"""Native ADK graph topology for one bounded Margvia decision run."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from google.adk.events.event import Event
from google.adk.workflow import FunctionNode, Workflow
from margvia_domain import (
    TOOL_NAMES,
    CandidatePlan,
    Incident,
    IncidentStatus,
    PolicyResult,
    SimulationResult,
)
from margvia_obs import business_span
from margvia_policy import Ranking, evaluate_plan, rank_plans
from margvia_sim import simulate_plan

from ..agents import action_planner, commerce_director, risk_auditor
from ..agents.schemas import CandidatePlanSet, Diagnosis, RiskAudit
from ..context import (
    RunContext,
    auditor_context,
    director_context,
    load_run_context,
    planner_context,
)
from .models import (
    DecisionFrame,
    WorkflowOutcome,
    dump_run_context,
    load_run_context_snapshot,
)
from .stages import RecordedStageAdapter

if TYPE_CHECKING:
    from ..recorder import RunRecorder
    from ..runner import BoundedRunEngine, TriggerPayload

NodeHandler = Callable[..., Any]


@dataclass(frozen=True)
class DecisionNodeHandlers:
    """Behavior injected into the fixed decision topology."""

    load_context: NodeHandler
    planning_gate: NodeHandler
    commerce_director: NodeHandler
    action_planner: NodeHandler
    materialize_candidates: NodeHandler
    deterministic_simulation: NodeHandler
    policy_gate: NodeHandler
    passing_router: NodeHandler
    risk_auditor: NodeHandler
    outcome_memory: NodeHandler
    plan_selector: NodeHandler
    persist_plans: NodeHandler
    selection_router: NodeHandler
    mark_no_action: NodeHandler
    action_executor: NodeHandler
    execution_router: NodeHandler
    mark_failed_execution: NodeHandler
    schedule_verification: NodeHandler
    finalize_decision: NodeHandler


def _function_node(name: str, handler: NodeHandler) -> FunctionNode:
    return FunctionNode(func=handler, name=name, rerun_on_resume=True)


def build_decision_workflow(handlers: DecisionNodeHandlers) -> Workflow:
    """Build the static, code-controlled ADK decision graph."""

    load_context = _function_node("LoadContext", handlers.load_context)
    planning_gate = _function_node("PlanningGate", handlers.planning_gate)
    commerce_director = _function_node("CommerceDirector", handlers.commerce_director)
    action_planner = _function_node("ActionPlanner", handlers.action_planner)
    materialize_candidates = _function_node(
        "MaterializeCandidates", handlers.materialize_candidates
    )
    deterministic_simulation = _function_node(
        "DeterministicSimulation", handlers.deterministic_simulation
    )
    policy_gate = _function_node("PolicyGate", handlers.policy_gate)
    passing_router = _function_node("PassingRouter", handlers.passing_router)
    risk_auditor = _function_node("RiskAuditor", handlers.risk_auditor)
    outcome_memory = _function_node("OutcomeMemory", handlers.outcome_memory)
    plan_selector = _function_node("PlanSelector", handlers.plan_selector)
    persist_plans = _function_node("PersistPlans", handlers.persist_plans)
    selection_router = _function_node("SelectionRouter", handlers.selection_router)
    mark_no_action = _function_node("MarkNoAction", handlers.mark_no_action)
    action_executor = _function_node("ActionExecutor", handlers.action_executor)
    execution_router = _function_node("ExecutionRouter", handlers.execution_router)
    mark_failed_execution = _function_node(
        "MarkFailedExecution", handlers.mark_failed_execution
    )
    schedule_verification = _function_node(
        "ScheduleVerification", handlers.schedule_verification
    )
    finalize_decision = _function_node("FinalizeDecision", handlers.finalize_decision)

    return Workflow(
        name="MargviaDecisionWorkflow",
        description="One bounded autonomous commerce decision with deterministic controls.",
        max_concurrency=1,
        edges=[
            ("START", load_context, planning_gate),
            (
                planning_gate,
                {"suppressed": mark_no_action, "plan": commerce_director},
            ),
            (
                commerce_director,
                action_planner,
                materialize_candidates,
                deterministic_simulation,
                policy_gate,
                passing_router,
            ),
            (
                passing_router,
                {"audit": risk_auditor, "skip_audit": plan_selector},
            ),
            (risk_auditor, outcome_memory, plan_selector),
            (plan_selector, persist_plans, selection_router),
            (
                selection_router,
                {"no_action": mark_no_action, "execute": action_executor},
            ),
            (action_executor, execution_router),
            (
                execution_router,
                {"failed": mark_failed_execution, "success": schedule_verification},
            ),
            (mark_no_action, finalize_decision),
            (mark_failed_execution, finalize_decision),
            (schedule_verification, finalize_decision),
        ],
    )


class DecisionExecution:
    """Bound node handlers for one native decision workflow invocation."""

    def __init__(
        self,
        engine: BoundedRunEngine,
        trigger: TriggerPayload,
        recorder: RunRecorder,
        loaded: list[RunContext],
    ) -> None:
        self._engine = engine
        self._trigger = trigger
        self._recorder = recorder
        self._loaded = loaded
        self._stages = RecordedStageAdapter(engine.stage_invoker)

    def handlers(self) -> DecisionNodeHandlers:
        return DecisionNodeHandlers(
            load_context=self.load_context,
            planning_gate=self.planning_gate,
            commerce_director=self.commerce_director,
            action_planner=self.action_planner,
            materialize_candidates=self.materialize_candidates,
            deterministic_simulation=self.deterministic_simulation,
            policy_gate=self.policy_gate,
            passing_router=self.passing_router,
            risk_auditor=self.risk_auditor,
            outcome_memory=self.outcome_memory,
            plan_selector=self.plan_selector,
            persist_plans=self.persist_plans,
            selection_router=self.selection_router,
            mark_no_action=self.mark_no_action,
            action_executor=self.action_executor,
            execution_router=self.execution_router,
            mark_failed_execution=self.mark_failed_execution,
            schedule_verification=self.schedule_verification,
            finalize_decision=self.finalize_decision,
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
    def _candidates(frame: DecisionFrame) -> list[CandidatePlan]:
        return [CandidatePlan.model_validate(plan) for plan in frame.candidate_plans]

    @staticmethod
    def _simulations(frame: DecisionFrame) -> dict[str, SimulationResult]:
        return {
            plan_id: SimulationResult.model_validate(result)
            for plan_id, result in frame.simulations_by_plan.items()
        }

    @staticmethod
    def _policies(frame: DecisionFrame) -> dict[str, PolicyResult]:
        return {
            plan_id: PolicyResult.model_validate(result)
            for plan_id, result in frame.policies_by_plan.items()
        }

    async def load_context(self, node_input: Any) -> DecisionFrame:
        del node_input
        with business_span(
            "context.load", {"workflow_run_id": self._recorder.workflow_run_id}
        ):
            context = await load_run_context(
                self._engine._platform,
                store_id=self._trigger.store_id,
                goal_id=self._trigger.goal_id,
                signal_id=self._trigger.signal_id,
                incident_id=self._trigger.incident_id,
            )
        self._recorder.record_stage("LoadContext")
        self._loaded.append(context)
        await self._engine._record_context_projection(context, self._recorder)
        self._recorder.summary.goal_id = context.goal.goal_id
        self._recorder.summary.goal_version = context.goal.version
        if context.incident is not None:
            self._recorder.summary.incident_id = context.incident.incident_id
        if self._trigger.correlation_id is None and context.signal is not None:
            self._recorder.summary.correlation_id = context.signal.correlation_id
            self._recorder.summary.root_trigger_id = context.signal.root_trigger_id
        return DecisionFrame(
            workflow_run_id=self._recorder.workflow_run_id,
            trigger=asdict(self._trigger),
            run_context=dump_run_context(context),
        )

    async def planning_gate(self, node_input: dict[str, Any]) -> Event:
        frame = self._frame(node_input)
        if (
            self._trigger.trigger_type == "daily_review"
            and self._trigger.gate_decision == "SUPPRESSED"
        ):
            return Event(output=frame.model_dump(mode="json"), route="suppressed")

        context = self._context(frame)
        incident = context.incident
        if incident is not None:
            if incident.status is IncidentStatus.OPEN:
                incident.transition(IncidentStatus.PLANNING)
            if self._recorder.workflow_run_id not in incident.workflow_run_ids:
                incident.workflow_run_ids.append(self._recorder.workflow_run_id)
            await self._engine._patch_incident(incident)
            frame.run_context = dump_run_context(context)
        return Event(output=frame.model_dump(mode="json"), route="plan")

    async def commerce_director(self, node_input: dict[str, Any]) -> DecisionFrame:
        frame = self._frame(node_input)
        output = await self._stages.invoke(
            commerce_director.spec(),
            director_context(self._context(frame), self._trigger.trigger_type),
            self._recorder,
        )
        assert isinstance(output, Diagnosis)
        frame.diagnosis = output.model_dump(mode="json")
        return frame

    async def action_planner(self, node_input: dict[str, Any]) -> DecisionFrame:
        frame = self._frame(node_input)
        assert frame.diagnosis is not None
        context = self._context(frame)
        stage_context = planner_context(
            context,
            self._trigger.trigger_type,
            frame.diagnosis,
            preferred_tools=self._trigger.preferred_tools,
            excluded_tools=self._trigger.excluded_tools,
        )
        output = await self._stages.invoke(
            action_planner.spec(stage_context if self._engine.real_model else None),
            stage_context,
            self._recorder,
        )
        assert isinstance(output, CandidatePlanSet)
        frame.candidate_plans = [plan.model_dump(mode="json") for plan in output.plans]
        return frame

    async def materialize_candidates(self, node_input: dict[str, Any]) -> DecisionFrame:
        frame = self._frame(node_input)
        context = self._context(frame)
        plan_set = CandidatePlanSet.model_validate({"plans": frame.candidate_plans})
        candidates = self._engine._materialize_candidates(
            plan_set, context, identity_seed=self._recorder.workflow_run_id
        )
        if self._trigger.excluded_tools:
            excluded = set(self._trigger.excluded_tools)
            candidates = [
                plan
                for plan in candidates
                if not plan.steps or all(step.tool not in excluded for step in plan.steps)
            ]
        frame.candidate_plans = [plan.model_dump(mode="json") for plan in candidates]
        return frame

    async def deterministic_simulation(
        self, node_input: dict[str, Any]
    ) -> DecisionFrame:
        from ..runner import simulation_seed_key

        frame = self._frame(node_input)
        context = self._context(frame)
        seed = self._engine.derive_seed(simulation_seed_key(self._trigger, context))
        simulations = {
            plan.plan_id: simulate_plan(
                plan, context.snapshot, context.goal, context.sim_config, seed=seed
            )
            for plan in self._candidates(frame)
        }
        self._recorder.record_stage("DeterministicSimulation")
        frame.simulations_by_plan = {
            plan_id: result.model_dump(mode="json")
            for plan_id, result in simulations.items()
        }
        return frame

    async def policy_gate(self, node_input: dict[str, Any]) -> DecisionFrame:
        from ..runner import _catalog_prices

        frame = self._frame(node_input)
        context = self._context(frame)
        strict_skus: set[str] = set()
        if context.signal is not None and context.signal.type == "inventory_plan_at_risk":
            strict_skus.update(context.signal.entity_ids)
        if (
            context.incident is not None
            and context.incident.signal_type == "inventory_plan_at_risk"
        ):
            strict_skus.update(context.incident.entity_ids)
        simulations = self._simulations(frame)
        policies = {
            plan.plan_id: evaluate_plan(
                plan,
                simulations[plan.plan_id],
                context.goal,
                remaining_budget=context.remaining_budget,
                locked_entity_ids=set(context.locked_entity_ids),
                registered_tools=set(TOOL_NAMES),
                rollback_available=True,
                current_prices=_catalog_prices(context.catalog),
                strict_improvement_skus=strict_skus,
            )
            for plan in self._candidates(frame)
        }
        self._recorder.record_stage("PolicyGate")
        frame.policies_by_plan = {
            plan_id: result.model_dump(mode="json") for plan_id, result in policies.items()
        }
        return frame

    async def passing_router(self, node_input: dict[str, Any]) -> Event:
        frame = self._frame(node_input)
        allowed = any(result.allowed for result in self._policies(frame).values())
        return Event(
            output=frame.model_dump(mode="json"),
            route="audit" if allowed else "skip_audit",
        )

    async def risk_auditor(self, node_input: dict[str, Any]) -> DecisionFrame:
        frame = self._frame(node_input)
        context = self._context(frame)
        policies = self._policies(frame)
        passing = [
            plan for plan in self._candidates(frame) if policies[plan.plan_id].allowed
        ]
        output = await self._stages.invoke(
            risk_auditor.spec(),
            auditor_context(
                context,
                [
                    {
                        "plan_id": plan.plan_id,
                        "hypothesis": plan.hypothesis,
                        "steps": [step.model_dump() for step in plan.steps],
                    }
                    for plan in passing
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
        context = self._context(frame)
        policies = self._policies(frame)
        passing = [
            plan for plan in self._candidates(frame) if policies[plan.plan_id].allowed
        ]
        audit = RiskAudit.model_validate(frame.risk_audit) if frame.risk_audit else None
        audit, blocked = self._engine.apply_outcome_memory(
            passing, context, audit, set(frame.audit_blocked_plan_ids)
        )
        frame.risk_audit = audit.model_dump(mode="json") if audit else None
        frame.audit_blocked_plan_ids = sorted(blocked)
        return frame

    async def plan_selector(self, node_input: dict[str, Any]) -> DecisionFrame:
        frame = self._frame(node_input)
        policies = self._policies(frame)
        simulations = self._simulations(frame)
        blocked = set(frame.audit_blocked_plan_ids)
        ranking = rank_plans(
            [
                (plan, simulations[plan.plan_id], policies[plan.plan_id])
                for plan in self._candidates(frame)
                if plan.plan_id not in blocked
            ]
        )
        self._recorder.record_stage("PlanSelector")
        self._recorder.set_selected_plan(
            ranking.selected.plan_id if ranking.selected else None
        )
        frame.ranking = ranking.model_dump(mode="json")
        frame.selected_plan_id = ranking.selected.plan_id if ranking.selected else None
        return frame

    async def persist_plans(self, node_input: dict[str, Any]) -> DecisionFrame:
        frame = self._frame(node_input)
        assert frame.ranking is not None
        await self._engine._persist_plans(
            self._recorder,
            self._context(frame),
            self._candidates(frame),
            self._simulations(frame),
            self._policies(frame),
            RiskAudit.model_validate(frame.risk_audit) if frame.risk_audit else None,
            set(frame.audit_blocked_plan_ids),
            Ranking.model_validate(frame.ranking),
        )
        return frame

    async def selection_router(self, node_input: dict[str, Any]) -> Event:
        frame = self._frame(node_input)
        return Event(
            output=frame.model_dump(mode="json"),
            route="execute" if frame.selected_plan_id else "no_action",
        )

    async def mark_no_action(self, node_input: dict[str, Any]) -> DecisionFrame:
        from ..interventions import create_intervention_request
        from ..runner import _every_action_plan_was_removed

        frame = self._frame(node_input)
        context = self._context(frame)
        incident = context.incident
        if frame.candidate_plans:
            candidates = self._candidates(frame)
            policies = self._policies(frame)
            policy_blocked = _every_action_plan_was_removed(
                candidates, policies, set(frame.audit_blocked_plan_ids)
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
                await self._engine._patch_incident(incident)
                if policy_blocked:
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
                        self._engine._platform,
                        incident=incident,
                        workflow_run_id=self._recorder.workflow_run_id,
                        reason="POLICY_BLOCKED",
                        reason_codes=reason_codes,
                        evaluated_values=evaluated_values,
                        verification_policy=(
                            candidates[0].verification if candidates else None
                        ),
                        channel=self._engine.channel,
                    )
        frame.terminal_status = "NO_ACTION"
        return frame

    async def action_executor(self, node_input: dict[str, Any]) -> DecisionFrame:
        from ..runner import PLANS, persisted_tool_call_count

        frame = self._frame(node_input)
        context = self._context(frame)
        selected = next(
            plan for plan in self._candidates(frame) if plan.plan_id == frame.selected_plan_id
        )
        incident = context.incident
        if incident is not None and incident.status in (
            IncidentStatus.PLANNING,
            IncidentStatus.REPLANNING,
        ):
            incident.transition(IncidentStatus.EXECUTING)
            await self._engine._patch_incident(incident)
            frame.run_context = dump_run_context(context)
        simulations = self._simulations(frame)
        verification_intent = await self._engine._prepare_verification_intent(
            selected, context, self._trigger
        )
        await self._engine._store.patch(
            PLANS,
            selected.plan_id,
            {"verification_intent": verification_intent},
        )
        execution = await self._engine._execute_plan(
            selected,
            context,
            self._recorder,
            self._trigger,
            simulations[selected.plan_id],
        )
        self._recorder.record_stage("ActionExecutor")
        self._recorder.record_tool_calls(persisted_tool_call_count(execution))
        await self._engine._store.patch(
            PLANS, selected.plan_id, {"execution": execution, "status": "EXECUTED"}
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

    async def mark_failed_execution(self, node_input: dict[str, Any]) -> DecisionFrame:
        frame = self._frame(node_input)
        assert frame.execution is not None
        self._recorder.record_error(
            f"plan execution {frame.execution.get('status')} at step "
            f"{frame.execution.get('failed_step')}"
        )
        incident = self._context(frame).incident
        if incident is not None and incident.status is IncidentStatus.EXECUTING:
            incident.transition(IncidentStatus.MONITORING)
            incident.transition(IncidentStatus.FAILED)
            await self._engine._patch_incident(incident)
        frame.terminal_status = "FAILED_EXECUTION"
        return frame

    async def schedule_verification(self, node_input: dict[str, Any]) -> DecisionFrame:
        frame = self._frame(node_input)
        context = self._context(frame)
        selected = next(
            plan for plan in self._candidates(frame) if plan.plan_id == frame.selected_plan_id
        )
        assert frame.execution is not None
        incident: Incident | None = context.incident
        if incident is not None and incident.status is IncidentStatus.EXECUTING:
            incident.transition(IncidentStatus.MONITORING)
            await self._engine._patch_incident(incident)
        verification = await self._engine._schedule_verification(
            selected, context, frame.execution, self._recorder, self._trigger
        )
        self._recorder.record_stage("ScheduleVerification")
        if incident is not None:
            await self._engine._announce_action(incident, selected, verification)
        frame.verification = verification
        frame.terminal_status = "SUCCESS"
        return frame

    async def finalize_decision(self, node_input: dict[str, Any]) -> WorkflowOutcome:
        frame = self._frame(node_input)
        return WorkflowOutcome(
            status=frame.terminal_status or "FAILED",
            selected_plan_id=frame.selected_plan_id,
        )
