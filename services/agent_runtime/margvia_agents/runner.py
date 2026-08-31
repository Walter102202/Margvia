"""Bounded agent workflow run (PRD 9.2, 15.1).

One trigger (signal, daily review, goal activation or verification replan)
becomes one bounded run: a ``workflow_run_id`` derived from the trigger's
identity (:func:`derive_workflow_run_id`, so a Pub/Sub redelivery maps to the
SAME run and its Tool Gateway idempotency keys) mapped to a native ADK
session, an OpenTelemetry trace, and the fixed stage sequence

``LoadContext -> CommerceDirector -> ActionPlanner -> DeterministicSimulation
-> PolicyGate -> RiskAuditor -> PlanSelector -> ActionExecutor ->
ScheduleVerification``

where every deterministic stage is plain Python wrapped in ``business_span``
and every LLM stage is a real ADK ``LlmAgent`` invocation. Structural
guarantees:

- The RiskAuditor receives ONLY policy-passing plans, so it can never resurrect
  a gate failure (PRD 15.2, 16.3).
- A schema violation performs one repair retry, then marks the run
  ``FAILED_SCHEMA`` with zero tool calls (PRD 15.3) — execution code is only
  reachable after every stage validated.
- The AgentRunSummary is finalized in a ``finally`` block, so no run completes
  without its summary (PRD 15.5).

Plan execution is delegated over HTTP to the commerce API
(``POST /internal/plans/execute``, WF3 addendum item 2): agent-runtime never
writes commerce collections (WF3 addendum item 7).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from google.adk.models.base_llm import BaseLlm
from google.adk.sessions import InMemorySessionService
from margvia_domain import (
    TOOL_NAMES,
    CandidatePlan,
    CausationRef,
    ExecuteActionDirective,
    GoalContract,
    Incident,
    IncidentStatus,
    PlanStep,
    PolicyResult,
    SimulationResult,
    VerificationPolicy,
    VerificationRun,
    validate_contract,
)
from margvia_domain.business_clock import (
    business_day_date,
    business_day_index,
    business_now,
    business_now_from_run,
    latest_scenario_run,
)
from margvia_domain.ids import new_id
from margvia_obs import bind_log_context, business_span, current_trace_ids, inject_headers
from margvia_platform.ports import Platform, VersionConflictError
from margvia_policy import Ranking, evaluate_plan, rank_plans
from margvia_pricing import PricingCatalog
from margvia_sim import simulate_plan

from .agents import (
    action_planner,
    commerce_director,
    morning_brief,
    objective_compiler,
    risk_auditor,
)
from .agents.schemas import (
    POLICY_ONLY_PARAMETER_KEYS,
    CandidatePlanSet,
    CompiledGoal,
    Diagnosis,
    MorningBrief,
    RiskAudit,
)
from .channels import ConsoleThreadChannel, MerchantInterventionChannel
from .context import (
    INCIDENTS,
    MissingContextError,
    RunContext,
    auditor_context,
    context_projection_record,
    director_context,
    load_run_context,
    morning_brief_context,
    parse_model,
    planner_context,
)
from .graph import SchemaViolationError, StageError, StageInvoker
from .intervention_verification import resolve_directed_verification
from .memory import merge_memory_flags, repeated_harmful_flags
from .notices import announce_decision, build_action_notice, business_occurred_at
from .recorder import AGENT_RUNS, DETERMINISTIC_MODEL_NAME, RunRecorder
from .verifier import horizon_bounded_window, read_metric, window_seconds

logger = logging.getLogger(__name__)

PLANS = "plans"
VERIFICATIONS = "verifications"
#: One merchant-facing morning brief per (goal, business date).
DAILY_BRIEFS = "daily_briefs"

MERCHANT_EDIT_PATHS = {
    "objective.metric",
    "objective.direction",
    "objective.target_value",
    "objective.comparison_baseline",
    "horizon.start_at",
    "horizon.end_at",
    "horizon.timezone",
    "hard_constraints.minimum_gross_margin_pct",
    "hard_constraints.maximum_marketing_spend",
    "risk_constraints.maximum_price_change_pct_per_action",
    "risk_constraints.maximum_discount_pct",
    "risk_constraints.maximum_stockout_probability_after_action",
    "risk_constraints.maximum_expected_downside",
    "risk_constraints.minimum_plan_confidence",
    "allowed_actions",
    "autonomy_mode",
}

PRODUCER_VERSION = "0.1.0"


def _every_action_plan_was_removed(
    candidates: list[CandidatePlan],
    policies: dict[str, PolicyResult],
    audit_blocked: set[str],
) -> bool:
    """True when nothing the agent could have executed reached the ranking.

    Separates the two causes of ``selected is None``. A plan with zero steps is
    the planner's own ``NO_ACTION`` candidate (PRD 15.2), never something that
    could be blocked, so only plans with steps count: if the agent proposed
    action plans and the gate or the auditor removed all of them, the outcome
    is a genuine block. If any survived — or the agent proposed no action plan
    at all — nothing was forbidden and the ranking simply scored none above
    zero (PRD 16.4), which is a judgement, not a rejection.
    """
    action_plans = [plan for plan in candidates if plan.steps]
    if not action_plans:
        return False
    return not any(
        policies[plan.plan_id].allowed and plan.plan_id not in audit_blocked
        for plan in action_plans
    )


def _catalog_prices(catalog: list[dict[str, Any]]) -> dict[str, float]:
    """``sku -> current price`` read from the store catalog, for the policy gate."""
    prices: dict[str, float] = {}
    for item in catalog:
        sku = item.get("sku")
        price = item.get("price")
        if isinstance(sku, str) and isinstance(price, int | float) and not isinstance(price, bool):
            prices[sku] = float(price)
    return prices


#: Run statuses that are not a decision: a redelivery re-runs them under the
#: same id instead of being echoed as a duplicate (see ``BoundedRunEngine.run``).
UNDECIDED_RUN_STATUSES: frozenset[str] = frozenset({"RUNNING", "FAILED"})


def derive_workflow_run_id(
    trigger: TriggerPayload, *, replan_count: int | None
) -> str | None:
    """Deterministic ``workflow_run_id`` for one trigger delivery (PRD 12.4, 26).

    Pub/Sub and Cloud Tasks are at-least-once and the Tool Gateway idempotency
    key is ``{workflow_run_id}:{plan_id}:step-N`` with ``plan_id`` itself
    derived from the run id — so the key can only protect a redelivery when
    the run id is a pure function of WHAT was delivered. The identity is:

    - the trigger type;
    - its delivery reference — the verification run for a verifier replan
      (``trigger_type == "verification"``: the replan trigger also carries
      the incident's signal id, which is the same for every replan of that
      incident), otherwise the signal, else the root event of a daily review
      or goal activation, else the correlation id;
    - the incident and its ``replan_count`` (incremented by the transition
      to ``REPLANNING`` before the replan is triggered);
    - the goal version.

    A redelivery of the same trigger reproduces the id; a verifier-driven
    replan (new verification ref AND replan count) is a new run. Returns
    ``None`` when the trigger carries no delivery reference at all (the
    Terraform horizon-check Scheduler job posts a bare
    ``{trigger_type, store_id}``): nothing identifies one delivery there, so
    the caller mints a fresh id and nothing is deduplicated. Directed and
    eval runs pass their own id and never call this.
    """
    if trigger.trigger_type == "verification":
        delivery_ref = trigger.ref_id or trigger.signal_id
    else:
        delivery_ref = trigger.signal_id or trigger.ref_id
    delivery_ref = delivery_ref or trigger.root_trigger_id or trigger.correlation_id
    if not delivery_ref:
        return None
    identity = ":".join(
        (
            trigger.trigger_type,
            delivery_ref,
            trigger.incident_id or "",
            str(trigger.goal_version or ""),
            str(replan_count if replan_count is not None else ""),
        )
    )
    return "run_" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]


def _parse_business_at(value: str | None) -> datetime | None:
    """Parse a trigger's ``occurred_at`` into an aware UTC instant."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def morning_brief_id(goal_id: str, business_date: str) -> str:
    """Deterministic ``daily_briefs`` id: one brief per goal per business date.

    Business identity, never a minted id — a redelivered daily review resolves
    to the same document and is never written (or billed) twice.
    """
    identity = f"{goal_id}:{business_date}"
    return "brief_" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]


def derive_verification_id(workflow_run_id: str, plan_id: str) -> str:
    """Return the stable one-verification identity for a selected run plan."""
    identity = f"{workflow_run_id}:{plan_id}:outcome"
    return "ver_" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]


def verification_task_name(verification_id: str, attempt: int) -> str:
    """Cloud-Tasks-safe stable name for one verification delivery attempt."""
    identity = f"{verification_id}:{attempt}"
    return "verification-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]


def persisted_tool_call_count(execution: dict[str, Any]) -> int:
    """Count gateway results that created work, excluding idempotent echoes."""
    results = list(execution.get("step_results") or []) + list(
        execution.get("compensation_results") or []
    )
    return sum(
        1 for result in results if result.get("status") != "SKIPPED_IDEMPOTENT"
    )


@dataclass
class TriggerPayload:
    """WF3 addendum item 1 trigger payload (plus the internal ``ref_id``)."""

    trigger_type: str
    store_id: str
    goal_id: str | None = None
    signal_id: str | None = None
    incident_id: str | None = None
    correlation_id: str | None = None
    root_trigger_id: str | None = None
    occurred_at: str | None = None
    ref_id: str | None = None
    merchant_instruction_id: str | None = None
    goal_version: int | None = None
    causation_ref: CausationRef | dict[str, str] | None = None
    preferred_tools: list[str] | None = None
    excluded_tools: list[str] | None = None
    #: Daily review only (design extension over PRD 9.3): the deterministic
    #: gate verdict and the facts behind it, carried on the trigger because the
    #: signal worker now publishes BOTH outcomes — ``TRIGGERED`` runs the
    #: planning stages, ``SUPPRESSED`` runs only the morning brief.
    gate_decision: str | None = None
    gate: dict[str, Any] | None = None
    #: Business day the review covers (the scenario timeline's ``virtual_day``).
    day_index: int | None = None

    @classmethod
    def from_payload(cls, data: dict[str, Any], *, default_store_id: str) -> TriggerPayload:
        return cls(
            trigger_type=str(data.get("trigger_type", "signal")),
            store_id=str(data.get("store_id") or default_store_id),
            goal_id=data.get("goal_id"),
            signal_id=data.get("signal_id"),
            incident_id=data.get("incident_id"),
            correlation_id=data.get("correlation_id"),
            root_trigger_id=data.get("root_trigger_id"),
            occurred_at=data.get("occurred_at"),
            ref_id=data.get("ref_id"),
            merchant_instruction_id=data.get("merchant_instruction_id"),
            goal_version=data.get("goal_version"),
            causation_ref=data.get("causation_ref"),
            preferred_tools=list(data.get("preferred_tools") or []),
            excluded_tools=list(data.get("excluded_tools") or []),
            gate_decision=(
                str(data["gate_decision"]) if data.get("gate_decision") else None
            ),
            gate=data.get("gate") if isinstance(data.get("gate"), dict) else None,
            day_index=(
                int(data["day_index"])
                if isinstance(data.get("day_index"), int)
                and not isinstance(data.get("day_index"), bool)
                else None
            ),
        )


def simulation_seed_key(trigger: TriggerPayload, ctx: RunContext) -> str:
    """Business identity of a bounded run, for the simulation seed.

    Store, trigger type, the signal type and entity ids the run responds to,
    the goal version and the incident's replan count: everything that makes
    two runs "the same decision", and nothing minted per delivery (run,
    signal and incident ids are uuids). The same decision in another process
    draws the same Monte-Carlo samples and reaches the same verdict.
    """
    signal_type = ""
    entity_ids: list[str] = []
    replan_count = 0
    if ctx.signal is not None:
        signal_type = str(getattr(ctx.signal.type, "value", ctx.signal.type))
        entity_ids = [str(entity) for entity in ctx.signal.entity_ids]
    if ctx.incident is not None:
        signal_type = signal_type or str(
            getattr(ctx.incident.signal_type, "value", ctx.incident.signal_type)
        )
        entity_ids = entity_ids or [str(entity) for entity in ctx.incident.entity_ids]
        replan_count = int(ctx.incident.replan_count)
    return ":".join(
        [
            ctx.goal.store_id,
            trigger.trigger_type,
            signal_type,
            ",".join(sorted(entity_ids)),
            str(ctx.goal.version),
            str(replan_count),
        ]
    )


class BoundedRunEngine:
    """Executes bounded agent workflow runs against a Platform + model backend."""

    def __init__(
        self,
        platform: Platform,
        model: BaseLlm | str,
        *,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        session_service: InMemorySessionService | None = None,
        pricing_catalog: PricingCatalog | None = None,
        channel: MerchantInterventionChannel | None = None,
    ) -> None:
        self._platform = platform
        #: Outbound merchant channel (design extension): fired by code on
        #: state transitions, never a tool the model can pick; every send is
        #: best-effort and happens AFTER the decision is persisted.
        self.channel: MerchantInterventionChannel = channel or ConsoleThreadChannel()
        self._store = platform.store
        self._clock = platform.clock
        self._settings = platform.settings
        self._client_factory = http_client_factory or (lambda: httpx.AsyncClient())
        self._session_service = session_service or InMemorySessionService()
        self.stage_invoker = StageInvoker(
            model,
            self._session_service,
            max_output_tokens=self._settings.model_max_output_tokens,
            planner_max_output_tokens=self._settings.model_planner_max_output_tokens,
        )
        self.pricing_catalog = pricing_catalog or PricingCatalog.load_default()
        self.model_name = model if isinstance(model, str) else model.model
        #: True when a real provider drives the stages. Stage contracts that only
        #: a real model can satisfy (context-bound post-validators) are bound only
        #: then. This keys on the INJECTED model, never on settings.model_backend:
        #: Settings no longer accepts "fake" at all, so a settings-based check is
        #: always true and would silently bind the contract to the deterministic
        #: double, which does not propose the alternatives the contract demands.
        self.real_model = self.model_name != DETERMINISTIC_MODEL_NAME
        from .workflows.compilation import GoalCompilationWorkflowRuntime
        from .workflows.directed import DirectedWorkflowRuntime
        from .workflows.morning_brief import MorningBriefWorkflowRuntime
        from .workflows.runtime import DecisionWorkflowRuntime

        self.workflow_runtime = DecisionWorkflowRuntime(self)
        self.directed_workflow_runtime = DirectedWorkflowRuntime(self)
        self.goal_compilation_workflow_runtime = GoalCompilationWorkflowRuntime(self)
        self.morning_brief_workflow_runtime = MorningBriefWorkflowRuntime(self)

    # ------------------------------------------------------------------ utils

    @staticmethod
    def new_run_id() -> str:
        return new_id("run")

    @staticmethod
    def derive_seed(key: str) -> int:
        """Deterministic simulation seed derived from ``key``.

        ``key`` must be business identity (:func:`simulation_seed_key`), never
        a freshly minted id: run ids are uuids, and a seed hashed from one made
        the Monte-Carlo stockout estimate — and with it policy rule 4 on a
        borderline plan — differ between two runs of the same scenario. The
        evals pass their case-derived run id here on purpose (deterministic).
        """
        return int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16)

    @staticmethod
    def apply_outcome_memory(
        passing: list[CandidatePlan],
        ctx: RunContext,
        audit: RiskAudit | None,
        audit_blocked: set[str],
    ) -> tuple[RiskAudit | None, set[str]]:
        """Outcome memory guard (PRD 15.4), merged into the audit verdict.

        Runs after the policy gate over the gate-passing plans only and — like
        the RiskAuditor — can only remove: a plan whose step repeats a
        ``(tool, entity, direction)`` the goal already verified HARMFUL (or
        rolled back) is blocked with a ``REPEATS_HARMFUL_ACTION`` flag and
        persists as ``REJECTED_AUDIT``. The prompts ask the planner and the
        auditor to remember the same thing; this is the half that does not
        depend on the model.
        """
        flags = repeated_harmful_flags(
            [
                {
                    "plan_id": plan.plan_id,
                    "steps": [step.model_dump() for step in plan.steps],
                }
                for plan in passing
            ],
            ctx.prior_outcomes,
            catalog=ctx.catalog,
            storefront=ctx.storefront,
        )
        for _flag in flags:
            logger.info("audit.memory_blocked")
        return merge_memory_flags(audit, audit_blocked, flags)

    async def _resolve_run_id(self, trigger: TriggerPayload) -> str | None:
        """The trigger-derived run id, or ``None`` when nothing identifies the delivery."""
        replan_count: int | None = None
        if trigger.incident_id:
            doc = await self._store.get(INCIDENTS, trigger.incident_id)
            if doc is not None:
                replan_count = int(doc.get("replan_count") or 0)
        return derive_workflow_run_id(trigger, replan_count=replan_count)

    async def _decided_summary(self, workflow_run_id: str) -> dict[str, Any] | None:
        """The persisted summary of a run with this id that reached a decision.

        ``RUNNING`` (the previous delivery died mid-run) and the generic
        ``FAILED`` (an unexpected exception — re-raised so the transport
        redelivers — or a stage/infra error) are NOT decisions: the retry
        must run again under the same id. Every other status is a recorded
        outcome and a redelivery is answered with it.
        """
        doc = await self._store.get(AGENT_RUNS, workflow_run_id)
        if doc is None or doc.get("status") in UNDECIDED_RUN_STATUSES:
            return None
        if not doc.get("completed_at"):
            return None
        summary = {key: value for key, value in doc.items() if not key.startswith("_")}
        summary["duplicate"] = True
        return summary

    async def _recover_completed_decision(
        self,
        workflow_run_id: str,
        recorder: RunRecorder,
        trigger: TriggerPayload,
    ) -> str | None:
        """Resume the durable tail after planning has already executed a tool.

        The selected plan, pre-action verification intent, simulation,
        execution result and task are checkpoints. A directed plan whose
        Commerce response was lost is replayed with the same idempotency key;
        once execution exists, recovery only finishes incident state,
        verification scheduling, notice audit and the summary.
        """
        plans = await self._store.query(
            PLANS, [("workflow_run_id", "==", workflow_run_id)]
        )
        for plan in plans:
            if not plan.get("selected"):
                continue
            selected = CandidatePlan.model_validate(
                {key: plan.get(key) for key in CandidatePlan.model_fields}
            )
            recorder.set_selected_plan(selected.plan_id)
            directed = plan.get("selection_basis") == "merchant_instruction"
            execution = plan.get("execution") or {}
            if not execution.get("status"):
                verification_intent = plan.get("verification_intent")
                simulation = plan.get("simulation")
                if (
                    not directed
                    or not isinstance(verification_intent, dict)
                    or not isinstance(simulation, dict)
                ):
                    continue
                context = await load_run_context(
                    self._platform,
                    store_id=trigger.store_id,
                    goal_id=trigger.goal_id,
                    signal_id=trigger.signal_id,
                    incident_id=trigger.incident_id,
                )
                execution = await self._execute_plan(
                    selected,
                    context,
                    recorder,
                    trigger,
                    SimulationResult.model_validate(simulation),
                )
                recorder.record_stage("ActionExecutor")
                recorder.record_tool_calls(persisted_tool_call_count(execution))
                await self._store.patch(
                    PLANS,
                    selected.plan_id,
                    {"execution": execution, "status": "EXECUTED"},
                )
            terminal_stages = (
                [
                    "LoadContext",
                    "DeterministicSimulation",
                    "PolicyGate",
                    "RiskAuditor",
                    "PlanSelector",
                    "ActionExecutor",
                ]
                if directed
                else [
                    "LoadContext",
                    "CommerceDirector",
                    "ActionPlanner",
                    "DeterministicSimulation",
                    "PolicyGate",
                    "RiskAuditor",
                    "PlanSelector",
                    "ActionExecutor",
                ]
            )
            incident: Incident | None = None
            if trigger.incident_id:
                incident_doc = await self._store.get(INCIDENTS, trigger.incident_id)
                incident = parse_model(Incident, incident_doc) if incident_doc else None

            if execution.get("status") != "SUCCESS":
                recorder.summary.agents_visited = terminal_stages
                recorder.record_error(
                    f"plan execution {execution.get('status')} at step "
                    f"{execution.get('failed_step')}"
                )
                if incident is not None and incident.status is IncidentStatus.EXECUTING:
                    incident.transition(IncidentStatus.MONITORING)
                    incident.transition(IncidentStatus.FAILED)
                    await self._patch_incident(incident)
                return "FAILED_EXECUTION"

            verification = await self._store.get(
                VERIFICATIONS,
                derive_verification_id(workflow_run_id, selected.plan_id),
            )
            if verification is None or not verification.get("task_id"):
                verification_intent = plan.get("verification_intent")
                if not isinstance(verification_intent, dict):
                    return None
                if incident is not None and incident.status is IncidentStatus.EXECUTING:
                    incident.transition(IncidentStatus.MONITORING)
                    await self._patch_incident(incident)
                verification = await self._schedule_verification(
                    selected,
                    None,
                    execution,
                    recorder,
                    trigger,
                    intent=verification_intent,
                )
            terminal_stages.append("ScheduleVerification")
            recorder.summary.agents_visited = terminal_stages
            if incident is not None:
                await self._announce_action(incident, selected, verification)
            return "SUCCESS"
        return None

    # -------------------------------------------------------------------- run

    async def run(
        self, trigger: TriggerPayload, *, workflow_run_id: str | None = None
    ) -> dict[str, Any]:
        """Execute one bounded workflow run; returns the finalized run summary.

        Without an explicit ``workflow_run_id`` the id is derived from the
        trigger (:func:`derive_workflow_run_id`) and a delivery whose run
        already reached a decision is answered with that run's persisted
        summary (``duplicate: true``) — no stage runs, no tool executes
        twice. A run still ``RUNNING`` (the previous delivery died mid-run)
        or ``FAILED`` (unexpected exception, re-raised so the transport
        redelivers) is retried under the same id, where the Tool Gateway
        replays applied steps as ``SKIPPED_IDEMPOTENT``. A trigger with no
        delivery reference (bare scheduler payload) gets a fresh id and is
        never deduplicated.
        """
        if workflow_run_id is None:
            workflow_run_id = await self._resolve_run_id(trigger)
            if workflow_run_id is None:
                workflow_run_id = self.new_run_id()
            else:
                decided = await self._decided_summary(workflow_run_id)
                if decided is not None:
                    logger.warning("agent_run.duplicate_delivery_suppressed")
                    return decided
        bind_log_context(
            store_id=trigger.store_id,
            goal_id=trigger.goal_id,
            signal_id=trigger.signal_id,
            incident_id=trigger.incident_id,
            correlation_id=trigger.correlation_id,
            root_trigger_id=trigger.root_trigger_id,
            causation_ref=trigger.causation_ref,
            goal_version=trigger.goal_version,
            workflow_run_id=workflow_run_id,
        )
        recorder = RunRecorder(
            self._platform,
            workflow_run_id=workflow_run_id,
            trigger_type=trigger.trigger_type,
            trigger_ref=trigger.ref_id
            or trigger.signal_id
            or trigger.incident_id
            or trigger.goal_id
            or trigger.store_id,
            store_id=trigger.store_id,
            model_name=self.model_name,
            goal_id=trigger.goal_id,
            incident_id=trigger.incident_id,
            correlation_id=trigger.correlation_id,
            root_trigger_id=trigger.root_trigger_id,
            causation_ref=trigger.causation_ref,
            goal_version=trigger.goal_version,
            adk_session_id=workflow_run_id,  # workflow_run_id maps to the ADK session
            catalog=self.pricing_catalog,
        )
        status = "FAILED"
        try:
            with business_span(
                "agent_run",
                {
                    "workflow_run_id": workflow_run_id,
                    "trigger_type": trigger.trigger_type,
                    "store_id": trigger.store_id,
                    "goal_id": trigger.goal_id or "",
                    "signal_id": trigger.signal_id or "",
                    "incident_id": trigger.incident_id or "",
                    "correlation_id": trigger.correlation_id or "",
                    "root_trigger_id": trigger.root_trigger_id or "",
                },
            ):
                logger.info("agent_run.started")
                await recorder.start()
                status = await self._recover_completed_decision(
                    workflow_run_id, recorder, trigger
                )
                if status is None:
                    status = await self._run_stages(trigger, recorder)
        except SchemaViolationError as exc:
            recorder.record_error(f"{exc.stage}: {exc.detail}"[:500])
            status = "FAILED_SCHEMA"
            await self._close_incident_failed_schema(trigger, recorder)
        except MissingContextError as exc:
            recorder.record_error(str(exc))
            status = "FAILED_PRECONDITION"
        except StageError as exc:
            recorder.record_error(str(exc))
            status = "FAILED"
        except Exception as exc:
            recorder.record_error(f"{type(exc).__name__}: {exc}"[:500])
            status = "FAILED"
            raise
        finally:
            # Structural PRD 15.5 guarantee: the run cannot be considered
            # complete until the AgentRunSummary is finalized.
            if not recorder.finalized:
                await recorder.finalize(status)
            logger.info("agent_run.completed")
        return recorder.summary.model_dump(mode="json")

    async def run_directed(
        self,
        trigger: TriggerPayload,
        directive: ExecuteActionDirective,
        *,
        workflow_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Run one merchant-selected plan through simulation, policy, audit and tools."""
        workflow_run_id = workflow_run_id or self.new_run_id()
        recorder = RunRecorder(
            self._platform,
            workflow_run_id=workflow_run_id,
            trigger_type="merchant_instruction",
            trigger_ref=trigger.merchant_instruction_id or trigger.incident_id or "",
            store_id=trigger.store_id,
            model_name=self.model_name,
            goal_id=trigger.goal_id,
            incident_id=trigger.incident_id,
            correlation_id=trigger.correlation_id,
            root_trigger_id=trigger.root_trigger_id,
            causation_ref=trigger.causation_ref,
            goal_version=trigger.goal_version,
            adk_session_id=workflow_run_id,
            catalog=self.pricing_catalog,
        )
        status = "FAILED"
        try:
            await recorder.start()
            recovered = await self._recover_completed_decision(
                workflow_run_id, recorder, trigger
            )
            if recovered is not None:
                status = recovered
                await recorder.finalize(status)
                return recorder.summary.model_dump(mode="json")
            if self._settings.agent_orchestrator == "workflow":
                outcome = await self.directed_workflow_runtime.execute(
                    trigger, directive, recorder
                )
                status = outcome.status
                await recorder.finalize(status)
                return recorder.summary.model_dump(mode="json")
            ctx = await load_run_context(
                self._platform,
                store_id=trigger.store_id,
                goal_id=trigger.goal_id,
                signal_id=trigger.signal_id,
                incident_id=trigger.incident_id,
            )
            recorder.record_stage("LoadContext")
            await self._record_context_projection(ctx, recorder)
            recorder.summary.goal_id = ctx.goal.goal_id
            recorder.summary.goal_version = trigger.goal_version or ctx.goal.version
            incident = ctx.incident
            if incident is None:
                raise MissingContextError("directed intervention requires an incident")
            if incident.status in {
                IncidentStatus.POLICY_BLOCKED,
                IncidentStatus.NO_ACTION,
                IncidentStatus.FAILED,
            }:
                incident.transition_merchant(IncidentStatus.PLANNING)
            elif incident.status is not IncidentStatus.PLANNING:
                raise MissingContextError(
                    f"incident {incident.incident_id} cannot run a directed action from "
                    f"{incident.status.value}"
                )
            if workflow_run_id not in incident.workflow_run_ids:
                incident.workflow_run_ids.append(workflow_run_id)
            await self._patch_incident(incident)
            verification = await resolve_directed_verification(
                self._store, incident.incident_id, incident.signal_type
            )
            if verification is None:
                status = "NO_VERIFICATION_POLICY"
            else:
                directed_plan_id = (
                    "plan_"
                    + hashlib.sha256(
                        f"{workflow_run_id}:merchant-directed".encode()
                    ).hexdigest()[:12]
                )
                plan = CandidatePlan(
                    plan_id=directed_plan_id,
                    incident_id=incident.incident_id,
                    goal_version=trigger.goal_version or ctx.goal.version,
                    hypothesis="Merchant selected an exact incident action.",
                    steps=[
                        PlanStep(
                            step=1,
                            tool=directive.tool,
                            parameters=dict(directive.parameters),
                        )
                    ],
                    verification=verification,
                )
                status = await self._run_directed_candidate(
                    trigger=trigger,
                    recorder=recorder,
                    ctx=ctx,
                    incident=incident,
                    plan=plan,
                )
        except MissingContextError as exc:
            recorder.record_error(str(exc))
            if status == "FAILED":
                status = "FAILED_PRECONDITION"
        except (SchemaViolationError, StageError) as exc:
            recorder.record_error(str(exc))
            status = "FAILED"
        except Exception as exc:
            recorder.record_error(f"{type(exc).__name__}: {exc}"[:500])
            status = "FAILED"
            raise
        finally:
            if not recorder.finalized:
                await recorder.finalize(status)
        return recorder.summary.model_dump(mode="json")

    async def _run_directed_candidate(
        self,
        *,
        trigger: TriggerPayload,
        recorder: RunRecorder,
        ctx: RunContext,
        incident: Incident,
        plan: CandidatePlan,
    ) -> str:
        seed = self.derive_seed(simulation_seed_key(trigger, ctx))
        simulation = simulate_plan(plan, ctx.snapshot, ctx.goal, ctx.sim_config, seed=seed)
        recorder.record_stage("DeterministicSimulation")
        strict_skus = (
            set(incident.entity_ids)
            if incident.signal_type == "inventory_plan_at_risk"
            else set()
        )
        policy = evaluate_plan(
            plan,
            simulation,
            ctx.goal,
            remaining_budget=ctx.remaining_budget,
            locked_entity_ids=set(ctx.locked_entity_ids),
            registered_tools=set(TOOL_NAMES),
            rollback_available=True,
            current_prices=_catalog_prices(ctx.catalog),
            strict_improvement_skus=strict_skus,
        )
        recorder.record_stage("PolicyGate")
        audit: RiskAudit | None = None
        audit_blocked: set[str] = set()
        if policy.allowed:
            session_id = await self.stage_invoker.ensure_session(recorder.workflow_run_id)
            output = await self.stage_invoker.invoke(
                risk_auditor.spec(),
                session_id,
                auditor_context(
                    ctx,
                    [
                        {
                            "plan_id": plan.plan_id,
                            "hypothesis": plan.hypothesis,
                            "steps": [step.model_dump() for step in plan.steps],
                        }
                    ],
                ),
                recorder,
            )
            assert isinstance(output, RiskAudit)
            audit = output
            audit_blocked = {
                flag.plan_id for flag in output.flags if flag.severity == "block"
            }
            # A merchant-directed call still traverses the outcome memory: a
            # repeat of a call the goal already verified HARMFUL is stopped by
            # the same deterministic guard (PRD 15.4; code controls).
            audit, audit_blocked = self.apply_outcome_memory(
                [plan], ctx, audit, audit_blocked
            )
        ranking = rank_plans([(plan, simulation, policy)])
        selected = plan if policy.allowed and plan.plan_id not in audit_blocked else None
        ranking = ranking.model_copy(update={"selected": selected})
        recorder.record_stage("PlanSelector")
        recorder.set_selected_plan(selected.plan_id if selected else None)
        await self._persist_plans(
            recorder,
            ctx,
            [plan],
            {plan.plan_id: simulation},
            {plan.plan_id: policy},
            audit,
            audit_blocked,
            ranking,
            selection_basis="merchant_instruction",
        )
        if not policy.allowed:
            incident.transition(IncidentStatus.POLICY_BLOCKED)
            await self._patch_incident(incident)
            from .interventions import create_intervention_request

            await create_intervention_request(
                self._platform,
                incident=incident,
                workflow_run_id=recorder.workflow_run_id,
                reason="POLICY_BLOCKED",
                reason_codes=list(policy.reason_codes),
                evaluated_values=dict(policy.evaluated_values),
                verification_policy=plan.verification,
                channel=self.channel,
            )
            return "REJECTED_POLICY"
        if selected is None:
            incident.transition(IncidentStatus.POLICY_BLOCKED)
            await self._patch_incident(incident)
            from .interventions import create_intervention_request

            await create_intervention_request(
                self._platform,
                incident=incident,
                workflow_run_id=recorder.workflow_run_id,
                reason="POLICY_BLOCKED",
                reason_codes=["AUDITOR_REJECTED"],
                verification_policy=plan.verification,
                channel=self.channel,
            )
            return "REJECTED_AUDIT"
        verification_intent = await self._prepare_verification_intent(
            selected, ctx, trigger
        )
        await self._store.patch(
            PLANS,
            selected.plan_id,
            {"verification_intent": verification_intent},
        )
        incident.transition(IncidentStatus.EXECUTING)
        await self._patch_incident(incident)
        execution = await self._execute_plan(selected, ctx, recorder, trigger, simulation)
        recorder.record_stage("ActionExecutor")
        recorder.record_tool_calls(persisted_tool_call_count(execution))
        await self._store.patch(
            PLANS, selected.plan_id, {"execution": execution, "status": "EXECUTED"}
        )
        if execution.get("status") != "SUCCESS":
            incident.transition(IncidentStatus.MONITORING)
            incident.transition(IncidentStatus.FAILED)
            await self._patch_incident(incident)
            return "FAILED_EXECUTION"
        incident.transition(IncidentStatus.MONITORING)
        await self._patch_incident(incident)
        verification = await self._schedule_verification(
            selected, ctx, execution, recorder, trigger
        )
        recorder.record_stage("ScheduleVerification")
        await self._announce_action(incident, selected, verification)
        return "SUCCESS"

    @staticmethod
    async def _record_context_projection(ctx: RunContext, recorder: RunRecorder) -> None:
        """Persist what LoadContext received vs what the LLM stages will be shown.

        Signal-triggered runs only: the signal's evidence and entity ids are the
        one channel where public commerce input reaches a stage context, and the
        projection is what stands between them (PRD 15.4 / 26 / 31).
        """
        if ctx.signal is None:
            return
        await recorder.record_context_projection(
            context_projection_record(
                evidence=ctx.signal.evidence, entity_ids=ctx.signal.entity_ids
            )
        )

    async def _run_stages(self, trigger: TriggerPayload, recorder: RunRecorder) -> str:
        """Run the decision stages, then — on a daily review — write the brief.

        The brief is prose ABOUT the day, not part of the day's decision: it is
        written whichever way the §9.3 gate went and whatever the decision
        turned out to be, and :meth:`_write_morning_brief` swallows its own
        failures so it can never change the outcome that reaches the merchant.
        """
        loaded: list[RunContext] = []
        try:
            if self._settings.agent_orchestrator == "workflow":
                outcome = await self.workflow_runtime.execute(trigger, recorder, loaded)
                return outcome.status
            return await self._run_decision_stages(trigger, recorder, loaded)
        finally:
            if trigger.trigger_type == "daily_review" and loaded:
                await self._write_morning_brief(trigger, loaded[0], recorder)

    async def _write_morning_brief(
        self, trigger: TriggerPayload, ctx: RunContext, recorder: RunRecorder
    ) -> dict[str, Any] | None:
        """Persist one ``daily_briefs`` document for this goal and business date.

        Idempotent per ``(goal_id, business_date)``: the id is derived from that
        pair, an existing brief short-circuits before the model call (a
        redelivered review must not be billed twice), and the write itself is
        create-only so two concurrent deliveries cannot both land.

        A schema failure after the single PRD 15.3 repair retry persists the
        brief as ``FAILED_SCHEMA`` with no prose. The run's decision, its
        status and its executed tools are untouched — the merchant loses a
        paragraph, never an action.
        """
        try:
            real_now = self._clock.now()
            run = await latest_scenario_run(self._store, ctx.goal.store_id)
            # The review's OWN business instant, never the clock as it reads
            # once the run is over: ``business_date`` is this document's
            # identity and its idempotency key, and at ``time_scale=300`` a
            # thirty-second run has already advanced the business clock two and
            # a half hours. Deriving the identity from the trigger keeps it a
            # function of the timeline, not of machine load (CLAUDE.md
            # determinism rule). The day itself is the run's business day —
            # a lab day starts at ``virtual_start``, not at UTC midnight — so
            # the writer and the dashboard name the same day.
            business_at = _parse_business_at(trigger.occurred_at) or business_now_from_run(
                run, real_now
            )
            business_date = business_day_date(run, business_at)
            brief_id = morning_brief_id(ctx.goal.goal_id, business_date)
            existing = await self._store.get(DAILY_BRIEFS, brief_id)
            if existing is not None:
                logger.info("morning_brief.already_written")
                return {key: value for key, value in existing.items() if not key.startswith("_")}

            day_index = trigger.day_index
            if day_index is None:
                # Same boundary as the date above, so the Goal-tab card can
                # never read "Day 3 - 2026-08-25" with the two disagreeing.
                day_index = business_day_index(run, business_at)
            context = morning_brief_context(
                ctx,
                business_date=business_date,
                day_index=day_index,
                gate_decision=trigger.gate_decision,
                gate=trigger.gate,
            )
            status = "SUCCESS"
            headline = ""
            paragraphs: list[str] = []
            mentions: list[str] = []
            brief_invocation_id: str | None = None
            try:
                if self._settings.agent_orchestrator == "workflow":
                    output, brief_invocation_id = (
                        await self.morning_brief_workflow_runtime.execute(context, recorder)
                    )
                else:
                    session_id = await self.stage_invoker.ensure_session(
                        recorder.workflow_run_id
                    )
                    output = await self.stage_invoker.invoke(
                        morning_brief.spec(context), session_id, context, recorder
                    )
                assert isinstance(output, MorningBrief)
                headline = output.headline
                paragraphs = list(output.paragraphs)
                mentions = list(output.mentions)
            except SchemaViolationError as exc:
                if self._settings.agent_orchestrator == "workflow":
                    brief_invocation_id = getattr(
                        exc, "adk_invocation_id", brief_invocation_id
                    )
                status = "FAILED_SCHEMA"
                recorder.record_error(f"{exc.stage}: {exc.detail}"[:500])
                logger.warning("morning_brief.failed_schema")
            except StageError as exc:
                if self._settings.agent_orchestrator == "workflow":
                    brief_invocation_id = getattr(
                        exc, "adk_invocation_id", brief_invocation_id
                    )
                status = "FAILED"
                recorder.record_error(str(exc)[:500])
                logger.warning("morning_brief.stage_error")
            except Exception as exc:  # noqa: BLE001 - persist the failed brief audit
                if self._settings.agent_orchestrator == "workflow":
                    brief_invocation_id = getattr(
                        exc, "adk_invocation_id", brief_invocation_id
                    )
                status = "FAILED"
                recorder.record_error(f"{type(exc).__name__}: {exc}"[:500])
                logger.warning("morning_brief.unexpected_error")

            doc: dict[str, Any] = {
                "brief_id": brief_id,
                "store_id": ctx.goal.store_id,
                "goal_id": ctx.goal.goal_id,
                "goal_version": ctx.goal.version,
                "business_date": business_date,
                "day_index": day_index,
                "generated_business_at": business_at.isoformat(),
                "generated_at": real_now.isoformat(),
                "workflow_run_id": recorder.workflow_run_id,
                "adk_invocation_id": brief_invocation_id,
                "gate_decision": trigger.gate_decision,
                "headline": headline,
                "paragraphs": paragraphs,
                "mentions": mentions,
                "model_call_id": recorder.last_model_call_id,
                "status": status,
                "schema_version": 1,
            }
            try:
                await self._store.put(DAILY_BRIEFS, brief_id, doc, expected_version=0)
            except VersionConflictError:
                logger.info("morning_brief.already_written")
                stored = await self._store.get(DAILY_BRIEFS, brief_id) or {}
                return {key: value for key, value in stored.items() if not key.startswith("_")}
            logger.info("morning_brief.written")
            return doc
        except Exception:  # noqa: BLE001 - the brief must never change the decision
            logger.exception("morning brief could not be written")
            return None

    async def _run_decision_stages(
        self, trigger: TriggerPayload, recorder: RunRecorder, loaded: list[RunContext]
    ) -> str:
        session_id = await self.stage_invoker.ensure_session(recorder.workflow_run_id)

        # LoadContext (deterministic).
        with business_span("context.load", {"workflow_run_id": recorder.workflow_run_id}):
            ctx = await load_run_context(
                self._platform,
                store_id=trigger.store_id,
                goal_id=trigger.goal_id,
                signal_id=trigger.signal_id,
                incident_id=trigger.incident_id,
            )
        recorder.record_stage("LoadContext")
        loaded.append(ctx)
        await self._record_context_projection(ctx, recorder)
        recorder.summary.goal_id = ctx.goal.goal_id
        recorder.summary.goal_version = ctx.goal.version
        if ctx.incident is not None:
            recorder.summary.incident_id = ctx.incident.incident_id
        if trigger.correlation_id is None and ctx.signal is not None:
            recorder.summary.correlation_id = ctx.signal.correlation_id
            recorder.summary.root_trigger_id = ctx.signal.root_trigger_id
        logger.info("context.loaded")

        # PRD 9.3 gates PLANNING, not the brief (documented deviation): a
        # suppressed review ends here, and _run_stages still writes the day's
        # morning brief on the way out.
        if trigger.trigger_type == "daily_review" and trigger.gate_decision == "SUPPRESSED":
            logger.info("daily_review.planning_suppressed")
            return "NO_ACTION"

        incident = ctx.incident
        if incident is not None:
            if incident.status is IncidentStatus.OPEN:
                incident.transition(IncidentStatus.PLANNING)
            if recorder.workflow_run_id not in incident.workflow_run_ids:
                incident.workflow_run_ids.append(recorder.workflow_run_id)
            await self._patch_incident(incident)

        # CommerceDirector (LLM).
        diagnosis = await self.stage_invoker.invoke(
            commerce_director.spec(),
            session_id,
            director_context(ctx, trigger.trigger_type),
            recorder,
        )
        assert isinstance(diagnosis, Diagnosis)

        # ActionPlanner (LLM) -> typed candidates; the deterministic layer mints ids.
        planner_stage_context = planner_context(
            ctx,
            trigger.trigger_type,
            diagnosis.model_dump(),
            preferred_tools=trigger.preferred_tools,
            excluded_tools=trigger.excluded_tools,
        )
        plan_set = await self.stage_invoker.invoke(
            action_planner.spec(planner_stage_context if self.real_model else None),
            session_id,
            planner_stage_context,
            recorder,
        )
        assert isinstance(plan_set, CandidatePlanSet)
        candidates = self._materialize_candidates(
            plan_set, ctx, identity_seed=recorder.workflow_run_id
        )
        if trigger.excluded_tools:
            excluded = set(trigger.excluded_tools)
            candidates = [
                plan
                for plan in candidates
                if not plan.steps or all(step.tool not in excluded for step in plan.steps)
            ]
        logger.info("candidate_plan.generated")

        # DeterministicSimulation, per candidate, seeded from the decision's
        # business identity (never the run id: see simulation_seed_key).
        seed = self.derive_seed(simulation_seed_key(trigger, ctx))
        simulations: dict[str, SimulationResult] = {}
        with business_span(
            "simulation", {"workflow_run_id": recorder.workflow_run_id, "seed": seed}
        ):
            for plan in candidates:
                simulations[plan.plan_id] = simulate_plan(
                    plan, ctx.snapshot, ctx.goal, ctx.sim_config, seed=seed
                )
        recorder.record_stage("DeterministicSimulation")
        logger.info("simulation.completed")

        # PolicyGate (deterministic; runs BEFORE the auditor — PRD 16.3).
        policies: dict[str, PolicyResult] = {}
        # Rule 3a must measure a price change against the STORE's current price,
        # never the ``old_price`` the planner wrote into the step (PRD 7.4).
        current_prices = _catalog_prices(ctx.catalog)
        # Rule 4 strictness is scoped to the SKUs THIS run is mitigating: an
        # inventory incident's plans must strictly improve its at-risk SKUs.
        strict_skus: set[str] = set()
        if ctx.signal is not None and ctx.signal.type == "inventory_plan_at_risk":
            strict_skus.update(ctx.signal.entity_ids)
        if ctx.incident is not None and ctx.incident.signal_type == "inventory_plan_at_risk":
            strict_skus.update(ctx.incident.entity_ids)
        with business_span("policy.gate", {"workflow_run_id": recorder.workflow_run_id}):
            for plan in candidates:
                policies[plan.plan_id] = evaluate_plan(
                    plan,
                    simulations[plan.plan_id],
                    ctx.goal,
                    remaining_budget=ctx.remaining_budget,
                    locked_entity_ids=set(ctx.locked_entity_ids),
                    registered_tools=set(TOOL_NAMES),
                    rollback_available=True,
                    current_prices=current_prices,
                    strict_improvement_skus=strict_skus,
                )
        recorder.record_stage("PolicyGate")
        for plan in candidates:
            if not policies[plan.plan_id].allowed:
                logger.info("policy.rejected")

        # RiskAuditor (LLM) over PASSING plans only — it cannot resurrect failures
        # because rejected plans never enter its input set (structural).
        passing = [plan for plan in candidates if policies[plan.plan_id].allowed]
        audit: RiskAudit | None = None
        audit_blocked: set[str] = set()
        if passing:
            audit_output = await self.stage_invoker.invoke(
                risk_auditor.spec(),
                session_id,
                auditor_context(
                    ctx,
                    [
                        {
                            "plan_id": plan.plan_id,
                            "hypothesis": plan.hypothesis,
                            "steps": [step.model_dump() for step in plan.steps],
                        }
                        for plan in passing
                    ],
                ),
                recorder,
            )
            assert isinstance(audit_output, RiskAudit)
            audit = audit_output
            audit_blocked = {
                flag.plan_id for flag in audit.flags if flag.severity == "block"
            }
            # Outcome memory guard (deterministic, PRD 15.4): code controls
            # what the planner and the auditor may both have forgotten.
            audit, audit_blocked = self.apply_outcome_memory(
                passing, ctx, audit, audit_blocked
            )

        # PlanSelector (deterministic ranking, PRD 16.4). Audit-blocked plans are
        # excluded from the ranking input (the auditor can only remove).
        with business_span("plan.select", {"workflow_run_id": recorder.workflow_run_id}):
            ranking = rank_plans(
                [
                    (plan, simulations[plan.plan_id], policies[plan.plan_id])
                    for plan in candidates
                    if plan.plan_id not in audit_blocked
                ]
            )
        recorder.record_stage("PlanSelector")
        selected = ranking.selected
        recorder.set_selected_plan(selected.plan_id if selected else None)
        logger.info("plan.selected")

        await self._persist_plans(
            recorder, ctx, candidates, simulations, policies, audit, audit_blocked, ranking
        )

        if selected is None:
            # Explicit NO_ACTION (PRD 9.2 step 9 / 16.4). The run outcome is the
            # same either way, but the incident's terminal status is not: the
            # merchant's lever differs. POLICY_BLOCKED means every proposed
            # action was forbidden — go loosen the constraint. NO_ACTION means
            # permitted actions survived and deterministic ranking still scored
            # none above zero — accept it, or disagree with the judgement.
            policy_blocked = _every_action_plan_was_removed(
                candidates, policies, audit_blocked
            )
            if incident is not None and incident.status in (
                IncidentStatus.PLANNING,
                IncidentStatus.REPLANNING,
            ):
                incident.transition(
                    IncidentStatus.POLICY_BLOCKED
                    if policy_blocked
                    else IncidentStatus.NO_ACTION
                )
                await self._patch_incident(incident)
                if policy_blocked:
                    from .interventions import create_intervention_request

                    reason_codes = sorted(
                        {
                            str(code)
                            for result in policies.values()
                            for code in result.reason_codes
                        }
                    )
                    evaluated_values: dict[str, Any] = {}
                    for result in policies.values():
                        evaluated_values.update(result.evaluated_values)
                    await create_intervention_request(
                        self._platform,
                        incident=incident,
                        workflow_run_id=recorder.workflow_run_id,
                        reason="POLICY_BLOCKED",
                        reason_codes=reason_codes,
                        evaluated_values=evaluated_values,
                        verification_policy=(
                            candidates[0].verification if candidates else None
                        ),
                        channel=self.channel,
                    )
            return "NO_ACTION"

        # ActionExecutor: HTTP to the commerce API (WF3 addendum item 2).
        if incident is not None and incident.status in (
            IncidentStatus.PLANNING,
            IncidentStatus.REPLANNING,
        ):
            incident.transition(IncidentStatus.EXECUTING)
            await self._patch_incident(incident)
        with business_span(
            "plan.execute",
            {"workflow_run_id": recorder.workflow_run_id, "plan_id": selected.plan_id},
        ):
            verification_intent = await self._prepare_verification_intent(
                selected, ctx, trigger
            )
            await self._store.patch(
                PLANS,
                selected.plan_id,
                {"verification_intent": verification_intent},
            )
            execution = await self._execute_plan(
                selected, ctx, recorder, trigger, simulations[selected.plan_id]
            )
        recorder.record_stage("ActionExecutor")
        recorder.record_tool_calls(persisted_tool_call_count(execution))
        await self._store.patch(
            PLANS,
            selected.plan_id,
            {"execution": execution, "status": "EXECUTED"},
        )

        if execution.get("status") != "SUCCESS":
            recorder.record_error(
                f"plan execution {execution.get('status')} at step {execution.get('failed_step')}"
            )
            if incident is not None and incident.status is IncidentStatus.EXECUTING:
                incident.transition(IncidentStatus.MONITORING)
                incident.transition(IncidentStatus.FAILED)
                await self._patch_incident(incident)
            return "FAILED_EXECUTION"

        if incident is not None and incident.status is IncidentStatus.EXECUTING:
            incident.transition(IncidentStatus.MONITORING)
            await self._patch_incident(incident)

        # ScheduleVerification (deterministic; WF3 addendum item 6).
        with business_span(
            "verification.schedule",
            {"workflow_run_id": recorder.workflow_run_id, "plan_id": selected.plan_id},
        ):
            verification = await self._schedule_verification(
                selected, ctx, execution, recorder, trigger
            )
        recorder.record_stage("ScheduleVerification")
        logger.info("verification.scheduled")
        if incident is not None:
            await self._announce_action(incident, selected, verification)
        return "SUCCESS"

    # -------------------------------------------------------------- materialize

    def _materialize_candidates(
        self,
        plan_set: CandidatePlanSet,
        ctx: RunContext,
        *,
        identity_seed: str | None = None,
    ) -> list[CandidatePlan]:
        """Mint plan ids and build strict CandidatePlans from planner proposals."""
        incident_id = ctx.incident.incident_id if ctx.incident is not None else ""
        candidates: list[CandidatePlan] = []
        for candidate_index, proposal in enumerate(plan_set.plans):
            steps = [
                PlanStep(
                    step=index + 1,
                    tool=step.tool,
                    parameters=dict(step.parameters),
                )
                for index, step in enumerate(
                    sorted(proposal.steps, key=lambda item: item.step)
                )
            ]
            candidates.append(
                CandidatePlan(
                    plan_id=(
                        "plan_"
                        + hashlib.sha256(
                            f"{identity_seed}:candidate:{candidate_index}".encode()
                        ).hexdigest()[:12]
                        if identity_seed
                        else new_id("plan")
                    ),
                    incident_id=incident_id,
                    goal_version=ctx.goal.version,
                    hypothesis=proposal.hypothesis,
                    steps=steps,
                    verification=VerificationPolicy(
                        primary_metric=proposal.verification.primary_metric,
                        expected_direction=proposal.verification.expected_direction,
                        success_threshold=proposal.verification.success_threshold,
                        window_type=proposal.verification.window_type,
                        window_value=proposal.verification.window_value,
                    ),
                )
            )
        return candidates

    async def _persist_plans(
        self,
        recorder: RunRecorder,
        ctx: RunContext,
        candidates: list[CandidatePlan],
        simulations: dict[str, SimulationResult],
        policies: dict[str, PolicyResult],
        audit: RiskAudit | None,
        audit_blocked: set[str],
        ranking: Ranking,
        *,
        selection_basis: Literal["autonomous_ranking", "merchant_instruction"] = (
            "autonomous_ranking"
        ),
    ) -> None:
        """Persist every candidate with its simulation, policy verdict, audit and rank."""
        ranked_scores = {
            entry.plan.plan_id: (rank, entry.risk_adjusted_score)
            for rank, entry in enumerate(ranking.ordered, start=1)
        }
        selected_id = ranking.selected.plan_id if ranking.selected else None
        # Merchant-facing DISPLAY stamp (PRD 22.3): during a Scenario Lab run
        # the plan must read as created on the virtual timeline its incident
        # lives on. Identity without a run; never fed into simulation/ranking.
        business_created_at = (
            await business_now(self._store, ctx.goal.store_id, self._clock.now())
        ).isoformat()
        for plan in candidates:
            existing_plan = await self._store.get(PLANS, plan.plan_id)
            if existing_plan is not None:
                existing_candidate = {
                    key: existing_plan.get(key) for key in CandidatePlan.model_fields
                }
                if existing_candidate != plan.model_dump(mode="json"):
                    raise StageError(
                        f"candidate identity {plan.plan_id} changed during run retry"
                    )
            policy = policies[plan.plan_id]
            rank, score = ranked_scores.get(plan.plan_id, (None, None))
            if plan.plan_id == selected_id:
                plan_status = "SELECTED"
            elif not policy.allowed:
                plan_status = "REJECTED_POLICY"
            elif plan.plan_id in audit_blocked:
                plan_status = "REJECTED_AUDIT"
            else:
                plan_status = "NOT_SELECTED"
            flags = (
                [flag.model_dump() for flag in audit.flags if flag.plan_id == plan.plan_id]
                if audit is not None
                else []
            )
            trace_id, span_id = current_trace_ids()
            await self._store.put(
                PLANS,
                plan.plan_id,
                {
                    **plan.model_dump(mode="json"),
                    "store_id": ctx.goal.store_id,
                    "goal_id": ctx.goal.goal_id,
                    "signal_id": ctx.signal.signal_id if ctx.signal else None,
                    "workflow_run_id": recorder.workflow_run_id,
                    "correlation_id": recorder.summary.correlation_id,
                    "root_trigger_id": recorder.summary.root_trigger_id,
                    "simulation": simulations[plan.plan_id].model_dump(mode="json"),
                    "policy": policy.model_dump(mode="json"),
                    "audit_flags": flags,
                    "risk_adjusted_score": score,
                    "rank": rank,
                    "status": plan_status,
                    "selected": plan.plan_id == selected_id,
                    "selection_basis": selection_basis,
                    "causation_ref": (
                        recorder.summary.causation_ref.model_dump(mode="json")
                        if recorder.summary.causation_ref
                        else {
                            "artifact_type": "agent_run",
                            "artifact_id": recorder.workflow_run_id,
                        }
                    ),
                    "business_created_at": business_created_at,
                    "trace_id": trace_id,
                    "span_id": span_id,
                    "schema_version": 1,
                },
            )

    # ---------------------------------------------------------------- execute

    @staticmethod
    def executable_plan(plan: CandidatePlan) -> CandidatePlan:
        """Strip policy-only parameter keys so steps match the typed tool params."""
        steps = []
        for step in plan.steps:
            parameters = dict(step.parameters)
            for key in POLICY_ONLY_PARAMETER_KEYS.get(step.tool, ()):
                parameters.pop(key, None)
            steps.append(PlanStep(step=step.step, tool=step.tool, parameters=parameters))
        return plan.model_copy(update={"steps": steps})

    def _internal_headers(self) -> dict[str, str]:
        return inject_headers({"X-Margvia-Internal": self._settings.internal_token})

    async def _execute_plan(
        self,
        plan: CandidatePlan,
        ctx: RunContext,
        recorder: RunRecorder,
        trigger: TriggerPayload,
        simulation: SimulationResult,
    ) -> dict[str, Any]:
        """POST the selected plan to the commerce API for gated execution."""
        expected_effect = {
            "expected_incremental_revenue": simulation.expected_incremental_revenue,
            "expected_gross_margin_pct": simulation.expected_gross_margin_pct,
            "expected_marketing_spend": simulation.expected_marketing_spend,
            "stockout_probability": simulation.stockout_probability,
            "expected_downside": simulation.expected_downside,
            "confidence": simulation.confidence,
        }
        body = {
            "plan": self.executable_plan(plan).model_dump(mode="json"),
            "context": {
                "goal_id": ctx.goal.goal_id,
                "goal_version": recorder.summary.goal_version or ctx.goal.version,
                "workflow_run_id": recorder.workflow_run_id,
                "correlation_id": recorder.summary.correlation_id
                or trigger.correlation_id
                or new_id("corr"),
                "root_trigger_id": recorder.summary.root_trigger_id
                or trigger.root_trigger_id
                or recorder.workflow_run_id,
                "signal_id": ctx.signal.signal_id if ctx.signal else None,
                "actor": "merchant" if trigger.merchant_instruction_id else "agent",
                "model_version": self.model_name,
                "expected_effect": expected_effect,
            },
        }
        url = f"{self._settings.commerce_api_url.rstrip('/')}/internal/plans/execute"
        logger.info("tool.started")
        async with self._client_factory() as client:
            response = await client.post(
                url, json=body, headers=self._internal_headers(), timeout=30.0
            )
        if response.status_code >= 400:
            raise StageError(
                f"commerce API plan execution failed: HTTP {response.status_code}"
            )
        result: dict[str, Any] = response.json()
        logger.info("tool.completed" if result.get("status") == "SUCCESS" else "tool.failed")
        return result

    async def post_rollback(
        self, action_id: str, requested_by: str, workflow_run_id: str | None = None
    ) -> dict[str, Any]:
        """POST one rollback request to the commerce API (WF3 addendum item 2).

        ``workflow_run_id`` (additive, optional) is the run that requested the
        rollback; the compensating ledger row is filed under it so that run's
        ``tool_call_count`` matches the action ledger (PRD 27).
        """
        url = f"{self._settings.commerce_api_url.rstrip('/')}/internal/actions/rollback"
        body: dict[str, Any] = {"action_id": action_id, "requested_by": requested_by}
        if workflow_run_id is not None:
            body["workflow_run_id"] = workflow_run_id
        async with self._client_factory() as client:
            response = await client.post(
                url,
                json=body,
                headers=self._internal_headers(),
                timeout=30.0,
            )
        if response.status_code >= 400:
            return {"status": "FAILED", "error_code": f"HTTP_{response.status_code}"}
        return response.json()

    async def propose_goal_amendment(
        self,
        goal_id: str,
        merchant_instruction_id: str,
        *,
        expected_goal_version: int,
        expected_instruction_version: int,
    ) -> dict[str, Any]:
        """Ask the Commerce owner to persist a confirmation-gated goal amendment."""
        url = (
            f"{self._settings.commerce_api_url.rstrip('/')}"
            f"/internal/goals/{goal_id}/amendments"
        )
        async with self._client_factory() as client:
            response = await client.post(
                url,
                json={
                    "merchant_instruction_id": merchant_instruction_id,
                    "expected_goal_version": expected_goal_version,
                    "expected_instruction_version": expected_instruction_version,
                },
                headers=self._internal_headers(),
                timeout=30.0,
            )
        if response.status_code >= 400:
            raise StageError(
                f"commerce API goal amendment failed: HTTP {response.status_code} "
                f"{response.text[:300]}"
            )
        result: dict[str, Any] = response.json()
        return result

    # ---------------------------------------------------------- verification

    async def _prepare_verification_intent(
        self,
        plan: CandidatePlan,
        ctx: RunContext,
        trigger: TriggerPayload,
    ) -> dict[str, Any]:
        """Persist only safe derived inputs needed after an execution crash."""
        policy = plan.verification
        now = self._clock.now()
        entity_ids = list(ctx.signal.entity_ids) if ctx.signal else []
        if not entity_ids and ctx.incident is not None:
            entity_ids = list(ctx.incident.entity_ids)
        seed = self.derive_seed(simulation_seed_key(trigger, ctx))
        baseline = read_metric(
            policy.primary_metric,
            snapshot=ctx.snapshot,
            sim_config=ctx.sim_config,
            entity_ids=entity_ids,
            horizon_days=ctx.horizon_days_remaining,
            seed=seed,
        )
        business_scheduled_for = await business_now(
            self._store, ctx.goal.store_id, now
        )
        requested_delay = window_seconds(policy.window_type, policy.window_value)
        delay = horizon_bounded_window(
            requested_delay,
            horizon_end=ctx.goal.horizon.end_at,
            business_now=business_scheduled_for,
        )
        return {
            "store_id": ctx.goal.store_id,
            "goal_id": ctx.goal.goal_id,
            "goal_version": trigger.goal_version or ctx.goal.version,
            "incident_id": ctx.incident.incident_id if ctx.incident else "",
            "entity_ids": entity_ids,
            "simulation_seed": seed,
            "baseline_value": baseline,
            "requested_delay_seconds": requested_delay,
            "effective_window_seconds": delay,
            "scheduled_for": now.isoformat(),
            "business_scheduled_for": business_scheduled_for.isoformat(),
            "business_due_at": (
                business_scheduled_for + timedelta(seconds=delay)
            ).isoformat(),
        }

    async def _schedule_verification(
        self,
        plan: CandidatePlan,
        ctx: RunContext | None,
        execution: dict[str, Any],
        recorder: RunRecorder,
        trigger: TriggerPayload,
        *,
        intent: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create the verifications doc and enqueue its deferred run (addendum item 6).

        Returns the stored verification document (the ``ACTION_EXECUTED``
        notice projects its metric and ``business_due_at``).
        """
        policy = plan.verification
        if intent is None:
            plan_doc = await self._store.get(PLANS, plan.plan_id) or {}
            persisted_intent = plan_doc.get("verification_intent")
            if isinstance(persisted_intent, dict):
                intent = persisted_intent
            else:
                assert ctx is not None
                intent = await self._prepare_verification_intent(plan, ctx, trigger)
        now = datetime.fromisoformat(str(intent["scheduled_for"]))
        entity_ids = [str(item) for item in intent.get("entity_ids") or []]
        seed = int(intent["simulation_seed"])
        baseline = intent.get("baseline_value")
        # The plan names the window it wants; the goal's own deadline decides
        # how much of it is actually observable (PRD 9.5 leaves the window
        # unbounded above, so a mid-week action may ask to be measured after the
        # week it serves has ended — and the rollback branch hangs off this
        # same timer). Bounded on the BUSINESS clock, the timeline the horizon
        # lives on and the one the task queue's time_scale division reaches.
        requested_delay = float(intent["requested_delay_seconds"])
        delay = float(intent["effective_window_seconds"])
        action_ids = list(execution.get("action_ids") or [])
        verification_id = derive_verification_id(recorder.workflow_run_id, plan.plan_id)
        existing = await self._store.get(VERIFICATIONS, verification_id)
        if existing is not None and existing.get("task_id"):
            return existing
        trace_id, span_id = current_trace_ids()
        verification = VerificationRun(
            verification_run_id=verification_id,
            store_id=str(intent["store_id"]),
            goal_id=str(intent["goal_id"]),
            planned_goal_version=int(intent["goal_version"]),
            evaluated_goal_version=int(intent["goal_version"]),
            incident_id=str(intent.get("incident_id") or ""),
            plan_id=plan.plan_id,
            action_id=action_ids[0] if action_ids else None,
            workflow_run_id=recorder.workflow_run_id,
            correlation_id=recorder.summary.correlation_id
            or trigger.correlation_id
            or new_id("corr"),
            root_trigger_id=recorder.summary.root_trigger_id
            or trigger.root_trigger_id
            or recorder.workflow_run_id,
            primary_metric=policy.primary_metric,
            expected_direction=policy.expected_direction,
            success_threshold=policy.success_threshold,
            baseline_value=baseline,
            window_type=policy.window_type,
            window_value=policy.window_value,
            effective_window_seconds=delay,
            window_shortened=delay < requested_delay,
            scheduled_for=now,
            trace_id=trace_id,
            span_id=span_id,
        )
        verification_doc = {
            **verification.model_dump(mode="json"),
            "entity_ids": entity_ids,
            "action_ids": action_ids,
            # The verifier reads the metric with the SAME seed as this
            # baseline, so the Monte-Carlo draws cancel and the outcome
            # reflects the store's state, not the sampling.
            "simulation_seed": seed,
            # DISPLAY stamps (PRD 22.3): the merchant sees the verification
            # on the business timeline; ``scheduled_for`` and the metric
            # reads stay on the real clock (deterministic).
            "business_scheduled_for": str(intent["business_scheduled_for"]),
            # When the verdict is actually due. ``scheduled_for`` records
            # when the verification was CREATED, so it can never answer the
            # merchant's question ("when will you know?"); the delay divides
            # by time_scale on the way to real seconds but advances business
            # time by exactly ``delay``, so this stamp holds at any speed.
            "business_due_at": str(intent["business_due_at"]),
        }
        stored_doc = verification_doc
        if existing is None:
            await self._store.put(VERIFICATIONS, verification_id, verification_doc)
        else:
            stored_doc = existing
        task_id = await self.enqueue_verification_task(
            verification_id,
            delay_seconds=delay,
            goal_id=verification.goal_id,
            incident_id=verification.incident_id,
            correlation_id=verification.correlation_id,
            root_trigger_id=verification.root_trigger_id,
        )
        await self._store.patch(VERIFICATIONS, verification_id, {"task_id": task_id})
        stored_doc["task_id"] = task_id
        return stored_doc

    async def _announce_action(
        self, incident: Incident, plan: CandidatePlan, verification: dict[str, Any]
    ) -> None:
        """Trigger point 1: the executed plan leaves the product (best-effort).

        Called only after the plan executed, the incident moved to MONITORING
        and the verification was persisted — the decision is complete before
        anyone is told about it, and a failed send changes nothing.
        """
        verification_id = str(verification.get("verification_run_id") or "")
        if not verification_id:
            return
        matching_audit = next(
            (
                item
                for item in incident.notifications
                if (item or {}).get("verification_id") == verification_id
                and (item or {}).get("kind") == "ACTION_EXECUTED"
            ),
            None,
        )
        if matching_audit is not None:
            await self._store.patch(
                VERIFICATIONS,
                verification_id,
                {"action_notice": {"status": "COMPLETED"}},
            )
            return
        for _retry in range(5):
            current = await self._store.get(VERIFICATIONS, verification_id)
            if current is None:
                return
            action_notice = current.get("action_notice")
            if isinstance(action_notice, dict) and action_notice.get("status") == "COMPLETED":
                return
            try:
                await self._store.patch(
                    VERIFICATIONS,
                    verification_id,
                    {
                        "action_notice": {
                            "status": "IN_PROGRESS",
                            "claimed_at": self._clock.now().isoformat(),
                        }
                    },
                    expected_version=int(current.get("_version") or 0),
                )
                break
            except VersionConflictError:
                continue
        else:
            logger.warning("action notice claim remained contended")
            return
        try:
            notice = build_action_notice(
                incident=incident,
                steps=[step.model_dump() for step in plan.steps],
                verification=verification,
                console_url=self._settings.console_url,
                occurred_at=await business_occurred_at(self._platform, incident.store_id),
            )
        except Exception:  # pragma: no cover - defensive: never fail the run
            logger.exception("could not build the ACTION_EXECUTED notice")
            await self._store.patch(
                VERIFICATIONS,
                verification_id,
                {"action_notice": {"status": "FAILED"}},
            )
            return
        await announce_decision(
            self._platform,
            self.channel,
            notice,
            audit_fields={
                "verification_id": verification_id,
                "plan_id": plan.plan_id,
            },
        )
        await self._store.patch(
            VERIFICATIONS,
            verification_id,
            {"action_notice": {"status": "COMPLETED"}},
        )

    async def enqueue_verification_task(
        self,
        verification_id: str,
        *,
        delay_seconds: float,
        goal_id: str | None,
        incident_id: str | None,
        correlation_id: str | None,
        root_trigger_id: str | None,
        attempt: int = 0,
    ) -> str:
        """Enqueue the deferred verification callback (local queue scales the delay).

        ``attempt`` distinguishes the single allowed INCONCLUSIVE window
        extension (attempt 1) from the initial delivery (attempt 0), so the
        callback's at-least-once guard can suppress Cloud Tasks duplicates of
        one attempt without suppressing the legitimate other.
        """
        target_url = (
            f"{self._settings.agent_runtime_url.rstrip('/')}"
            f"/internal/verifications/{verification_id}/run"
        )
        return await self._platform.tasks.enqueue(
            self._settings.queue_verification,
            target_url,
            {
                "verification_id": verification_id,
                "goal_id": goal_id,
                "incident_id": incident_id,
                "correlation_id": correlation_id,
                "root_trigger_id": root_trigger_id,
                "attempt": attempt,
            },
            delay_seconds,
            # Trace context + the shared internal token: the deploy runbook's
            # auth matrix documents that the verification task carries
            # X-Margvia-Internal in every mode, not only via the local queue's
            # own header injection.
            self._internal_headers(),
            task_name=verification_task_name(verification_id, attempt),
        )

    # ------------------------------------------------------------------ misc

    async def _close_incident_failed_schema(
        self, trigger: TriggerPayload, recorder: RunRecorder
    ) -> None:
        """A FAILED_SCHEMA run closes its incident terminally (PRD 15.3 + 18).

        The run died inside an LLM stage with zero tools executed, so no later
        stage will ever advance the incident: leaving it in PLANNING/REPLANNING
        would show an eternal "active situation" in the console. The stage
        failure unwound past the in-memory context, so the incident is re-read
        from the store.
        """
        incident_id = recorder.summary.incident_id or trigger.incident_id
        if not incident_id:
            return
        doc = await self._store.get(INCIDENTS, incident_id)
        if doc is None:
            return
        incident = parse_model(Incident, doc)
        if incident.status in (IncidentStatus.PLANNING, IncidentStatus.REPLANNING):
            incident.transition(IncidentStatus.FAILED)
            incident.evidence["recoverable"] = True
            await self._patch_incident(incident)
            from .interventions import create_intervention_request

            await create_intervention_request(
                self._platform,
                incident=incident,
                workflow_run_id=recorder.workflow_run_id,
                reason="RECOVERABLE_FAILURE",
                reason_codes=["FAILED_SCHEMA"],
            )

    async def _patch_incident(self, incident: Incident) -> None:
        fields: dict[str, Any] = {
            "status": incident.status.value,
            "replan_count": incident.replan_count,
            "workflow_run_ids": list(incident.workflow_run_ids),
            "goal_version": incident.goal_version,
            "evidence": dict(incident.evidence),
            "active_instruction_id": incident.active_instruction_id,
        }
        if incident.resolved_at is not None:
            fields["resolved_at"] = incident.resolved_at.isoformat()
        await self._store.patch(INCIDENTS, incident.incident_id, fields)

    # --------------------------------------------------------------- compile

    async def compile_goal(
        self,
        source_text: str,
        store_id: str,
        *,
        guided: bool = False,
        messages: list[Any] | None = None,
        draft: dict[str, Any] | None = None,
        edited_fields: list[str] | None = None,
    ) -> dict[str, Any]:
        if self._settings.agent_orchestrator == "workflow":
            return await self.goal_compilation_workflow_runtime.execute(
                source_text,
                store_id,
                guided=guided,
                messages=messages,
                draft=draft,
                edited_fields=edited_fields,
            )
        return await self._compile_goal_legacy(
            source_text,
            store_id,
            guided=guided,
            messages=messages,
            draft=draft,
            edited_fields=edited_fields,
        )

    async def _compile_goal_legacy(
        self,
        source_text: str,
        store_id: str,
        *,
        guided: bool = False,
        messages: list[Any] | None = None,
        draft: dict[str, Any] | None = None,
        edited_fields: list[str] | None = None,
        workflow_run_id: str | None = None,
    ) -> dict[str, Any]:
        """Objective Compiler: LLM draft + deterministic validator (PRD 10.3).

        Returns a draft GoalContract dict (``status="draft"``) or
        ``{"error": "UNSUPPORTED_GOAL", "explanation": ...}``.
        """
        merchant_edits = [
            field for field in (edited_fields or []) if field in MERCHANT_EDIT_PATHS
        ]
        workflow_run_id = workflow_run_id or self.new_run_id()
        recorder = RunRecorder(
            self._platform,
            workflow_run_id=workflow_run_id,
            trigger_type="goal_activated",
            trigger_ref=f"compile:{store_id}",
            store_id=store_id,
            model_name=self.model_name,
            adk_session_id=workflow_run_id,
            catalog=self.pricing_catalog,
        )
        result: dict[str, Any]
        status = "FAILED"
        try:
            with business_span(
                "goal.compile", {"workflow_run_id": workflow_run_id, "store_id": store_id}
            ):
                await recorder.start()
                session_id = await self.stage_invoker.ensure_session(workflow_run_id)
                output = await self.stage_invoker.invoke(
                    objective_compiler.spec(),
                    session_id,
                    {
                        "source_text": source_text,
                        "store_id": store_id,
                        "guided": guided,
                        "messages": messages or [],
                        "draft": draft,
                        "edited_fields": merchant_edits,
                    },
                    recorder,
                )
                assert isinstance(output, CompiledGoal)
                # Horizon anchored to the business clock so a compiled "this
                # week" spans the SIMULATED week during a Scenario Lab run
                # (identity without a run — margvia_domain.business_clock).
                now = await business_now(self._store, store_id, self._clock.now())
                result = (
                    self._guided_compile_result(
                        output,
                        source_text,
                        store_id,
                        now,
                        submitted_draft=draft,
                        edited_fields=merchant_edits,
                    )
                    if guided
                    else self._validated_draft(output, source_text, store_id, now)
                )
                status = (
                    "SUCCESS"
                    if "error" not in result and result.get("status") != "unsupported"
                    else "UNSUPPORTED_GOAL"
                )
        except SchemaViolationError as exc:
            recorder.record_error(f"{exc.stage}: {exc.detail}"[:500])
            status = "FAILED_SCHEMA"
            result = {
                "error": "UNSUPPORTED_GOAL",
                "explanation": "The compiler could not produce a schema-valid contract.",
            }
        finally:
            if not recorder.finalized:
                await recorder.finalize(status)
        return result

    def _guided_compile_result(
        self,
        output: CompiledGoal,
        source_text: str,
        store_id: str,
        now: datetime,
        *,
        submitted_draft: dict[str, Any] | None,
        edited_fields: list[str],
    ) -> dict[str, Any]:
        if not output.supported or output.contract is None:
            return {
                "status": "unsupported",
                "assistant_message": output.assistant_message or output.explanation,
                "confirmed_fields": list(output.confirmed_fields),
                "question": output.question.model_dump(mode="json") if output.question else None,
                "draft": None,
            }

        draft = self._validated_draft(output, source_text, store_id, now)
        if "error" in draft:
            return draft
        draft = self._preserve_merchant_edits(draft, submitted_draft, edited_fields)
        if "error" in draft:
            return draft
        return {
            "status": output.status,
            "assistant_message": output.assistant_message or output.explanation,
            "confirmed_fields": list(output.confirmed_fields),
            "question": output.question.model_dump(mode="json") if output.question else None,
            "draft": draft,
        }

    @staticmethod
    def _preserve_merchant_edits(
        generated: dict[str, Any],
        submitted: dict[str, Any] | None,
        edited_fields: list[str],
    ) -> dict[str, Any]:
        if submitted is None or not edited_fields:
            return generated
        merged = deepcopy(generated)
        for path in edited_fields:
            if path not in MERCHANT_EDIT_PATHS:
                continue
            parts = path.split(".")
            source: Any = submitted
            target: Any = merged
            for part in parts[:-1]:
                if not isinstance(source, dict) or part not in source:
                    break
                source = source[part]
                if not isinstance(target, dict) or part not in target:
                    break
                target = target[part]
            else:
                field = parts[-1]
                if isinstance(source, dict) and field in source and isinstance(target, dict):
                    target[field] = deepcopy(source[field])

        errors = validate_contract(merged)
        if errors:
            return {
                "error": "INVALID_GOAL_EDIT",
                "explanation": "; ".join(f"{error.code}: {error.message}" for error in errors),
                "validation_errors": [error.model_dump(mode="json") for error in errors],
            }
        try:
            return GoalContract.model_validate(merged).model_dump(mode="json")
        except ValueError as exc:
            return {"error": "INVALID_GOAL_EDIT", "explanation": str(exc)}

    def _validated_draft(
        self, output: CompiledGoal, source_text: str, store_id: str, now: datetime
    ) -> dict[str, Any]:
        if not output.supported or output.contract is None:
            return {"error": "UNSUPPORTED_GOAL", "explanation": output.explanation}
        compiled = output.contract
        draft = {
            "goal_id": new_id("goal"),
            "store_id": store_id,
            "source_text": source_text,
            "objective": compiled.objective.model_dump(),
            "horizon": {
                "start_at": now.isoformat(),
                "end_at": (now + timedelta(days=compiled.horizon_days)).isoformat(),
                "timezone": "UTC",
            },
            "hard_constraints": compiled.hard_constraints.model_dump(),
            "risk_constraints": compiled.risk_constraints.model_dump(),
            "allowed_actions": list(compiled.allowed_actions),
            "autonomy_mode": "autonomous_within_policy",
            "status": "draft",
            "version": 1,
        }
        errors = validate_contract(draft)
        if errors:
            return {
                "error": "UNSUPPORTED_GOAL",
                "explanation": "; ".join(f"{err.code}: {err.message}" for err in errors),
                "validation_errors": [err.model_dump() for err in errors],
            }
        # Round-trip through the strict model so the draft is provably valid.
        contract = GoalContract.model_validate(draft)
        return contract.model_dump(mode="json")
