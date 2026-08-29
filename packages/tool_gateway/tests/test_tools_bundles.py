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
    # The rollback switches the discount off from the restored bundle (the
    # projection in margvia_tools.shopify.reversal), addressed by the id kept
    # on the document — nothing about that call is frozen on the ledger row.
    assert "store_inverses" not in result.rollback_payload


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
    # the discount is deactivated, never deleted, so the rollback's projection
    # of the restored (active) bundle can switch the same id back on
    assert "store_inverses" not in result.rollback_payload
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


# -- replace_bundle_product writes through; no bundle tool freezes a store call --


async def put_discounted_bundle(store, bundle_id: str = "bnd_shop_deep") -> None:
    """A live bundle whose discount Margvia opened: the seeded Hair Duo with the
    id ``create_bundle`` keeps on the document, priced at 18.00 so the saving
    it implies changes when a member changes. The id is this file's own — the
    reversal suite seeds a discounted bundle of its own at the seeded price, and
    the two must never read as one bundle with two prices."""
    seeded = await store.get("bundles", "bnd_hairduo")
    doc = {key: value for key, value in seeded.items() if not key.startswith("_")}
    await store.put(
        "bundles",
        bundle_id,
        {
            **doc,
            "bundle_id": bundle_id,
            "bundle_price": 18.0,
            "external_discount_id": SHOPIFY_DISCOUNT_GID,
        },
    )


async def test_replace_bundle_product_moves_the_store_discount_to_the_new_member(
    shopify_gateway, shopify_platform, shopify_api
):
    """Conditioner out, soap in. The get side of the buy-X-get-Y discount follows
    the last member; the buy side still leads with shampoo, so it is not sent.
    The depth follows the members' prices: shampoo at 15.00 plus soap at 6.00
    is 21.00 bought separately, so the 18.00 bundle now saves 14.29% instead
    of the 34.78% it saved against conditioner's 12.60."""
    await put_discounted_bundle(shopify_platform.store)
    await shopify_platform.store.patch("inventory", "SKU-SOAP", {"on_hand": 10})
    req = make_request(
        "replace_bundle_product",
        {"bundle_id": "bnd_shop_deep", "old_sku": "SKU-COND", "new_sku": "SKU-SOAP"},
    )
    result = await shopify_gateway.execute(req)

    assert result.status == "SUCCESS"
    variables = shopify_api.only_call("update_bxgy_discount")
    assert variables["id"] == SHOPIFY_DISCOUNT_GID
    discount = variables["discount"]
    assert discount["customerGets"]["items"]["products"] == {
        "productsToAdd": ["gid://shopify/Product/3"],
        "productsToRemove": ["gid://shopify/Product/2"],
    }
    assert "items" not in discount["customerBuys"]
    effect = discount["customerGets"]["value"]["discountOnQuantity"]["effect"]
    assert effect["percentage"] == 0.1429

    stored = await shopify_platform.store.get("bundles", "bnd_shop_deep")
    assert stored["product_skus"] == ["SKU-SHAMPOO", "SKU-SOAP"]
    assert stored["external_discount_id"] == SHOPIFY_DISCOUNT_GID
    action = await shopify_platform.store.get("actions", req.action_id)
    evaluation = action["constraint_evaluation"]
    assert evaluation["shopify"]["operations"] == ["update_bxgy_discount"]
    assert evaluation["store_discount"] == {"discount_id": SHOPIFY_DISCOUNT_GID}
    assert evaluation["bundle_discount"] == {"discount_pct": 0.1429}
    # the rollback projects the restored members; nothing is frozen on the row
    assert "store_inverses" not in result.rollback_payload
    assert result.rollback_payload["operations"][0]["restore"] == {
        "product_skus": ["SKU-SHAMPOO", "SKU-COND"]
    }


async def test_replace_bundle_product_moves_the_buy_side_when_a_leading_member_changes(
    shopify_gateway, shopify_platform, shopify_api
):
    """Shampoo out, soap in. The substitute takes the old member's position, so
    the buy side of the buy-X-get-Y discount is the side that changes and the
    get side — still conditioner — is not sent. Soap at 6.00 plus conditioner
    at 12.60 is 18.60 bought separately, so the 18.00 bundle now saves 3.23%."""
    await put_discounted_bundle(shopify_platform.store)
    await shopify_platform.store.patch("inventory", "SKU-SOAP", {"on_hand": 10})
    req = make_request(
        "replace_bundle_product",
        {"bundle_id": "bnd_shop_deep", "old_sku": "SKU-SHAMPOO", "new_sku": "SKU-SOAP"},
    )
    result = await shopify_gateway.execute(req)

    assert result.status == "SUCCESS"
    variables = shopify_api.only_call("update_bxgy_discount")
    assert variables["id"] == SHOPIFY_DISCOUNT_GID
    discount = variables["discount"]
    assert discount["customerBuys"]["items"]["products"] == {
        "productsToAdd": ["gid://shopify/Product/3"],
        "productsToRemove": ["gid://shopify/Product/1"],
    }
    assert "items" not in discount["customerGets"]
    effect = discount["customerGets"]["value"]["discountOnQuantity"]["effect"]
    assert effect["percentage"] == 0.0323

    stored = await shopify_platform.store.get("bundles", "bnd_shop_deep")
    assert stored["product_skus"] == ["SKU-SOAP", "SKU-COND"]
    action = await shopify_platform.store.get("actions", req.action_id)
    assert action["constraint_evaluation"]["bundle_discount"] == {"discount_pct": 0.0323}
    assert result.rollback_payload["operations"][0]["restore"] == {
        "product_skus": ["SKU-SHAMPOO", "SKU-COND"]
    }


async def test_replace_bundle_product_moves_the_discount_back_on_a_local_conflict(
    shopify_gateway, shopify_platform, shopify_api
):
    """The store has already moved the discount when the local commit finds a
    stale version; a swap that never committed here must not leave the
    merchant's offer pointing at the substitute, so the previous members come
    back at the previous depth."""
    await put_discounted_bundle(shopify_platform.store)
    await shopify_platform.store.patch("inventory", "SKU-SOAP", {"on_hand": 10})
    req = make_request(
        "replace_bundle_product",
        {"bundle_id": "bnd_shop_deep", "old_sku": "SKU-COND", "new_sku": "SKU-SOAP"},
        expected_resource_version=999,
    )
    result = await shopify_gateway.execute(req)

    assert result.status == "FAILED"
    assert result.error_code == "VERSION_CONFLICT"
    assert [name for name, _ in shopify_api.calls] == [
        "update_bxgy_discount",
        "update_bxgy_discount",
    ]
    undo = shopify_api.calls[1][1]["discount"]
    assert undo["customerGets"]["items"]["products"] == {
        "productsToAdd": ["gid://shopify/Product/2"],
        "productsToRemove": ["gid://shopify/Product/3"],
    }
    assert undo["customerGets"]["value"]["discountOnQuantity"]["effect"]["percentage"] == 0.3478
    stored = await shopify_platform.store.get("bundles", "bnd_shop_deep")
    assert stored["product_skus"] == ["SKU-SHAMPOO", "SKU-COND"]


async def test_replace_bundle_product_without_a_store_discount_swaps_locally_only(
    shopify_gateway, shopify_platform, shopify_api
):
    """A bundle that predates the write-through has no discount to move; the
    local swap is the whole correct change, the same rule pause_bundle follows."""
    await shopify_platform.store.patch("inventory", "SKU-SOAP", {"on_hand": 10})
    req = make_request(
        "replace_bundle_product",
        {"bundle_id": "bnd_hairduo", "old_sku": "SKU-COND", "new_sku": "SKU-SOAP"},
    )
    result = await shopify_gateway.execute(req)

    assert result.status == "SUCCESS"
    assert shopify_api.calls == []
    stored = await shopify_platform.store.get("bundles", "bnd_hairduo")
    assert stored["product_skus"] == ["SKU-SHAMPOO", "SKU-SOAP"]
    action = await shopify_platform.store.get("actions", req.action_id)
    evaluation = action["constraint_evaluation"]
    assert "shopify" not in evaluation
    assert "skipped" in evaluation["store_discount"]
    assert "store_inverses" not in result.rollback_payload


async def test_replace_bundle_product_touches_no_store_with_the_flag_off(gateway, platform):
    """Flag-off is the simulated suite's contract: even a bundle that carries a
    discount id swaps with no receipt and no store inverse."""
    await put_discounted_bundle(platform.store)
    await platform.store.patch("inventory", "SKU-SOAP", {"on_hand": 10})
    req = make_request(
        "replace_bundle_product",
        {"bundle_id": "bnd_shop_deep", "old_sku": "SKU-COND", "new_sku": "SKU-SOAP"},
    )
    result = await gateway.execute(req)

    assert result.status == "SUCCESS"
    stored = await platform.store.get("bundles", "bnd_shop_deep")
    assert stored["product_skus"] == ["SKU-SHAMPOO", "SKU-SOAP"]
    assert "store_inverses" not in result.rollback_payload
    action = await platform.store.get("actions", req.action_id)
    assert "shopify" not in action["constraint_evaluation"]
    # nor does the simulated row name a store discount the simulation never touched
    assert "store_discount" not in action["constraint_evaluation"]


async def test_create_bundle_and_pause_bundle_no_longer_freeze_a_store_inverse(shopify_gateway):
    """The rollback projects the restored bundle at rollback time, so neither
    tool records a store call on its ledger row: arguments frozen at execution
    time are exactly what goes stale between an action and its rollback."""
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
    paused = await shopify_gateway.execute(make_request("pause_bundle", {"bundle_id": "bnd_new"}))

    assert created.status == "SUCCESS"
    assert paused.status == "SUCCESS"
    assert "store_inverses" not in created.rollback_payload
    assert "store_inverses" not in paused.rollback_payload
