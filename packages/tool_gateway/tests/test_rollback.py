"""Manual rollback: restores before-state as its own causally-linked tool call."""

from .conftest import make_request


async def test_rollback_restores_before_state(gateway, platform, bus):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    executed = await gateway.execute(req)
    assert executed.status == "SUCCESS"

    result = await gateway.rollback_action(req.action_id, requested_by="merchant")

    assert result.status == "SUCCESS"
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0
    # rollback captured its own before/after around the restore
    assert result.before_state["products/p_shampoo"]["price"] == 12.5
    assert result.after_state["products/p_shampoo"]["price"] == 15.0
    # rollback of a rollback is not offered (PRD section 17: reversibility N/A)
    assert result.rollback_payload == {}


async def test_rollback_writes_own_ledger_record_with_causation(gateway, platform):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    await gateway.execute(req)
    await gateway.rollback_action(req.action_id, requested_by="merchant")

    records = await platform.store.query(
        "actions", [("tool", "==", "rollback_action")]
    )
    assert len(records) == 1
    record = records[0]
    assert record["actor"] == "merchant"
    assert record["status"] == "SUCCESS"
    assert record["parameters"]["action_id"] == req.action_id
    assert record["causation_ref"] == {
        "artifact_type": "action",
        "artifact_id": req.action_id,
    }
    # causal identity inherited from the original action
    assert record["correlation_id"] == req.correlation_id
    assert record["root_trigger_id"] == req.root_trigger_id
    assert record["plan_id"] == req.plan_id
    assert record["action_id"] != req.action_id  # its own record


async def test_rollback_event_carries_12_5_causation(gateway, platform, bus):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    await gateway.execute(req)
    result = await gateway.rollback_action(req.action_id, requested_by="merchant")

    assert len(result.emitted_event_ids) == 1
    event = await platform.store.get("events", result.emitted_event_ids[0])
    assert event["event_type"] == "product.price_changed"
    assert event["causation_ref"]["artifact_type"] == "action"
    # caused by the rollback action itself, not the original
    assert event["causation_ref"]["artifact_id"] != req.action_id
    assert event["correlation_id"] == req.correlation_id
    assert event["root_trigger_id"] == req.root_trigger_id
    assert event["payload"]["restored_from_action_id"] == req.action_id


async def test_rollback_is_idempotent_per_action(gateway, platform):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    await gateway.execute(req)
    first = await gateway.rollback_action(req.action_id, requested_by="merchant")
    second = await gateway.rollback_action(req.action_id, requested_by="merchant")

    assert first.status == "SUCCESS"
    assert second.status == "SKIPPED_IDEMPOTENT"
    product = await platform.store.get("products", "p_shampoo")
    # v1 seed, v2 price change, v3 restore — the second rollback wrote nothing
    assert product["_version"] == 3
    assert product["price"] == 15.0


async def test_rollback_unknown_action_fails(gateway):
    result = await gateway.rollback_action("act_missing00001", requested_by="merchant")
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_rollback_of_failed_action_fails(gateway, platform):
    req = make_request(
        "update_product_price",
        {"sku": "SKU-SHAMPOO", "new_price": 12.5},
        expected_resource_version=999,  # forces FAILED
    )
    executed = await gateway.execute(req)
    assert executed.status == "FAILED"

    result = await gateway.rollback_action(req.action_id, requested_by="merchant")
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_rollback_of_campaign_pause_emits_campaign_started(gateway, platform):
    req = make_request("pause_campaign", {"campaign_id": "cmp_loyal"})
    await gateway.execute(req)
    result = await gateway.rollback_action(req.action_id, requested_by="merchant")

    assert result.status == "SUCCESS"
    campaign = await platform.store.get("campaigns", "cmp_loyal")
    assert campaign["status"] == "active"
    event = await platform.store.get("events", result.emitted_event_ids[0])
    assert event["event_type"] == "campaign.started"
