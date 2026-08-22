"""Additional flows: inventory signal templates, goal activation, failure paths."""

from typing import Any

import httpx
from margvia_platform.ports import Platform

from .conftest import AUTH, GOAL_ID, STORE_ID, iso, now, signal_trigger_payload

INV_SIGNAL = "sig_inv000000001"
INV_INCIDENT = "inc_inv000000001"


async def _seed_inventory_signal(platform: Platform) -> dict[str, Any]:
    await platform.store.put(
        "signals",
        INV_SIGNAL,
        {
            "signal_id": INV_SIGNAL,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "type": "inventory_plan_at_risk",
            "severity": "high",
            "entity_ids": ["SKU-SHAMPOO"],
            "detected_at": iso(now()),
            "detector_run_id": "detector_inv0001",
            "correlation_id": "corr_inv00000001",
            "root_trigger_id": "evt_inv000000001",
            "input_state_version": 12,
            "evidence": {
                "available_inventory": 95,
                "stockout_probability": 0.71,
                "resolve_threshold": 0.40,
            },
            "goal_impact": {"estimated_revenue_at_risk": 400.0},
            "goal_relevance": {
                "relationship": "direct",
                "objective_or_constraint": (
                    "risk_constraints.maximum_stockout_probability_after_action"
                ),
                "explanation": (
                    "Projected availability exceeds the goal's accepted stockout-risk limit."
                ),
                "estimated_goal_impact": 400.0,
                "impact_calculation": {"estimated_revenue_at_risk": 400.0},
                "action_authorized": True,
            },
            "eligible_actions": [
                "update_product_price",
                "pause_bundle",
                "set_featured_product",
            ],
            "materiality_score": 0.86,
            "deduplication_key": "inventory_plan_at_risk:SKU-SHAMPOO",
            "verification_policy": {"window_type": "hours", "window_value": 6},
            "incident_id": INV_INCIDENT,
            "schema_version": 1,
        },
    )
    await platform.store.put(
        "incidents",
        INV_INCIDENT,
        {
            "incident_id": INV_INCIDENT,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "signal_id": INV_SIGNAL,
            "signal_type": "inventory_plan_at_risk",
            "severity": "high",
            "status": "OPEN",
            "priority": 2,
            "deduplication_key": "inventory_plan_at_risk:SKU-SHAMPOO",
            "entity_ids": ["SKU-SHAMPOO"],
            "locked_entity_ids": ["SKU-SHAMPOO"],
            "replan_count": 0,
            "workflow_run_ids": [],
            "correlation_id": "corr_inv00000001",
            "root_trigger_id": "evt_inv000000001",
            "evidence": {},
            "opened_at": iso(now()),
            "schema_version": 1,
        },
    )
    payload = signal_trigger_payload()
    payload.update(
        {
            "signal_id": INV_SIGNAL,
            "incident_id": INV_INCIDENT,
            "correlation_id": "corr_inv00000001",
            "root_trigger_id": "evt_inv000000001",
        }
    )
    return payload


async def test_inventory_signal_uses_phase2_step_parameter_conventions(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """Price steps carry sku + old_price + new_price; pause steps carry bundle_id."""
    payload = await _seed_inventory_signal(platform)
    response = await client.post("/internal/agent-runs", json=payload, headers=AUTH)
    assert response.status_code == 200
    summary = response.json()

    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    price_plans = [
        plan
        for plan in plans
        if any(step["tool"] == "update_product_price" for step in plan["steps"])
    ]
    assert price_plans
    step = price_plans[0]["steps"][0]
    assert step["parameters"]["sku"] == "SKU-SHAMPOO"
    assert step["parameters"]["old_price"] == 15.0
    # +5% capped by the goal's 8% per-action limit -> passes the price rule.
    assert step["parameters"]["new_price"] == 15.75
    assert "PRICE_CHANGE_LIMIT" not in price_plans[0]["policy"]["reason_codes"]

    pause_plans = [
        plan
        for plan in plans
        if any(step["tool"] == "pause_bundle" for step in plan["steps"])
    ]
    assert pause_plans
    assert pause_plans[0]["steps"][0]["parameters"] == {"bundle_id": "bnd_hairduo"}
    # Verification policy mirrors the section 14.1 resolve threshold.
    assert pause_plans[0]["verification"]["primary_metric"] == "stockout_probability"
    assert pause_plans[0]["verification"]["success_threshold"] == 0.40


async def test_own_incident_locks_do_not_block_own_plans(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """Locks held by the triggering incident itself must not reject its plans."""
    payload = await _seed_inventory_signal(platform)
    response = await client.post("/internal/agent-runs", json=payload, headers=AUTH)
    summary = response.json()
    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    for plan in plans:
        assert "RESOURCE_LOCKED" not in plan["policy"]["reason_codes"]


async def test_goal_activated_trigger_without_signal_runs_and_records(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    response = await client.post(
        "/internal/agent-runs",
        json={"trigger_type": "goal_activated", "ref_id": GOAL_ID, "store_id": STORE_ID},
        headers=AUTH,
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["trigger_type"] == "goal_activated"
    assert summary["goal_id"] == GOAL_ID
    # Degraded seeded conversion -> a corrective plan is proposed and executed,
    # or NO_ACTION is explicitly recorded; either way the run completes cleanly.
    assert summary["status"] in ("SUCCESS", "NO_ACTION")
    run_doc = await platform.store.get("agent_runs", summary["workflow_run_id"])
    assert run_doc is not None and run_doc["completed_at"] is not None


async def test_missing_active_goal_fails_precondition_without_model_calls(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await platform.store.patch("goals", GOAL_ID, {"status": "paused"})
    response = await client.post(
        "/internal/agent-runs",
        json={"trigger_type": "daily_review", "store_id": STORE_ID},
        headers=AUTH,
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["status"] == "FAILED_PRECONDITION"
    assert summary["model_call_count"] == 0
    assert summary["tool_call_count"] == 0
    assert summary["errors"]


async def test_failed_execution_marks_run_and_incident_failed(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """A tool precondition failure downstream yields FAILED_EXECUTION + FAILED incident."""
    # The planner will feature p_soap (best stocked); deactivating it makes the
    # gateway's PRODUCT_IDS_VALID precondition fail at execution time.
    await platform.store.patch("products", "p_soap", {"active": False})
    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["status"] == "FAILED_EXECUTION"
    assert summary["errors"]
    # The failed attempt is a ledger entry too (failed attempts are recorded).
    assert summary["tool_call_count"] >= 1
    incident = await platform.store.get("incidents", "inc_conv00000001")
    assert incident["status"] == "FAILED"
    plan = await platform.store.get("plans", summary["selected_plan_id"])
    assert plan["execution"]["status"] in ("FAILED_COMPENSATED", "FAILED_PARTIAL")


async def test_run_bootstraps_when_no_snapshot_exists(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """Goal activation before any signal-worker snapshot still runs (empty baseline)."""
    # Remove the snapshot pointer by replacing it with nothing readable: the
    # store has no delete, so point the run at a store with no snapshot doc.
    await platform.store.put(
        "business_snapshots",
        f"current_{STORE_ID}",
        {"snapshot_id": "snap_current0001", "store_id": STORE_ID},
    )
    # An unparseable/empty snapshot doc must not crash the run.
    response = await client.post(
        "/internal/agent-runs",
        json={"trigger_type": "goal_activated", "goal_id": GOAL_ID, "store_id": STORE_ID},
        headers=AUTH,
    )
    assert response.status_code == 200
    assert response.json()["status"] in ("SUCCESS", "NO_ACTION", "FAILED_PRECONDITION")
