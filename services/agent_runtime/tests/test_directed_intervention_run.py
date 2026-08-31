"""Merchant selection bypasses ranking only; deterministic controls still win."""

import pytest
from margvia_agents.intervention_verification import (
    _SIGNAL_VERIFICATION_FALLBACKS,
    resolve_directed_verification,
)
from margvia_agents.runner import TriggerPayload
from margvia_agents.verifier import read_metric
from margvia_agents.workflows.directed import (
    DirectedNodeHandlers,
    DirectedWorkflowRuntime,
    build_directed_workflow,
)
from margvia_domain import BusinessSnapshot, CampaignSnapshot, ExecuteActionDirective
from margvia_sim import SimulationConfig

from .conftest import (
    CORRELATION_ID,
    GOAL_ID,
    INCIDENT_ID,
    ROOT_TRIGGER_ID,
    SIGNAL_ID,
    STORE_ID,
)


def test_directed_workflow_exposes_every_safety_and_effect_node() -> None:
    """Collapsing directed execution into one Python node would hide which
    safety controls and effects ADK actually orchestrates."""

    def passthrough(node_input):
        return node_input

    workflow = build_directed_workflow(
        DirectedNodeHandlers(
            **{
                field: passthrough
                for field in DirectedNodeHandlers.__dataclass_fields__
            }
        )
    )

    assert workflow.max_concurrency == 1
    assert {node.name for node in workflow.graph.nodes} == {
        "__START__",
        "LoadContext",
        "MaterializeDirectedPlan",
        "DeterministicSimulation",
        "PolicyGate",
        "PassingRouter",
        "RiskAuditor",
        "OutcomeMemory",
        "PlanSelectorOverride",
        "PersistPlans",
        "SelectionRouter",
        "MarkNoVerificationPolicy",
        "MarkRejectedPolicy",
        "MarkRejectedAudit",
        "ActionExecutor",
        "ExecutionRouter",
        "MarkFailedExecution",
        "ScheduleVerification",
        "FinalizeDirected",
    }
    sources = {edge.from_node.name for edge in workflow.graph.edges}
    assert {node.name for node in workflow.graph.nodes} - sources == {
        "FinalizeDirected"
    }
    routes = {
        (edge.from_node.name, edge.route, edge.to_node.name)
        for edge in workflow.graph.edges
        if edge.route is not None
    }
    assert {
        ("MaterializeDirectedPlan", "candidate", "DeterministicSimulation"),
        (
            "MaterializeDirectedPlan",
            "no_policy",
            "MarkNoVerificationPolicy",
        ),
        ("PassingRouter", "audit", "RiskAuditor"),
        ("PassingRouter", "skip_audit", "PlanSelectorOverride"),
        ("SelectionRouter", "execute", "ActionExecutor"),
        ("SelectionRouter", "rejected_policy", "MarkRejectedPolicy"),
        ("SelectionRouter", "rejected_audit", "MarkRejectedAudit"),
        ("ExecutionRouter", "success", "ScheduleVerification"),
        ("ExecutionRouter", "failed", "MarkFailedExecution"),
    } <= routes


async def seed_no_action_with_verification(platform) -> dict:
    goal = await platform.store.get("goals", GOAL_ID)
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert goal is not None and incident is not None
    await platform.store.patch(
        "goals",
        GOAL_ID,
        {"allowed_actions": [*goal["allowed_actions"], "request_restock"]},
        expected_version=int(goal["_version"]),
    )
    await platform.store.patch(
        "incidents",
        INCIDENT_ID,
        {"status": "NO_ACTION", "goal_version": 1},
        expected_version=int(incident["_version"]),
    )
    await platform.store.put(
        "plans",
        "plan_prior_ranked",
        {
            "plan_id": "plan_prior_ranked",
            "store_id": STORE_ID,
            "incident_id": INCIDENT_ID,
            "goal_id": GOAL_ID,
            "goal_version": 1,
            "created_at": platform.clock.now().isoformat(),
            "verification": {
                "primary_metric": "stockout_probability",
                "expected_direction": "decrease",
                "success_threshold": 0.40,
                "window_type": "hours",
                "window_value": 6,
            },
        },
    )
    current = await platform.store.get("incidents", INCIDENT_ID)
    assert current is not None
    return current


def trigger_for(instruction_id: str) -> TriggerPayload:
    return TriggerPayload(
        trigger_type="merchant_instruction",
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        signal_id=SIGNAL_ID,
        incident_id=INCIDENT_ID,
        correlation_id=CORRELATION_ID,
        root_trigger_id=ROOT_TRIGGER_ID,
        merchant_instruction_id=instruction_id,
        goal_version=1,
        causation_ref={"artifact_type": "merchant_instruction", "artifact_id": instruction_id},
    )


async def test_merchant_selected_restock_can_beat_ranking(agent_app, platform) -> None:
    await seed_no_action_with_verification(platform)
    agent_app.state.engine._settings.agent_orchestrator = "workflow"

    summary = await agent_app.state.engine.run_directed(
        trigger_for("minst_directed_ok"),
        ExecuteActionDirective(
            tool="request_restock",
            parameters={"sku": "SKU-SHAMPOO", "units": 20, "lead_time_days": 2},
        ),
    )

    assert summary["status"] == "SUCCESS"
    assert summary["adk_invocation_id"]
    plan = await platform.store.get("plans", summary["selected_plan_id"])
    assert plan["selection_basis"] == "merchant_instruction"
    assert plan["policy"]["allowed"] is True
    assert [step["tool"] for step in plan["steps"]] == ["request_restock"]
    actions = await platform.store.query("actions")
    assert [action["actor"] for action in actions] == ["merchant"]


async def test_directed_retry_recovers_execution_before_verification(
    agent_app, platform, monkeypatch
) -> None:
    """A restart after Commerce must replay idempotently, not restart ADK."""
    await seed_no_action_with_verification(platform)
    engine = agent_app.state.engine
    engine._settings.agent_orchestrator = "workflow"
    original_patch = platform.store.patch
    crashed = False

    async def lose_execution_checkpoint(collection, document_id, fields, **kwargs):
        nonlocal crashed
        if not crashed and collection == "plans" and "execution" in fields:
            crashed = True
            raise RuntimeError("process died after directed Commerce execution")
        return await original_patch(collection, document_id, fields, **kwargs)

    monkeypatch.setattr(platform.store, "patch", lose_execution_checkpoint)
    trigger = trigger_for("minst_directed_recovery")
    directive = ExecuteActionDirective(
        tool="request_restock",
        parameters={"sku": "SKU-SHAMPOO", "units": 20, "lead_time_days": 2},
    )
    run_id = "run_directed_recovery"

    with pytest.raises(RuntimeError, match="after directed Commerce execution"):
        await engine.run_directed(
            trigger,
            directive,
            workflow_run_id=run_id,
        )

    selected = await platform.store.query(
        "plans", [("workflow_run_id", "==", run_id), ("selected", "==", True)]
    )
    assert len(selected) == 1
    assert selected[0].get("execution") is None
    assert isinstance(selected[0].get("verification_intent"), dict)
    first_actions = await platform.store.query(
        "actions", [("workflow_run_id", "==", run_id)]
    )
    first_model_calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", run_id)]
    )
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident is not None and incident["status"] == "EXECUTING"
    assert await platform.store.query(
        "verifications", [("workflow_run_id", "==", run_id)]
    ) == []

    engine.directed_workflow_runtime = DirectedWorkflowRuntime(engine)
    retry = await engine.run_directed(
        trigger,
        directive,
        workflow_run_id=run_id,
    )

    assert retry["status"] == "SUCCESS"
    assert retry["selected_plan_id"] == selected[0]["plan_id"]
    assert retry["agents_visited"] == [
        "LoadContext",
        "DeterministicSimulation",
        "PolicyGate",
        "RiskAuditor",
        "PlanSelector",
        "ActionExecutor",
        "ScheduleVerification",
    ]
    assert await platform.store.query(
        "actions", [("workflow_run_id", "==", run_id)]
    ) == first_actions
    assert await platform.store.query(
        "model_calls", [("workflow_run_id", "==", run_id)]
    ) == first_model_calls
    assert len(await platform.store.query("verifications")) == 1
    assert len(platform.tasks.tasks) == 1
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident is not None and incident["status"] == "MONITORING"


async def test_merchant_selected_price_change_still_loses_to_policy(
    agent_app, platform
) -> None:
    await seed_no_action_with_verification(platform)
    agent_app.state.engine._settings.agent_orchestrator = "workflow"

    summary = await agent_app.state.engine.run_directed(
        trigger_for("minst_directed_blocked"),
        ExecuteActionDirective(
            tool="update_product_price",
            parameters={"sku": "SKU-SHAMPOO", "new_price": 18.0},
        ),
    )

    assert summary["status"] == "REJECTED_POLICY"
    assert summary["agents_visited"] == [
        "LoadContext",
        "DeterministicSimulation",
        "PolicyGate",
        "PlanSelector",
    ]
    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert plans[0]["policy"]["reason_codes"] == ["PRICE_CHANGE_LIMIT"]
    assert await platform.store.query("actions") == []


# --- the directed fallback verification must survive the action it verifies ------------------


def test_no_directed_fallback_verifies_on_a_metric_its_own_mitigation_destroys() -> None:
    """A merchant-directed pause must not be verified by the paused entity's metric.

    ``state.compute_snapshot`` projects only ACTIVE campaigns, so
    ``campaign_incremental_profit`` is the one metric in the closed
    ``VerificationMetric`` set that stops being readable the instant the
    directive executes ``pause_campaign`` — the principal mitigation of
    ``campaign_underperforming`` (PRD 14.3). A fallback naming it could only
    ever land INCONCLUSIVE, and ``read_metric``'s single-campaign fallback can
    answer it with an unrelated campaign's losses, rolling back a pause the
    merchant asked for. The planner (prompt v8 + ``llm/fake``) already carries
    this rule; the deterministic fallback is the third producer of a
    verification policy and must carry it too.
    """
    for signal_type, policy in _SIGNAL_VERIFICATION_FALLBACKS.items():
        assert policy["primary_metric"] != "campaign_incremental_profit", (
            f"{signal_type} falls back to a metric that its own mitigation makes unreadable"
        )


async def test_the_campaign_underperforming_fallback_is_readable_after_the_pause(
    platform,
) -> None:
    """End-to-end: resolve the fallback, then read it off the post-pause store.

    The snapshot carries no campaign at all (the directed pause removed the only
    one) plus one unrelated campaign bleeding money, which is exactly the shape
    that made the old metric answer with the wrong entity.
    """
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident is not None
    # No persisted plan contract carries a verification, so the closed signal
    # fallback is what a merchant-directed pause would be verified against.
    for plan in await platform.store.query(
        "plans", [("store_id", "==", STORE_ID), ("incident_id", "==", INCIDENT_ID)]
    ):
        await platform.store.patch(
            "plans",
            str(plan["plan_id"]),
            {"verification": None},
            expected_version=int(plan["_version"]),
        )

    policy = await resolve_directed_verification(
        platform.store, INCIDENT_ID, "campaign_underperforming"
    )
    assert policy is not None

    bleeding = -500.0
    snapshot = BusinessSnapshot(
        snapshot_id="snap_afterpause2",
        store_id=STORE_ID,
        state_version=1,
        as_of="2026-08-22T00:00:00+00:00",  # type: ignore[arg-type]
        rolling_7d_gross_margin_pct=0.41,
        campaigns={
            "cmp_unrelated": CampaignSnapshot(
                campaign_id="cmp_unrelated",
                spend=500.0,
                attributable_revenue=0.0,
                incremental_profit=bleeding,
            )
        },
    )
    observed = read_metric(
        policy.primary_metric,
        snapshot=snapshot,
        sim_config=SimulationConfig(),
        entity_ids=["cmp_paused_by_directive"],
        horizon_days=7,
        seed=1,
    )
    assert observed is not None, (
        f"{policy.primary_metric} is unreadable once the directed pause executes"
    )
    assert observed != bleeding, "an unrelated campaign answered for the paused one"
