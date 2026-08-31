"""Native routed ADK workflow for one deferred verification run."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any

from google.adk.apps import App, ResumabilityConfig
from google.adk.events.event import Event
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.workflow import FunctionNode, Workflow
from google.genai import types
from margvia_domain import (
    BusinessSnapshot,
    GoalContract,
    VerificationOutcome,
    VerificationRun,
    default_next_decision,
)
from margvia_domain.business_clock import business_now
from margvia_domain.marketing_ledger import goal_marketing_spend
from margvia_obs import bind_log_context, business_span
from margvia_sim import SimulationConfig
from pydantic import BaseModel, Field

from ..context import (
    CAMPAIGNS,
    PRODUCTS,
    SNAPSHOTS,
    MissingContextError,
    merge_product_economics,
    parse_model,
    strip_meta,
)
from ..graph import SchemaViolationError, StageError
from ..recorder import RunRecorder
from ..verifier import (
    GOALS,
    STORES,
    VERIFICATIONS,
    attempt_progress,
    decide_attribution,
    decide_outcome,
    read_metric,
    verification_seed,
)

if TYPE_CHECKING:
    from ..verifier import VerificationEngine

APP_NAME = "margvia_verification_workflow"
USER_ID = "agent"
logger = logging.getLogger(__name__)


class VerificationFrame(BaseModel):
    """JSON-safe state passed between deterministic verification nodes."""

    verification_id: str
    workflow_run_id: str
    attempt: int = 0
    source_doc: dict[str, Any] = Field(default_factory=dict)
    verification: dict[str, Any] = Field(default_factory=dict)
    goal: dict[str, Any] | None = None
    snapshot: dict[str, Any] = Field(default_factory=dict)
    sim_config: dict[str, Any] = Field(default_factory=dict)
    entity_ids: list[str] = Field(default_factory=list)
    action_ids: list[str] = Field(default_factory=list)
    marketing_spend: float = 0.0
    observed_value: float | None = None
    outcome: str | None = None
    next_decision: str | None = None
    summary_text: str | None = None
    business_evaluated_at: str | None = None
    attribution: str | None = None
    terminal_status: str = "FAILED"


class VerificationExecution:
    """Bound handlers for the explicit normal and post-rollback routes."""

    def __init__(
        self,
        engine: VerificationEngine,
        verification_id: str,
        workflow_run_id: str,
        attempt: int = 0,
    ) -> None:
        self.engine = engine
        self.verification_id = verification_id
        self.workflow_run_id = workflow_run_id
        self.attempt = attempt
        self.recorder: RunRecorder | None = None

    @staticmethod
    def _frame(value: VerificationFrame | dict[str, Any]) -> VerificationFrame:
        return (
            value
            if isinstance(value, VerificationFrame)
            else VerificationFrame.model_validate(value)
        )

    @staticmethod
    def _verification(frame: VerificationFrame) -> VerificationRun:
        return VerificationRun.model_validate(frame.verification)

    @staticmethod
    def _goal(frame: VerificationFrame) -> GoalContract | None:
        return GoalContract.model_validate(frame.goal) if frame.goal is not None else None

    @staticmethod
    def _snapshot(frame: VerificationFrame) -> BusinessSnapshot:
        return BusinessSnapshot.model_validate(frame.snapshot)

    @staticmethod
    def _sim_config(frame: VerificationFrame) -> SimulationConfig:
        return SimulationConfig.model_validate(frame.sim_config)

    async def load_context(self, node_input: Any) -> VerificationFrame:
        del node_input
        doc = await self.engine._store.get(VERIFICATIONS, self.verification_id)
        if doc is None:
            raise MissingContextError(f"verification {self.verification_id!r} not found")
        known = set(VerificationRun.model_fields)
        verification = VerificationRun.model_validate(
            {key: value for key, value in strip_meta(doc).items() if key in known}
        )
        store_id = verification.store_id
        goal_doc = await self.engine._store.get(GOALS, verification.goal_id)
        goal = parse_model(GoalContract, goal_doc) if goal_doc else None
        snapshot_doc = await self.engine._store.get(SNAPSHOTS, f"current_{store_id}")
        snapshot = (
            parse_model(BusinessSnapshot, snapshot_doc)
            if snapshot_doc
            else BusinessSnapshot(
                snapshot_id="snap_bootstrap00",
                store_id=store_id,
                state_version=0,
                as_of=self.engine._clock.now(),
            )
        )
        store_doc = await self.engine._store.get(STORES, store_id) or {}
        try:
            sim_config = SimulationConfig.model_validate(
                store_doc.get("simulation_config") or {}
            )
        except Exception:
            sim_config = SimulationConfig()
        products = await self.engine._store.query(
            PRODUCTS, [("store_id", "==", store_id)]
        )
        sim_config = merge_product_economics(sim_config, products)
        campaigns = await self.engine._store.query(
            CAMPAIGNS, [("store_id", "==", store_id)]
        )
        marketing_spend = goal_marketing_spend(goal_doc, campaigns)
        bind_log_context(
            store_id=store_id,
            goal_id=verification.goal_id,
            incident_id=verification.incident_id,
            plan_id=verification.plan_id,
            correlation_id=verification.correlation_id,
            root_trigger_id=verification.root_trigger_id,
        )
        frame = VerificationFrame(
            verification_id=self.verification_id,
            workflow_run_id=self.workflow_run_id,
            attempt=self.attempt,
            source_doc=strip_meta(doc),
            verification=verification.model_dump(mode="json"),
            goal=goal.model_dump(mode="json") if goal is not None else None,
            snapshot=snapshot.model_dump(mode="json"),
            sim_config=sim_config.model_dump(mode="json"),
            entity_ids=[str(item) for item in doc.get("entity_ids") or []],
            action_ids=[str(item) for item in doc.get("action_ids") or []],
            marketing_spend=marketing_spend,
        )
        progress = attempt_progress(doc, self.attempt)
        if verification.kind == "post_rollback" and doc.get("evaluated_at"):
            frame.workflow_run_id = str(doc.get("workflow_run_id") or "")
            frame.attribution = doc.get("attribution")
            frame.terminal_status = "ALREADY_EVALUATED"
            return frame
        if verification.kind == "outcome" and progress.get("stage") == "APPLIED":
            frame.workflow_run_id = str(progress.get("workflow_run_id") or "")
            frame.observed_value = progress.get("observed_value")
            frame.outcome = progress.get("outcome")
            frame.next_decision = progress.get("next_decision")
            frame.business_evaluated_at = progress.get("business_evaluated_at")
            frame.terminal_status = "ALREADY_APPLIED"
            return frame
        self.recorder = RunRecorder(
            self.engine._platform,
            workflow_run_id=self.workflow_run_id,
            trigger_type="verification",
            trigger_ref=self.verification_id,
            store_id=store_id,
            model_name=self.engine._run_engine.model_name,
            goal_id=verification.goal_id,
            incident_id=verification.incident_id,
            correlation_id=verification.correlation_id,
            root_trigger_id=verification.root_trigger_id,
            causation_ref={
                "artifact_type": "verification",
                "artifact_id": self.verification_id,
            },
            goal_version=(
                goal.version if goal is not None else verification.planned_goal_version
            ),
            adk_session_id=None,
            catalog=self.engine._run_engine.pricing_catalog,
        )
        await self.recorder.start()
        if verification.kind == "outcome" and progress.get("stage") == "VERDICT_PERSISTED":
            frame.observed_value = progress.get("observed_value")
            frame.outcome = progress.get("outcome")
            frame.next_decision = progress.get("next_decision")
            frame.business_evaluated_at = progress.get("business_evaluated_at")
            frame.terminal_status = "VERDICT_PERSISTED"
        return frame

    async def kind_router(self, node_input: dict[str, Any]) -> Event:
        frame = self._frame(node_input)
        if frame.terminal_status in {"ALREADY_EVALUATED", "ALREADY_APPLIED"}:
            route = "already"
        elif frame.terminal_status == "VERDICT_PERSISTED":
            route = "resume_apply"
        else:
            route = (
                "post_rollback"
                if self._verification(frame).kind == "post_rollback"
                else "normal"
            )
        return Event(output=frame.model_dump(mode="json"), route=route)

    async def metric_read(self, node_input: dict[str, Any]) -> VerificationFrame:
        frame = self._frame(node_input)
        verification = self._verification(frame)
        assert self.recorder is not None
        self.recorder.record_stage("VerificationMetricRead")
        seed = verification_seed(
            frame.source_doc, verification, self.engine._run_engine.derive_seed
        )
        with business_span("verification.metric", {"metric": verification.primary_metric}):
            frame.observed_value = read_metric(
                verification.primary_metric,
                snapshot=self._snapshot(frame),
                sim_config=self._sim_config(frame),
                entity_ids=frame.entity_ids,
                horizon_days=self.engine._horizon_days_remaining(self._goal(frame)),
                seed=seed,
            )
        return frame

    async def decide_outcome(self, node_input: dict[str, Any]) -> VerificationFrame:
        frame = self._frame(node_input)
        verification = self._verification(frame)
        outcome = decide_outcome(
            expected_direction=verification.expected_direction,
            success_threshold=verification.success_threshold,
            baseline_value=verification.baseline_value,
            observed_value=frame.observed_value,
            hard_constraint_breached=self.engine._hard_constraint_breached(
                self._goal(frame), self._snapshot(frame), frame.marketing_spend
            ),
        )
        frame.outcome = outcome.value
        frame.next_decision = default_next_decision(outcome)
        return frame

    async def verifier_summary(self, node_input: dict[str, Any]) -> VerificationFrame:
        frame = self._frame(node_input)
        assert self.recorder is not None
        assert frame.outcome is not None and frame.next_decision is not None
        frame.summary_text = await self.engine._summarize(
            self.recorder,
            self._verification(frame),
            frame.outcome,
            frame.observed_value,
            frame.next_decision,
        )
        return frame

    async def persist_verdict(self, node_input: dict[str, Any]) -> VerificationFrame:
        frame = self._frame(node_input)
        verification = self._verification(frame)
        goal = self._goal(frame)
        assert self.recorder is not None
        assert frame.outcome is not None and frame.next_decision is not None
        trace_id, span_id = self.engine._current_trace_ids()
        business_evaluated = await business_now(
            self.engine._store, verification.store_id, self.engine._clock.now()
        )
        frame.business_evaluated_at = business_evaluated.isoformat()
        await self.engine._persist_attempt_verdict(
            frame.verification_id,
            attempt=frame.attempt,
            fields={
                "observed_value": frame.observed_value,
                "evaluated_at": self.engine._clock.now().isoformat(),
                "business_evaluated_at": frame.business_evaluated_at,
                "outcome": frame.outcome,
                "next_decision": frame.next_decision,
                "workflow_run_id": self.recorder.workflow_run_id,
                "trace_id": trace_id,
                "span_id": span_id,
                "summary": frame.summary_text,
                "evaluated_goal_version": (
                    goal.version
                    if goal is not None
                    else verification.planned_goal_version
                ),
            },
        )
        await self.engine._mark_attempt_stage(
            frame.verification_id,
            attempt=frame.attempt,
            stage="VERDICT_PERSISTED",
        )
        return frame

    async def outcome_router(self, node_input: dict[str, Any]) -> Event:
        frame = self._frame(node_input)
        assert frame.outcome is not None
        return Event(output=frame.model_dump(mode="json"), route="apply")

    async def apply_next_decision(self, node_input: dict[str, Any]) -> VerificationFrame:
        frame = self._frame(node_input)
        verification = self._verification(frame)
        assert self.recorder is not None and frame.outcome is not None
        assert frame.business_evaluated_at is not None
        await self.engine._apply_next_decision(
            verification_id=frame.verification_id,
            verification=verification,
            outcome=VerificationOutcome(frame.outcome),
            observed=frame.observed_value,
            action_ids=frame.action_ids,
            entity_ids=frame.entity_ids,
            already_extended=self.engine._already_extended(
                verification,
                attempt=frame.attempt,
                progress=attempt_progress(frame.source_doc, frame.attempt),
            ),
            recorder=self.recorder,
            goal=self._goal(frame),
            business_now_at=datetime.fromisoformat(frame.business_evaluated_at),
            source_doc=frame.source_doc,
        )
        await self.engine._mark_attempt_stage(
            frame.verification_id,
            attempt=frame.attempt,
            stage="APPLIED",
        )
        frame.terminal_status = frame.outcome
        logger.info("verification.completed")
        return frame

    async def post_rollback_metric_read(
        self, node_input: dict[str, Any]
    ) -> VerificationFrame:
        frame = self._frame(node_input)
        verification = self._verification(frame)
        assert self.recorder is not None
        self.recorder.record_stage("PostRollbackMetricRead")
        seed = verification_seed(
            frame.source_doc, verification, self.engine._run_engine.derive_seed
        )
        with business_span("verification.metric", {"metric": verification.primary_metric}):
            frame.observed_value = read_metric(
                verification.primary_metric,
                snapshot=self._snapshot(frame),
                sim_config=self._sim_config(frame),
                entity_ids=frame.entity_ids,
                horizon_days=self.engine._horizon_days_remaining(self._goal(frame)),
                seed=seed,
            )
        return frame

    async def attribute_harm(self, node_input: dict[str, Any]) -> VerificationFrame:
        frame = self._frame(node_input)
        verification = self._verification(frame)
        frame.attribution = decide_attribution(
            expected_direction=verification.expected_direction,
            baseline_value=verification.baseline_value,
            observed_value=frame.observed_value,
        )
        return frame

    async def persist_attribution(self, node_input: dict[str, Any]) -> VerificationFrame:
        frame = self._frame(node_input)
        verification = self._verification(frame)
        goal = self._goal(frame)
        assert self.recorder is not None and frame.attribution is not None
        trace_id, span_id = self.engine._current_trace_ids()
        evaluated = await business_now(
            self.engine._store, verification.store_id, self.engine._clock.now()
        )
        await self.engine._store.patch(
            VERIFICATIONS,
            frame.verification_id,
            {
                "observed_value": frame.observed_value,
                "evaluated_at": self.engine._clock.now().isoformat(),
                "business_evaluated_at": evaluated.isoformat(),
                "attribution": frame.attribution,
                "workflow_run_id": self.recorder.workflow_run_id,
                "trace_id": trace_id,
                "span_id": span_id,
                "evaluated_goal_version": (
                    goal.version
                    if goal is not None
                    else verification.planned_goal_version
                ),
            },
        )
        self.recorder.record_stage(f"PostRollbackAttributed:{frame.attribution}")
        frame.terminal_status = "COMPLETED"
        logger.info("verification.post_rollback_completed")
        return frame

    async def finalize(self, node_input: dict[str, Any]) -> dict[str, Any]:
        frame = self._frame(node_input)
        if self.recorder is not None and not self.recorder.finalized:
            await self.recorder.finalize(frame.terminal_status)
        status = (
            frame.outcome
            if frame.terminal_status == "ALREADY_APPLIED" and frame.outcome is not None
            else frame.terminal_status
        )
        return {
            "verification_id": frame.verification_id,
            "outcome": frame.outcome,
            "attribution": frame.attribution,
            "workflow_run_id": (
                self.recorder.workflow_run_id
                if self.recorder is not None
                else frame.workflow_run_id
            ),
            "status": status,
        }


def _node(name: str, func: Any) -> FunctionNode:
    return FunctionNode(func=func, name=name, rerun_on_resume=True)


def build_verification_workflow(execution: VerificationExecution) -> Workflow:
    load = _node("LoadVerificationContext", execution.load_context)
    kind = _node("VerificationKindRouter", execution.kind_router)
    metric = _node("MetricRead", execution.metric_read)
    decide = _node("DecideOutcome", execution.decide_outcome)
    summary = _node("VerifierSummary", execution.verifier_summary)
    persist = _node("PersistVerdict", execution.persist_verdict)
    outcome = _node("OutcomeRouter", execution.outcome_router)
    apply = _node("ApplyNextDecision", execution.apply_next_decision)
    post_metric = _node("PostRollbackMetricRead", execution.post_rollback_metric_read)
    attribute = _node("AttributeHarm", execution.attribute_harm)
    persist_attr = _node("PersistAttribution", execution.persist_attribution)
    finalize = _node("FinalizeVerification", execution.finalize)
    return Workflow(
        name="MargviaVerificationWorkflow",
        max_concurrency=1,
        edges=[
            ("START", load, kind),
            (
                kind,
                {
                    "normal": metric,
                    "post_rollback": post_metric,
                    "already": finalize,
                    "resume_apply": apply,
                },
            ),
            (metric, decide, summary, persist, outcome),
            (outcome, {"apply": apply}),
            (apply, finalize),
            (post_metric, attribute, persist_attr, finalize),
        ],
    )


class VerificationWorkflowRuntime:
    """Execute the explicit verification graph under one bounded root."""

    def __init__(self, engine: VerificationEngine) -> None:
        self._engine = engine
        self._sessions = InMemorySessionService()

    async def execute(self, verification_id: str, *, attempt: int = 0) -> dict[str, Any]:
        source = await self._engine._store.get(VERIFICATIONS, verification_id) or {}
        progress = attempt_progress(source, attempt)
        workflow_run_id = str(progress.get("workflow_run_id") or "")
        if not workflow_run_id or progress.get("stage") not in {
            "VERDICT_PERSISTED",
            "APPLIED",
        }:
            workflow_run_id = self._engine._run_engine.new_run_id()
        execution = VerificationExecution(
            self._engine, verification_id, workflow_run_id, attempt
        )
        workflow = build_verification_workflow(execution)
        if await self._sessions.get_session(
            app_name=APP_NAME, user_id=USER_ID, session_id=workflow_run_id
        ) is None:
            await self._sessions.create_session(
                app_name=APP_NAME, user_id=USER_ID, session_id=workflow_run_id
            )
        runner = Runner(
            app=App(
                name=APP_NAME,
                root_agent=workflow,
                resumability_config=ResumabilityConfig(is_resumable=True),
            ),
            session_service=self._sessions,
        )
        output: Any = None
        invocation_id: str | None = None
        failure_status: str | None = None
        span_name = (
            "verification.post_rollback"
            if source.get("kind") == "post_rollback"
            else "verification.run"
        )
        try:
            with business_span(
                span_name,
                {
                    "verification_run_id": verification_id,
                    "workflow_run_id": workflow_run_id,
                },
            ):
                async for event in runner.run_async(
                    user_id=USER_ID,
                    session_id=workflow_run_id,
                    new_message=types.Content(
                        role="user",
                        parts=[
                            types.Part.from_text(
                                text="Run the deferred Margvia verification."
                            )
                        ],
                    ),
                ):
                    invocation_id = event.invocation_id or invocation_id
                    if event.output is not None:
                        output = event.output
        except (SchemaViolationError, StageError) as exc:
            failure_status = (
                "FAILED_SCHEMA" if isinstance(exc, SchemaViolationError) else "FAILED"
            )
            if execution.recorder is not None:
                execution.recorder.record_error(str(exc))
        except Exception as exc:
            if execution.recorder is not None:
                execution.recorder.record_error(f"{type(exc).__name__}: {exc}")
            raise
        finally:
            if execution.recorder is not None and not execution.recorder.finalized:
                await execution.recorder.finalize(failure_status or "FAILED")
        if failure_status is not None:
            output = {
                "verification_id": verification_id,
                "outcome": None,
                "workflow_run_id": workflow_run_id,
                "status": failure_status,
            }
        if not isinstance(output, dict):
            raise RuntimeError("verification workflow completed without an output")
        actual_run_id = str(output.get("workflow_run_id") or workflow_run_id)
        if invocation_id and execution.recorder is not None:
            await self._engine._store.patch(
                "agent_runs", actual_run_id, {"adk_invocation_id": invocation_id}
            )
            output["adk_invocation_id"] = invocation_id
        return output
