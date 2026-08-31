"""Native bounded workflow for an exact merchant-selected action."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from google.adk.apps import App, ResumabilityConfig
from google.adk.events.event import Event
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.workflow import FunctionNode, Workflow
from google.genai import types
from margvia_domain import (
    TOOL_NAMES,
    CandidatePlan,
    Incident,
    IncidentStatus,
    PlanStep,
    PolicyResult,
    SimulationResult,
)
from margvia_policy import Ranking, evaluate_plan, rank_plans
from margvia_sim import simulate_plan

from ..agents import risk_auditor
from ..agents.schemas import RiskAudit
from ..context import MissingContextError, RunContext, auditor_context, load_run_context
from ..intervention_verification import resolve_directed_verification
from .models import (
    DecisionFrame,
    WorkflowOutcome,
    dump_run_context,
    load_run_context_snapshot,
)
from .stages import RecordedStageAdapter

if TYPE_CHECKING:
    from margvia_domain import ExecuteActionDirective

    from ..recorder import RunRecorder
    from ..runner import BoundedRunEngine, TriggerPayload

APP_NAME = "margvia_directed_workflow"
USER_ID = "agent"

NodeHandler = Callable[..., Any]


@dataclass(frozen=True)
class DirectedNodeHandlers:
    """Behavior injected into the fixed directed-action topology."""

    load_context: NodeHandler
    materialize_directed_plan: NodeHandler
    deterministic_simulation: NodeHandler
    policy_gate: NodeHandler
    passing_router: NodeHandler
    risk_auditor: NodeHandler
    outcome_memory: NodeHandler
    plan_selector_override: NodeHandler
    persist_plans: NodeHandler
    selection_router: NodeHandler
    mark_no_verification_policy: NodeHandler
    mark_rejected_policy: NodeHandler
    mark_rejected_audit: NodeHandler
    action_executor: NodeHandler
    execution_router: NodeHandler
    mark_failed_execution: NodeHandler
    schedule_verification: NodeHandler
    finalize_directed: NodeHandler


def _function_node(name: str, handler: NodeHandler) -> FunctionNode:
    return FunctionNode(func=handler, name=name, rerun_on_resume=True)


def build_directed_workflow(handlers: DirectedNodeHandlers) -> Workflow:
    """Build the static graph that keeps merchant direction behind every safety gate."""

    load_context = _function_node("LoadContext", handlers.load_context)
    materialize_directed_plan = _function_node(
        "MaterializeDirectedPlan", handlers.materialize_directed_plan
    )
    deterministic_simulation = _function_node(
        "DeterministicSimulation", handlers.deterministic_simulation
    )
    policy_gate = _function_node("PolicyGate", handlers.policy_gate)
    passing_router = _function_node("PassingRouter", handlers.passing_router)
    auditor = _function_node("RiskAuditor", handlers.risk_auditor)
    outcome_memory = _function_node("OutcomeMemory", handlers.outcome_memory)
    plan_selector_override = _function_node(
        "PlanSelectorOverride", handlers.plan_selector_override
    )
    persist_plans = _function_node("PersistPlans", handlers.persist_plans)
    selection_router = _function_node("SelectionRouter", handlers.selection_router)
    mark_no_verification_policy = _function_node(
        "MarkNoVerificationPolicy", handlers.mark_no_verification_policy
    )
    mark_rejected_policy = _function_node(
        "MarkRejectedPolicy", handlers.mark_rejected_policy
    )
    mark_rejected_audit = _function_node(
        "MarkRejectedAudit", handlers.mark_rejected_audit
    )
    action_executor = _function_node("ActionExecutor", handlers.action_executor)
    execution_router = _function_node("ExecutionRouter", handlers.execution_router)
    mark_failed_execution = _function_node(
        "MarkFailedExecution", handlers.mark_failed_execution
    )
    schedule_verification = _function_node(
        "ScheduleVerification", handlers.schedule_verification
    )
    finalize_directed = _function_node(
        "FinalizeDirected", handlers.finalize_directed
    )

    return Workflow(
        name="MargviaDirectedActionWorkflow",
        description=(
            "One bounded merchant-directed action with deterministic simulation, "
            "policy, audit, execution, and verification controls."
        ),
        max_concurrency=1,
        edges=[
            ("START", load_context, materialize_directed_plan),
            (
                materialize_directed_plan,
                {
                    "candidate": deterministic_simulation,
                    "no_policy": mark_no_verification_policy,
                },
            ),
            (deterministic_simulation, policy_gate, passing_router),
            (
                passing_router,
                {"audit": auditor, "skip_audit": plan_selector_override},
            ),
            (auditor, outcome_memory, plan_selector_override),
            (plan_selector_override, persist_plans, selection_router),
            (
                selection_router,
                {
                    "execute": action_executor,
                    "rejected_policy": mark_rejected_policy,
                    "rejected_audit": mark_rejected_audit,
                },
            ),
            (action_executor, execution_router),
            (
                execution_router,
                {
                    "success": schedule_verification,
                    "failed": mark_failed_execution,
                },
            ),
            (mark_no_verification_policy, finalize_directed),
            (mark_rejected_policy, finalize_directed),
            (mark_rejected_audit, finalize_directed),
            (mark_failed_execution, finalize_directed),
            (schedule_verification, finalize_directed),
        ],
    )


class DirectedExecution:
    """Bound handlers for one merchant-directed workflow invocation."""

    def __init__(
        self,
        engine: BoundedRunEngine,
        trigger: TriggerPayload,
        directive: ExecuteActionDirective,
        recorder: RunRecorder,
    ) -> None:
        self._engine = engine
        self._trigger = trigger
        self._directive = directive
        self._recorder = recorder
        self._stages = RecordedStageAdapter(engine.stage_invoker)

    def handlers(self) -> DirectedNodeHandlers:
        return DirectedNodeHandlers(
            load_context=self.load_context,
            materialize_directed_plan=self.materialize_directed_plan,
            deterministic_simulation=self.deterministic_simulation,
            policy_gate=self.policy_gate,
            passing_router=self.passing_router,
            risk_auditor=self.risk_auditor,
            outcome_memory=self.outcome_memory,
            plan_selector_override=self.plan_selector_override,
            persist_plans=self.persist_plans,
            selection_router=self.selection_router,
            mark_no_verification_policy=self.mark_no_verification_policy,
            mark_rejected_policy=self.mark_rejected_policy,
            mark_rejected_audit=self.mark_rejected_audit,
            action_executor=self.action_executor,
            execution_router=self.execution_router,
            mark_failed_execution=self.mark_failed_execution,
            schedule_verification=self.schedule_verification,
            finalize_directed=self.finalize_directed,
        )

    @staticmethod
    def _frame(node_input: DecisionFrame | dict[str, Any]) -> DecisionFrame:
        return (
            node_input
            if isinstance(node_input, DecisionFrame)
            else DecisionFrame.model_validate(node_input)
        )

    @staticmethod
    def _context(frame: DecisionFrame) -> RunContext:
        assert frame.run_context is not None
        return load_run_context_snapshot(frame.run_context)

    @staticmethod
    def _plan(frame: DecisionFrame) -> CandidatePlan:
        return CandidatePlan.model_validate(frame.candidate_plans[0])

    @staticmethod
    def _simulation(frame: DecisionFrame) -> SimulationResult:
        plan = DirectedExecution._plan(frame)
        return SimulationResult.model_validate(frame.simulations_by_plan[plan.plan_id])

    @staticmethod
    def _policy(frame: DecisionFrame) -> PolicyResult:
        plan = DirectedExecution._plan(frame)
        return PolicyResult.model_validate(frame.policies_by_plan[plan.plan_id])

    async def load_context(self, node_input: Any) -> DecisionFrame:
        del node_input
        context = await load_run_context(
            self._engine._platform,
            store_id=self._trigger.store_id,
            goal_id=self._trigger.goal_id,
            signal_id=self._trigger.signal_id,
            incident_id=self._trigger.incident_id,
        )
        self._recorder.record_stage("LoadContext")
        await self._engine._record_context_projection(context, self._recorder)
        self._recorder.summary.goal_id = context.goal.goal_id
        self._recorder.summary.goal_version = (
            self._trigger.goal_version or context.goal.version
        )
        incident = context.incident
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
        if self._recorder.workflow_run_id not in incident.workflow_run_ids:
            incident.workflow_run_ids.append(self._recorder.workflow_run_id)
        await self._engine._patch_incident(incident)
        return DecisionFrame(
            workflow_run_id=self._recorder.workflow_run_id,
            trigger=asdict(self._trigger),
            run_context=dump_run_context(context),
        )

    async def materialize_directed_plan(self, node_input: dict[str, Any]) -> Event:
        frame = self._frame(node_input)
        context = self._context(frame)
        assert context.incident is not None
        verification = await resolve_directed_verification(
            self._engine._store,
            context.incident.incident_id,
            context.incident.signal_type,
        )
        if verification is None:
            return Event(output=frame.model_dump(mode="json"), route="no_policy")
        plan_id = "plan_" + hashlib.sha256(
            f"{self._recorder.workflow_run_id}:merchant-directed".encode()
        ).hexdigest()[:12]
        plan = CandidatePlan(
            plan_id=plan_id,
            incident_id=context.incident.incident_id,
            goal_version=self._trigger.goal_version or context.goal.version,
            hypothesis="Merchant selected an exact incident action.",
            steps=[
                PlanStep(
                    step=1,
                    tool=self._directive.tool,
                    parameters=dict(self._directive.parameters),
                )
            ],
            verification=verification,
        )
        frame.candidate_plans = [plan.model_dump(mode="json")]
        return Event(output=frame.model_dump(mode="json"), route="candidate")

    async def deterministic_simulation(
        self, node_input: dict[str, Any]
    ) -> DecisionFrame:
        from ..runner import simulation_seed_key

        frame = self._frame(node_input)
        context = self._context(frame)
        plan = self._plan(frame)
        seed = self._engine.derive_seed(simulation_seed_key(self._trigger, context))
        simulation = simulate_plan(
            plan, context.snapshot, context.goal, context.sim_config, seed=seed
        )
        self._recorder.record_stage("DeterministicSimulation")
        frame.simulations_by_plan = {
            plan.plan_id: simulation.model_dump(mode="json")
        }
        return frame

    async def policy_gate(self, node_input: dict[str, Any]) -> DecisionFrame:
        from ..runner import _catalog_prices

        frame = self._frame(node_input)
        context = self._context(frame)
        plan = self._plan(frame)
        incident = context.incident
        assert incident is not None
        strict_skus = (
            set(incident.entity_ids)
            if incident.signal_type == "inventory_plan_at_risk"
            else set()
        )
        policy = evaluate_plan(
            plan,
            self._simulation(frame),
            context.goal,
            remaining_budget=context.remaining_budget,
            locked_entity_ids=set(context.locked_entity_ids),
            registered_tools=set(TOOL_NAMES),
            rollback_available=True,
            current_prices=_catalog_prices(context.catalog),
            strict_improvement_skus=strict_skus,
        )
        self._recorder.record_stage("PolicyGate")
        frame.policies_by_plan = {plan.plan_id: policy.model_dump(mode="json")}
        return frame

    async def passing_router(self, node_input: dict[str, Any]) -> Event:
        frame = self._frame(node_input)
        return Event(
            output=frame.model_dump(mode="json"),
            route="audit" if self._policy(frame).allowed else "skip_audit",
        )

    async def risk_auditor(self, node_input: dict[str, Any]) -> DecisionFrame:
        frame = self._frame(node_input)
        plan = self._plan(frame)
        output = await self._stages.invoke(
            risk_auditor.spec(),
            auditor_context(
                self._context(frame),
                [
                    {
                        "plan_id": plan.plan_id,
                        "hypothesis": plan.hypothesis,
                        "steps": [step.model_dump() for step in plan.steps],
                    }
                ],
            ),
            self._recorder,
        )
        assert isinstance(output, RiskAudit)
        frame.risk_audit = output.model_dump(mode="json")
        frame.audit_blocked_plan_ids = [
            flag.plan_id for flag in output.flags if flag.severity == "block"
        ]
        return frame

    async def outcome_memory(self, node_input: dict[str, Any]) -> DecisionFrame:
        frame = self._frame(node_input)
        audit = RiskAudit.model_validate(frame.risk_audit) if frame.risk_audit else None
        audit, blocked = self._engine.apply_outcome_memory(
            [self._plan(frame)],
            self._context(frame),
            audit,
            set(frame.audit_blocked_plan_ids),
        )
        frame.risk_audit = audit.model_dump(mode="json") if audit else None
        frame.audit_blocked_plan_ids = sorted(blocked)
        return frame

    async def plan_selector_override(
        self, node_input: dict[str, Any]
    ) -> DecisionFrame:
        frame = self._frame(node_input)
        plan = self._plan(frame)
        policy = self._policy(frame)
        ranking = rank_plans([(plan, self._simulation(frame), policy)])
        selected = (
            plan
            if policy.allowed and plan.plan_id not in frame.audit_blocked_plan_ids
            else None
        )
        ranking = ranking.model_copy(update={"selected": selected})
        self._recorder.record_stage("PlanSelector")
        self._recorder.set_selected_plan(selected.plan_id if selected else None)
        frame.ranking = ranking.model_dump(mode="json")
        frame.selected_plan_id = selected.plan_id if selected else None
        return frame

    async def persist_plans(self, node_input: dict[str, Any]) -> DecisionFrame:
        frame = self._frame(node_input)
        assert frame.ranking is not None
        plan = self._plan(frame)
        await self._engine._persist_plans(
            self._recorder,
            self._context(frame),
            [plan],
            {plan.plan_id: self._simulation(frame)},
            {plan.plan_id: self._policy(frame)},
            RiskAudit.model_validate(frame.risk_audit) if frame.risk_audit else None,
            set(frame.audit_blocked_plan_ids),
            Ranking.model_validate(frame.ranking),
            selection_basis="merchant_instruction",
        )
        return frame

    async def selection_router(self, node_input: dict[str, Any]) -> Event:
        frame = self._frame(node_input)
        if frame.selected_plan_id:
            route = "execute"
        elif not self._policy(frame).allowed:
            route = "rejected_policy"
        else:
            route = "rejected_audit"
        return Event(output=frame.model_dump(mode="json"), route=route)

    async def mark_no_verification_policy(
        self, node_input: dict[str, Any]
    ) -> DecisionFrame:
        frame = self._frame(node_input)
        frame.terminal_status = "NO_VERIFICATION_POLICY"
        return frame

    async def mark_rejected_policy(
        self, node_input: dict[str, Any]
    ) -> DecisionFrame:
        from ..interventions import create_intervention_request

        frame = self._frame(node_input)
        context = self._context(frame)
        incident = context.incident
        assert incident is not None
        policy = self._policy(frame)
        incident.transition(IncidentStatus.POLICY_BLOCKED)
        await self._engine._patch_incident(incident)
        await create_intervention_request(
            self._engine._platform,
            incident=incident,
            workflow_run_id=self._recorder.workflow_run_id,
            reason="POLICY_BLOCKED",
            reason_codes=list(policy.reason_codes),
            evaluated_values=dict(policy.evaluated_values),
            verification_policy=self._plan(frame).verification,
            channel=self._engine.channel,
        )
        frame.terminal_status = "REJECTED_POLICY"
        return frame

    async def mark_rejected_audit(
        self, node_input: dict[str, Any]
    ) -> DecisionFrame:
        from ..interventions import create_intervention_request

        frame = self._frame(node_input)
        context = self._context(frame)
        incident = context.incident
        assert incident is not None
        incident.transition(IncidentStatus.POLICY_BLOCKED)
        await self._engine._patch_incident(incident)
        await create_intervention_request(
            self._engine._platform,
            incident=incident,
            workflow_run_id=self._recorder.workflow_run_id,
            reason="POLICY_BLOCKED",
            reason_codes=["AUDITOR_REJECTED"],
            verification_policy=self._plan(frame).verification,
            channel=self._engine.channel,
        )
        frame.terminal_status = "REJECTED_AUDIT"
        return frame

    async def action_executor(self, node_input: dict[str, Any]) -> DecisionFrame:
        from ..runner import PLANS, persisted_tool_call_count

        frame = self._frame(node_input)
        context = self._context(frame)
        incident = context.incident
        assert incident is not None
        plan = self._plan(frame)
        verification_intent = await self._engine._prepare_verification_intent(
            plan, context, self._trigger
        )
        await self._engine._store.patch(
            PLANS,
            plan.plan_id,
            {"verification_intent": verification_intent},
        )
        incident.transition(IncidentStatus.EXECUTING)
        await self._engine._patch_incident(incident)
        frame.run_context = dump_run_context(context)
        execution = await self._engine._execute_plan(
            plan,
            context,
            self._recorder,
            self._trigger,
            self._simulation(frame),
        )
        self._recorder.record_stage("ActionExecutor")
        self._recorder.record_tool_calls(persisted_tool_call_count(execution))
        await self._engine._store.patch(
            PLANS, plan.plan_id, {"execution": execution, "status": "EXECUTED"}
        )
        frame.execution = execution
        return frame

    async def execution_router(self, node_input: dict[str, Any]) -> Event:
        frame = self._frame(node_input)
        assert frame.execution is not None
        return Event(
            output=frame.model_dump(mode="json"),
            route=(
                "success" if frame.execution.get("status") == "SUCCESS" else "failed"
            ),
        )

    async def mark_failed_execution(
        self, node_input: dict[str, Any]
    ) -> DecisionFrame:
        frame = self._frame(node_input)
        incident = self._context(frame).incident
        assert incident is not None
        incident.transition(IncidentStatus.MONITORING)
        incident.transition(IncidentStatus.FAILED)
        await self._engine._patch_incident(incident)
        frame.terminal_status = "FAILED_EXECUTION"
        return frame

    async def schedule_verification(
        self, node_input: dict[str, Any]
    ) -> DecisionFrame:
        frame = self._frame(node_input)
        context = self._context(frame)
        incident: Incident | None = context.incident
        assert incident is not None
        assert frame.execution is not None
        plan = self._plan(frame)
        incident.transition(IncidentStatus.MONITORING)
        await self._engine._patch_incident(incident)
        verification = await self._engine._schedule_verification(
            plan, context, frame.execution, self._recorder, self._trigger
        )
        self._recorder.record_stage("ScheduleVerification")
        await self._engine._announce_action(incident, plan, verification)
        frame.verification = verification
        frame.terminal_status = "SUCCESS"
        return frame

    async def finalize_directed(self, node_input: dict[str, Any]) -> WorkflowOutcome:
        frame = self._frame(node_input)
        return WorkflowOutcome(
            status=frame.terminal_status or "FAILED",
            selected_plan_id=frame.selected_plan_id,
        )


class DirectedWorkflowRuntime:
    """Run directed work through a visible native ADK graph boundary."""

    def __init__(self, engine: BoundedRunEngine) -> None:
        self._engine = engine
        self._sessions = InMemorySessionService()

    async def execute(
        self,
        trigger: TriggerPayload,
        directive: ExecuteActionDirective,
        recorder: RunRecorder,
    ) -> WorkflowOutcome:
        execution = DirectedExecution(self._engine, trigger, directive, recorder)
        workflow = build_directed_workflow(execution.handlers())
        if await self._sessions.get_session(
            app_name=APP_NAME, user_id=USER_ID, session_id=recorder.workflow_run_id
        ) is None:
            await self._sessions.create_session(
                app_name=APP_NAME,
                user_id=USER_ID,
                session_id=recorder.workflow_run_id,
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
        async for event in runner.run_async(
            user_id=USER_ID,
            session_id=recorder.workflow_run_id,
            new_message=types.Content(
                role="user",
                parts=[types.Part.from_text(text="Run the directed Margvia action.")],
            ),
        ):
            recorder.summary.adk_invocation_id = (
                event.invocation_id or recorder.summary.adk_invocation_id
            )
            if event.output is not None:
                output = event.output
        if output is None:
            raise RuntimeError("directed workflow completed without an output")
        return WorkflowOutcome.model_validate(output)
