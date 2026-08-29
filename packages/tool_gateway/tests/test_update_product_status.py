"""update_product_status: taking a SKU off sale, putting it back, and the no-op guard."""

from .conftest import make_request


async def test_take_off_sale_happy_path(gateway, platform, bus):
    req = make_request("update_product_status", {"sku": "SKU-SHAMPOO", "active": False})
    result = await gateway.execute(req)

    assert result.status == "SUCCESS"
    assert result.error_code is None
    assert result.before_state["active"] is True
    assert result.after_state["active"] is False
    assert result.resource_version == 2  # seed put = v1, update = v2

    product = await platform.store.get("products", "p_shampoo")
    assert product["active"] is False
    # Only the listing changed: the offer itself is untouched.
    assert product["price"] == 15.0
    assert product["discount_pct"] == 0.0

    assert len(result.emitted_event_ids) == 1
    topic, payload, attributes = bus.published[0]
    assert topic == platform.settings.topic_commerce_events
    assert payload["event_type"] == "storefront.layout_changed"
    assert payload["payload"]["old_active"] is True
    assert payload["payload"]["new_active"] is False
    assert attributes["correlation_id"] == req.correlation_id


async def test_put_back_on_sale_is_allowed_on_an_inactive_product(gateway, platform):
    """The precondition is "exists", not "is active" — reversal is the point."""
    req = make_request("update_product_status", {"sku": "SKU-RETIRED", "active": True})
    result = await gateway.execute(req)

    assert result.status == "SUCCESS"
    product = await platform.store.get("products", "p_retired")
    assert product["active"] is True


async def test_unknown_sku_fails(gateway, bus):
    req = make_request("update_product_status", {"sku": "SKU-NOPE", "active": False})
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"
    assert result.emitted_event_ids == []
    assert bus.published == []


async def test_writing_back_the_current_status_is_rejected(gateway, platform, bus):
    """A call that changes nothing must not become a ledger record and an event."""
    req = make_request("update_product_status", {"sku": "SKU-SHAMPOO", "active": True})
    result = await gateway.execute(req)

    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"
    assert bus.published == []
    product = await platform.store.get("products", "p_shampoo")
    assert product["_version"] == 1  # untouched


async def test_rollback_payload_restores_the_status_in_both_stores(gateway):
    req = make_request("update_product_status", {"sku": "SKU-SHAMPOO", "active": False})
    result = await gateway.execute(req)

    operations = result.rollback_payload["operations"]
    assert len(operations) == 1
    op = operations[0]
    assert op["collection"] == "products"
    assert op["doc_id"] == "p_shampoo"
    # field-scoped: exactly the field the tool changed, nothing else
    assert op["restore"] == {"active": True}
    # Without the store inverse a rollback would put the product back on sale in
    # Margvia while leaving it drafted in the merchant's Shopify store.
    assert result.rollback_payload["store_inverses"] == [
        {"method": "set_product_active", "kwargs": {"sku": "SKU-SHAMPOO", "active": True}}
    ]
