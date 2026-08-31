"""Run and model-call audit records (PRD 15.5, 24.5-24.7).

After every model response the :class:`RunRecorder` builds a
:class:`margvia_domain.ModelCallSummary` — usage from the response
``usage_metadata``, deterministic cost via :mod:`margvia_pricing` at the call
time, prompt-template metadata from the stage constants, ADK ids from the
session/invocation, trace ids via :func:`margvia_obs.current_trace_ids` — and
persists it immediately. The :class:`~margvia_domain.AgentRunSummary`
accumulates across the run and MUST be finalized before the run is considered
complete: the workflow runner calls :meth:`RunRecorder.finalize` in a
``finally`` block (structural guarantee, PRD 15.5).

No prompt or response bodies are persisted (PRD 24.8) — only identifiers,
versions, latency, status, token usage and estimated cost.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Final

from margvia_domain import (
    AgentRunSummary,
    CausationRef,
    ContextProjection,
    ModelCallSummary,
    ModelUsage,
)
from margvia_domain.business_clock import business_now
from margvia_domain.ids import new_id
from margvia_obs import current_trace_ids
from margvia_platform.ports import Platform
from margvia_pricing import PricingCatalog, UsageBreakdown, estimate_cost

if TYPE_CHECKING:
    from .graph import StageCall, StageSpec

logger = logging.getLogger(__name__)

MODEL_CALLS = "model_calls"
AGENT_RUNS = "agent_runs"
ACTIONS = "actions"

#: The model name the CI/eval FakeGeminiLlm reports. Production code recognises
#: the deterministic double by this name rather than importing it, so the double
#: never enters an executable runtime's import path (PRD 15.3 runtime boundary).
DETERMINISTIC_MODEL_NAME: Final[str] = "fake-gemini"

#: Pricing alias: the CI/eval FakeGeminiLlm reports model "fake-gemini", which has
#: no entry in the demo pricing catalog. Pricing it as the primary model string
#: keeps the entire cost pipeline live in deterministic tests/evals (build plan FakeGeminiLlm
#: contract); the truthful model name is still persisted on the summary.
PRICING_MODEL_ALIASES: dict[str, str] = {DETERMINISTIC_MODEL_NAME: "gemini-3.7-flash"}


def _usage_from_metadata(metadata: Any) -> tuple[ModelUsage | None, UsageBreakdown | None]:
    """Map genai ``usage_metadata`` to the PRD 24.5 usage categories."""
    if metadata is None:
        return None, None
    usage = ModelUsage(
        prompt_tokens=metadata.prompt_token_count or 0,
        candidate_tokens=metadata.candidates_token_count or 0,
        cached_content_tokens=metadata.cached_content_token_count or 0,
        tool_use_prompt_tokens=metadata.tool_use_prompt_token_count or 0,
        thought_tokens=metadata.thoughts_token_count or 0,
        total_tokens=metadata.total_token_count or 0,
    )
    breakdown = UsageBreakdown(
        prompt_tokens=metadata.prompt_token_count,
        candidate_tokens=metadata.candidates_token_count,
        cached_content_tokens=metadata.cached_content_token_count,
        tool_use_prompt_tokens=metadata.tool_use_prompt_token_count,
        thought_tokens=metadata.thoughts_token_count,
        total_tokens=metadata.total_token_count,
    )
    return usage, breakdown


class RunRecorder:
    """Accumulates one bounded run's audit records and persists them."""

    def __init__(
        self,
        platform: Platform,
        *,
        workflow_run_id: str,
        trigger_type: str,
        trigger_ref: str,
        store_id: str,
        model_name: str,
        goal_id: str | None = None,
        incident_id: str | None = None,
        correlation_id: str | None = None,
        root_trigger_id: str | None = None,
        causation_ref: CausationRef | dict[str, str] | None = None,
        goal_version: int | None = None,
        adk_session_id: str | None = None,
        catalog: PricingCatalog | None = None,
    ) -> None:
        self._platform = platform
        self._store = platform.store
        self._clock = platform.clock
        self._model_name = model_name
        self._pricing_model = PRICING_MODEL_ALIASES.get(model_name, model_name)
        self._catalog = catalog or PricingCatalog.load_default()
        self._cost_total: Decimal | None = None
        self._finalized = False
        self._business_started_at: str | None = None
        #: Id of the most recently persisted ModelCallSummary. Artifacts written
        #: outside the run summary (the morning brief) cite the call that
        #: produced them, so the cost of a piece of merchant-facing prose is
        #: traceable to the exact billed call (PRD 24.5).
        self.last_model_call_id: str | None = None
        self.summary = AgentRunSummary(
            workflow_run_id=workflow_run_id,
            store_id=store_id,
            goal_id=goal_id,
            incident_id=incident_id,
            trigger_type=trigger_type,  # type: ignore[arg-type]
            trigger_ref=trigger_ref,
            correlation_id=correlation_id,
            root_trigger_id=root_trigger_id,
            causation_ref=causation_ref,
            goal_version=goal_version,
            adk_session_id=adk_session_id,
            started_at=platform.clock.now(),
            status="RUNNING",
        )

    @property
    def finalized(self) -> bool:
        return self._finalized

    @property
    def workflow_run_id(self) -> str:
        return self.summary.workflow_run_id

    async def start(self) -> None:
        """Backward-compatible alias for :meth:`start_or_resume`."""
        await self.start_or_resume()

    async def start_or_resume(self) -> None:
        """Start a new summary or resume the durable accounting for this run id."""
        existing = await self._store.get(AGENT_RUNS, self.summary.workflow_run_id)
        if existing is not None:
            await self._resume(existing)
            return

        trace_id, _span_id = current_trace_ids()
        self.summary.trace_id = trace_id or self.summary.trace_id
        # Merchant-facing DISPLAY stamp only (PRD 22.3 business trace): the
        # summary's started_at stays on the real clock — deterministic run
        # math must never read the interpolated virtual clock.
        self._business_started_at = (
            await business_now(self._store, self.summary.store_id, self._clock.now())
        ).isoformat()
        await self._persist_summary()

    async def _resume(self, existing: dict[str, Any]) -> None:
        """Reconcile a retry with the call ledger instead of zeroing billed usage."""
        summary_fields = AgentRunSummary.model_fields
        restored = AgentRunSummary.model_validate(
            {key: value for key, value in existing.items() if key in summary_fields}
        )
        restored.status = "RUNNING"
        restored.completed_at = None
        restored.retry_count += 1

        calls = await self._store.query(
            MODEL_CALLS,
            [("workflow_run_id", "==", restored.workflow_run_id)],
            order_by="started_at",
        )
        actions = await self._store.query(
            ACTIONS, [("workflow_run_id", "==", restored.workflow_run_id)]
        )
        totals = ModelUsage()
        cost_total = Decimal(0)
        has_cost = False
        for call in calls:
            stage = str(call.get("agent_stage") or "")
            if stage and stage not in restored.agents_visited:
                restored.agents_visited.append(stage)
            usage = call.get("usage") or {}
            totals = ModelUsage(
                prompt_tokens=totals.prompt_tokens + int(usage.get("prompt_tokens") or 0),
                candidate_tokens=(
                    totals.candidate_tokens + int(usage.get("candidate_tokens") or 0)
                ),
                cached_content_tokens=(
                    totals.cached_content_tokens
                    + int(usage.get("cached_content_tokens") or 0)
                ),
                tool_use_prompt_tokens=(
                    totals.tool_use_prompt_tokens
                    + int(usage.get("tool_use_prompt_tokens") or 0)
                ),
                thought_tokens=totals.thought_tokens
                + int(usage.get("thought_tokens") or 0),
                total_tokens=totals.total_tokens + int(usage.get("total_tokens") or 0),
            )
            call_cost = call.get("estimated_cost_usd")
            if call_cost is not None:
                cost_total += Decimal(str(call_cost))
                has_cost = True

        restored.model_call_count = len(calls)
        restored.tool_call_count = sum(
            1 for action in actions if action.get("status") != "SKIPPED_IDEMPOTENT"
        )
        restored.token_totals = totals
        restored.estimated_model_cost_usd = cost_total if has_cost else None
        self.summary = restored
        self._cost_total = cost_total if has_cost else None
        if calls:
            self.last_model_call_id = str(calls[-1].get("model_call_id") or "") or None
        self._business_started_at = existing.get("business_started_at")
        await self._persist_summary()

    async def record_model_call(
        self, spec: StageSpec, call: StageCall, *, status: str
    ) -> ModelCallSummary:
        """Persist one ModelCallSummary (PRD 24.5) and fold it into the run summary."""
        usage, breakdown = _usage_from_metadata(call.usage_metadata)
        started_at = self._clock.now()
        cost = estimate_cost(breakdown, self._pricing_model, started_at, self._catalog)
        trace_id, span_id = current_trace_ids()
        summary = ModelCallSummary(
            model_call_id=new_id("llm"),
            workflow_run_id=self.summary.workflow_run_id,
            goal_id=self.summary.goal_id,
            incident_id=self.summary.incident_id,
            agent_stage=spec.name,
            adk_session_id=self.summary.adk_session_id,
            adk_invocation_id=call.adk_invocation_id,
            adk_event_id=call.adk_event_id,
            model=self._model_name,
            model_version=call.model_version,
            prompt_template_id=spec.prompt_template_id,
            prompt_template_version=spec.prompt_template_version,
            prompt_template_hash=spec.prompt_template_hash,
            started_at=started_at,
            latency_ms=max(0, call.latency_ms),
            status=status,
            usage=usage,
            pricing_catalog_version=cost.pricing_catalog_version,
            estimated_cost_usd=cost.estimated_cost_usd,
            trace_id=trace_id,
            span_id=span_id,
            store_id=self.summary.store_id,
        )
        await self._store.put(
            MODEL_CALLS, summary.model_call_id, summary.model_dump(mode="json")
        )
        self.last_model_call_id = summary.model_call_id

        self.summary.model_call_count += 1
        if spec.name not in self.summary.agents_visited:
            self.summary.agents_visited.append(spec.name)
        if usage is not None:
            totals = self.summary.token_totals
            self.summary.token_totals = ModelUsage(
                prompt_tokens=totals.prompt_tokens + usage.prompt_tokens,
                candidate_tokens=totals.candidate_tokens + usage.candidate_tokens,
                cached_content_tokens=(
                    totals.cached_content_tokens + usage.cached_content_tokens
                ),
                tool_use_prompt_tokens=(
                    totals.tool_use_prompt_tokens + usage.tool_use_prompt_tokens
                ),
                thought_tokens=totals.thought_tokens + usage.thought_tokens,
                total_tokens=totals.total_tokens + usage.total_tokens,
            )
        if cost.estimated_cost_usd is not None:
            self._cost_total = (self._cost_total or Decimal(0)) + cost.estimated_cost_usd
            self.summary.estimated_model_cost_usd = self._cost_total
        return summary

    def record_stage(self, name: str) -> None:
        """Record a visited deterministic stage (PRD 24.6 'agents and stages visited')."""
        if name not in self.summary.agents_visited:
            self.summary.agents_visited.append(name)

    async def record_context_projection(self, record: dict[str, Any]) -> None:
        """Persist what LoadContext received vs what the LLM stages were shown.

        Written as soon as the context is projected — before any model call —
        so the window exists even for a run that later fails (PRD 7.10: the
        Console shows the persisted projection, never a re-derivation).
        """
        self.summary.context_projection = ContextProjection.model_validate(record)
        await self._persist_summary()

    async def record_schema_repair(self) -> None:
        """Persist the repair boundary before the second billed model attempt."""
        self.summary.schema_repair_count += 1
        self.summary.retry_count += 1
        await self._persist_summary()

    def record_tool_calls(self, count: int) -> None:
        self.summary.tool_call_count += max(0, count)

    def record_error(self, message: str) -> None:
        self.summary.errors.append(message)

    def set_selected_plan(self, plan_id: str | None) -> None:
        self.summary.selected_plan_id = plan_id

    async def record_adk_invocation(self, invocation_id: str) -> None:
        """Persist the outer root before any workflow node can fail."""
        self.summary.adk_invocation_id = invocation_id
        await self._persist_summary()

    async def finalize(self, status: str) -> AgentRunSummary:
        """Complete and persist the run summary. Idempotent; the run is not
        complete until this has happened (PRD 15.5)."""
        if self._finalized:
            return self.summary
        self._finalized = True
        self.summary.status = status
        self.summary.completed_at = self._clock.now()
        trace_id, _span_id = current_trace_ids()
        if self.summary.trace_id is None:
            self.summary.trace_id = trace_id
        await self._persist_summary()
        return self.summary

    async def _persist_summary(self) -> None:
        doc = self.summary.model_dump(mode="json")
        if self._business_started_at is not None:
            doc["business_started_at"] = self._business_started_at
        try:
            await self._store.put(AGENT_RUNS, self.summary.workflow_run_id, doc)
        except Exception:
            # The audit write is mandatory in spirit, but a mid-run snapshot
            # failure must not kill the business flow; finalize() retries the put.
            logger.exception(
                "failed to persist agent run summary %s", self.summary.workflow_run_id
            )
            if self._finalized:
                raise
