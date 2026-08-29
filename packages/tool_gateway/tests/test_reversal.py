"""project_store_state: the store call a rollback makes is a projection of the restored document."""

import inspect
import re

import pytest
from margvia_tools import compensation
from margvia_tools.bundle_pricing import MAX_DISCOUNT_PCT, bundle_depth
from margvia_tools.compensation import INVERTIBLE_IN_STORE, build_rollback_payload
from margvia_tools.shopify import reversal
from margvia_tools.shopify.reversal import (
    NO_STORE_REVERSAL,
    STORE_REVERSALS,
    Projection,
    StoreCall,
    project_store_state,
)
from margvia_tools.shopify.writer import ShopifyWriter

SHAMPOO = {
    "product_id": "p_shampoo",
    "sku": "SKU-SHAMPOO",
    "price": 15.0,
    "discount_pct": 0.0,
    "active": True,
}
COND = {
    "product_id": "p_conditioner",
    "sku": "SKU-COND",
    "price": 14.0,
    "discount_pct": 0.10,
    "active": True,
}
SOAP = {
    "product_id": "p_soap",
    "sku": "SKU-SOAP",
    "price": 6.0,
    "discount_pct": 0.0,
    "active": True,
}
CATALOG = {p["product_id"]: p for p in (SHAMPOO, COND, SOAP)}
NOW = "2026-08-28T12:00:00Z"
DISCOUNT_GID = "gid://shopify/DiscountAutomaticNode/1"


# --- bundle_depth -------------------------------------------------------------------------------


def test_bundle_depth_is_the_saving_against_effective_member_prices():
    # 15.00 + 14.00 * 0.9 = 27.60; a 24.00 bundle is 13.04% off that
    assert bundle_depth([SHAMPOO, COND], 24.0) == 0.1304


def test_bundle_depth_is_zero_when_the_bundle_saves_nothing():
    assert bundle_depth([SHAMPOO, COND], 30.0) == 0.0
    assert bundle_depth([], 10.0) == 0.0


def test_bundle_depth_never_gives_a_member_away():
    assert bundle_depth([SHAMPOO, COND], 0.001) == MAX_DISCOUNT_PCT


# --- the registry -------------------------------------------------------------------------------


def test_registry_covers_the_thirteen_reversible_tools():
    assert set(STORE_REVERSALS) == {
        "update_product_price",
        "update_product_discount",
        "update_product_status",
        "create_bundle",
        "pause_bundle",
        "replace_bundle_product",
        "reorder_storefront",
        "set_featured_product",
        "update_free_shipping_threshold",
        "update_checkout_message",
        "create_campaign",
        "pause_campaign",
        "request_restock",
    }
    assert NO_STORE_REVERSAL == frozenset()


def test_unknown_tool_raises():
    with pytest.raises(KeyError):
        project_store_state("rollback_action", {}, {}, {}, CATALOG, NOW)


# --- products -----------------------------------------------------------------------------------


def restored_product(**changes):
    doc = {**SHAMPOO, "store_id": "demo_store", **changes}
    return {"products/p_shampoo": doc}


def test_price_rollback_writes_the_pair_from_the_restored_document():
    # The restored document carries a discount set by a LATER action; the
    # projection must send THAT discount, not the one frozen at execution time.
    projection = project_store_state(
        "update_product_price",
        restored_product(price=15.0, discount_pct=0.2),
        restored_product(price=18.0, discount_pct=0.2),
        {},
        CATALOG,
        NOW,
    )
    assert projection == Projection(
        calls=[
            StoreCall("set_price", {"sku": "SKU-SHAMPOO", "list_price": 15.0, "discount_pct": 0.2})
        ],
        skipped=[],
    )


def test_discount_rollback_writes_the_same_pair():
    projection = project_store_state(
        "update_product_discount",
        restored_product(discount_pct=0.0),
        restored_product(discount_pct=0.3),
        {},
        CATALOG,
        NOW,
    )
    assert projection.calls == [
        StoreCall("set_price", {"sku": "SKU-SHAMPOO", "list_price": 15.0, "discount_pct": 0.0})
    ]


def test_status_rollback_writes_only_the_status():
    projection = project_store_state(
        "update_product_status",
        restored_product(active=True),
        restored_product(active=False),
        {},
        CATALOG,
        NOW,
    )
    assert projection.calls == [
        StoreCall("set_product_active", {"sku": "SKU-SHAMPOO", "active": True})
    ]


def test_status_rollback_drafts_the_product_again():
    # The other direction: the tool also puts a drafted product back on sale,
    # and rolling THAT back must send the restored ``False``, not "on sale".
    projection = project_store_state(
        "update_product_status",
        restored_product(active=False),
        restored_product(active=True),
        {},
        CATALOG,
        NOW,
    )
    assert projection.calls == [
        StoreCall("set_product_active", {"sku": "SKU-SHAMPOO", "active": False})
    ]


# --- bundles ------------------------------------------------------------------------------------


def bundle(**changes):
    return {
        "bundles/bnd_hairduo": {
            "bundle_id": "bnd_hairduo",
            "store_id": "demo_store",
            "name": "Hair Duo",
            "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
            "bundle_price": 24.0,
            "status": "active",
            "external_discount_id": DISCOUNT_GID,
            **changes,
        }
    }


def test_bundle_status_rollback_toggles_the_discount():
    projection = project_store_state(
        "pause_bundle", bundle(status="active"), bundle(status="paused"), {}, CATALOG, NOW
    )
    assert projection.calls == [
        StoreCall("set_discount_active", {"discount_gid": DISCOUNT_GID, "active": True})
    ]


def test_created_bundle_rollback_deactivates_the_discount_from_the_ledger_id():
    doc = bundle(status="paused")
    del doc["bundles/bnd_hairduo"]["external_discount_id"]
    projection = project_store_state(
        "create_bundle",
        doc,
        bundle(status="active"),
        {"discount": "gid://shopify/DiscountAutomaticNode/9"},
        CATALOG,
        NOW,
    )
    assert projection.calls == [
        StoreCall(
            "set_discount_active",
            {"discount_gid": "gid://shopify/DiscountAutomaticNode/9", "active": False},
        )
    ]


def test_bundle_without_a_discount_skips_with_a_reason():
    doc = bundle(status="active")
    del doc["bundles/bnd_hairduo"]["external_discount_id"]
    projection = project_store_state("pause_bundle", doc, bundle(status="paused"), {}, CATALOG, NOW)
    assert projection.calls == []
    assert projection.skipped == [
        "bundle bnd_hairduo carries no store discount; nothing to reverse in the store"
    ]


def test_member_swap_rollback_updates_both_sides_with_the_restored_depth():
    projection = project_store_state(
        "replace_bundle_product",
        bundle(product_skus=["SKU-SHAMPOO", "SKU-COND"]),
        bundle(product_skus=["SKU-SHAMPOO", "SKU-SOAP"]),
        {},
        CATALOG,
        NOW,
    )
    assert projection.calls == [
        StoreCall(
            "update_bundle_discount",
            {
                "discount_gid": DISCOUNT_GID,
                "skus_before": ["SKU-SHAMPOO", "SKU-SOAP"],
                "skus_after": ["SKU-SHAMPOO", "SKU-COND"],
                "discount_pct": bundle_depth([SHAMPOO, COND], 24.0),
            },
        )
    ]


# --- storefront ---------------------------------------------------------------------------------


def storefront(**changes):
    return {
        "stores/demo_store": {
            "store_id": "demo_store",
            "storefront": {
                "featured_ids": ["p_shampoo"],
                "product_order": ["p_shampoo", "p_conditioner", "p_soap"],
                "featured_product_id": "p_shampoo",
                "free_shipping_threshold": 50.0,
                "checkout_message": "",
                "checkout_message_template_id": None,
                **changes,
            },
        }
    }


def test_reorder_rollback_leads_with_the_restored_featured_skus():
    projection = project_store_state(
        "reorder_storefront",
        storefront(featured_ids=["p_conditioner", "p_shampoo"]),
        storefront(),
        {},
        CATALOG,
        NOW,
    )
    assert projection.calls == [
        StoreCall("reorder_featured", {"skus": ["SKU-COND", "SKU-SHAMPOO"]})
    ]


def test_reorder_rollback_ignores_ids_the_catalog_no_longer_carries():
    projection = project_store_state(
        "reorder_storefront",
        storefront(featured_ids=["p_gone", "p_soap"]),
        storefront(),
        {},
        CATALOG,
        NOW,
    )
    assert projection.calls == [StoreCall("reorder_featured", {"skus": ["SKU-SOAP"]})]


@pytest.mark.parametrize("featured_ids", [[], ["p_gone"]], ids=["empty", "all-gone"])
def test_reorder_rollback_with_nothing_to_lead_with_emits_nothing(featured_ids):
    """A storefront that led with nothing has no order to restore; switching
    the merchant's collection to MANUAL for an empty order would be a change
    the rollback never needed, so the skip is stated instead."""
    projection = project_store_state(
        "reorder_storefront", storefront(featured_ids=featured_ids), storefront(), {}, CATALOG, NOW
    )
    assert projection.calls == []
    assert projection.skipped == [
        "the restored storefront leads with nothing the catalog carries; "
        "the collection keeps its order"
    ]


def test_hero_rollback_to_none_emits_nothing():
    projection = project_store_state(
        "set_featured_product", storefront(featured_product_id=None), storefront(), {}, CATALOG, NOW
    )
    assert projection.calls == []
    assert projection.skipped == [
        "the restored storefront names no hero; the collection keeps its order"
    ]


def test_hero_rollback_leads_with_the_previous_hero():
    projection = project_store_state(
        "set_featured_product",
        storefront(featured_product_id="p_soap"),
        storefront(),
        {},
        CATALOG,
        NOW,
    )
    assert projection.calls == [StoreCall("reorder_featured", {"skus": ["SKU-SOAP"]})]


def test_threshold_rollback_points_the_discount_at_the_restored_subtotal():
    projection = project_store_state(
        "update_free_shipping_threshold",
        storefront(free_shipping_threshold=50.0),
        storefront(free_shipping_threshold=75.0),
        {},
        CATALOG,
        NOW,
    )
    assert projection.calls == [
        StoreCall("set_free_shipping_threshold", {"threshold": 50.0, "starts_at": NOW})
    ]


def test_threshold_rollback_to_none_deactivates_the_discount_the_action_created():
    projection = project_store_state(
        "update_free_shipping_threshold",
        storefront(free_shipping_threshold=None),
        storefront(free_shipping_threshold=75.0),
        {"discount": "gid://shopify/DiscountAutomaticNode/7"},
        CATALOG,
        NOW,
    )
    assert projection.calls == [
        StoreCall(
            "set_discount_active",
            {"discount_gid": "gid://shopify/DiscountAutomaticNode/7", "active": False},
        )
    ]


def test_checkout_message_rollback_rewrites_the_metafield():
    projection = project_store_state(
        "update_checkout_message",
        storefront(checkout_message=""),
        storefront(checkout_message="Free shipping over $75"),
        {},
        CATALOG,
        NOW,
    )
    assert projection.calls == [
        StoreCall("set_shop_metafield", {"key": "checkout_message", "value": ""})
    ]


def test_checkout_message_rollback_rewrites_the_copy_the_store_carried():
    # "" is also the seed default and what a projection that ignored the
    # restored document would send; only a non-empty restored copy tells the
    # two apart.
    projection = project_store_state(
        "update_checkout_message",
        storefront(checkout_message="Old copy"),
        storefront(checkout_message="Free shipping over $75"),
        {},
        CATALOG,
        NOW,
    )
    assert projection.calls == [
        StoreCall("set_shop_metafield", {"key": "checkout_message", "value": "Old copy"})
    ]


# --- campaigns ----------------------------------------------------------------------------------


def campaign(**changes):
    return {
        "campaigns/cmp_1": {
            "campaign_id": "cmp_1",
            "store_id": "demo_store",
            "name": "seg_loyal: 10% off p_shampoo",
            "status": "active",
            "offer": {"daily_budget": 25.0},
            **changes,
        }
    }


def test_campaign_rollback_upserts_the_restored_status_and_budget():
    projection = project_store_state(
        "create_campaign", campaign(status="paused"), campaign(), {}, CATALOG, NOW
    )
    assert projection.calls == [
        StoreCall(
            "upsert_campaign",
            {
                "campaign_id": "cmp_1",
                "title": "seg_loyal: 10% off p_shampoo",
                "active": False,
                "daily_budget": 25.0,
            },
        )
    ]


# --- inventory ----------------------------------------------------------------------------------


def test_restock_rollback_deletes_the_transfer_named_on_the_ledger():
    docs = {"inventory/SKU-SHAMPOO": {"sku": "SKU-SHAMPOO", "inbound": []}}
    projection = project_store_state(
        "request_restock",
        docs,
        docs,
        {"transfer": "gid://shopify/InventoryTransfer/3"},
        CATALOG,
        NOW,
    )
    assert projection.calls == [
        StoreCall("delete_transfer", {"transfer_gid": "gid://shopify/InventoryTransfer/3"})
    ]


def test_restock_rollback_without_a_transfer_id_skips_with_a_reason():
    docs = {"inventory/SKU-SHAMPOO": {"sku": "SKU-SHAMPOO", "inbound": []}}
    projection = project_store_state("request_restock", docs, docs, {}, CATALOG, NOW)
    assert projection.calls == []
    assert projection.skipped == [
        "no transfer id on the ledger row; the store holds no transfer to withdraw"
    ]


# --- the closed set -----------------------------------------------------------------------------


def test_no_tool_can_freeze_a_store_inverse_on_the_payload():
    """The truth lives in one place: the projection.

    ``build_rollback_payload`` takes no ``store_inverses`` and there is no
    ``store_inverse`` helper, so a payload can only name what to restore — a
    new tool that froze an inverse would be silently ignored whenever the
    projection covers it and replayed stale otherwise. Rows written before the
    projection existed still carry the field; only the executor reads it.
    """
    assert "store_inverses" not in inspect.signature(build_rollback_payload).parameters
    assert not hasattr(compensation, "store_inverse")


def test_every_method_a_projection_can_emit_is_invertible_in_store():
    # Read off the projection source rather than a list kept by hand: a
    # projection that starts emitting a tenth method must appear here, be a
    # member of the closed set the executor accepts, and be a writer coroutine
    # — otherwise the rollback would raise at the store step, after the
    # document restore was already computed.
    emitted = set(re.findall(r'StoreCall\(\s*"([a-z_]+)"', inspect.getsource(reversal)))
    assert emitted == {
        "set_price",
        "set_product_active",
        "set_discount_active",
        "update_bundle_discount",
        "reorder_featured",
        "set_free_shipping_threshold",
        "set_shop_metafield",
        "upsert_campaign",
        "delete_transfer",
    }
    assert emitted <= INVERTIBLE_IN_STORE
    for method in emitted:
        assert inspect.iscoroutinefunction(getattr(ShopifyWriter, method)), method
