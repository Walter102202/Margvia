"""ShopifyWriter: the two new operations, lookup-before-create, and the discount lookup.

The last two tests pin the contract of the ``RecordingShopify`` fake itself — the
states a later rollback test relies on (a store without a frontpage collection, a
store that refuses one mutation) must be answered the way the real Admin API would.
"""

import pytest
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_tools.shopify.operations import OPERATIONS, ShopifyWriteError
from margvia_tools.shopify.writer import ShopifyIdentityError, ShopifyWriter

from .conftest import (
    SHOPIFY_DISCOUNT_GID,
    SHOPIFY_TRANSFER_GID,
    STORE_ID,
    RecordingShopify,
    shopify_link_documents,
)

STARTS_AT = "2026-08-28T00:00:00Z"


async def make_writer(api: RecordingShopify) -> ShopifyWriter:
    store = InMemoryDocumentStore()
    for sku, doc in shopify_link_documents().items():
        await store.put("shopify_links", sku, doc)
    return ShopifyWriter(api, store, STORE_ID)


def test_the_two_operations_are_registered_with_write_scopes_and_inverses():
    assert OPERATIONS["update_bxgy_discount"].scope == "write_discounts"
    assert OPERATIONS["update_bxgy_discount"].inverse == "update_bxgy_discount"
    assert OPERATIONS["delete_inventory_transfer"].scope == "write_inventory_transfers"
    assert OPERATIONS["create_inventory_transfer"].inverse == "delete_inventory_transfer"
    assert len(OPERATIONS) == 19


async def test_update_bundle_discount_sends_deltas_for_both_sides():
    api = RecordingShopify()
    writer = await make_writer(api)
    # SHAMPOO stays on the buy side; the get side swaps COND -> SOAP
    receipt = await writer.update_bundle_discount(
        SHOPIFY_DISCOUNT_GID,
        skus_before=["SKU-SHAMPOO", "SKU-COND"],
        skus_after=["SKU-SHAMPOO", "SKU-SOAP"],
        discount_pct=0.25,
    )
    variables = api.only_call("update_bxgy_discount")
    assert variables["id"] == SHOPIFY_DISCOUNT_GID
    discount = variables["discount"]
    # nothing changed on the buy side, so Shopify is told nothing about it
    assert "items" not in discount["customerBuys"]
    assert discount["customerGets"]["items"]["products"] == {
        "productsToAdd": ["gid://shopify/Product/3"],
        "productsToRemove": ["gid://shopify/Product/2"],
    }
    assert discount["customerGets"]["value"]["discountOnQuantity"]["effect"]["percentage"] == 0.25
    assert receipt.operations == ["update_bxgy_discount"]
    assert receipt.external_ids == {"discount": SHOPIFY_DISCOUNT_GID}


async def test_update_bundle_discount_replacing_the_last_member_changes_both_sides():
    api = RecordingShopify()
    writer = await make_writer(api)
    # SOAP becomes the get-side member and COND moves to the buy side
    await writer.update_bundle_discount(
        SHOPIFY_DISCOUNT_GID,
        skus_before=["SKU-SHAMPOO", "SKU-COND"],
        skus_after=["SKU-COND", "SKU-SOAP"],
        discount_pct=0.1,
    )
    discount = api.only_call("update_bxgy_discount")["discount"]
    assert discount["customerBuys"]["items"]["products"] == {
        "productsToAdd": ["gid://shopify/Product/2"],
        "productsToRemove": ["gid://shopify/Product/1"],
    }
    assert discount["customerGets"]["items"]["products"] == {
        "productsToAdd": ["gid://shopify/Product/3"],
        "productsToRemove": ["gid://shopify/Product/2"],
    }


async def test_the_fake_refuses_a_second_delete_of_the_same_transfer():
    """The store holds no transfer under a deleted id, so a second delete is a refusal."""
    api = RecordingShopify()
    writer = await make_writer(api)
    await writer.delete_transfer(SHOPIFY_TRANSFER_GID)
    with pytest.raises(ShopifyWriteError, match="Transfer not found"):
        await writer.delete_transfer(SHOPIFY_TRANSFER_GID)
    assert [name for name, _ in api.calls] == [
        "delete_inventory_transfer",
        "delete_inventory_transfer",
    ]


async def test_delete_transfer_withdraws_the_draft():
    api = RecordingShopify()
    writer = await make_writer(api)
    receipt = await writer.delete_transfer(SHOPIFY_TRANSFER_GID)
    assert api.only_call("delete_inventory_transfer") == {"id": SHOPIFY_TRANSFER_GID}
    assert receipt.operations == ["delete_inventory_transfer"]
    assert receipt.external_ids == {"transfer": SHOPIFY_TRANSFER_GID}


async def test_create_bundle_discount_reuses_the_discount_that_already_carries_its_title():
    api = RecordingShopify()
    api.discounts_by_title["Margvia bundle bnd_new"] = "gid://shopify/DiscountAutomaticNode/42"
    writer = await make_writer(api)
    receipt = await writer.create_bundle_discount(
        "bnd_new", skus=["SKU-SHAMPOO", "SKU-COND"], discount_pct=0.13, starts_at=STARTS_AT
    )
    assert [name for name, _ in api.calls] == ["update_bxgy_discount"]
    variables = api.only_call("update_bxgy_discount")
    assert variables["id"] == "gid://shopify/DiscountAutomaticNode/42"
    # every member is offered to its side; Shopify ignores one already there
    assert variables["discount"]["customerBuys"]["items"]["products"] == {
        "productsToAdd": ["gid://shopify/Product/1"]
    }
    assert variables["discount"]["customerGets"]["items"]["products"] == {
        "productsToAdd": ["gid://shopify/Product/2"]
    }
    assert receipt.external_ids == {"discount": "gid://shopify/DiscountAutomaticNode/42"}
    assert receipt.detail["reused"] is True


async def test_create_bundle_discount_creates_when_none_carries_its_title():
    api = RecordingShopify()
    writer = await make_writer(api)
    receipt = await writer.create_bundle_discount(
        "bnd_new", skus=["SKU-SHAMPOO", "SKU-COND"], discount_pct=0.13, starts_at=STARTS_AT
    )
    assert [name for name, _ in api.calls] == ["create_bxgy_discount"]
    assert any("automaticDiscountNodes" in query for query, _ in api.reads)
    assert receipt.external_ids == {"discount": SHOPIFY_DISCOUNT_GID}
    assert "reused" not in receipt.detail


async def test_discount_lookup_matches_any_automatic_discount_type_across_pages():
    api = RecordingShopify()
    api.discounts_by_title["Margvia free shipping"] = "gid://shopify/DiscountAutomaticNode/5"
    api.pages_before_match = 2  # the fake answers two full pages of other titles first
    writer = await make_writer(api)
    found = await writer._find_automatic_discount("Margvia free shipping")
    assert found == "gid://shopify/DiscountAutomaticNode/5"
    lookups = [variables for query, variables in api.reads if "automaticDiscountNodes" in query]
    assert len(lookups) == 3
    assert lookups[0]["after"] is None
    assert lookups[1]["after"] is not None


async def test_discount_lookup_returns_none_when_the_pages_run_out():
    api = RecordingShopify()
    api.pages_before_match = 1
    writer = await make_writer(api)
    assert await writer._find_automatic_discount("Margvia free shipping") is None
    lookups = [variables for query, variables in api.reads if "automaticDiscountNodes" in query]
    assert len(lookups) == 2


async def test_reorder_featured_on_a_store_without_a_frontpage_collection_reports_it():
    api = RecordingShopify()
    api.collection = None  # the store has no frontpage collection to reorder
    writer = await make_writer(api)
    receipt = await writer.reorder_featured(["SKU-SHAMPOO"])
    assert receipt.applied is False
    assert receipt.detail == {"reason": "no frontpage collection"}
    assert api.calls == []


async def test_reorder_featured_resolves_every_link_before_it_mutates_anything():
    """A missing link must fail before the collection's sort order is switched.

    The sort switch to MANUAL is a one-way change to the merchant's own
    arrangement; made ahead of a link that then turns out to be missing, the
    executor reports nothing mutated while the store has already moved.
    """
    api = RecordingShopify()
    api.collection = ("gid://shopify/Collection/1", "BEST_SELLING")  # a switch is due
    writer = await make_writer(api)
    with pytest.raises(ShopifyIdentityError, match="SKU-NOPE"):
        await writer.reorder_featured(["SKU-SHAMPOO", "SKU-NOPE"])
    assert api.calls == []


async def test_reorder_featured_with_no_products_touches_nothing():
    """An empty order is no order. A rollback restoring a storefront that led
    with nothing must not switch the merchant's collection to MANUAL, nor
    record a membership write it never issued."""
    api = RecordingShopify()
    api.collection = ("gid://shopify/Collection/1", "BEST_SELLING")  # a switch would be due
    writer = await make_writer(api)
    receipt = await writer.reorder_featured([])
    assert receipt.applied is False
    assert receipt.operations == []
    assert receipt.detail == {"reason": "empty order"}
    assert api.calls == []


async def test_the_fake_refuses_exactly_one_mutation_when_asked():
    api = RecordingShopify()
    api.refuse_next_mutation = True  # a missing scope, once
    writer = await make_writer(api)
    with pytest.raises(ShopifyWriteError, match="Access denied"):
        await writer.delete_transfer(SHOPIFY_TRANSFER_GID)
    assert api.calls == []
    receipt = await writer.delete_transfer(SHOPIFY_TRANSFER_GID)
    assert receipt.applied is True
    assert [name for name, _ in api.calls] == ["delete_inventory_transfer"]


# --- a link the sync drafted ------------------------------------------------------------------


async def make_writer_with_drafted(api: RecordingShopify, sku: str) -> ShopifyWriter:
    """The catalog after a sync ran while ``sku`` was off sale: its link is inactive."""
    store = InMemoryDocumentStore()
    for link_sku, doc in shopify_link_documents().items():
        await store.put("shopify_links", link_sku, {**doc, "active": link_sku != sku})
    return ShopifyWriter(api, store, STORE_ID)


async def test_publishing_addresses_a_product_through_the_link_the_sync_drafted():
    api = RecordingShopify()
    writer = await make_writer_with_drafted(api, "SKU-SHAMPOO")
    receipt = await writer.set_product_active("SKU-SHAMPOO", active=True)
    assert api.only_call("set_product_status") == {
        "product": {"id": "gid://shopify/Product/1", "status": "ACTIVE"}
    }
    assert receipt.detail == {"status": "ACTIVE"}


async def test_taking_down_addresses_a_product_through_the_link_the_sync_drafted():
    """The rollback of a publish made through a drafted link drafts it again through that link.

    No sync runs between the publish and its rollback, so the link is still
    inactive when the product has to come down; a status write that required
    an active link here would leave the product on sale in the store.
    """
    api = RecordingShopify()
    writer = await make_writer_with_drafted(api, "SKU-SHAMPOO")
    receipt = await writer.set_product_active("SKU-SHAMPOO", active=False)
    assert api.only_call("set_product_status") == {
        "product": {"id": "gid://shopify/Product/1", "status": "DRAFT"}
    }
    assert receipt.detail == {"status": "DRAFT"}


async def test_every_other_write_still_needs_an_active_link():
    api = RecordingShopify()
    writer = await make_writer_with_drafted(api, "SKU-SHAMPOO")
    with pytest.raises(ShopifyIdentityError, match="no active Shopify link"):
        await writer.set_price("SKU-SHAMPOO", list_price=15.0, discount_pct=0.0)
    assert api.calls == []


async def test_publishing_prefers_the_active_link_when_the_store_holds_both():
    api = RecordingShopify()
    store = InMemoryDocumentStore()
    docs = shopify_link_documents()
    stale = {**docs["SKU-SHAMPOO"], "active": False, "product_gid": "gid://shopify/Product/9"}
    await store.put("shopify_links", "SKU-SHAMPOO:stale", stale)
    for sku, doc in docs.items():
        await store.put("shopify_links", sku, doc)
    writer = ShopifyWriter(api, store, STORE_ID)
    await writer.set_product_active("SKU-SHAMPOO", active=True)
    assert api.only_call("set_product_status")["product"]["id"] == "gid://shopify/Product/1"


# --- sibling variants -------------------------------------------------------------------------


async def make_writer_with_sibling(
    api: RecordingShopify, sku: str, sibling: str, *, active: bool = True, gone: bool = False
) -> ShopifyWriter:
    """The catalog after a sync found ``sibling`` to be another variant of ``sku``'s product.

    ``gone`` is the link the sync leaves behind when Shopify no longer has the
    variant: inactive and tombstoned (``variant_gone``).
    """
    store = InMemoryDocumentStore()
    docs = shopify_link_documents()
    for link_sku, doc in docs.items():
        await store.put("shopify_links", link_sku, doc)
    await store.put(
        "shopify_links",
        sibling,
        {
            **docs[sku],
            "sku": sibling,
            "variant_gid": "gid://shopify/ProductVariant/99",
            "inventory_item_gid": "gid://shopify/InventoryItem/99",
            "active": False if gone else active,
            **({"variant_gone": True} if gone else {}),
        },
    )
    return ShopifyWriter(api, store, STORE_ID)


async def test_a_variant_shopify_deleted_is_no_sibling_and_no_identity():
    """The sync keeps a deleted variant's link (tombstoned) so its SKU's history
    stays addressable; it is not a variant a status write would move, and it
    is no identity to write through — a product that became single-variant
    can be paused again, and its gone sibling cannot be written."""
    api = RecordingShopify()
    writer = await make_writer_with_sibling(api, "SKU-SHAMPOO", "SKU-SHAMPOO-XL", gone=True)
    assert await writer.sibling_skus("SKU-SHAMPOO") == []
    assert await writer.sibling_skus("SKU-SHAMPOO-XL") == []
    with pytest.raises(ShopifyIdentityError, match="no active Shopify link"):
        await writer.set_product_active("SKU-SHAMPOO-XL", active=True)
    assert api.calls == []


async def test_sibling_skus_names_every_other_variant_of_the_product_whatever_its_state():
    """A drafted sibling is still a variant a status write would move."""
    api = RecordingShopify()
    writer = await make_writer_with_sibling(api, "SKU-SHAMPOO", "SKU-SHAMPOO-XL", active=False)
    assert await writer.sibling_skus("SKU-SHAMPOO") == ["SKU-SHAMPOO-XL"]
    assert await writer.sibling_skus("SKU-SHAMPOO-XL") == ["SKU-SHAMPOO"]
    assert await writer.sibling_skus("SKU-COND") == []
    assert api.calls == []
    assert api.reads == []


async def test_sibling_skus_is_empty_for_a_sku_with_no_link():
    """No link is no answer here; the status write itself then fails on identity."""
    writer = await make_writer(RecordingShopify())
    assert await writer.sibling_skus("SKU-NOPE") == []
    with pytest.raises(ShopifyIdentityError, match="no active Shopify link"):
        await writer.set_product_active("SKU-NOPE", active=False)
