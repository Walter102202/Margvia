"""Happy path + precondition failures for the bundle tools."""

from .conftest import SHOPIFY_DISCOUNT_GID, make_request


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


# -- real-store mode: the bundle decision reaches the merchant's shop ---------


async def test_create_bundle_opens_a_discount_at_the_derived_percentage(
    shopify_gateway, shopify_platform, shopify_api
):
    """Shampoo at 15.00 plus conditioner at 14.00 less its 10% markdown is 27.60
    bought separately; a 24.00 bundle is 13.04% off that."""
    req = make_request(
        "create_bundle",
        {
            "bundle_id": "bnd_new",
            "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
            "bundle_price": 24.0,
            "title": "Wash & Care",
        },
    )
    result = await shopify_gateway.execute(req)

    assert result.status == "SUCCESS"
    discount = shopify_api.only_call("create_bxgy_discount")["discount"]
    effect = discount["customerGets"]["value"]["discountOnQuantity"]["effect"]
    assert effect["percentage"] == 0.1304
    # buy the leading members, get the last one at that percentage off
    assert discount["customerBuys"]["items"]["products"]["productsToAdd"] == [
        "gid://shopify/Product/1"
    ]
    assert discount["customerGets"]["items"]["products"]["productsToAdd"] == [
        "gid://shopify/Product/2"
    ]
    assert discount["startsAt"].endswith("Z")

    action = await shopify_platform.store.get("actions", req.action_id)
    evaluation = action["constraint_evaluation"]
    assert evaluation["bundle_discount"] == {
        "discount_pct": 0.1304,
        "member_price_total": 27.6,
    }
    assert evaluation["shopify"]["operations"] == ["create_bxgy_discount"]


async def test_create_bundle_keeps_the_discount_id_pause_will_need(
    shopify_gateway, shopify_platform
):
    req = make_request(
        "create_bundle",
        {
            "bundle_id": "bnd_new",
            "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
            "bundle_price": 24.0,
            "title": "Wash & Care",
        },
    )
    result = await shopify_gateway.execute(req)

    assert result.status == "SUCCESS"
    stored = await shopify_platform.store.get("bundles", "bnd_new")
    assert stored["external_discount_id"] == SHOPIFY_DISCOUNT_GID
    # Without the store inverse the rollback would pause the bundle in Margvia
    # and leave the buy-X-get-Y discount live on the merchant's storefront.
    assert result.rollback_payload["store_inverses"] == [
        {
            "method": "set_discount_active",
            "kwargs": {"discount_gid": SHOPIFY_DISCOUNT_GID, "active": False},
        }
    ]


async def test_create_bundle_priced_above_its_members_writes_nothing_to_the_store(
    shopify_gateway, shopify_platform, shopify_api
):
    """30.00 for members that cost 27.60 separately is no saving, and there is no
    percentage Shopify could express for it."""
    req = make_request(
        "create_bundle",
        {
            "bundle_id": "bnd_new",
            "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
            "bundle_price": 30.0,
            "title": "Convenience pack",
        },
    )
    result = await shopify_gateway.execute(req)

    assert result.status == "SUCCESS"
    assert shopify_api.calls == []
    assert "store_inverses" not in result.rollback_payload
    stored = await shopify_platform.store.get("bundles", "bnd_new")
    assert "external_discount_id" not in stored
    action = await shopify_platform.store.get("actions", req.action_id)
    evaluation = action["constraint_evaluation"]
    assert "shopify" not in evaluation
    assert evaluation["bundle_discount"]["discount_pct"] == 0.0
    assert "skipped" in evaluation["bundle_discount"]


async def test_pause_bundle_turns_off_the_discount_create_bundle_opened(
    shopify_gateway, shopify_platform, shopify_api
):
    created = await shopify_gateway.execute(
        make_request(
            "create_bundle",
            {
                "bundle_id": "bnd_new",
                "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
                "bundle_price": 24.0,
                "title": "Wash & Care",
            },
        )
    )
    assert created.status == "SUCCESS"

    req = make_request("pause_bundle", {"bundle_id": "bnd_new"})
    result = await shopify_gateway.execute(req)

    assert result.status == "SUCCESS"
    assert shopify_api.only_call("set_discount_inactive") == {"id": SHOPIFY_DISCOUNT_GID}
    stored = await shopify_platform.store.get("bundles", "bnd_new")
    assert stored["status"] == "paused"
    # the discount is deactivated, never deleted, so reactivating it is enough
    assert result.rollback_payload["store_inverses"] == [
        {
            "method": "set_discount_active",
            "kwargs": {"discount_gid": SHOPIFY_DISCOUNT_GID, "active": True},
        }
    ]
    action = await shopify_platform.store.get("actions", req.action_id)
    assert action["constraint_evaluation"]["shopify"]["operations"] == ["set_discount_inactive"]


async def test_pause_bundle_without_a_stored_discount_id_still_succeeds(
    shopify_gateway, shopify_platform, shopify_api
):
    """A bundle that predates the write-through has no discount to switch off;
    the local pause is the whole correct change, not a failure."""
    req = make_request("pause_bundle", {"bundle_id": "bnd_hairduo"})
    result = await shopify_gateway.execute(req)

    assert result.status == "SUCCESS"
    assert shopify_api.calls == []
    assert "store_inverses" not in result.rollback_payload
    stored = await shopify_platform.store.get("bundles", "bnd_hairduo")
    assert stored["status"] == "paused"
    action = await shopify_platform.store.get("actions", req.action_id)
    evaluation = action["constraint_evaluation"]
    assert "shopify" not in evaluation
    assert "skipped" in evaluation["store_discount"]


async def test_bundles_touch_no_store_with_the_flag_off(gateway, platform):
    """Flag-off is the whole simulated suite's contract: no receipt, no store
    inverse, and no store-side id on the document."""
    create = make_request(
        "create_bundle",
        {
            "bundle_id": "bnd_new",
            "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
            "bundle_price": 24.0,
            "title": "Wash & Care",
        },
    )
    pause = make_request("pause_bundle", {"bundle_id": "bnd_new"})
    created = await gateway.execute(create)
    paused = await gateway.execute(pause)

    assert created.status == "SUCCESS"
    assert paused.status == "SUCCESS"
    stored = await platform.store.get("bundles", "bnd_new")
    assert "external_discount_id" not in stored
    assert "store_inverses" not in created.rollback_payload
    assert "store_inverses" not in paused.rollback_payload
    for request in (create, pause):
        action = await platform.store.get("actions", request.action_id)
        assert "shopify" not in action["constraint_evaluation"]
