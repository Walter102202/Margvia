"""``update_product_status`` end to end: proposed, directed, executed, verified (PRD 9.5).

The one inventory lever that stops the store taking orders it cannot fill.
Two things had to be true for its verification to ever read SUCCESS, and
neither was:

- a run that starts AFTER the pause must not price the paused SKU's residual
  velocity as demand (the window keeps up to seven days of pre-pause sales);
- the verifier's stockout read must apply the simulator's zero-demand rule
  (a SKU nobody can buy cannot stock out, even below its safety buffer).

The autonomous path proposes the pause but never selects it: forfeiting the
SKU's revenue scores below zero in PRD 16.4 ranking, so the merchant directs
it. That directed run is the only path that executes the tool today, and the
one this module drives.
"""

from typing import Any

import httpx
from margvia_agents.runner import TriggerPayload
from margvia_domain import ExecuteActionDirective
from margvia_platform.ports import Platform

from .conftest import (
    AUTH,
    GOAL_ID,
    STORE_ID,
    RecordingTaskQueue,
    iso,
    now,
    signal_trigger_payload,
)

SIGNAL = "sig_soap00000001"
INCIDENT = "inc_soap00000001"
CORRELATION = "corr_soap0000001"
ROOT = "evt_soap00000001"
SKU = "SKU-SOAP"
INSTRUCTION = "minst_stop_selling"


async def seed_starved_soap_incident(platform: Platform) -> dict[str, Any]:
    """SKU-SOAP at 3 available against a 5-unit reserve, selling 3/day, with
    no replenishment on the table: the detector lists ``request_restock`` as
    it always does, the goal contract never allowed it."""
    goal = await platform.store.get("goals", GOAL_ID)
    await platform.store.patch(
        "goals",
        GOAL_ID,
        {"allowed_actions": [*goal["allowed_actions"], "update_product_status"]},
    )
    await platform.store.patch("inventory", SKU, {"on_hand": 3, "reserved": 0, "safety_stock": 5})
    snapshot = await platform.store.get("business_snapshots", f"current_{STORE_ID}")
    stock = dict(snapshot["stock"])
    stock[SKU] = {
        "on_hand": 3,
        "reserved": 0,
        "available": 3,
        "safety_stock": 5,
        "inbound": [],
        "age_days": 30,
    }
    await platform.store.patch("business_snapshots", f"current_{STORE_ID}", {"stock": stock})
    await platform.store.put(
        "signals",
        SIGNAL,
        {
            "signal_id": SIGNAL,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "type": "inventory_plan_at_risk",
            "severity": "high",
            "entity_ids": [SKU],
            "detected_at": iso(now()),
            "detector_run_id": "detector_soap0001",
            "correlation_id": CORRELATION,
            "root_trigger_id": ROOT,
            "input_state_version": 12,
            "evidence": {
                "available_inventory": 3,
                "forecast_demand_until_goal_end": 21.0,
                "unserved_forecast_demand": 18.0,
                "stockout_probability": 1.0,
                "resolve_threshold": 0.40,
            },
            "goal_impact": {"estimated_revenue_at_risk": 108.0},
            "goal_relevance": {
                "relationship": "direct",
                "objective_or_constraint": (
                    "risk_constraints.maximum_stockout_probability_after_action"
                ),
                "explanation": (
                    "Projected availability exceeds the goal's accepted stockout-risk limit."
                ),
                "estimated_goal_impact": 108.0,
                "impact_calculation": {"estimated_revenue_at_risk": 108.0},
                "action_authorized": True,
            },
            "eligible_actions": [
                "pause_bundle",
                "replace_bundle_product",
                "update_product_price",
                "reorder_storefront",
                "request_restock",
                "update_product_status",
            ],
            "materiality_score": 0.9,
            "deduplication_key": f"inventory_plan_at_risk:{SKU}",
            "verification_policy": {"window_type": "hours", "window_value": 6},
            "incident_id": INCIDENT,
            "schema_version": 1,
        },
    )
    await platform.store.put(
        "incidents",
        INCIDENT,
        {
            "incident_id": INCIDENT,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "goal_version": 1,
            "signal_id": SIGNAL,
            "signal_type": "inventory_plan_at_risk",
            "severity": "high",
            "status": "OPEN",
            "priority": 2,
            "deduplication_key": f"inventory_plan_at_risk:{SKU}",
            "entity_ids": [SKU],
            "locked_entity_ids": [SKU],
            "replan_count": 0,
            "workflow_run_ids": [],
            "correlation_id": CORRELATION,
            "root_trigger_id": ROOT,
            "evidence": {},
            "opened_at": iso(now()),
            "schema_version": 1,
        },
    )
    payload = signal_trigger_payload()
    payload.update(
        {
            "signal_id": SIGNAL,
            "incident_id": INCIDENT,
            "correlation_id": CORRELATION,
            "root_trigger_id": ROOT,
        }
    )
    return payload


def directed_trigger() -> TriggerPayload:
    return TriggerPayload(
        trigger_type="merchant_instruction",
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        signal_id=SIGNAL,
        incident_id=INCIDENT,
        correlation_id=CORRELATION,
        root_trigger_id=ROOT,
        merchant_instruction_id=INSTRUCTION,
        goal_version=1,
        causation_ref={"artifact_type": "merchant_instruction", "artifact_id": INSTRUCTION},
    )


async def test_stop_selling_is_proposed_and_gate_approved_but_ranking_declines_it(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """Autonomous run: with no supply lever, the planner proposes the pause and
    the deterministic gate approves it (it strictly improves the at-risk SKU),
    but forfeited revenue scores below zero, so the run ends in NO_ACTION."""
    payload = await seed_starved_soap_incident(platform)

    response = await client.post("/internal/agent-runs", json=payload, headers=AUTH)
    assert response.status_code == 200, response.text
    summary = response.json()

    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    pause = [
        plan
        for plan in plans
        if any(
            step["tool"] == "update_product_status"
            and step["parameters"] == {"sku": SKU, "active": False}
            for step in plan["steps"]
        )
    ]
    assert len(pause) == 1, [plan["steps"] for plan in plans]
    assert pause[0]["policy"]["allowed"] is True, pause[0]["policy"]
    assert pause[0]["simulation"]["constraint_results"]["baseline_stockout_by_sku"][SKU] == 1.0
    assert pause[0]["simulation"]["constraint_results"]["stockout_by_sku"][SKU] == 0.0
    assert pause[0]["selected"] is False
    assert summary["selected_plan_id"] is None
    incident = await platform.store.get("incidents", INCIDENT)
    assert incident["status"] == "NO_ACTION"
    product = await platform.store.get("products", "p_soap")
    assert product["active"] is True, "nothing executed"


async def test_directed_stop_selling_executes_and_its_verification_reads_success(
    client: httpx.AsyncClient,
    agent_app,
    platform: Platform,
    task_queue: RecordingTaskQueue,
) -> None:
    """Merchant-directed run -> tool executes -> scheduled verification, read
    with the persisted seed, sees no stockout risk -> SUCCESS -> RESOLVED."""
    await seed_starved_soap_incident(platform)
    await platform.store.patch("incidents", INCIDENT, {"status": "NO_ACTION"})

    summary = await agent_app.state.engine.run_directed(
        directed_trigger(),
        ExecuteActionDirective(
            tool="update_product_status", parameters={"sku": SKU, "active": False}
        ),
    )
    assert summary["status"] == "SUCCESS", summary

    # The tool ran: the product is off sale, and the ledger says who did it.
    product = await platform.store.get("products", "p_soap")
    assert product["active"] is False
    actions = await platform.store.query(
        "actions", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert [(row["tool"], row["parameters"]) for row in actions] == [
        ("update_product_status", {"sku": SKU, "active": False})
    ]
    assert actions[0]["status"] == "SUCCESS"
    assert actions[0]["actor"] == "merchant"

    # The verification was scheduled against the pre-action baseline — a
    # certain stockout (3 available, 5 reserved, 3/day) — with its seed persisted.
    verifications = await platform.store.query(
        "verifications", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert len(verifications) == 1
    verification = verifications[0]
    verification_id = verification["verification_run_id"]
    assert verification["primary_metric"] == "stockout_probability"
    assert verification["expected_direction"] == "decrease"
    assert verification["success_threshold"] == 0.40
    assert verification["baseline_value"] == 1.0
    assert verification["entity_ids"] == [SKU]
    assert isinstance(verification["simulation_seed"], int)
    scheduled = [task for task in task_queue.tasks if task["queue"] == "verification-tasks"]
    assert len(scheduled) == 1
    assert scheduled[0]["target_url"].endswith(f"/internal/verifications/{verification_id}/run")
    incident = await platform.store.get("incidents", INCIDENT)
    assert incident["status"] == "MONITORING"

    # Deliver the scheduled read. The velocity window still shows 3/day of
    # pre-pause sales and the SKU is still below its safety buffer; a product
    # nobody can buy carries no stockout risk.
    response = await client.post(
        f"/internal/verifications/{verification_id}/run", json={"attempt": 0}, headers=AUTH
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["outcome"] == "SUCCESS", result

    doc = await platform.store.get("verifications", verification_id)
    assert doc["observed_value"] == 0.0
    assert doc["next_decision"] == "RESOLVE"
    incident = await platform.store.get("incidents", INCIDENT)
    assert incident["status"] == "RESOLVED"
    assert incident["replan_count"] == 0
