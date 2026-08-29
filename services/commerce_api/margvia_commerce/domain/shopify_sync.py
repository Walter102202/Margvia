"""Shopify catalog reconciliation for the flag-gated single-location mode."""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from margvia_domain.shopify_map import from_shopify_price
from margvia_platform.ports import Platform

logger = logging.getLogger(__name__)

PRODUCTS = "products"
INVENTORY = "inventory"
SHOPIFY_LINKS = "shopify_links"

#: Only ever used for a product Margvia has not seen before. Shopify has no
#: elasticity, so this number is invented — and it is the simulator's own
#: invention (``margvia_sim.effects.SimulationConfig.default_elasticity``), so
#: that a product whose elasticity was defaulted here behaves exactly like one
#: the simulator defaulted itself. Two different guesses would make the same
#: unknown product respond to a price move differently depending on which side
#: filled the blank.
DEFAULT_ELASTICITY = -1.5
DEFAULT_COST_RATIO = 0.6
DEFAULT_SAFETY_STOCK = 5


def _gid_tail(gid: str) -> str:
    """Return the stable tail of a Shopify GID or a bare legacy id."""
    return str(gid).rsplit("/", 1)[-1]


def _available_quantity(inventory_item: dict[str, Any]) -> int:
    level = inventory_item.get("inventoryLevel") or {}
    for quantity in level.get("quantities") or []:
        if quantity.get("name") == "available":
            value = quantity.get("quantity")
            if value is None:
                return 0
            return max(0, int(value))
    return 0


def _inventory_updated_at(inventory_item: dict[str, Any]) -> str | None:
    raw = (inventory_item.get("inventoryLevel") or {}).get("updatedAt")
    if not raw:
        return None
    value = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


@dataclass(frozen=True)
class CatalogVariant:
    variant_gid: str
    product_gid: str
    product_id: str
    inventory_item_gid: str
    sku: str
    external_sku: str
    name: str
    category: str
    price: float
    unit_cost: float
    discount_pct: float
    on_hand: int
    source_updated_at: str | None
    active: bool

    @property
    def variant_tail(self) -> str:
        return _gid_tail(self.variant_gid)

    @property
    def link_id(self) -> str:
        return f"variant_{self.variant_tail}"


class ShopifyCatalogSync:
    """Fetch a complete Shopify variant snapshot, then reconcile local documents."""

    def __init__(self, platform: Platform) -> None:
        self._platform = platform
        self._store = platform.store
        self._settings = platform.settings
        self._clock = platform.clock

    async def sync(self, client: Any) -> dict[str, int]:
        """Reconcile every variant only after all upstream pages validate."""
        nodes = await self._fetch_snapshot(client)
        variants = self._normalize_variants(nodes)
        counts = await self._apply_snapshot(variants)
        logger.info("shopify catalog reconciliation finished: %s", counts)
        return counts

    async def _fetch_snapshot(self, client: Any) -> list[dict[str, Any]]:
        location_id = self._settings.shopify_location_id
        if not location_id:
            raise ValueError("shopify catalog sync requires shopify_location_id")
        nodes: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            page = await client.get_variants_page(cursor, location_id)
            page_nodes = page.get("nodes")
            page_info = page.get("pageInfo")
            if not isinstance(page_nodes, list) or not isinstance(page_info, dict):
                raise ValueError("Shopify variants page is missing nodes/pageInfo")
            nodes.extend(page_nodes)
            if not page_info.get("hasNextPage"):
                return nodes
            next_cursor = page_info.get("endCursor")
            if not next_cursor or next_cursor == cursor:
                raise ValueError("Shopify variants page has an invalid endCursor")
            cursor = str(next_cursor)

    def _normalize_variants(self, nodes: list[dict[str, Any]]) -> list[CatalogVariant]:
        external_skus = [(node.get("sku") or "").strip() for node in nodes]
        sku_counts = Counter(sku for sku in external_skus if sku)
        used_skus = {sku for sku, count in sku_counts.items() if count == 1}
        seen_variants: set[str] = set()
        variants: list[CatalogVariant] = []

        for node, external_sku in zip(nodes, external_skus, strict=True):
            variant_gid = str(node.get("id") or "")
            variant_tail = _gid_tail(variant_gid)
            if not variant_gid or not variant_tail or variant_tail in seen_variants:
                raise ValueError(f"invalid or duplicate Shopify variant id: {variant_gid!r}")
            seen_variants.add(variant_tail)

            product = node.get("product") or {}
            product_gid = str(product.get("id") or "")
            inventory_item = node.get("inventoryItem") or {}
            inventory_item_gid = str(inventory_item.get("id") or "")
            if not product_gid or not inventory_item_gid:
                raise ValueError(f"Shopify variant {variant_gid!r} has incomplete identity")

            if external_sku and sku_counts[external_sku] == 1:
                sku = external_sku
            else:
                base_sku = f"SHOPIFY-{variant_tail}"
                sku = base_sku
                suffix = 1
                while sku in used_skus:
                    sku = f"{base_sku}-{suffix}"
                    suffix += 1
                used_skus.add(sku)
            # The pair, never either half alone: Margvia carries the list price
            # and the markdown separately and multiplies them back together, so
            # reading Shopify's (already marked-down) price into `price` while
            # also deriving `discount_pct` from compareAtPrice takes the
            # discount off twice (margvia_domain.shopify_map).
            paid = float(node["price"])
            compare_at = node.get("compareAtPrice")
            price, discount_pct = from_shopify_price(
                paid, float(compare_at) if compare_at else None
            )
            unit_cost_raw = (inventory_item.get("unitCost") or {}).get("amount")
            unit_cost = (
                float(unit_cost_raw)
                if unit_cost_raw is not None
                else round(price * DEFAULT_COST_RATIO, 2)
            )

            variants.append(
                CatalogVariant(
                    variant_gid=variant_gid,
                    product_gid=product_gid,
                    product_id=f"prod_shop_{variant_tail}",
                    inventory_item_gid=inventory_item_gid,
                    sku=sku,
                    external_sku=external_sku,
                    name=str(product.get("title") or f"Shopify variant {variant_tail}"),
                    category=str(product.get("productType") or "general").lower(),
                    price=price,
                    unit_cost=unit_cost,
                    discount_pct=discount_pct,
                    on_hand=_available_quantity(inventory_item),
                    source_updated_at=_inventory_updated_at(inventory_item),
                    active=product.get("status") == "ACTIVE",
                )
            )
        return variants

    @staticmethod
    def _link_doc_id(link: dict[str, Any]) -> str:
        return str(link.get("link_id") or link.get("sku") or "")

    async def _apply_snapshot(self, variants: list[CatalogVariant]) -> dict[str, int]:
        store_id = self._settings.store_id
        location_id = self._settings.shopify_location_id
        assert location_id is not None
        existing_links = await self._store.query(
            SHOPIFY_LINKS,
            [("store_id", "==", store_id)],
        )
        links_by_variant: dict[str, dict[str, Any]] = {}
        for link in existing_links:
            tail = _gid_tail(str(link.get("variant_gid") or ""))
            current = links_by_variant.get(tail)
            if current is None or link.get("active", True):
                links_by_variant[tail] = link

        desired_tails = {variant.variant_tail for variant in variants}
        counts = {
            "variants": 0,
            "products": 0,
            "inventory": 0,
            "links": 0,
            "synthetic_skus": 0,
            "deactivated": 0,
        }

        for variant in variants:
            old_link = links_by_variant.get(variant.variant_tail)
            old_sku = str(old_link.get("sku") or "") if old_link else ""
            # Elasticity has no Shopify counterpart, so a resync has nothing to
            # say about it: re-defaulting it would throw away a value tuned for
            # this product and silently change what the simulator predicts a
            # price move will do, the same way re-defaulting safety_stock below
            # would throw away the merchant's buffer.
            current_product = await self._store.get(PRODUCTS, variant.product_id)
            tuned_elasticity = (current_product or {}).get("elasticity")
            current_inventory = None
            if old_sku:
                current_inventory = await self._store.get(INVENTORY, old_sku)
            if current_inventory is None:
                current_inventory = await self._store.get(INVENTORY, variant.sku)

            inventory_doc = {
                "sku": variant.sku,
                "store_id": store_id,
                "on_hand": variant.on_hand,
                "reserved": int((current_inventory or {}).get("reserved", 0)),
                "safety_stock": int(
                    (current_inventory or {}).get("safety_stock", DEFAULT_SAFETY_STOCK)
                ),
                "inbound": list((current_inventory or {}).get("inbound", [])),
                "stocked_at": (current_inventory or {}).get("stocked_at")
                or self._clock.now().isoformat(),
                "shopify_active": variant.active,
                "shopify_variant_gid": variant.variant_gid,
                "shopify_location_id": location_id,
                "shopify_updated_at": variant.source_updated_at
                or (current_inventory or {}).get("shopify_updated_at"),
                "schema_version": 1,
            }

            if old_sku and old_sku != variant.sku:
                old_inventory = await self._store.get(INVENTORY, old_sku)
                if old_inventory is not None:
                    await self._store.patch(
                        INVENTORY,
                        old_sku,
                        {"on_hand": 0, "shopify_active": False},
                        expected_version=int(old_inventory["_version"]),
                    )
                old_link_id = self._link_doc_id(old_link or {})
                if old_link_id and old_link_id != variant.link_id:
                    old_link_doc = await self._store.get(SHOPIFY_LINKS, old_link_id)
                    if old_link_doc is not None:
                        await self._store.patch(
                            SHOPIFY_LINKS,
                            old_link_id,
                            {"active": False},
                            expected_version=int(old_link_doc["_version"]),
                        )

            await self._store.put(
                PRODUCTS,
                variant.product_id,
                {
                    "product_id": variant.product_id,
                    "store_id": store_id,
                    "sku": variant.sku,
                    "name": variant.name,
                    "category": variant.category,
                    "price": variant.price,
                    "unit_cost": variant.unit_cost,
                    "discount_pct": variant.discount_pct,
                    "elasticity": (
                        float(tuned_elasticity)
                        if tuned_elasticity is not None
                        else DEFAULT_ELASTICITY
                    ),
                    "active": variant.active,
                    "schema_version": 1,
                },
            )
            await self._store.put(INVENTORY, variant.sku, inventory_doc)
            await self._store.put(
                SHOPIFY_LINKS,
                variant.link_id,
                {
                    "link_id": variant.link_id,
                    "sku": variant.sku,
                    "external_sku": variant.external_sku,
                    "store_id": store_id,
                    "product_id": variant.product_id,
                    "product_gid": variant.product_gid,
                    "variant_gid": variant.variant_gid,
                    "inventory_item_gid": variant.inventory_item_gid,
                    "location_gid": location_id,
                    "active": variant.active,
                    "schema_version": 1,
                },
            )
            counts["variants"] += 1
            counts["products"] += 1
            counts["inventory"] += 1
            counts["links"] += 1
            if not variant.external_sku or variant.sku != variant.external_sku:
                counts["synthetic_skus"] += 1

        for link in existing_links:
            tail = _gid_tail(str(link.get("variant_gid") or ""))
            # A variant the store no longer lists is deactivated once and
            # tombstoned (``variant_gone``): the link stays so the SKU's
            # history remains addressable, but it is neither an identity the
            # writer addresses nor a sibling a status write would move — an
            # inactive link without the tombstone is a drafted variant that
            # still exists. Already-tombstoned links are not deactivated again.
            if tail in desired_tails or link.get("variant_gone"):
                continue
            product_id = str(link.get("product_id") or "")
            sku = str(link.get("sku") or "")
            product = await self._store.get(PRODUCTS, product_id)
            if product is not None:
                await self._store.patch(
                    PRODUCTS,
                    product_id,
                    {"active": False},
                    expected_version=int(product["_version"]),
                )
            inventory = await self._store.get(INVENTORY, sku)
            if inventory is not None:
                await self._store.patch(
                    INVENTORY,
                    sku,
                    {"on_hand": 0, "shopify_active": False},
                    expected_version=int(inventory["_version"]),
                )
            link_id = self._link_doc_id(link)
            link_doc = await self._store.get(SHOPIFY_LINKS, link_id)
            if link_doc is not None:
                await self._store.patch(
                    SHOPIFY_LINKS,
                    link_id,
                    {"active": False, "variant_gone": True},
                    expected_version=int(link_doc["_version"]),
                )
            counts["deactivated"] += 1
        return counts

    async def _active_links(self) -> list[dict[str, Any]]:
        links = await self._store.query(
            SHOPIFY_LINKS,
            [("store_id", "==", self._settings.store_id)],
        )
        return [link for link in links if link.get("active", True)]

    async def link_for_variant(self, variant_id: str) -> dict[str, Any] | None:
        wanted = _gid_tail(str(variant_id))
        for link in await self._active_links():
            if _gid_tail(str(link.get("variant_gid") or "")) == wanted:
                return link
        return None

    async def link_for_inventory_item(self, inventory_item_id: str) -> dict[str, Any] | None:
        wanted = _gid_tail(str(inventory_item_id))
        for link in await self._active_links():
            if _gid_tail(str(link.get("inventory_item_gid") or "")) == wanted:
                return link
        return None

    async def link_for_external_sku(self, sku: str) -> dict[str, Any] | None:
        """Resolve an external SKU only when it identifies exactly one active variant."""
        wanted = sku.strip()
        matches = [
            link
            for link in await self._active_links()
            if str(link.get("external_sku") or "").strip() == wanted
        ]
        return matches[0] if len(matches) == 1 else None
