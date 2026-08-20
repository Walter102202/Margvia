"""Happy path + precondition failures for the storefront config tools."""

from .conftest import STORE_ID, make_request


async def test_reorder_storefront_happy_path(gateway, platform, bus):
    req = make_request("reorder_storefront", {"featured_ids": ["p_soap", "p_conditioner"]})
    result = await gateway.execute(req)

    assert result.status == "SUCCESS"
    store_doc = await platform.store.get("stores", STORE_ID)
    sf = store_doc["storefront"]
    assert sf["featured_ids"] == ["p_soap", "p_conditioner"]
    # featured first, remainder keeps its previous relative order
    assert sf["product_order"] == ["p_soap", "p_conditioner", "p_shampoo"]
    assert bus.published[0][1]["event_type"] == "storefront.layout_changed"
    # field-scoped inverse: only the two storefront keys this tool owns
    restore = result.rollback_payload["operations"][0]["restore"]
    assert restore == {
        "storefront": {
            "featured_ids": ["p_shampoo"],
            "product_order": ["p_shampoo", "p_conditioner", "p_soap"],
        }
    }


async def test_reorder_storefront_unknown_product_fails(gateway, platform):
    req = make_request("reorder_storefront", {"featured_ids": ["p_ghost"]})
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"
    store_doc = await platform.store.get("stores", STORE_ID)
    assert store_doc["storefront"]["featured_ids"] == ["p_shampoo"]


async def test_reorder_storefront_inactive_product_fails(gateway):
    req = make_request("reorder_storefront", {"featured_ids": ["p_retired"]})
    result = await gateway.execute(req)
    assert result.status == "FAILED"


async def test_set_featured_product_happy_path(gateway, platform):
    req = make_request("set_featured_product", {"product_id": "p_conditioner"})
    result = await gateway.execute(req)
    assert result.status == "SUCCESS"
    store_doc = await platform.store.get("stores", STORE_ID)
    assert store_doc["storefront"]["featured_product_id"] == "p_conditioner"
    restore = result.rollback_payload["operations"][0]["restore"]
    assert restore == {"storefront": {"featured_product_id": "p_shampoo"}}


async def test_set_featured_inactive_product_fails(gateway):
    req = make_request("set_featured_product", {"product_id": "p_retired"})
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_update_free_shipping_threshold_happy_path(gateway, platform, bus):
    req = make_request("update_free_shipping_threshold", {"threshold": 35.0})
    result = await gateway.execute(req)
    assert result.status == "SUCCESS"
    store_doc = await platform.store.get("stores", STORE_ID)
    assert store_doc["storefront"]["free_shipping_threshold"] == 35.0
    payload = bus.published[0][1]["payload"]
    assert payload["old_threshold"] == 50.0
    assert payload["new_threshold"] == 35.0
    restore = result.rollback_payload["operations"][0]["restore"]
    assert restore == {"storefront": {"free_shipping_threshold": 50.0}}


async def test_update_free_shipping_threshold_out_of_range_fails(gateway, platform):
    # configured range in the seed store doc is [10, 100]
    req = make_request("update_free_shipping_threshold", {"threshold": 150.0})
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"
    store_doc = await platform.store.get("stores", STORE_ID)
    assert store_doc["storefront"]["free_shipping_threshold"] == 50.0


async def test_update_checkout_message_happy_path(gateway, platform):
    req = make_request(
        "update_checkout_message",
        {"template_id": "free_shipping_nudge", "message": "Add $10 for free shipping!"},
    )
    result = await gateway.execute(req)
    assert result.status == "SUCCESS"
    store_doc = await platform.store.get("stores", STORE_ID)
    sf = store_doc["storefront"]
    assert sf["checkout_message"] == "Add $10 for free shipping!"
    assert sf["checkout_message_template_id"] == "free_shipping_nudge"
    restore = result.rollback_payload["operations"][0]["restore"]
    assert restore == {
        "storefront": {"checkout_message": "", "checkout_message_template_id": None}
    }


async def test_update_checkout_message_unapproved_template_fails(gateway):
    req = make_request(
        "update_checkout_message", {"template_id": "clickbait", "message": "BUY NOW!!!"}
    )
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"
