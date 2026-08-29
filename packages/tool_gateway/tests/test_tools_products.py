"""Happy path + precondition failures for the product tools."""


from .conftest import make_request


async def test_update_price_happy_path(gateway, platform, bus):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    result = await gateway.execute(req)

    assert result.status == "SUCCESS"
    assert result.error_code is None
    assert result.before_state["price"] == 15.0
    assert result.after_state["price"] == 12.5
    assert result.resource_version == 2  # seed put = v1, update = v2

    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 12.5

    # one child event, published on the commerce-events topic
    assert len(result.emitted_event_ids) == 1
    assert len(bus.published) == 1
    topic, payload, attributes = bus.published[0]
    assert topic == platform.settings.topic_commerce_events
    assert payload["event_type"] == "product.price_changed"
    assert payload["payload"]["old_price"] == 15.0
    assert payload["payload"]["new_price"] == 12.5
    assert attributes["correlation_id"] == req.correlation_id
    assert attributes["root_trigger_id"] == req.root_trigger_id


async def test_update_price_unknown_sku_fails(gateway, platform, bus):
    req = make_request("update_product_price", {"sku": "SKU-NOPE", "new_price": 9.0})
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"
    assert result.emitted_event_ids == []
    assert bus.published == []


async def test_update_price_inactive_product_fails(gateway):
    req = make_request("update_product_price", {"sku": "SKU-RETIRED", "new_price": 8.0})
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_update_price_below_unit_cost_fails(gateway, platform):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 5.0})
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0  # unchanged


async def test_update_price_rollback_payload_restores_before_values(gateway):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    result = await gateway.execute(req)
    operations = result.rollback_payload["operations"]
    assert len(operations) == 1
    op = operations[0]
    assert op["collection"] == "products"
    assert op["doc_id"] == "p_shampoo"
    # field-scoped: exactly the field the tool changed, nothing else
    assert op["restore"] == {"price": 15.0}
    # The store side of the rollback is projected from the restored document at
    # rollback time (margvia_tools.shopify.reversal); nothing is frozen here.
    assert "store_inverses" not in result.rollback_payload


async def test_update_discount_rollback_payload_names_only_the_discount(gateway):
    req = make_request(
        "update_product_discount", {"sku": "SKU-SHAMPOO", "discount_pct": 0.2}
    )
    result = await gateway.execute(req)
    op = result.rollback_payload["operations"][0]
    assert op["collection"] == "products"
    assert op["doc_id"] == "p_shampoo"
    assert op["restore"] == {"discount_pct": 0.0}


async def test_update_discount_happy_path(gateway, platform, bus):
    req = make_request(
        "update_product_discount", {"sku": "SKU-SHAMPOO", "discount_pct": 0.2}
    )
    result = await gateway.execute(req)
    assert result.status == "SUCCESS"
    product = await platform.store.get("products", "p_shampoo")
    assert product["discount_pct"] == 0.2
    payload = bus.published[0][1]
    assert payload["event_type"] == "product.price_changed"
    assert payload["payload"]["old_discount_pct"] == 0.0
    assert payload["payload"]["new_discount_pct"] == 0.2


async def test_update_discount_breaching_margin_fails(gateway, platform):
    # SKU-SOAP: price 6.0, cost 2.0 -> a 70% discount sells below cost.
    req = make_request("update_product_discount", {"sku": "SKU-SOAP", "discount_pct": 0.7})
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"
    product = await platform.store.get("products", "p_soap")
    assert product["discount_pct"] == 0.0
