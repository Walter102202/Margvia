"""Action detail and merchant-initiated rollback with human-intervention recording."""

import pytest

from .conftest import STORE_ID, seed_commerce


@pytest.fixture
async def executed_action(client, platform, internal_headers):
    """Seed commerce data + an incident, then execute one price change through the gateway."""
    await seed_commerce(platform.store)
    await platform.store.put(
        "incidents",
        "inc_m1",
        {
            "incident_id": "inc_m1",
            "store_id": STORE_ID,
            "signal_type": "margin_floor_at_risk",
            "severity": "medium",
            "status": "MONITORING",
            "priority": 3,
            "opened_at": "2026-08-19T09:00:00+00:00",
        },
    )
    body = {
        "tool": "update_product_price",
        "parameters": {"sku": "SKU-1", "new_price": 24.0},
        "action_id": "act_m1",
        "plan_id": "plan_m1",
        "goal_id": "goal_m1",
        "incident_id": "inc_m1",
        "signal_id": None,
        "workflow_run_id": "run_m1",
        "tool_call_id": "tc_m1",
        "correlation_id": "corr_m1",
        "root_trigger_id": "evt_m1",
        "idempotency_key": "key-m1",
    }
    response = await client.post(
        "/internal/actions/update_product_price", json=body, headers=internal_headers
    )
    assert response.json()["status"] == "SUCCESS"
    return platform


async def test_get_action_detail(client, executed_action):
    response = await client.get("/v1/actions/act_m1")
    assert response.status_code == 200
    body = response.json()
    assert body["tool"] == "update_product_price"
    assert body["before_state"]["price"] == 20.0
    assert body["after_state"]["price"] == 24.0
    assert body["rollback_payload"]["operations"]


async def test_get_action_unknown_404(client):
    response = await client.get("/v1/actions/act_missing")
    assert response.status_code == 404


async def test_merchant_rollback_restores_state_and_records_intervention(
    client, executed_action
):
    response = await client.post("/v1/actions/act_m1/rollback")
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "SUCCESS"

    product = await executed_action.store.get("products", "p_shampoo")
    assert product["price"] == 20.0  # before-state restored

    incident = await executed_action.store.get("incidents", "inc_m1")
    interventions = incident["human_interventions"]
    assert len(interventions) == 1
    assert interventions[0]["type"] == "manual_rollback"
    assert interventions[0]["action_id"] == "act_m1"
    assert interventions[0]["requested_by"] == "merchant"
    assert interventions[0]["status"] == "SUCCESS"

    # The rollback itself is a ledger entry attributed to the merchant.
    ledger = await executed_action.store.query(
        "actions", [("tool", "==", "rollback_action")]
    )
    assert len(ledger) == 1
    assert ledger[0]["actor"] == "merchant"


async def test_second_merchant_rollback_is_idempotent(client, executed_action):
    first = await client.post("/v1/actions/act_m1/rollback")
    assert first.json()["status"] == "SUCCESS"
    second = await client.post("/v1/actions/act_m1/rollback")
    assert second.json()["status"] == "SKIPPED_IDEMPOTENT"

    product = await executed_action.store.get("products", "p_shampoo")
    assert product["price"] == 20.0


async def test_rollback_unknown_action_404(client):
    response = await client.post("/v1/actions/act_missing/rollback")
    assert response.status_code == 404
