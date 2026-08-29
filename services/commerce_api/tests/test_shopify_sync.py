"""Catalog reconciliation contracts for the single-location Shopify bridge."""

from __future__ import annotations

from copy import deepcopy

import pytest
from margvia_commerce.domain.shopify_sync import ShopifyCatalogSync
from margvia_platform.settings import Settings

from .conftest import INTERNAL_TOKEN, STORE_ID

LOCATION_ID = "gid://shopify/Location/42"


@pytest.fixture
def shopify_platform(platform):
    platform.settings = Settings(
        _env_file=None,
        store_id=STORE_ID,
        internal_token=INTERNAL_TOKEN,
        shopify_enabled=True,
        shopify_shop_domain="demo.myshopify.com",
        shopify_admin_token="test-token",
        shopify_webhook_secret="test-secret",
        shopify_location_id=LOCATION_ID,
    )
    return platform


def variant(
    variant_id: int,
    *,
    sku: str | None = None,
    available: int = 40,
    product_id: int | None = None,
    updated_at: str = "2026-08-23T11:00:00Z",
) -> dict:
    product_id = product_id or 100_000 + variant_id
    return {
        "id": f"gid://shopify/ProductVariant/{variant_id}",
        "sku": sku if sku is not None else f"SKU-{variant_id}",
        "price": "25.00",
        "compareAtPrice": None,
        "product": {
            "id": f"gid://shopify/Product/{product_id}",
            "title": f"Product {product_id}",
            "status": "ACTIVE",
            "productType": "Skin",
        },
        "inventoryItem": {
            "id": f"gid://shopify/InventoryItem/{200_000 + variant_id}",
            "unitCost": {"amount": "9.50"},
            "inventoryLevel": {
                "updatedAt": updated_at,
                "quantities": [{"name": "available", "quantity": available}],
            },
        },
    }


def page(nodes: list[dict], *, has_next: bool, cursor: str | None) -> dict:
    return {
        "pageInfo": {"hasNextPage": has_next, "endCursor": cursor},
        "nodes": deepcopy(nodes),
    }


class FakePagedClient:
    def __init__(self, pages: list[dict], *, fail_at: int | None = None) -> None:
        self.pages = pages
        self.fail_at = fail_at
        self.calls: list[tuple[str | None, str]] = []

    async def get_variants_page(self, cursor: str | None, location_id: str) -> dict:
        index = len(self.calls)
        self.calls.append((cursor, location_id))
        if self.fail_at == index:
            raise RuntimeError("upstream page failed")
        return deepcopy(self.pages[index])


async def test_fetches_every_variant_before_writing(shopify_platform):
    first = [variant(index) for index in range(1, 101)]
    last = [variant(101)]
    client = FakePagedClient(
        [
            page(first, has_next=True, cursor="cursor-2"),
            page(last, has_next=False, cursor=None),
        ]
    )

    result = await ShopifyCatalogSync(shopify_platform).sync(client)

    assert result["variants"] == 101
    assert len(await shopify_platform.store.query("products")) == 101
    assert len(await shopify_platform.store.query("inventory")) == 101
    assert len(await shopify_platform.store.query("shopify_links")) == 101
    assert client.calls == [(None, LOCATION_ID), ("cursor-2", LOCATION_ID)]


async def test_upstream_page_failure_writes_nothing(shopify_platform):
    client = FakePagedClient(
        [
            page([variant(1)], has_next=True, cursor="cursor-2"),
            page([variant(2)], has_next=False, cursor=None),
        ],
        fail_at=1,
    )

    with pytest.raises(RuntimeError, match="upstream page failed"):
        await ShopifyCatalogSync(shopify_platform).sync(client)

    assert await shopify_platform.store.query("products") == []
    assert await shopify_platform.store.query("inventory") == []
    assert await shopify_platform.store.query("shopify_links") == []


async def test_resync_preserves_local_inventory_fields(shopify_platform):
    sync = ShopifyCatalogSync(shopify_platform)
    await sync.sync(FakePagedClient([page([variant(1)], has_next=False, cursor=None)]))
    inventory = await shopify_platform.store.get("inventory", "SKU-1")
    await shopify_platform.store.patch(
        "inventory",
        "SKU-1",
        {
            "reserved": 7,
            "safety_stock": 19,
            "inbound": [{"eta": "2026-08-25", "quantity": 11}],
            "stocked_at": "2026-08-01T00:00:00+00:00",
        },
        expected_version=int(inventory["_version"]),
    )

    await sync.sync(
        FakePagedClient(
            [
                page(
                    [variant(1, available=12, updated_at="2026-08-23T12:00:00Z")],
                    has_next=False,
                    cursor=None,
                )
            ]
        )
    )

    updated = await shopify_platform.store.get("inventory", "SKU-1")
    assert updated["on_hand"] == 12
    assert updated["reserved"] == 7
    assert updated["safety_stock"] == 19
    assert updated["inbound"] == [{"eta": "2026-08-25", "quantity": 11}]
    assert updated["stocked_at"] == "2026-08-01T00:00:00+00:00"
    assert updated["shopify_updated_at"] == "2026-08-23T12:00:00+00:00"


async def test_resync_keeps_an_elasticity_tuned_for_the_product(shopify_platform):
    """Elasticity is the only input to the simulator's price-effect factor.

    Shopify has no elasticity to resync FROM, so re-defaulting it on every
    upsert would quietly change what the agent predicts a price move will do —
    the store would look identical and the forecast would not be.
    """
    sync = ShopifyCatalogSync(shopify_platform)
    await sync.sync(FakePagedClient([page([variant(1)], has_next=False, cursor=None)]))
    product = await shopify_platform.store.get("products", "prod_shop_1")
    # a product Margvia has not seen before starts on the simulator's own guess
    assert product["elasticity"] == -1.5
    await shopify_platform.store.patch(
        "products",
        "prod_shop_1",
        {"elasticity": -2.3},
        expected_version=int(product["_version"]),
    )

    await sync.sync(
        FakePagedClient([page([variant(1, available=12)], has_next=False, cursor=None)])
    )

    resynced = await shopify_platform.store.get("products", "prod_shop_1")
    assert resynced["elasticity"] == -2.3
    # the fields Shopify IS the source of still follow the store
    assert (await shopify_platform.store.get("inventory", "SKU-1"))["on_hand"] == 12


async def test_sku_rename_and_deletion_leave_no_stale_active_mapping(shopify_platform):
    sync = ShopifyCatalogSync(shopify_platform)
    await sync.sync(
        FakePagedClient([page([variant(1, sku="OLD-SKU")], has_next=False, cursor=None)])
    )
    old_inventory = await shopify_platform.store.get("inventory", "OLD-SKU")
    await shopify_platform.store.patch(
        "inventory",
        "OLD-SKU",
        {"reserved": 3, "safety_stock": 17},
        expected_version=int(old_inventory["_version"]),
    )

    await sync.sync(
        FakePagedClient([page([variant(1, sku="NEW-SKU")], has_next=False, cursor=None)])
    )

    links = [
        link
        for link in await shopify_platform.store.query("shopify_links")
        if link.get("active", True)
    ]
    assert [(link["sku"], link["active"]) for link in links] == [("NEW-SKU", True)]
    migrated = await shopify_platform.store.get("inventory", "NEW-SKU")
    assert migrated["reserved"] == 3
    assert migrated["safety_stock"] == 17
    assert (await shopify_platform.store.get("inventory", "OLD-SKU"))["on_hand"] == 0

    await sync.sync(FakePagedClient([page([], has_next=False, cursor=None)]))

    product = await shopify_platform.store.get("products", "prod_shop_1")
    link = (await shopify_platform.store.query("shopify_links"))[0]
    assert product["active"] is False
    assert link["active"] is False
    assert (await shopify_platform.store.get("inventory", "NEW-SKU"))["on_hand"] == 0
    assert await sync.link_for_variant("1") is None
    # Tombstoned, not merely inactive: a variant Shopify deleted is no sibling
    # and no identity to write through, and a later sync does not deactivate
    # it a second time.
    assert link["variant_gone"] is True
    counts = await sync.sync(FakePagedClient([page([], has_next=False, cursor=None)]))
    assert counts["deactivated"] == 0


async def test_a_variant_deleted_in_shopify_is_no_longer_a_sibling(shopify_platform):
    """Two variants of one product; the merchant deletes one in Shopify. The
    survivor is a single-variant product again for the status write, and the
    deleted one is no identity the writer will address."""
    from margvia_tools.shopify.writer import ShopifyIdentityError, ShopifyWriter

    sync = ShopifyCatalogSync(shopify_platform)
    both = [variant(1, sku="SKU-A", product_id=7), variant(2, sku="SKU-B", product_id=7)]
    await sync.sync(FakePagedClient([page(both, has_next=False, cursor=None)]))
    writer = ShopifyWriter(None, shopify_platform.store, STORE_ID)
    assert await writer.sibling_skus("SKU-A") == ["SKU-B"]

    survivor = [variant(1, sku="SKU-A", product_id=7)]
    await sync.sync(FakePagedClient([page(survivor, has_next=False, cursor=None)]))

    assert await writer.sibling_skus("SKU-A") == []
    with pytest.raises(ShopifyIdentityError):
        await writer.link("SKU-B", any_status=True)


async def test_blank_and_duplicate_skus_get_stable_synthetic_keys(shopify_platform):
    sync = ShopifyCatalogSync(shopify_platform)
    nodes = [
        variant(1, sku=""),
        variant(2, sku="DUPLICATE"),
        variant(3, sku="DUPLICATE"),
        variant(4, sku="SHOPIFY-1"),
    ]

    await sync.sync(FakePagedClient([page(nodes, has_next=False, cursor=None)]))

    links = sorted(
        await shopify_platform.store.query("shopify_links"),
        key=lambda doc: doc["variant_gid"],
    )
    assert [link["sku"] for link in links] == [
        "SHOPIFY-1-1",
        "SHOPIFY-2",
        "SHOPIFY-3",
        "SHOPIFY-1",
    ]
    assert [link["external_sku"] for link in links] == [
        "",
        "DUPLICATE",
        "DUPLICATE",
        "SHOPIFY-1",
    ]
    assert len({link["sku"] for link in links}) == len(links)
    assert all(link["location_gid"] == LOCATION_ID for link in links)
