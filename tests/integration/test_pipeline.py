"""PRD section 27 integration list — the deterministic pipeline stages.

Covers, over ONE reactive inventory_risk chain driven through the real apps:

raw event -> state; state -> DetectorRun; DetectorRun -> signal / deterministic
suppression; signal -> incident; incident -> plan; plan -> simulation -> policy;
plan -> tools -> action ledger; tools -> causally linked generated events;
action -> deferred task -> verification; verification -> terminal state.
"""

from __future__ import annotations

import pytest
from margvia_domain import IncidentPriority

from .conftest import (
    ACTIVATION_THRESHOLD,
    AUTH,
    BURST_UNITS,
    DAMAGED_UNITS,
    RISK_SKU,
    SEED_ON_HAND,
    STORE_ID,
    Chain,
    incident_verification,
    reactive_incident,
    reactive_signal,
    requests_to,
    signal_run,
)

AVAILABLE_AFTER_CHAIN = SEED_ON_HAND - BURST_UNITS - DAMAGED_UNITS  # 58 - 26 - 8 = 24

#: PRD 16.2 simulation output fields persisted with every candidate plan.
SIMULATION_FIELDS = {
    "plan_id",
    "expected_incremental_revenue",
    "expected_gross_margin_pct",
    "expected_marketing_spend",
    "stockout_probability",
    "expected_downside",
    "confidence",
    "constraint_results",
    "risk_adjusted_score",
}


async def test_seed_loaded_and_goal_activated_through_the_api(chain: Chain) -> None:
    """Harness preconditions: real seed, one active goal created via compile->create->activate."""
    assert chain.seed_counts["products"] == 12
    assert chain.seed_counts["orders"] > 0
    goal = await chain.store.get("goals", chain.goal_id)
    assert goal is not None
    assert goal["status"] == "active"
    assert goal["source_text"] == chain.compile_draft["source_text"]
    # The compiled hard constraints match the PRD section 1 sentence.
    assert goal["hard_constraints"]["minimum_gross_margin_pct"] == pytest.approx(0.30)
    assert goal["hard_constraints"]["maximum_marketing_spend"] == pytest.approx(300.0)
    activation_event = await chain.store.get("events", chain.activation_event_id)
    assert activation_event is not None
    assert activation_event["event_type"] == "goal.activated"


async def test_raw_events_persisted_with_causal_envelope(chain: Chain) -> None:
    """Every injected raw event lands in the immutable log with the PRD 12.1 envelope."""
    assert len(chain.injected) == 7  # six-order burst + one inventory adjustment
    for item in chain.injected:
        event = await chain.store.get("events", item["event_id"])
        assert event is not None, item
        # Root events self-reference their root trigger (PRD 12.3).
        assert event["root_trigger_id"] == event["event_id"]
        assert event["correlation_id"].startswith("corr_")
        assert event["causation_ref"] is None
        assert event["store_id"] == STORE_ID
        assert event["producer"]["service"] == "commerce-api"
        assert event["schema_version"] == 1
        assert event["occurred_at"].startswith("2026-08-19")


async def test_raw_events_updated_business_state(chain: Chain) -> None:
    """Raw event -> store state: orders persisted, inventory decremented, snapshot advanced."""
    for index in range(1, 7):
        order = await chain.store.get("orders", f"ord_scn_inv_0{index}")
        assert order is not None
        assert order["status"] == "created"
    inventory = await chain.store.get("inventory", RISK_SKU)
    assert inventory is not None
    assert inventory["on_hand"] == AVAILABLE_AFTER_CHAIN
    snapshot = await chain.store.get("business_snapshots", f"current_{STORE_ID}")
    assert snapshot is not None
    assert snapshot["state_version"] >= len(chain.injected)
    assert snapshot["stock"][RISK_SKU]["available"] == AVAILABLE_AFTER_CHAIN


async def test_state_change_produced_detector_runs(chain: Chain) -> None:
    """State change -> DetectorRun: all seven detectors evaluated the trigger event."""
    runs = await chain.store.query(
        "detector_runs", [("root_trigger_id", "==", chain.adjustment_event_id)]
    )
    evaluating = [
        run for run in runs if chain.adjustment_event_id in run.get("input_event_ids", [])
    ]
    assert len(evaluating) == 7, "one DetectorRun per registered detector"
    for run in evaluating:
        assert run["detector_run_id"].startswith("detector_")
        assert isinstance(run["input_state_version"], int)
        assert run["reason_code"], run
        assert run["decision"] in {
            "TRIGGERED",
            "UPDATED_EXISTING_INCIDENT",
            "SUPPRESSED",
            "NO_MATERIAL_CHANGE",
        }


async def test_detector_run_emitted_signal_or_deterministic_suppression(chain: Chain) -> None:
    """DetectorRun -> signal for the crossing detector; deterministic reasons otherwise."""
    signal = await reactive_signal(chain)
    triggered = await chain.store.query("detector_runs", [("decision", "==", "TRIGGERED")])
    triggered = [run for run in triggered if run["detector_name"] != "daily_review_gate"]
    assert len(triggered) == 1, "exactly one detector crossed its threshold"
    run = triggered[0]
    assert run["detector_name"] == "inventory_plan_at_risk"
    assert run["reason_code"] == "THRESHOLD_EXCEEDED"
    assert run["observed_value"] > ACTIVATION_THRESHOLD
    assert run["threshold_value"] == pytest.approx(ACTIVATION_THRESHOLD)
    assert signal["detector_run_id"] == run["detector_run_id"]
    # The suppressed evaluations of the same event carry deterministic reasons
    # and emitted nothing (only one signal exists in the whole store).
    same_event = await chain.store.query(
        "detector_runs", [("root_trigger_id", "==", chain.adjustment_event_id)]
    )
    suppressed = [item for item in same_event if item["decision"] != "TRIGGERED"]
    assert suppressed, "the other detectors were evaluated and suppressed"
    assert {item["reason_code"] for item in suppressed} <= {
        "BELOW_THRESHOLD",
        "BELOW_MATERIALITY",
        "COOLDOWN_ACTIVE",
        "DUPLICATE_INCIDENT",
        "GOAL_NOT_AFFECTED",
        "NO_ELIGIBLE_ACTION",
        "HYSTERESIS_HOLD",
    }


async def test_signal_matches_scenario_trigger_arithmetic(chain: Chain) -> None:
    """The emitted signal mirrors the PRD 14.1 arithmetic documented in the scenario."""
    signal = await reactive_signal(chain)
    assert signal["type"] == "inventory_plan_at_risk"
    assert signal["entity_ids"] == [RISK_SKU]
    assert signal["goal_id"] == chain.goal_id
    assert signal["root_trigger_id"] == chain.adjustment_event_id
    evidence = signal["evidence"]
    assert evidence["available_inventory"] == AVAILABLE_AFTER_CHAIN
    # Fixed detector Monte Carlo seed (20260819) makes this exact: 0.9880.
    assert evidence["stockout_probability"] == pytest.approx(0.988, abs=1e-3)
    assert signal["severity"] == "critical"  # 0.988 >= critical threshold 0.9
    assert signal["input_state_version"] > 0
    assert set(signal["eligible_actions"]) >= {"update_product_price", "reorder_storefront"}


async def test_signal_opened_incident(chain: Chain) -> None:
    """Signal -> incident: opened once, causally referencing the signal."""
    signal = await reactive_signal(chain)
    incident = await reactive_incident(chain)
    assert incident["signal_id"] == signal["signal_id"]
    assert signal["incident_id"] == incident["incident_id"]
    assert incident["signal_type"] == "inventory_plan_at_risk"
    assert incident["deduplication_key"] == signal["deduplication_key"]
    assert incident["causation_ref"] == {
        "artifact_type": "signal",
        "artifact_id": signal["signal_id"],
    }
    assert incident["correlation_id"] == signal["correlation_id"]
    assert incident["root_trigger_id"] == chain.adjustment_event_id
    assert RISK_SKU in incident["entity_ids"]
    assert incident["priority"] == int(
        IncidentPriority.IMMINENT_STOCKOUT_OR_HARMFUL_ACTION
    )
    # Priority at or above the locking threshold locks the affected entity (PRD 18).
    assert RISK_SKU in incident["locked_entity_ids"]


async def test_incident_planned_by_one_bounded_run(chain: Chain) -> None:
    """Incident -> ADK plan: one bounded workflow run, recorded on the incident."""
    incident = await reactive_incident(chain)
    run = await signal_run(chain)
    assert incident["workflow_run_ids"] == [run["workflow_run_id"]]
    assert run["goal_id"] == chain.goal_id
    assert run["incident_id"] == incident["incident_id"]
    assert run["status"] == "SUCCESS"
    assert run["correlation_id"] == incident["correlation_id"]
    assert run["root_trigger_id"] == chain.adjustment_event_id
    # The fixed PRD 15.1 stage sequence was visited.
    for stage in (
        "LoadContext",
        "CommerceDirector",
        "ActionPlanner",
        "DeterministicSimulation",
        "PolicyGate",
        "RiskAuditor",
        "PlanSelector",
        "ActionExecutor",
        "ScheduleVerification",
    ):
        assert stage in run["agents_visited"], stage


async def test_plans_carry_simulation_and_policy_verdicts(chain: Chain) -> None:
    """Plan -> simulation -> policy: every alternative persisted with both verdicts."""
    run = await signal_run(chain)
    plans = await chain.store.query(
        "plans", [("workflow_run_id", "==", run["workflow_run_id"])]
    )
    assert len(plans) == 4  # request-restock, raise-price, reduce-exposure, explicit NO_ACTION
    assert any(plan["steps"] == [] for plan in plans), "NO_ACTION alternative included"
    for plan in plans:
        assert set(plan["simulation"]) == SIMULATION_FIELDS
        policy = plan["policy"]
        assert isinstance(policy["allowed"], bool)
        assert isinstance(policy["reason_codes"], list)
        assert isinstance(policy["evaluated_values"], dict)
        assert plan["goal_id"] == chain.goal_id
        assert plan["correlation_id"] == run["correlation_id"]
    selected = [plan for plan in plans if plan["selected"]]
    assert len(selected) == 1
    assert selected[0]["plan_id"] == run["selected_plan_id"]
    assert selected[0]["status"] == "EXECUTED"
    # At the trigger's real 15:00 business instant there is no unrelated
    # conversion shortfall for a placement rotation to recover. The PRD 14.1
    # supply-side remedy therefore wins the deterministic ranking.
    steps = selected[0]["steps"]
    assert [step["tool"] for step in steps] == ["request_restock"]
    assert steps[0]["parameters"]["sku"] == RISK_SKU
    assert steps[0]["parameters"]["units"] > 0
    assert 1 <= steps[0]["parameters"]["lead_time_days"] <= 7


async def test_selected_plan_executed_through_the_tool_gateway_ledger(chain: Chain) -> None:
    """Plan -> tool execution -> immutable action ledger (PRD 17/18)."""
    incident = await reactive_incident(chain)
    run = await signal_run(chain)
    actions = await chain.store.query(
        "actions", [("incident_id", "==", incident["incident_id"])]
    )
    assert len(actions) == 1
    action = actions[0]
    assert action["tool"] == "request_restock"
    assert action["status"] == "SUCCESS"
    assert action["actor"] == "agent"
    assert action["goal_id"] == chain.goal_id
    assert action["plan_id"] == run["selected_plan_id"]
    assert action["workflow_run_id"] == run["workflow_run_id"]
    assert action["idempotency_key"]
    assert action["rollback_payload"], "every executed action stores a rollback payload"
    assert action["before_state"] != action["after_state"]
    assert action["expected_effect"], "simulation effect recorded on the ledger entry"
    assert isinstance(action["latency_ms"], int)
    # The run summary counted exactly the ledger's tool calls (PRD section 27).
    assert run["tool_call_count"] == len(actions)
    # The mutation is live in commerce state: the inventory document now owns
    # the confirmed lot (agent-runtime never wrote this doc itself, WF3 item 7).
    plan = await chain.store.get("plans", run["selected_plan_id"])
    assert plan is not None
    inventory = await chain.store.get("inventory", RISK_SKU)
    assert inventory is not None
    requested_units = plan["steps"][0]["parameters"]["units"]
    assert any(lot["quantity"] == requested_units for lot in inventory["inbound"])


async def test_tool_execution_emitted_causally_linked_events(chain: Chain) -> None:
    """Tool execution -> generated events carrying the PRD 12.5 action causation."""
    incident = await reactive_incident(chain)
    actions = await chain.store.query(
        "actions", [("incident_id", "==", incident["incident_id"])]
    )
    action = actions[0]
    assert action["generated_event_ids"], "the restock emitted at least one event"
    for event_id in action["generated_event_ids"]:
        event = await chain.store.get("events", event_id)
        assert event is not None
        assert event["event_type"] == "inventory.inbound_confirmed"
        assert event["causation_ref"] == {
            "artifact_type": "action",
            "artifact_id": action["action_id"],
        }
        assert event["correlation_id"] == incident["correlation_id"]
        assert event["root_trigger_id"] == chain.adjustment_event_id
        assert event["producer"]["service"] == "tool_gateway"
        assert event["source"] == "tool_gateway"


async def test_action_scheduled_deferred_verification_task(chain: Chain) -> None:
    """Action -> task queue -> verification callback (WF3 addendum item 6)."""
    verification = await incident_verification(chain)
    run = await signal_run(chain)
    assert verification["plan_id"] == run["selected_plan_id"]
    actions = await chain.store.query("actions", [("plan_id", "==", run["selected_plan_id"])])
    assert verification["action_id"] == actions[0]["action_id"]
    assert verification["action_ids"] == [actions[0]["action_id"]]
    # The callback was delivered by the local task queue over HTTP.
    deliveries = requests_to(
        chain, f"/internal/verifications/{verification['verification_run_id']}/run"
    )
    assert len(deliveries) == 1
    assert deliveries[0].headers.get("x-margvia-internal") == AUTH["X-Margvia-Internal"]
    assert not chain.platform.tasks.pending, "drain() left no pending tasks"


async def test_verification_reached_terminal_state(chain: Chain) -> None:
    """Verification -> terminal state: SUCCESS resolves the incident (PRD 9.5)."""
    verification = await incident_verification(chain)
    incident = await reactive_incident(chain)
    assert verification["outcome"] == "SUCCESS"
    assert verification["next_decision"] == "RESOLVE"
    assert verification["evaluated_at"] is not None
    assert incident["status"] == "RESOLVED"
    assert incident["resolved_at"] is not None
    assert incident["replan_count"] == 0


async def test_full_reactive_chain_shares_one_causal_identity(chain: Chain) -> None:
    """Every artifact of the chain carries the same correlation and root trigger."""
    signal = await reactive_signal(chain)
    incident = await reactive_incident(chain)
    run = await signal_run(chain)
    verification = await incident_verification(chain)
    correlation = signal["correlation_id"]
    for artifact in (incident, run, verification):
        assert artifact["correlation_id"] == correlation
        assert artifact["root_trigger_id"] == chain.adjustment_event_id
    root_event = await chain.store.get("events", chain.adjustment_event_id)
    assert root_event is not None
    assert root_event["correlation_id"] == correlation
