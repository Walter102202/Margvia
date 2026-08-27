"""Happy path + precondition failures for the bundle tools."""

from .conftest import make_request


async def test_create_bundle_happy_path(gateway, platform, bus):
    req = make_request(
        "create_bundle",
        {
            "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
            "bundle_price": 24.0,
            "title": "Wash & Care",
        },
    )
    result = await gateway.execute(req)

    assert result.status == "SUCCESS"
    assert result.before_state == {}
    bundle_id = result.after_state["bundle_id"]
    assert bundle_id.startswith("bnd_")
    stored = await platform.store.get("bundles", bundle_id)
    assert stored["status"] == "active"
    assert stored["product_skus"] == ["SKU-SHAMPOO", "SKU-COND"]

    payload = bus.published[0][1]
    assert payload["event_type"] == "storefront.layout_changed"
    assert payload["payload"]["change"] == "bundle_created"

    # creations reverse to a pause; only the status field is restored
    restore = result.rollback_payload["operations"][0]["restore"]
    assert restore == {"status": "paused"}


async def test_create_bundle_with_explicit_taken_id_fails(gateway):
    req = make_request(
        "create_bundle",
        {
            "bundle_id": "bnd_hairduo",
            "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
            "bundle_price": 24.0,
            "title": "Clash",
        },
    )
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_create_bundle_out_of_stock_sku_fails(gateway):
    req = make_request(
        "create_bundle",
        {
            "product_skus": ["SKU-SHAMPOO", "SKU-SOAP"],  # soap has 0 available
            "bundle_price": 18.0,
            "title": "No stock",
        },
    )
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_create_bundle_credits_inbound_matured_in_business_time(gateway, platform):
    await platform.store.patch(
        "inventory",
        "SKU-SOAP",
        {
            "inbound": [
                {
                    "eta": platform.clock.now().date().isoformat(),
                    "quantity": 2,
                }
            ]
        },
    )
    req = make_request(
        "create_bundle",
        {
            "product_skus": ["SKU-SHAMPOO", "SKU-SOAP"],
            "bundle_price": 18.0,
            "title": "Arrived stock",
        },
    )

    result = await gateway.execute(req)

    assert result.status == "SUCCESS"
    action = await platform.store.get("actions", req.action_id)
    assert action["constraint_evaluation"]["products_active_and_stocked"]["SKU-SOAP"] == 2


async def test_create_bundle_price_below_cost_fails(gateway):
    req = make_request(
        "create_bundle",
        {
            "product_skus": ["SKU-SHAMPOO", "SKU-COND"],  # total cost 11.0
            "bundle_price": 10.0,
            "title": "Loss maker",
        },
    )
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_pause_bundle_happy_path(gateway, platform, bus):
    req = make_request("pause_bundle", {"bundle_id": "bnd_hairduo"})
    result = await gateway.execute(req)
    assert result.status == "SUCCESS"
    stored = await platform.store.get("bundles", "bnd_hairduo")
    assert stored["status"] == "paused"
    assert result.rollback_payload["operations"][0]["restore"] == {"status": "active"}
    assert bus.published[0][1]["event_type"] == "storefront.layout_changed"


async def test_pause_bundle_already_paused_fails(gateway):
    req = make_request("pause_bundle", {"bundle_id": "bnd_paused"})
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_replace_bundle_product_happy_path(gateway, platform):
    req = make_request(
        "replace_bundle_product",
        {"bundle_id": "bnd_paused", "old_sku": "SKU-SOAP", "new_sku": "SKU-COND"},
    )
    result = await gateway.execute(req)
    assert result.status == "SUCCESS"
    stored = await platform.store.get("bundles", "bnd_paused")
    assert stored["product_skus"] == ["SKU-SHAMPOO", "SKU-COND"]
    restore = result.rollback_payload["operations"][0]["restore"]
    assert restore == {"product_skus": ["SKU-SHAMPOO", "SKU-SOAP"]}


async def test_replace_bundle_product_old_sku_not_in_bundle_fails(gateway):
    req = make_request(
        "replace_bundle_product",
        {"bundle_id": "bnd_hairduo", "old_sku": "SKU-SOAP", "new_sku": "SKU-SHAMPOO"},
    )
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_replace_bundle_product_unstocked_substitute_fails(gateway):
    req = make_request(
        "replace_bundle_product",
        {"bundle_id": "bnd_hairduo", "old_sku": "SKU-COND", "new_sku": "SKU-SOAP"},
    )
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"
