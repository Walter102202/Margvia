"""request_restock: inbound lot recording, rollback (cancel) and param validation."""

from datetime import UTC, datetime, timedelta

from margvia_tools.compensation import REMOVE_ITEMS

from .conftest import make_request


async def test_request_restock_happy_path(gateway, platform, bus):
    req = make_request(
        "request_restock", {"sku": "SKU-SHAMPOO", "units": 60, "lead_time_days": 2.0}
    )
    result = await gateway.execute(req)

    assert result.status == "SUCCESS"
    assert result.error_code is None
    assert result.before_state["inbound"] == []
    assert len(result.after_state["inbound"]) == 1

    inventory = await platform.store.get("inventory", "SKU-SHAMPOO")
    lot = inventory["inbound"][0]
    assert lot["quantity"] == 60
    # No scenario run in this platform: business time IS the real clock, so the
    # ETA is lead_time_days from now.
    expected_eta = (datetime.now(tz=UTC) + timedelta(days=2)).date()
    assert lot["eta"] == expected_eta.isoformat()
    # on_hand is untouched — the stock has not arrived yet.
    assert inventory["on_hand"] == 40

    assert len(result.emitted_event_ids) == 1
    topic, payload, attributes = bus.published[0]
    assert topic == platform.settings.topic_commerce_events
    assert payload["event_type"] == "inventory.inbound_confirmed"
    assert payload["payload"]["quantity"] == 60
    assert payload["payload"]["eta"] == expected_eta.isoformat()
    assert attributes["correlation_id"] == req.correlation_id


async def test_request_restock_appends_to_existing_inbound(gateway, platform):
    first = await gateway.execute(
        make_request("request_restock", {"sku": "SKU-COND", "units": 10, "lead_time_days": 1.0})
    )
    assert first.status == "SUCCESS"
    second = await gateway.execute(
        make_request("request_restock", {"sku": "SKU-COND", "units": 20, "lead_time_days": 3.0})
    )
    assert second.status == "SUCCESS"
    inventory = await platform.store.get("inventory", "SKU-COND")
    assert [lot["quantity"] for lot in inventory["inbound"]] == [10, 20]


async def test_request_restock_rollback_cancels_only_the_new_lot(gateway, platform):
    seeded = await gateway.execute(
        make_request("request_restock", {"sku": "SKU-SHAMPOO", "units": 5, "lead_time_days": 1.0})
    )
    assert seeded.status == "SUCCESS"
    req = make_request(
        "request_restock", {"sku": "SKU-SHAMPOO", "units": 60, "lead_time_days": 2.0}
    )
    result = await gateway.execute(req)
    op = result.rollback_payload["operations"][0]
    assert op["collection"] == "inventory"
    assert op["doc_id"] == "SKU-SHAMPOO"
    # The restore names THIS lot to drop, not the list as it stood: a snapshot
    # of the list is only correct while nothing else appends to it.
    assert op["restore"]["inbound"][REMOVE_ITEMS] == [
        {"eta": result.after_state["inbound"][-1]["eta"], "quantity": 60}
    ]

    rollback = await gateway.rollback_action(req.action_id, requested_by="verifier")
    assert rollback.status == "SUCCESS"
    inventory = await platform.store.get("inventory", "SKU-SHAMPOO")
    assert [lot["quantity"] for lot in inventory["inbound"]] == [5]


async def test_rolling_back_the_earlier_restock_keeps_the_later_one(gateway, platform):
    """The case a whole-list restore got wrong: two lots, roll back the FIRST.

    Restoring the list captured when the first order ran would have cancelled
    the second order too — inventory the merchant is still counting on.
    """
    first = make_request("request_restock", {"sku": "SKU-SHAMPOO", "units": 60, "lead_time_days": 2})
    assert (await gateway.execute(first)).status == "SUCCESS"
    second = make_request("request_restock", {"sku": "SKU-SHAMPOO", "units": 20, "lead_time_days": 3})
    assert (await gateway.execute(second)).status == "SUCCESS"

    rollback = await gateway.rollback_action(first.action_id, requested_by="verifier")

    assert rollback.status == "SUCCESS"
    inventory = await platform.store.get("inventory", "SKU-SHAMPOO")
    assert [lot["quantity"] for lot in inventory["inbound"]] == [20]


async def test_request_restock_unknown_sku_fails(gateway, bus):
    result = await gateway.execute(
        make_request("request_restock", {"sku": "SKU-NOPE", "units": 10, "lead_time_days": 1.0})
    )
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"
    assert bus.published == []


async def test_request_restock_inactive_product_fails(gateway):
    result = await gateway.execute(
        make_request("request_restock", {"sku": "SKU-RETIRED", "units": 10, "lead_time_days": 1.0})
    )
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_request_restock_invalid_parameters_fail(gateway):
    for params in (
        {"sku": "SKU-SHAMPOO", "units": 0, "lead_time_days": 1.0},
        {"sku": "SKU-SHAMPOO", "units": -3, "lead_time_days": 1.0},
        {"sku": "SKU-SHAMPOO", "units": 10_001, "lead_time_days": 1.0},
        {"sku": "SKU-SHAMPOO", "units": 10, "lead_time_days": 0.0},
        {"sku": "SKU-SHAMPOO", "units": 10, "lead_time_days": 7.5},
        {"sku": "SKU-SHAMPOO", "units": 10, "lead_time_days": 1.0, "vendor": "x"},
    ):
        result = await gateway.execute(make_request("request_restock", params))
        assert result.status == "FAILED", params
        assert result.error_code == "INVALID_PARAMETERS", params
