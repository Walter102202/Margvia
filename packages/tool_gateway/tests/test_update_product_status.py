"""update_product_status: taking a SKU off sale, putting it back, and the no-op guard.

The real-store cases at the end pin the one precondition that exists only in
that mode: Shopify's availability is the whole product's, so a SKU that is
one variant among several is refused before the store is touched.
"""

import pytest

from .conftest import PRODUCER_VERSION, ToolGateway, make_request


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


async def test_rollback_payload_restores_the_status_field_only(gateway):
    req = make_request("update_product_status", {"sku": "SKU-SHAMPOO", "active": False})
    result = await gateway.execute(req)

    operations = result.rollback_payload["operations"]
    assert len(operations) == 1
    op = operations[0]
    assert op["collection"] == "products"
    assert op["doc_id"] == "p_shampoo"
    # field-scoped: exactly the field the tool changed, nothing else
    assert op["restore"] == {"active": True}
    # The store call a rollback makes is not frozen here: it is projected from
    # the restored document at rollback time (margvia_tools.shopify.reversal),
    # so the payload names what to restore and nothing about the store.
    assert "store_inverses" not in result.rollback_payload


# --- real-store mode: a product's status is the whole product's ---------------------------------


async def link_sibling(store, sku: str, sibling: str, *, active: bool = True) -> None:
    """The catalog after a sync found ``sibling`` to be another variant of ``sku``'s product."""
    link = await store.get("shopify_links", sku)
    await store.put(
        "shopify_links",
        sibling,
        {
            **{key: value for key, value in link.items() if not key.startswith("_")},
            "sku": sibling,
            "variant_gid": "gid://shopify/ProductVariant/99",
            "inventory_item_gid": "gid://shopify/InventoryItem/99",
            "active": active,
        },
    )


@pytest.mark.parametrize("active", [False, True], ids=["take off sale", "put back on sale"])
async def test_a_variant_with_siblings_is_refused_before_the_store_is_touched(
    shopify_gateway, shopify_platform, shopify_api, active
):
    """``Product.status`` is one field for every variant: drafting this SKU would
    draft its siblings, publishing it would publish them. Neither is what the
    agent decided, so the call fails its precondition with the siblings named,
    and nothing reaches the store or the document."""
    store = shopify_platform.store
    await link_sibling(store, "SKU-SHAMPOO", "SKU-SHAMPOO-XL", active=False)
    if active:  # the product is off sale locally, so putting it back is a real change
        product = await store.get("products", "p_shampoo")
        await store.patch(
            "products", "p_shampoo", {"active": False}, expected_version=product["_version"]
        )
    before = await store.get("products", "p_shampoo")
    req = make_request("update_product_status", {"sku": "SKU-SHAMPOO", "active": active})

    result = await shopify_gateway.execute(req)

    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"
    record = await store.get("actions", req.action_id)
    evaluation = record["constraint_evaluation"]
    assert evaluation["failed_check"] == "SINGLE_VARIANT_PRODUCT"
    assert evaluation["observed"] == {"sku": "SKU-SHAMPOO", "sibling_skus": ["SKU-SHAMPOO-XL"]}
    assert "['SKU-SHAMPOO-XL']" in evaluation["message"]
    assert ("put them on sale" if active else "take them off sale") in evaluation["message"]
    assert shopify_api.calls == []
    assert await store.get("products", "p_shampoo") == before


async def test_a_single_variant_product_still_changes_status(
    shopify_gateway, shopify_platform, shopify_api
):
    req = make_request("update_product_status", {"sku": "SKU-SHAMPOO", "active": False})
    result = await shopify_gateway.execute(req)

    assert result.status == "SUCCESS", result
    assert shopify_api.only_call("set_product_status") == {
        "product": {"id": "gid://shopify/Product/1", "status": "DRAFT"}
    }
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["active"] is False


async def test_siblings_are_never_consulted_with_the_flag_off(platform, shopify_api):
    """Simulated mode has no store to protect: a link document changes nothing."""
    links = {
        "store_id": platform.settings.store_id,
        "product_gid": "gid://shopify/Product/1",
        "variant_gid": "gid://shopify/ProductVariant/1",
        "inventory_item_gid": "gid://shopify/InventoryItem/1",
        "location_gid": "gid://shopify/Location/42",
        "active": True,
    }
    for sku in ("SKU-SHAMPOO", "SKU-SHAMPOO-XL"):
        await platform.store.put("shopify_links", sku, {**links, "sku": sku})
    gateway = ToolGateway(platform, PRODUCER_VERSION, shopify_api)

    result = await gateway.execute(
        make_request("update_product_status", {"sku": "SKU-SHAMPOO", "active": False})
    )

    assert result.status == "SUCCESS", result
    assert shopify_api.calls == []
    assert "shopify" not in result.after_state
