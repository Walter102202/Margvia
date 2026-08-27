"""Internal tool execution: /internal/actions/{tool}, /internal/plans/execute, rollback."""

import pytest

from .conftest import seed_commerce


@pytest.fixture
async def seeded(platform):
    await seed_commerce(platform.store)
    await platform.store.put(
        "goals",
        "goal_i1",
        {"goal_id": "goal_i1", "store_id": "demo_store", "version": 1},
    )
    return platform


def _tool_call(tool: str, parameters: dict, *, action_id: str, key: str) -> dict:
    return {
        "tool": tool,
        "parameters": parameters,
        "action_id": action_id,
        "plan_id": "plan_i1",
        "goal_id": "goal_i1",
        "incident_id": "inc_i1",
        "signal_id": "sig_i1",
        "workflow_run_id": "run_i1",
        "tool_call_id": f"tc_{action_id}",
        "correlation_id": "corr_i1",
        "root_trigger_id": "evt_i1",
        "idempotency_key": key,
    }


async def test_execute_tool_mutates_state_and_writes_ledger(
    client, seeded, internal_headers
):
    body = _tool_call(
        "update_product_price",
        {"sku": "SKU-1", "new_price": 21.5},
        action_id="act_i1",
        key="key-i1",
    )
    response = await client.post(
        "/internal/actions/update_product_price", json=body, headers=internal_headers
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "SUCCESS"
    assert result["emitted_event_ids"]

    product = await seeded.store.get("products", "p_shampoo")
    assert product["price"] == 21.5

    ledger = await seeded.store.get("actions", "act_i1")
    assert ledger["tool"] == "update_product_price"
    assert ledger["status"] == "SUCCESS"
    assert ledger["before_state"]["price"] == 20.0

    # The generated event references the action that caused it (PRD 12.5).
    event = await seeded.store.get("events", result["emitted_event_ids"][0])
    assert event["causation_ref"] == {"artifact_type": "action", "artifact_id": "act_i1"}
    assert event["correlation_id"] == "corr_i1"
    assert event["root_trigger_id"] == "evt_i1"


async def test_execute_tool_path_body_mismatch_400(client, seeded, internal_headers):
    body = _tool_call(
        "update_product_price",
        {"sku": "SKU-1", "new_price": 21.5},
        action_id="act_i2",
        key="key-i2",
    )
    response = await client.post(
        "/internal/actions/update_product_discount", json=body, headers=internal_headers
    )
    assert response.status_code == 400


async def test_execute_unknown_tool_fails_cleanly(client, seeded, internal_headers):
    body = _tool_call("explode_warehouse", {}, action_id="act_i3", key="key-i3")
    response = await client.post(
        "/internal/actions/explode_warehouse", json=body, headers=internal_headers
    )
    assert response.status_code == 200
    assert response.json()["status"] == "FAILED"
    assert response.json()["error_code"] == "UNKNOWN_TOOL"


async def test_execute_plan_runs_steps_sequentially(client, seeded, internal_headers):
    body = {
        "plan": {
            "plan_id": "plan_multi",
            "incident_id": "inc_i1",
            "hypothesis": "Adjust price and discount together.",
            "steps": [
                {
                    "step": 1,
                    "tool": "update_product_price",
                    "parameters": {"sku": "SKU-1", "new_price": 22.0},
                },
                {
                    "step": 2,
                    "tool": "update_product_discount",
                    "parameters": {"sku": "SKU-2", "discount_pct": 0.05},
                },
            ],
            "verification": {
                "primary_metric": "net_revenue",
                "expected_direction": "increase",
                "success_threshold": 0.05,
                "window_type": "hours",
                "window_value": 6,
            },
        },
        "context": {
            "goal_id": "goal_i1",
            "workflow_run_id": "run_i1",
            "correlation_id": "corr_i1",
            "root_trigger_id": "evt_i1",
            "signal_id": "sig_i1",
        },
    }
    response = await client.post(
        "/internal/plans/execute", json=body, headers=internal_headers
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "SUCCESS"
    assert result["failed_step"] is None
    assert len(result["action_ids"]) == 2

    shampoo = await seeded.store.get("products", "p_shampoo")
    soap = await seeded.store.get("products", "p_soap")
    assert shampoo["price"] == 22.0
    assert soap["discount_pct"] == 0.05

    for action_id in result["action_ids"]:
        ledger = await seeded.store.get("actions", action_id)
        assert ledger["status"] == "SUCCESS"


async def test_execute_plan_invalid_plan_422(client, seeded, internal_headers):
    body = {
        "plan": {
            "plan_id": "plan_bad",
            "incident_id": "inc_i1",
            "hypothesis": "Too many steps.",
            "steps": [
                {"step": n, "tool": "update_product_price", "parameters": {}}
                for n in range(1, 5)  # 4 steps > MAX_PLAN_STEPS
            ],
            "verification": {
                "primary_metric": "net_revenue",
                "expected_direction": "increase",
                "success_threshold": 0.05,
                "window_type": "hours",
                "window_value": 6,
            },
        },
        "context": {
            "goal_id": "goal_i1",
            "workflow_run_id": "run_i1",
            "correlation_id": "corr_i1",
            "root_trigger_id": "evt_i1",
        },
    }
    response = await client.post(
        "/internal/plans/execute", json=body, headers=internal_headers
    )
    assert response.status_code == 422


async def test_execute_plan_rejects_stale_goal_before_any_tool(
    client, seeded, internal_headers
):
    await seeded.store.put(
        "goals",
        "goal_i1",
        {"goal_id": "goal_i1", "store_id": "demo_store", "version": 2},
    )
    body = {
        "plan": {
            "plan_id": "plan_stale_goal",
            "incident_id": "inc_i1",
            "goal_version": 1,
            "hypothesis": "A stale plan must never execute.",
            "steps": [
                {
                    "step": 1,
                    "tool": "update_product_price",
                    "parameters": {"sku": "SKU-1", "new_price": 22.0},
                }
            ],
            "verification": {
                "primary_metric": "net_revenue",
                "expected_direction": "increase",
                "success_threshold": 0.05,
                "window_type": "hours",
                "window_value": 6,
            },
        },
        "context": {
            "goal_id": "goal_i1",
            "goal_version": 1,
            "workflow_run_id": "run_stale",
            "correlation_id": "corr_i1",
            "root_trigger_id": "evt_i1",
        },
    }

    response = await client.post(
        "/internal/plans/execute", json=body, headers=internal_headers
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "STALE_GOAL_VERSION"
    assert await seeded.store.query("actions") == []


async def test_internal_rollback_restores_before_state(client, seeded, internal_headers):
    body = _tool_call(
        "update_product_price",
        {"sku": "SKU-1", "new_price": 25.0},
        action_id="act_rb",
        key="key-rb",
    )
    await client.post(
        "/internal/actions/update_product_price", json=body, headers=internal_headers
    )
    response = await client.post(
        "/internal/actions/rollback",
        json={"action_id": "act_rb", "requested_by": "agent"},
        headers=internal_headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "SUCCESS"
    product = await seeded.store.get("products", "p_shampoo")
    assert product["price"] == 20.0
