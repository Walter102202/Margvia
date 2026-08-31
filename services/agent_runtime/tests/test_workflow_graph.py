"""Native ADK workflow contracts (PRD section 15.1)."""

import importlib

import pytest
from margvia_agents.context import load_run_context

from .conftest import GOAL_ID, INCIDENT_ID, SIGNAL_ID, STORE_ID


def workflow_models():
    try:
        return importlib.import_module("margvia_agents.workflows.models")
    except ModuleNotFoundError:
        pytest.fail("native workflow models are not implemented")


def workflow_decision():
    try:
        return importlib.import_module("margvia_agents.workflows.decision")
    except ModuleNotFoundError:
        pytest.fail("native decision workflow is not implemented")


def workflow_verification():
    try:
        return importlib.import_module("margvia_agents.workflows.verification")
    except ModuleNotFoundError:
        pytest.fail("native verification workflow is not implemented")


async def test_run_context_snapshot_round_trips_the_single_decision_view(platform):
    """Dropping a RunContext field during serialization would let later graph
    nodes reason over a different decision view than LoadContext established."""
    context = await load_run_context(
        platform,
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        signal_id=SIGNAL_ID,
        incident_id=INCIDENT_ID,
    )

    models = workflow_models()
    restored = models.load_run_context_snapshot(models.dump_run_context(context))

    assert restored.goal == context.goal
    assert restored.snapshot == context.snapshot
    assert restored.locked_entity_ids == context.locked_entity_ids
    assert restored.remaining_budget == context.remaining_budget
    assert restored.catalog == context.catalog
    assert restored.prior_outcomes == context.prior_outcomes


def test_decision_frame_is_json_serializable():
    """An arbitrary Python object in Event.output would break workflow replay
    and persistent session adapters."""
    frame = workflow_models().DecisionFrame(
        workflow_run_id="run_graphcontract01",
        trigger={"trigger_type": "signal", "store_id": STORE_ID},
    )

    assert frame.model_dump(mode="json") == {
        "workflow_run_id": "run_graphcontract01",
        "trigger": {"trigger_type": "signal", "store_id": STORE_ID},
        "run_context": None,
        "diagnosis": None,
        "candidate_plans": [],
        "simulations_by_plan": {},
        "policies_by_plan": {},
        "risk_audit": None,
        "audit_blocked_plan_ids": [],
        "ranking": None,
        "selected_plan_id": None,
        "execution": None,
        "verification": None,
        "terminal_status": None,
        "failure_detail": None,
    }


def test_decision_workflow_exposes_the_code_controlled_topology():
    """Removing or bypassing a graph node must not silently turn policy or
    execution back into optional Python choreography."""
    decision = workflow_decision()

    def passthrough(node_input):
        return node_input

    handlers = decision.DecisionNodeHandlers(
        **{
            field: passthrough
            for field in decision.DecisionNodeHandlers.__dataclass_fields__
        }
    )
    workflow = decision.build_decision_workflow(handlers)

    assert workflow.max_concurrency == 1
    assert {node.name for node in workflow.graph.nodes} == {
        "__START__",
        "LoadContext",
        "PlanningGate",
        "CommerceDirector",
        "ActionPlanner",
        "MaterializeCandidates",
        "DeterministicSimulation",
        "PolicyGate",
        "PassingRouter",
        "RiskAuditor",
        "OutcomeMemory",
        "PlanSelector",
        "PersistPlans",
        "SelectionRouter",
        "MarkNoAction",
        "ActionExecutor",
        "ExecutionRouter",
        "MarkFailedExecution",
        "ScheduleVerification",
        "FinalizeDecision",
    }
    sources = {edge.from_node.name for edge in workflow.graph.edges}
    assert {node.name for node in workflow.graph.nodes} - sources == {
        "FinalizeDecision"
    }
    routes = {
        (edge.from_node.name, edge.route, edge.to_node.name)
        for edge in workflow.graph.edges
        if edge.route is not None
    }
    assert {
        ("PlanningGate", "suppressed", "MarkNoAction"),
        ("PlanningGate", "plan", "CommerceDirector"),
        ("PassingRouter", "audit", "RiskAuditor"),
        ("PassingRouter", "skip_audit", "PlanSelector"),
        ("SelectionRouter", "no_action", "MarkNoAction"),
        ("SelectionRouter", "execute", "ActionExecutor"),
        ("ExecutionRouter", "failed", "MarkFailedExecution"),
        ("ExecutionRouter", "success", "ScheduleVerification"),
    } <= routes


def test_verification_workflow_exposes_normal_and_model_free_routes():
    verification = workflow_verification()
    execution = verification.VerificationExecution(None, "ver_graph01", "run_graph01")
    workflow = verification.build_verification_workflow(execution)

    assert workflow.max_concurrency == 1
    names = {node.name for node in workflow.graph.nodes}
    assert {
        "LoadVerificationContext",
        "VerificationKindRouter",
        "MetricRead",
        "DecideOutcome",
        "VerifierSummary",
        "PersistVerdict",
        "OutcomeRouter",
        "ApplyNextDecision",
        "PostRollbackMetricRead",
        "AttributeHarm",
        "PersistAttribution",
        "FinalizeVerification",
    } <= names
    routes = {
        (edge.from_node.name, edge.route, edge.to_node.name)
        for edge in workflow.graph.edges
        if edge.route is not None
    }
    assert (
        "VerificationKindRouter",
        "normal",
        "MetricRead",
    ) in routes
    assert (
        "VerificationKindRouter",
        "post_rollback",
        "PostRollbackMetricRead",
    ) in routes
    post_sources = {
        "PostRollbackMetricRead",
        "AttributeHarm",
        "PersistAttribution",
    }
    assert all(
        edge.to_node.name not in {"VerifierSummary", "ApplyNextDecision"}
        for edge in workflow.graph.edges
        if edge.from_node.name in post_sources
    )
