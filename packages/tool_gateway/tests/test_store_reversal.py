"""A rollback makes the store equal to the restored document — for every write-through tool.

Every case executes a tool in real-store mode, rolls it back through the
gateway, and asserts on the VARIABLES of the mutation the store recorded — the
"15.00" the variant is priced back to, the product gid that leads the
collection again, the PAUSED status the activity returns to — because the
operation name alone cannot tell a stale frozen payload from a projection of
the document the rollback produced.
"""

import pytest
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings
from margvia_tools.executor import NO_STORE_CONNECTION_SKIPPED, ToolGateway
from margvia_tools.shopify import reversal
from margvia_tools.shopify.operations import ShopifyWriteError

from .conftest import (
    PRODUCER_VERSION,
    SHOPIFY_DISCOUNT_GID,
    SHOPIFY_TRANSFER_GID,
    STORE_ID,
    conflict_next_patch,
    fail_next_get,
    fail_next_put,
    make_request,
)

PRODUCT_1 = "gid://shopify/Product/1"  # SKU-SHAMPOO
PRODUCT_2 = "gid://shopify/Product/2"  # SKU-COND
PRODUCT_3 = "gid://shopify/Product/3"  # SKU-SOAP
VARIANT_1 = "gid://shopify/ProductVariant/1"
COLLECTION_GID = "gid://shopify/Collection/1"

PRICE_CHANGE = {"sku": "SKU-SHAMPOO", "new_price": 18.0}
NEW_BUNDLE = {
    "bundle_id": "bnd_new",
    "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
    "bundle_price": 24.0,
    "title": "Wash & Care",
}
MEMBER_SWAP = {"bundle_id": "bnd_shop", "old_sku": "SKU-COND", "new_sku": "SKU-SOAP"}
NEW_CAMPAIGN = {
    "campaign_id": "cmp_new",
    "segment_id": "seg_loyal",
    "product_or_bundle_id": "p_shampoo",
    "offer_pct": 0.1,
    "daily_budget": 20.0,
}
RESTOCK = {"sku": "SKU-SHAMPOO", "units": 20, "lead_time_days": 3}


async def execute_then_rollback(gateway, api, tool, params):
    """Execute ``tool``, forget the forward calls, roll it back.

    Returns the request (its ``action_id`` names the ledger row) and the
    rollback result; ``api.calls`` afterwards holds the rollback's calls only.
    """
    req = make_request(tool, params)
    executed = await gateway.execute(req)
    assert executed.status == "SUCCESS", executed
    api.calls.clear()
    api.reads.clear()
    rolled = await gateway.rollback_action(req.action_id, requested_by="test")
    return req, rolled


async def stock_soap(store):
    """SKU-SOAP has no stock in the seed; a member swap needs a stocked substitute."""
    await store.patch("inventory", "SKU-SOAP", {"on_hand": 5}, expected_version=1)


async def draft_in_store(store, sku, product_id):
    """The catalog after a sync ran while ``sku`` was off sale: product and link both inactive."""
    product = await store.get("products", product_id)
    await store.patch(
        "products", product_id, {"active": False}, expected_version=product["_version"]
    )
    link = await store.get("shopify_links", sku)
    await store.patch("shopify_links", sku, {"active": False}, expected_version=link["_version"])


async def clear_threshold(store):
    """A store that carried no free-shipping threshold, and so no Margvia discount."""
    doc = await store.get("stores", STORE_ID)
    await store.patch(
        "stores",
        STORE_ID,
        {"storefront": {**doc["storefront"], "free_shipping_threshold": None}},
        expected_version=doc["_version"],
    )


async def set_checkout_copy(store, message):
    """A storefront that already carried checkout copy before the action rewrote it."""
    doc = await store.get("stores", STORE_ID)
    await store.patch(
        "stores",
        STORE_ID,
        {"storefront": {**doc["storefront"], "checkout_message": message}},
        expected_version=doc["_version"],
    )


async def clear_hero(store):
    """A storefront that named no hero before the action led with one."""
    doc = await store.get("stores", STORE_ID)
    await store.patch(
        "stores",
        STORE_ID,
        {"storefront": {**doc["storefront"], "featured_product_id": None}},
        expected_version=doc["_version"],
    )


# --- products -----------------------------------------------------------------------------------


async def test_price_rollback_writes_the_previous_pair(
    shopify_gateway, shopify_platform, shopify_api
):
    _, rolled = await execute_then_rollback(
        shopify_gateway, shopify_api, "update_product_price", PRICE_CHANGE
    )

    assert rolled.status == "SUCCESS"
    variables = shopify_api.only_call("set_variant_price")
    assert variables["productId"] == PRODUCT_1
    assert variables["variants"] == [{"id": VARIANT_1, "price": "15.00", "compareAtPrice": None}]
    receipt = rolled.after_state["shopify"]
    assert receipt["skipped"] == []
    [reversed_receipt] = receipt["reversed"]
    assert reversed_receipt["operations"] == ["set_variant_price"]
    assert reversed_receipt["detail"]["price"] == 15.0
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0


async def test_price_rollback_carries_the_markdown_as_it_stands_now(
    shopify_gateway, shopify_platform, shopify_api
):
    """The drift case: a markdown set AFTER the price change is the one the rollback sends.

    A payload frozen at execution time would write the 0% markdown the price
    change saw, while the local restore touches ``price`` only — the store and
    the document would end on different effective prices.
    """
    price = make_request("update_product_price", PRICE_CHANGE)
    assert (await shopify_gateway.execute(price)).status == "SUCCESS"
    markdown = make_request("update_product_discount", {"sku": "SKU-SHAMPOO", "discount_pct": 0.2})
    assert (await shopify_gateway.execute(markdown)).status == "SUCCESS"
    shopify_api.calls.clear()

    rolled = await shopify_gateway.rollback_action(price.action_id, requested_by="test")

    assert rolled.status == "SUCCESS"
    [variant] = shopify_api.only_call("set_variant_price")["variants"]
    assert variant["price"] == "12.00"  # 15.00 less the 20% that stands now
    assert variant["compareAtPrice"] == "15.00"
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0
    assert product["discount_pct"] == 0.2


async def test_discount_rollback_writes_the_standing_markdown_back(
    shopify_gateway, shopify_platform, shopify_api
):
    _, rolled = await execute_then_rollback(
        shopify_gateway,
        shopify_api,
        "update_product_discount",
        {"sku": "SKU-COND", "discount_pct": 0.3},
    )

    assert rolled.status == "SUCCESS"
    variables = shopify_api.only_call("set_variant_price")
    assert variables["productId"] == PRODUCT_2
    [variant] = variables["variants"]
    assert variant["price"] == "12.60"  # 14.00 less the conditioner's standing 10%
    assert variant["compareAtPrice"] == "14.00"
    product = await shopify_platform.store.get("products", "p_conditioner")
    assert product["discount_pct"] == 0.1


async def test_status_rollback_puts_the_product_back_on_sale(
    shopify_gateway, shopify_platform, shopify_api
):
    _, rolled = await execute_then_rollback(
        shopify_gateway,
        shopify_api,
        "update_product_status",
        {"sku": "SKU-SHAMPOO", "active": False},
    )

    assert rolled.status == "SUCCESS"
    assert shopify_api.only_call("set_product_status") == {
        "product": {"id": PRODUCT_1, "status": "ACTIVE"}
    }
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["active"] is True


async def test_status_rollback_drafts_the_product_again(
    shopify_gateway, shopify_platform, shopify_api
):
    """The other direction: a product put back on sale is drafted again by the rollback."""
    drafted = make_request("update_product_status", {"sku": "SKU-SHAMPOO", "active": False})
    assert (await shopify_gateway.execute(drafted)).status == "SUCCESS"
    _, rolled = await execute_then_rollback(
        shopify_gateway,
        shopify_api,
        "update_product_status",
        {"sku": "SKU-SHAMPOO", "active": True},
    )

    assert rolled.status == "SUCCESS"
    assert shopify_api.only_call("set_product_status") == {
        "product": {"id": PRODUCT_1, "status": "DRAFT"}
    }
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["active"] is False


async def test_status_rollback_drafts_again_through_the_link_the_publish_used(
    shopify_gateway, shopify_platform, shopify_api
):
    """The publish went through a link the sync drafted; its rollback addresses the same link.

    No sync runs between the two, so the link is still inactive when the
    rollback drafts the product again. Requiring an active link here would
    fail the rollback and leave the product on sale in Shopify with
    ``active: True`` in Margvia — the store keeping a change the ledger says
    was undone, which is the hazard the reversal exists to close.
    """
    await draft_in_store(shopify_platform.store, "SKU-SHAMPOO", "p_shampoo")
    _, rolled = await execute_then_rollback(
        shopify_gateway,
        shopify_api,
        "update_product_status",
        {"sku": "SKU-SHAMPOO", "active": True},
    )

    assert rolled.status == "SUCCESS", rolled
    assert shopify_api.only_call("set_product_status") == {
        "product": {"id": PRODUCT_1, "status": "DRAFT"}
    }
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["active"] is False


# --- bundles ------------------------------------------------------------------------------------


async def test_created_bundle_rollback_switches_its_discount_off(
    shopify_gateway, shopify_platform, shopify_api
):
    _, rolled = await execute_then_rollback(
        shopify_gateway, shopify_api, "create_bundle", NEW_BUNDLE
    )

    assert rolled.status == "SUCCESS"
    assert shopify_api.only_call("set_discount_inactive") == {"id": SHOPIFY_DISCOUNT_GID}
    bundle = await shopify_platform.store.get("bundles", "bnd_new")
    assert bundle["status"] == "paused"


async def test_paused_bundle_rollback_switches_its_discount_back_on(
    shopify_gateway, shopify_platform, shopify_api
):
    _, rolled = await execute_then_rollback(
        shopify_gateway, shopify_api, "pause_bundle", {"bundle_id": "bnd_shop"}
    )

    assert rolled.status == "SUCCESS"
    assert shopify_api.only_call("set_discount_active") == {"id": SHOPIFY_DISCOUNT_GID}
    bundle = await shopify_platform.store.get("bundles", "bnd_shop")
    assert bundle["status"] == "active"


async def test_member_swap_rollback_moves_the_discount_back_to_the_previous_member(
    shopify_gateway, shopify_platform, shopify_api
):
    """Whatever the forward swap wrote, the rollback projects the restored members."""
    await stock_soap(shopify_platform.store)
    _, rolled = await execute_then_rollback(
        shopify_gateway, shopify_api, "replace_bundle_product", MEMBER_SWAP
    )

    assert rolled.status == "SUCCESS"
    variables = shopify_api.only_call("update_bxgy_discount")
    assert variables["id"] == SHOPIFY_DISCOUNT_GID
    discount = variables["discount"]
    # the shampoo stays on the buy side; the get side returns to the conditioner
    assert "items" not in discount["customerBuys"]
    assert discount["customerGets"]["items"]["products"] == {
        "productsToAdd": [PRODUCT_2],
        "productsToRemove": [PRODUCT_3],
    }
    # 15.00 + 14.00 * 0.9 = 27.60 bought separately; 25.00 is 9.42% off that
    effect = discount["customerGets"]["value"]["discountOnQuantity"]["effect"]
    assert effect["percentage"] == 0.0942
    bundle = await shopify_platform.store.get("bundles", "bnd_shop")
    assert bundle["product_skus"] == ["SKU-SHAMPOO", "SKU-COND"]


# --- storefront ---------------------------------------------------------------------------------


async def test_reorder_rollback_leads_with_the_previous_featured_products(
    shopify_gateway, shopify_platform, shopify_api
):
    _, rolled = await execute_then_rollback(
        shopify_gateway,
        shopify_api,
        "reorder_storefront",
        {"featured_ids": ["p_conditioner", "p_shampoo"]},
    )

    assert rolled.status == "SUCCESS"
    assert shopify_api.only_call("set_product_collections")["product"] == {
        "id": PRODUCT_1,
        "collectionsToJoin": [COLLECTION_GID],
    }
    assert shopify_api.only_call("reorder_collection_products") == {
        "id": COLLECTION_GID,
        "moves": [{"id": PRODUCT_1, "newPosition": "0"}],
    }
    storefront = (await shopify_platform.store.get("stores", STORE_ID))["storefront"]
    assert storefront["featured_ids"] == ["p_shampoo"]


async def test_hero_rollback_leads_with_the_previous_hero(
    shopify_gateway, shopify_platform, shopify_api
):
    _, rolled = await execute_then_rollback(
        shopify_gateway, shopify_api, "set_featured_product", {"product_id": "p_conditioner"}
    )

    assert rolled.status == "SUCCESS"
    assert shopify_api.only_call("reorder_collection_products")["moves"] == [
        {"id": PRODUCT_1, "newPosition": "0"}
    ]
    storefront = (await shopify_platform.store.get("stores", STORE_ID))["storefront"]
    assert storefront["featured_product_id"] == "p_shampoo"


async def test_threshold_rollback_points_the_discount_at_the_previous_subtotal(
    shopify_gateway, shopify_platform, shopify_api
):
    shopify_api.discounts_by_title["Margvia free shipping"] = SHOPIFY_DISCOUNT_GID
    _, rolled = await execute_then_rollback(
        shopify_gateway, shopify_api, "update_free_shipping_threshold", {"threshold": 75.0}
    )

    assert rolled.status == "SUCCESS"
    variables = shopify_api.only_call("update_free_shipping_discount")
    assert variables["id"] == SHOPIFY_DISCOUNT_GID
    subtotal = variables["discount"]["minimumRequirement"]["subtotal"]
    assert subtotal == {"greaterThanOrEqualToSubtotal": "50.00"}
    assert variables["discount"]["startsAt"].endswith("Z")
    storefront = (await shopify_platform.store.get("stores", STORE_ID))["storefront"]
    assert storefront["free_shipping_threshold"] == 50.0


async def test_threshold_rollback_switches_off_the_discount_the_action_created(
    shopify_gateway, shopify_platform, shopify_api
):
    """A store that carried no threshold had no discount: the created one is turned off."""
    await clear_threshold(shopify_platform.store)
    req, rolled = await execute_then_rollback(
        shopify_gateway, shopify_api, "update_free_shipping_threshold", {"threshold": 75.0}
    )

    forward = await shopify_platform.store.get("actions", req.action_id)
    assert forward["constraint_evaluation"]["shopify"]["operations"] == [
        "create_free_shipping_discount"
    ]
    assert rolled.status == "SUCCESS"
    assert shopify_api.only_call("set_discount_inactive") == {"id": SHOPIFY_DISCOUNT_GID}
    receipt = rolled.after_state["shopify"]
    assert receipt["skipped"] == []
    [reversed_receipt] = receipt["reversed"]
    assert reversed_receipt["operations"] == ["set_discount_inactive"]
    assert reversed_receipt["external_ids"] == {"discount": SHOPIFY_DISCOUNT_GID}
    storefront = (await shopify_platform.store.get("stores", STORE_ID))["storefront"]
    assert storefront["free_shipping_threshold"] is None


async def test_checkout_message_rollback_rewrites_the_previous_copy(
    shopify_gateway, shopify_platform, shopify_api
):
    _, rolled = await execute_then_rollback(
        shopify_gateway,
        shopify_api,
        "update_checkout_message",
        {"template_id": "reassurance", "message": "We ship today"},
    )

    assert rolled.status == "SUCCESS"
    [metafield] = shopify_api.only_call("set_shop_metafield")["metafields"]
    assert metafield["ownerId"] == "gid://shopify/Shop/1"
    assert metafield["key"] == "checkout_message"
    assert metafield["value"] == ""  # the store carried no copy before
    storefront = (await shopify_platform.store.get("stores", STORE_ID))["storefront"]
    assert storefront["checkout_message"] == ""


async def test_checkout_message_rollback_rewrites_the_copy_the_store_carried(
    shopify_gateway, shopify_platform, shopify_api
):
    """The store carried copy before: the rollback writes THAT back, not the empty default.

    "" is the seed's value and what a projection that ignored the restored
    document would send, so restoring it proves nothing; only copy the
    store carried tells the restored document from the default.
    """
    await set_checkout_copy(shopify_platform.store, "Old copy")
    _, rolled = await execute_then_rollback(
        shopify_gateway,
        shopify_api,
        "update_checkout_message",
        {"template_id": "reassurance", "message": "We ship today"},
    )

    assert rolled.status == "SUCCESS"
    [metafield] = shopify_api.only_call("set_shop_metafield")["metafields"]
    assert metafield["key"] == "checkout_message"
    assert metafield["value"] == "Old copy"
    storefront = (await shopify_platform.store.get("stores", STORE_ID))["storefront"]
    assert storefront["checkout_message"] == "Old copy"


# --- campaigns ----------------------------------------------------------------------------------


async def test_created_campaign_rollback_pauses_the_activity(
    shopify_gateway, shopify_platform, shopify_api
):
    _, rolled = await execute_then_rollback(
        shopify_gateway, shopify_api, "create_campaign", NEW_CAMPAIGN
    )

    assert rolled.status == "SUCCESS"
    activity = shopify_api.only_call("upsert_marketing_activity")["input"]
    assert activity["remoteId"] == "cmp_new"
    assert activity["status"] == "PAUSED"
    assert activity["budget"]["total"]["amount"] == "20.00"
    campaign = await shopify_platform.store.get("campaigns", "cmp_new")
    assert campaign["status"] == "paused"


async def test_paused_campaign_rollback_reactivates_the_activity(
    shopify_gateway, shopify_platform, shopify_api
):
    _, rolled = await execute_then_rollback(
        shopify_gateway, shopify_api, "pause_campaign", {"campaign_id": "cmp_shop"}
    )

    assert rolled.status == "SUCCESS"
    activity = shopify_api.only_call("upsert_marketing_activity")["input"]
    assert activity["remoteId"] == "cmp_shop"
    assert activity["title"] == "Loyalty push"
    assert activity["status"] == "ACTIVE"
    assert activity["budget"]["total"]["amount"] == "25.00"
    campaign = await shopify_platform.store.get("campaigns", "cmp_shop")
    assert campaign["status"] == "active"


# --- inventory ----------------------------------------------------------------------------------


async def test_restock_rollback_withdraws_the_transfer_named_on_the_ledger(
    shopify_gateway, shopify_platform, shopify_api
):
    _, rolled = await execute_then_rollback(
        shopify_gateway, shopify_api, "request_restock", RESTOCK
    )

    assert rolled.status == "SUCCESS"
    assert shopify_api.only_call("delete_inventory_transfer") == {"id": SHOPIFY_TRANSFER_GID}
    inventory = await shopify_platform.store.get("inventory", "SKU-SHAMPOO")
    assert inventory["inbound"] == []


# --- the projection emits nothing ---------------------------------------------------------------


async def test_pausing_a_bundle_without_a_store_discount_rolls_back_locally_and_says_so(
    shopify_gateway, shopify_platform, shopify_api
):
    """A bundle created before Margvia held the store has no discount to switch back on.

    The projection finds no id, so it makes no call; the local restore
    proceeds and the receipt says why the store was not touched — the store
    never held that object.
    """
    _, rolled = await execute_then_rollback(
        shopify_gateway, shopify_api, "pause_bundle", {"bundle_id": "bnd_hairduo"}
    )

    assert rolled.status == "SUCCESS"
    assert shopify_api.calls == []
    assert rolled.after_state["shopify"] == {
        "reversed": [],
        "skipped": [
            "bundle bnd_hairduo carries no store discount; nothing to reverse in the store"
        ],
    }
    bundle = await shopify_platform.store.get("bundles", "bnd_hairduo")
    assert bundle["status"] == "active"


async def test_hero_rollback_to_no_hero_leaves_the_collection_and_says_so(
    shopify_gateway, shopify_platform, shopify_api
):
    """A storefront that named no hero has no lead to restore; the collection keeps its order."""
    await clear_hero(shopify_platform.store)
    _, rolled = await execute_then_rollback(
        shopify_gateway, shopify_api, "set_featured_product", {"product_id": "p_conditioner"}
    )

    assert rolled.status == "SUCCESS"
    assert shopify_api.calls == []
    assert rolled.after_state["shopify"] == {
        "reversed": [],
        "skipped": ["the restored storefront names no hero; the collection keeps its order"],
    }
    storefront = (await shopify_platform.store.get("stores", STORE_ID))["storefront"]
    assert storefront["featured_product_id"] is None


# --- the store refuses --------------------------------------------------------------------------


async def test_a_refused_reversal_leaves_the_document_as_the_action_left_it(
    shopify_gateway, shopify_platform, shopify_api
):
    """The store is reverted first, so a refusal costs nothing locally and can be retried."""
    req = make_request("update_product_price", PRICE_CHANGE)
    assert (await shopify_gateway.execute(req)).status == "SUCCESS"
    shopify_api.refuse_next_mutation = True

    rolled = await shopify_gateway.rollback_action(req.action_id, requested_by="test")

    assert rolled.status == "FAILED"
    assert rolled.error_code == "EXTERNAL_STORE_REJECTED"
    record = await shopify_platform.store.get("actions", rolled.action_id)
    assert record["constraint_evaluation"]["failed_check"] == "SHOPIFY_WRITE_REJECTED"
    assert "Access denied" in record["constraint_evaluation"]["message"]
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["price"] == 18.0
    # the merchant grants the scope and asks again: a failed rollback does not block a retry
    retried = await shopify_gateway.rollback_action(req.action_id, requested_by="test")
    assert retried.status == "SUCCESS"
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0


# --- the conflict window ------------------------------------------------------------------------


async def test_a_conflict_after_the_reversal_is_compensated_by_reprojecting_the_document(
    shopify_gateway, shopify_platform, shopify_api
):
    """The store went back to 15.00; the document lost its race and still says 18.00.

    The current document is projected once more so the store agrees with it
    again, and the row records both writes.
    """
    req = make_request("update_product_price", PRICE_CHANGE)
    assert (await shopify_gateway.execute(req)).status == "SUCCESS"
    shopify_api.calls.clear()
    conflict_next_patch(shopify_platform.store, "products")

    rolled = await shopify_gateway.rollback_action(req.action_id, requested_by="test")

    assert rolled.status == "FAILED"
    assert rolled.error_code == "VERSION_CONFLICT"
    record = await shopify_platform.store.get("actions", rolled.action_id)
    evaluation = record["constraint_evaluation"]
    assert evaluation["failed_check"] == "RESOURCE_VERSION"
    [reversed_receipt] = evaluation["shopify"]["reversed"]
    assert reversed_receipt["operations"] == ["set_variant_price"]
    assert reversed_receipt["detail"]["price"] == 15.0
    [reprojected] = evaluation["shopify"]["reprojected"]
    assert reprojected["operations"] == ["set_variant_price"]
    assert reprojected["detail"]["price"] == 18.0
    prices = [
        variables["variants"][0]["price"]
        for name, variables in shopify_api.calls
        if name == "set_variant_price"
    ]
    assert prices == ["15.00", "18.00"]
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["price"] == 18.0


async def test_a_conflict_after_a_member_swap_reversal_moves_the_discount_forward_again(
    shopify_gateway, shopify_platform, shopify_api
):
    """The discount went back to the conditioner; the document lost its race and still names soap.

    The store now holds the members the reversal wrote, so the re-projection
    is a delta FROM those TO the document as it stands: the get side moves to
    the soap again. Projecting the re-read document against itself would send
    an empty delta and leave the store on the conditioner while the row
    claimed otherwise.
    """
    await stock_soap(shopify_platform.store)
    req = make_request("replace_bundle_product", MEMBER_SWAP)
    assert (await shopify_gateway.execute(req)).status == "SUCCESS"
    shopify_api.calls.clear()
    conflict_next_patch(shopify_platform.store, "bundles")

    rolled = await shopify_gateway.rollback_action(req.action_id, requested_by="test")

    assert rolled.status == "FAILED"
    assert rolled.error_code == "VERSION_CONFLICT"
    record = await shopify_platform.store.get("actions", rolled.action_id)
    shopify = record["constraint_evaluation"]["shopify"]
    [reversed_receipt] = shopify["reversed"]
    assert reversed_receipt["detail"]["skus"] == ["SKU-SHAMPOO", "SKU-COND"]
    [reprojected] = shopify["reprojected"]
    assert reprojected["operations"] == ["update_bxgy_discount"]
    assert reprojected["detail"]["skus"] == ["SKU-SHAMPOO", "SKU-SOAP"]
    back, forward = [
        variables["discount"]
        for name, variables in shopify_api.calls
        if name == "update_bxgy_discount"
    ]
    assert back["customerGets"]["items"]["products"] == {
        "productsToAdd": [PRODUCT_2],
        "productsToRemove": [PRODUCT_3],
    }
    assert "items" not in forward["customerBuys"]  # the shampoo stays on the buy side
    assert forward["customerGets"]["items"]["products"] == {
        "productsToAdd": [PRODUCT_3],
        "productsToRemove": [PRODUCT_2],
    }
    # 15.00 + 6.00 = 21.00 bought separately; a 25.00 bundle saves nothing
    effect = forward["customerGets"]["value"]["discountOnQuantity"]["effect"]
    assert effect["percentage"] == 0.0
    bundle = await shopify_platform.store.get("bundles", "bnd_shop")
    assert bundle["product_skus"] == ["SKU-SHAMPOO", "SKU-SOAP"]


async def test_a_conflict_after_a_withdrawn_transfer_records_the_divergence(
    shopify_gateway, shopify_platform, shopify_api
):
    """A deleted transfer has no identity to recreate; the row says so instead."""
    req = make_request("request_restock", RESTOCK)
    assert (await shopify_gateway.execute(req)).status == "SUCCESS"
    shopify_api.calls.clear()
    conflict_next_patch(shopify_platform.store, "inventory")

    rolled = await shopify_gateway.rollback_action(req.action_id, requested_by="test")

    assert rolled.status == "FAILED"
    assert rolled.error_code == "VERSION_CONFLICT"
    record = await shopify_platform.store.get("actions", rolled.action_id)
    shopify = record["constraint_evaluation"]["shopify"]
    [reversed_receipt] = shopify["reversed"]
    assert reversed_receipt["operations"] == ["delete_inventory_transfer"]
    assert shopify["reprojected"] == {
        "skipped": "a deleted transfer cannot be recreated under its original identity"
    }
    assert [name for name, _ in shopify_api.calls] == ["delete_inventory_transfer"]
    inventory = await shopify_platform.store.get("inventory", "SKU-SHAMPOO")
    assert [lot["quantity"] for lot in inventory["inbound"]] == [20]


async def test_a_redelivered_restock_rollback_skips_the_transfer_the_first_attempt_withdrew(
    shopify_gateway, shopify_platform, shopify_api
):
    """The first attempt deleted the transfer and lost its race; the second must not delete it again.

    A FAILED row does not block the redelivery (the verifier's or the
    merchant's next request), and the store refuses a second delete of the
    same id — so a redelivery that re-projected the delete would fail
    ``EXTERNAL_STORE_REJECTED`` every time, with the local lot never removed
    and no sync to reconcile it (the catalog sync copies ``inbound`` from the
    local document). The receipt on the failed row is the record that the
    transfer is gone.
    """
    req = make_request("request_restock", RESTOCK)
    assert (await shopify_gateway.execute(req)).status == "SUCCESS"
    conflict_next_patch(shopify_platform.store, "inventory")
    first = await shopify_gateway.rollback_action(req.action_id, requested_by="test")
    assert (first.status, first.error_code) == ("FAILED", "VERSION_CONFLICT")
    shopify_api.calls.clear()

    second = await shopify_gateway.rollback_action(req.action_id, requested_by="test")

    assert second.status == "SUCCESS", second
    assert shopify_api.calls == []
    assert second.after_state["shopify"] == {
        "reversed": [],
        "skipped": [
            f"transfer {SHOPIFY_TRANSFER_GID} was already withdrawn by rollback "
            f"{first.action_id}, which lost its version race after the store was "
            "reverted; nothing left to delete"
        ],
    }
    inventory = await shopify_platform.store.get("inventory", "SKU-SHAMPOO")
    assert inventory["inbound"] == []


# --- legacy rows --------------------------------------------------------------------------------


async def test_a_legacy_row_with_frozen_inverses_still_rolls_back(
    shopify_gateway, shopify_platform, shopify_api, monkeypatch
):
    """Rows written before the projection existed replay their inverses, newest change first."""
    req = make_request("update_product_price", PRICE_CHANGE)
    assert (await shopify_gateway.execute(req)).status == "SUCCESS"
    row = await shopify_platform.store.get("actions", req.action_id)
    legacy_payload = {
        "kind": "restore_state",
        "operations": row["rollback_payload"]["operations"],
        "note": "restore price of SKU-SHAMPOO to 15.0",
        "store_inverses": [
            {
                "method": "set_price",
                "kwargs": {"sku": "SKU-SHAMPOO", "list_price": 15.0, "discount_pct": 0.0},
            },
            {"method": "set_product_active", "kwargs": {"sku": "SKU-SHAMPOO", "active": True}},
        ],
    }
    await shopify_platform.store.patch(
        "actions", req.action_id, {"rollback_payload": legacy_payload}
    )
    monkeypatch.delitem(reversal.STORE_REVERSALS, "update_product_price")
    shopify_api.calls.clear()

    rolled = await shopify_gateway.rollback_action(req.action_id, requested_by="test")

    assert rolled.status == "SUCCESS"
    assert [name for name, _ in shopify_api.calls] == ["set_product_status", "set_variant_price"]
    [variant] = shopify_api.only_call("set_variant_price")["variants"]
    assert variant["price"] == "15.00"
    receipt = rolled.after_state["shopify"]
    assert [r["operations"] for r in receipt["reversed"]] == [
        ["set_product_status"],
        ["set_variant_price"],
    ]
    assert receipt["skipped"] == []
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0


async def test_a_legacy_row_naming_a_method_outside_the_closed_set_is_refused_before_any_call(
    shopify_gateway, shopify_platform, shopify_api, monkeypatch
):
    """``store_inverses`` is ledger data replayed without review: the closed set is enforced.

    ``link`` is a real writer coroutine, so resolving names by attribute would
    call it. It comes LAST in replay order here: a check made call by call
    would have priced the product before refusing, and the store must not
    move at all under a row the executor refuses.
    """
    req = make_request("update_product_price", PRICE_CHANGE)
    assert (await shopify_gateway.execute(req)).status == "SUCCESS"
    row = await shopify_platform.store.get("actions", req.action_id)
    legacy_payload = {
        "kind": "restore_state",
        "operations": row["rollback_payload"]["operations"],
        "note": "restore price of SKU-SHAMPOO to 15.0",
        "store_inverses": [
            {"method": "link", "kwargs": {"sku": "SKU-SHAMPOO"}},
            {
                "method": "set_price",
                "kwargs": {"sku": "SKU-SHAMPOO", "list_price": 15.0, "discount_pct": 0.0},
            },
        ],
    }
    await shopify_platform.store.patch(
        "actions", req.action_id, {"rollback_payload": legacy_payload}
    )
    monkeypatch.delitem(reversal.STORE_REVERSALS, "update_product_price")
    shopify_api.calls.clear()

    rolled = await shopify_gateway.rollback_action(req.action_id, requested_by="test")

    assert rolled.status == "FAILED"
    assert rolled.error_code == "PRECONDITION_FAILED"
    record = await shopify_platform.store.get("actions", rolled.action_id)
    assert record["constraint_evaluation"]["failed_check"] == "ROLLBACK_STORE_INVERSE"
    assert record["constraint_evaluation"]["observed"] == {"methods": ["link"]}
    assert shopify_api.calls == []
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["price"] == 18.0


async def test_a_legacy_row_that_loses_the_race_records_that_it_cannot_be_reprojected(
    shopify_gateway, shopify_platform, shopify_api, monkeypatch, caplog
):
    """Frozen inverses have no projection to run again: the row says so, and does not stack-trace."""
    req = make_request("update_product_price", PRICE_CHANGE)
    assert (await shopify_gateway.execute(req)).status == "SUCCESS"
    row = await shopify_platform.store.get("actions", req.action_id)
    legacy_payload = {
        "kind": "restore_state",
        "operations": row["rollback_payload"]["operations"],
        "note": "restore price of SKU-SHAMPOO to 15.0",
        "store_inverses": [
            {
                "method": "set_price",
                "kwargs": {"sku": "SKU-SHAMPOO", "list_price": 15.0, "discount_pct": 0.0},
            },
        ],
    }
    await shopify_platform.store.patch(
        "actions", req.action_id, {"rollback_payload": legacy_payload}
    )
    monkeypatch.delitem(reversal.STORE_REVERSALS, "update_product_price")
    shopify_api.calls.clear()
    conflict_next_patch(shopify_platform.store, "products")

    with caplog.at_level("ERROR", logger="margvia_tools.executor"):
        rolled = await shopify_gateway.rollback_action(req.action_id, requested_by="test")

    assert rolled.status == "FAILED"
    assert rolled.error_code == "VERSION_CONFLICT"
    record = await shopify_platform.store.get("actions", rolled.action_id)
    shopify = record["constraint_evaluation"]["shopify"]
    [reversed_receipt] = shopify["reversed"]
    assert reversed_receipt["operations"] == ["set_variant_price"]
    assert reversed_receipt["detail"]["price"] == 15.0
    assert shopify["reprojected"] == {
        "skipped": "a row written before the projection existed carries frozen inverses only; "
        "nothing can be re-projected"
    }
    assert [name for name, _ in shopify_api.calls] == ["set_variant_price"]
    assert caplog.records == []
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["price"] == 18.0


# --- flag off -----------------------------------------------------------------------------------

FLAG_OFF_CASES = [
    ("update_product_price", PRICE_CHANGE, None),
    ("update_product_discount", {"sku": "SKU-COND", "discount_pct": 0.3}, None),
    ("update_product_status", {"sku": "SKU-SHAMPOO", "active": False}, None),
    ("create_bundle", NEW_BUNDLE, None),
    ("pause_bundle", {"bundle_id": "bnd_shop"}, None),
    ("replace_bundle_product", MEMBER_SWAP, stock_soap),
    ("reorder_storefront", {"featured_ids": ["p_conditioner", "p_shampoo"]}, None),
    ("set_featured_product", {"product_id": "p_conditioner"}, None),
    ("update_free_shipping_threshold", {"threshold": 75.0}, None),
    ("update_free_shipping_threshold", {"threshold": 75.0}, clear_threshold),
    (
        "update_checkout_message",
        {"template_id": "reassurance", "message": "We ship today"},
        None,
    ),
    ("create_campaign", NEW_CAMPAIGN, None),
    ("pause_campaign", {"campaign_id": "cmp_shop"}, None),
    ("request_restock", RESTOCK, None),
]


@pytest.mark.parametrize(
    ("tool", "params", "setup"),
    FLAG_OFF_CASES,
    ids=[f"{tool}-{setup.__name__}" if setup else tool for tool, _, setup in FLAG_OFF_CASES],
)
async def test_flag_off_rollback_never_touches_the_store(
    platform, shopify_api, tool, params, setup
):
    """With the flag off a connection is never used, even when one is attached.

    Byte-identity with the simulated suite: no projection runs, no receipt is
    written, and no ``shopify`` key appears on either ledger row.
    """
    gateway = ToolGateway(platform, PRODUCER_VERSION, shopify_api)
    if setup is not None:
        await setup(platform.store)
    req = make_request(tool, params)
    executed = await gateway.execute(req)
    assert executed.status == "SUCCESS", executed

    rolled = await gateway.rollback_action(req.action_id, requested_by="test")

    assert rolled.status == "SUCCESS"
    assert shopify_api.calls == []
    assert shopify_api.reads == []
    assert "shopify" not in rolled.after_state
    for action_id in (req.action_id, rolled.action_id):
        record = await platform.store.get("actions", action_id)
        assert "shopify" not in record["constraint_evaluation"]
        assert "shopify" not in record["after_state"]


async def test_a_conflict_after_creating_the_discount_switches_it_off_again(
    shopify_gateway, shopify_platform, shopify_api
):
    """The forward path's conflict window makes the same reversal a rollback
    would: the discount this call created on a store that carried no threshold
    is switched off when the local commit loses a version race, so a failed
    action never leaves a live free-shipping offer behind it."""
    await clear_threshold(shopify_platform.store)
    req = make_request(
        "update_free_shipping_threshold", {"threshold": 75.0}, expected_resource_version=999
    )
    result = await shopify_gateway.execute(req)

    assert result.status == "FAILED"
    assert result.error_code == "VERSION_CONFLICT"
    assert [name for name, _ in shopify_api.calls] == [
        "create_free_shipping_discount",
        "set_discount_inactive",
    ]
    assert shopify_api.calls[1][1] == {"id": SHOPIFY_DISCOUNT_GID}
    storefront = (await shopify_platform.store.get("stores", STORE_ID))["storefront"]
    assert storefront["free_shipping_threshold"] is None


async def test_a_failed_local_commit_undoes_the_store_write_whatever_the_failure(
    shopify_gateway, shopify_platform, shopify_api
):
    """A version conflict is not the only way the local commit can fail.

    On GCP the document store itself can refuse the write — a transient
    Firestore error, arriving as whatever the adapter raised. The store has
    already been written by then, so the undo must run for ANY failure:
    otherwise the ledger records ``FAILED`` while the shop keeps the new
    price, the one outcome the write order exists to prevent.
    """
    before = await shopify_platform.store.get("products", "p_shampoo")
    fail_next_put(shopify_platform.store, "products", RuntimeError("Firestore: UNAVAILABLE"))
    req = make_request("update_product_price", PRICE_CHANGE)

    result = await shopify_gateway.execute(req)

    assert result.status == "FAILED"
    assert result.error_code == "TOOL_EXECUTION_ERROR"
    record = await shopify_platform.store.get("actions", req.action_id)
    assert record["constraint_evaluation"] == {
        "failed_check": "UNEXPECTED_ERROR",
        "message": "RuntimeError: Firestore: UNAVAILABLE",
    }
    prices = [
        variables["variants"][0]["price"]
        for name, variables in shopify_api.calls
        if name == "set_variant_price"
    ]
    assert [name for name, _ in shopify_api.calls] == ["set_variant_price", "set_variant_price"]
    assert prices == ["18.00", "15.00"]  # the write, then its undo
    assert await shopify_platform.store.get("products", "p_shampoo") == before


async def test_a_failed_local_commit_switches_off_the_discount_it_created(
    shopify_gateway, shopify_platform, shopify_api
):
    """The same undo for a create: the discount a failed threshold change opened
    is switched off, not left live on the storefront behind a ``FAILED`` row."""
    await clear_threshold(shopify_platform.store)
    fail_next_put(shopify_platform.store, "stores", RuntimeError("Firestore: UNAVAILABLE"))
    req = make_request("update_free_shipping_threshold", {"threshold": 75.0})

    result = await shopify_gateway.execute(req)

    assert result.status == "FAILED"
    assert result.error_code == "TOOL_EXECUTION_ERROR"
    assert [name for name, _ in shopify_api.calls] == [
        "create_free_shipping_discount",
        "set_discount_inactive",
    ]
    assert shopify_api.calls[1][1] == {"id": SHOPIFY_DISCOUNT_GID}
    storefront = (await shopify_platform.store.get("stores", STORE_ID))["storefront"]
    assert storefront["free_shipping_threshold"] is None


# --- no store connection at rollback time -------------------------------------------------------


def disconnected_gateway(how: str, shopify_platform, shopify_api) -> ToolGateway:
    """A gateway over the same documents that cannot reach the store.

    Two ways that happens after an action reached the store: the service has
    not attached its connection yet (``commerce_api`` builds the gateway at
    import time and the client in its lifespan), or the flag was turned off.
    """
    if how == "writer not attached":
        return ToolGateway(shopify_platform, PRODUCER_VERSION)
    flag_off = Platform(
        settings=Settings(_env_file=None, store_id=STORE_ID),
        store=shopify_platform.store,
        bus=shopify_platform.bus,
        tasks=shopify_platform.tasks,
        clock=shopify_platform.clock,
    )
    return ToolGateway(flag_off, PRODUCER_VERSION, shopify_api)


@pytest.mark.parametrize("how", ["writer not attached", "flag turned off"])
async def test_a_rollback_without_a_store_connection_says_the_store_keeps_the_change(
    shopify_gateway, shopify_platform, shopify_api, how
):
    """The action reached the store; this rollback cannot. The row must say so.

    Restoring Margvia's document is still right — the merchant asked for the
    decision undone — but a plain ``SUCCESS`` would read as the store having
    been reverted too. The receipt names the divergence instead, the way a
    missing id does on a connected rollback.
    """
    req = make_request("update_product_price", PRICE_CHANGE)
    assert (await shopify_gateway.execute(req)).status == "SUCCESS"
    shopify_api.calls.clear()
    shopify_api.reads.clear()

    rolled = await disconnected_gateway(how, shopify_platform, shopify_api).rollback_action(
        req.action_id, requested_by="test"
    )

    assert rolled.status == "SUCCESS", rolled
    assert rolled.after_state["shopify"] == {
        "reversed": [],
        "skipped": [NO_STORE_CONNECTION_SKIPPED],
    }
    record = await shopify_platform.store.get("actions", rolled.action_id)
    assert record["after_state"]["shopify"]["skipped"] == [NO_STORE_CONNECTION_SKIPPED]
    assert shopify_api.calls == []
    assert shopify_api.reads == []
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0


async def test_a_rollback_without_a_store_connection_stays_silent_when_the_store_was_never_written(
    shopify_gateway, shopify_platform, shopify_api
):
    """A receipt that applied nothing (no frontpage collection) leaves the store nothing to keep."""
    shopify_api.collection = None
    req = make_request("set_featured_product", {"product_id": "p_conditioner"})
    assert (await shopify_gateway.execute(req)).status == "SUCCESS"

    rolled = await ToolGateway(shopify_platform, PRODUCER_VERSION).rollback_action(
        req.action_id, requested_by="test"
    )

    assert rolled.status == "SUCCESS", rolled
    assert "shopify" not in rolled.after_state
    storefront = (await shopify_platform.store.get("stores", STORE_ID))["storefront"]
    assert storefront["featured_product_id"] == "p_shampoo"


async def test_status_rollback_refuses_when_a_sibling_variant_appeared_since(
    shopify_gateway, shopify_platform, shopify_api
):
    """The pause went through a single-variant product; the merchant then added
    a variant and a sync linked it. Reversing the status would publish the
    whole product — the sibling with it — so the rollback refuses before any
    store call, the way the forward path refuses, and the ledger says why."""
    req = make_request("update_product_status", {"sku": "SKU-SHAMPOO", "active": False})
    executed = await shopify_gateway.execute(req)
    assert executed.status == "SUCCESS", executed
    shopify_api.calls.clear()
    link = await shopify_platform.store.get("shopify_links", "SKU-SHAMPOO")
    await shopify_platform.store.put(
        "shopify_links",
        "SKU-SHAMPOO-XL",
        {
            **{key: value for key, value in link.items() if not key.startswith("_")},
            "sku": "SKU-SHAMPOO-XL",
            "variant_gid": "gid://shopify/ProductVariant/99",
            "inventory_item_gid": "gid://shopify/InventoryItem/99",
            "active": True,
        },
    )

    rolled = await shopify_gateway.rollback_action(req.action_id, requested_by="test")

    assert rolled.status == "FAILED", rolled
    assert rolled.error_code == "PRECONDITION_FAILED"
    record = await shopify_platform.store.get("actions", rolled.action_id)
    assert record["constraint_evaluation"]["failed_check"] == "SINGLE_VARIANT_PRODUCT"
    assert record["constraint_evaluation"]["observed"]["sibling_skus"] == ["SKU-SHAMPOO-XL"]
    assert shopify_api.calls == []
    # The pause stands, in Margvia as in the store: nothing was half-undone.
    assert (await shopify_platform.store.get("products", "p_shampoo"))["active"] is False


async def test_a_failed_undo_leaves_its_trace_on_the_failed_row(
    shopify_gateway, shopify_platform, shopify_api, monkeypatch
):
    """The local commit fails, the store write is undone — and the undo fails
    too (the same outage, a 429 that outlived the retry). The row is FAILED
    over a store that keeps the change: the ledger must say so, the way the
    rollback path records a store that moved (``StoreReversedConflict``),
    instead of leaving the divergence in a log line."""
    fail_next_put(shopify_platform.store, "products", RuntimeError("Firestore: UNAVAILABLE"))
    writer = shopify_gateway._shopify
    original = writer.set_price
    attempts = 0

    async def flaky_set_price(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 2:  # the undo
            raise ShopifyWriteError("set_variant_price", "429 outlived the retry")
        return await original(*args, **kwargs)

    monkeypatch.setattr(writer, "set_price", flaky_set_price)
    req = make_request("update_product_price", PRICE_CHANGE)

    result = await shopify_gateway.execute(req)

    assert result.status == "FAILED"
    assert result.error_code == "TOOL_EXECUTION_ERROR"
    assert attempts == 2
    record = await shopify_platform.store.get("actions", req.action_id)
    evaluation = record["constraint_evaluation"]
    assert evaluation["message"] == "RuntimeError: Firestore: UNAVAILABLE"
    assert evaluation["shopify"] == {
        "store_keeps_the_change": True,
        "undo_failed": (
            "ShopifyWriteError: shopify operation 'set_variant_price' failed: "
            "429 outlived the retry"
        ),
    }
    # The forward write stands in the store, the document did not move.
    assert [name for name, _ in shopify_api.calls] == ["set_variant_price"]
    assert (await shopify_platform.store.get("products", "p_shampoo"))["price"] == 15.0


async def test_a_failed_read_back_after_the_commit_never_fails_the_call(
    shopify_gateway, shopify_platform, shopify_api
):
    """The store was written and the local commit landed; then the read-back
    of the committed document fails (a transient store error). The change is
    applied everywhere, so the call is a SUCCESS with a rollback payload —
    a FAILED row here would be a lie over a live change that nothing could
    then reverse through the gateway (a redelivery re-executes and fails on
    the precondition; rollback_action refuses a row that is not SUCCESS)."""
    # update_product_price finds the product by query, so the first get of
    # "products" is the read-back that follows the commit.
    fail_next_get(shopify_platform.store, "products", RuntimeError("Firestore: UNAVAILABLE"))
    req = make_request("update_product_price", PRICE_CHANGE)

    result = await shopify_gateway.execute(req)

    assert result.status == "SUCCESS", result
    assert result.after_state["price"] == PRICE_CHANGE["new_price"]
    assert result.after_state["_version"] == result.resource_version
    record = await shopify_platform.store.get("actions", req.action_id)
    assert record["status"] == "SUCCESS"
    assert record["rollback_payload"]["operations"]
    assert (await shopify_platform.store.get("products", "p_shampoo"))["price"] == (
        PRICE_CHANGE["new_price"]
    )
    assert [name for name, _ in shopify_api.calls] == ["set_variant_price"]
