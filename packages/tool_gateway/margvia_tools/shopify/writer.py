"""Turns a Margvia intent into Shopify identity plus one or more operations.

The Tool Gateway's tools speak Margvia's vocabulary — a SKU, a threshold, a
campaign id. Shopify speaks in global ids. This writer is the only place the
two are joined, and it joins them through the ``shopify_links`` documents the
catalog sync maintains, never by querying Shopify for a SKU at write time: the
link is the identity Margvia already agreed with the store, so a rename or a
duplicated SKU cannot silently retarget a write.

Each method here is small and does one merchandising thing. Where a change has
no single Shopify mutation (a free-shipping threshold is a discount that must
be found or created, a bundle is a buy-X-get-Y discount) the method composes
operations from :mod:`margvia_tools.shopify.operations` and returns a receipt
naming every one it ran, so the action ledger records exactly what happened in
the store.
"""

from dataclasses import dataclass, field
from typing import Any, Final

from margvia_domain.shopify_map import field_map, to_shopify_price

from . import operations as ops
from .protocol import ShopifyGraphQL

SHOPIFY_LINKS = "shopify_links"

#: Discounts the agent owns are addressed by title, so a repeated change edits
#: the same discount instead of stacking a second one on the storefront.
FREE_SHIPPING_TITLE = "Margvia free shipping"
BUNDLE_TITLE_PREFIX = "Margvia bundle"

#: Namespace for the shop metafields Margvia writes.
METAFIELD_NAMESPACE = "margvia"

#: The collection whose manual order is the storefront's featured row.
FEATURED_COLLECTION_HANDLE = "frontpage"

#: The reads a writer performs to address what already exists. Module
#: constants rather than inline strings so ``tests/test_shopify_map.py`` can
#: hold them against ``ShopifyClient.is_mutation``: a read the client took for
#: a mutation would not be retried on the transport errors a slow page hits.
SHOP_QUERY: Final = "{ shop { id } }"
COLLECTION_QUERY: Final = """
query MargviaCollection($query: String!) {
  collections(first: 1, query: $query) { nodes { id sortOrder } }
}
"""
#: ``automaticDiscount`` is a union of the four automatic discount types, so
#: the title is read through a fragment per type: a lookup that only knew one
#: type would miss a same-titled discount of another and create a second one.
AUTOMATIC_DISCOUNTS_QUERY: Final = """
query MargviaDiscount($query: String!, $after: String) {
  automaticDiscountNodes(first: 50, query: $query, after: $after) {
    nodes {
      id
      automaticDiscount {
        ... on DiscountAutomaticBxgy { title }
        ... on DiscountAutomaticFreeShipping { title }
        ... on DiscountAutomaticBasic { title }
        ... on DiscountAutomaticApp { title }
      }
    }
    pageInfo { hasNextPage endCursor }
  }
}
"""
READ_DOCUMENTS: Final[tuple[str, ...]] = (SHOP_QUERY, COLLECTION_QUERY, AUTOMATIC_DISCOUNTS_QUERY)


class ShopifyIdentityError(RuntimeError):
    """No active Shopify link for a SKU the tool was asked to change."""


@dataclass(frozen=True)
class ShopifyLink:
    """The identity of one Margvia SKU inside the store."""

    sku: str
    product_gid: str
    variant_gid: str
    inventory_item_gid: str
    location_gid: str


@dataclass
class Receipt:
    """What a write actually did in the store, for the action ledger."""

    applied: bool
    operations: list[str] = field(default_factory=list)
    external_ids: dict[str, str] = field(default_factory=dict)
    detail: dict[str, Any] = field(default_factory=dict)

    def record(self, operation: str, **ids: str) -> None:
        self.operations.append(operation)
        self.external_ids.update({k: v for k, v in ids.items() if v})

    def as_dict(self) -> dict[str, Any]:
        return {
            "applied": self.applied,
            "operations": list(self.operations),
            "external_ids": dict(self.external_ids),
            **({"detail": self.detail} if self.detail else {}),
        }


class ShopifyWriter:
    """Applies Margvia's decisions to the real store, one small operation at a time."""

    def __init__(self, api: ShopifyGraphQL, store: Any, store_id: str) -> None:
        self._api = api
        self._store = store
        self._store_id = store_id

    # -- identity ----------------------------------------------------------

    async def link(self, sku: str, *, any_status: bool = False) -> ShopifyLink:
        """The link for ``sku``; raises when the catalog has not been synced.

        An active link addresses a product on sale. The sync marks a link
        inactive when the product is drafted, so the one write whose whole
        purpose is to move a product between those two states (the status
        write) passes ``any_status=True`` and takes the newest link whatever
        its state, an active one first; every other write keeps requiring an
        active one — a drafted product's price is not the merchant's shelf.
        """
        filters: list[tuple[str, str, Any]] = [
            ("store_id", "==", self._store_id),
            ("sku", "==", sku),
        ]
        if not any_status:
            filters.append(("active", "==", True))
        # A variant Shopify deleted keeps its link, tombstoned by the sync
        # (``variant_gone``); it is no identity to write through in any state.
        docs = [
            doc
            for doc in await self._store.query(SHOPIFY_LINKS, filters)
            if not doc.get("variant_gone")
        ]
        docs.sort(
            key=lambda d: (bool(d.get("active", True)), str(d.get("_updated_at") or "")),
            reverse=True,
        )
        if not docs:
            raise ShopifyIdentityError(
                f"no active Shopify link for sku {sku!r}: run the catalog sync before "
                "asking the agent to change this product in the store"
            )
        doc = docs[0]
        missing = [
            key
            for key in ("product_gid", "variant_gid", "inventory_item_gid", "location_gid")
            if not doc.get(key)
        ]
        if missing:
            raise ShopifyIdentityError(f"Shopify link for {sku!r} is missing {missing}")
        return ShopifyLink(
            sku=sku,
            product_gid=str(doc["product_gid"]),
            variant_gid=str(doc["variant_gid"]),
            inventory_item_gid=str(doc["inventory_item_gid"]),
            location_gid=str(doc["location_gid"]),
        )

    async def sibling_skus(self, sku: str) -> list[str]:
        """The other SKUs linked to the same Shopify product as ``sku``, sorted.

        Availability in Shopify is ``Product.status``, one field for the
        whole product, so a status write on a SKU that is one variant of a
        multi-variant product moves its siblings with it.
        ``update_product_status`` asks here before writing and refuses when
        the answer is not empty. Links of any state count — a drafted sibling
        is still a variant the write would move — except the tombstoned link
        of a variant Shopify deleted (``variant_gone``, left by the catalog
        sync): nothing in the store moves with it, so a product that became
        single-variant can be paused again. A SKU with no link at all answers
        ``[]``: that write fails on identity, which stays the right error for
        it.
        """
        try:
            link = await self.link(sku, any_status=True)
        except ShopifyIdentityError:
            return []
        docs = await self._store.query(
            SHOPIFY_LINKS,
            [("store_id", "==", self._store_id), ("product_gid", "==", link.product_gid)],
        )
        return sorted(
            {
                str(doc["sku"])
                for doc in docs
                if doc.get("sku") and doc["sku"] != sku and not doc.get("variant_gone")
            }
        )

    # -- price -------------------------------------------------------------

    async def set_price(self, sku: str, *, list_price: float, discount_pct: float) -> Receipt:
        """Write Margvia's list price and markdown as Shopify's price pair.

        The pair is the whole mapping: the customer pays
        ``list_price * (1 - discount_pct)`` and sees ``list_price`` struck
        through when there is a markdown. Sending the markdown as a Shopify
        discount object instead would stack it on top of this price at
        checkout (``margvia_domain.shopify_map``, ``products.price``).
        """
        row = field_map("products.price")
        assert row.write_op == ops.SET_VARIANT_PRICE.name
        link = await self.link(sku)
        effective, compare_at = to_shopify_price(list_price, discount_pct)
        variant: dict[str, Any] = {"id": link.variant_gid, "price": effective}
        variant["compareAtPrice"] = compare_at
        payload = await ops.execute(
            self._api,
            ops.SET_VARIANT_PRICE,
            {"productId": link.product_gid, "variants": [variant]},
        )
        receipt = Receipt(applied=True)
        receipt.record(ops.SET_VARIANT_PRICE.name, variant=link.variant_gid)
        receipt.detail = {
            "price": float(effective),
            "compare_at_price": compare_at,
            "returned": (payload.get("productVariants") or [{}])[0],
        }
        return receipt

    # -- availability ------------------------------------------------------

    async def set_product_active(self, sku: str, *, active: bool) -> Receipt:
        """Publish a product to the storefront or take it down (never archive).

        Both directions accept a link the sync drafted. A catalog sync run
        while the product was off sale marks its link inactive, and the
        rollback of an ``update_product_status`` (or the merchant asking for
        the product back) must still be able to name it; and once a product
        has been published through that drafted link, rolling the publish
        back must draft it again through the same link — no sync has run in
        between, so an active-link rule here would leave the product on sale
        in the store after the ledger said it was undone. The status is an
        absolute set, so drafting an already-drafted product is harmless.
        """
        link = await self.link(sku, any_status=True)
        status = "ACTIVE" if active else "DRAFT"
        await ops.execute(
            self._api,
            ops.SET_PRODUCT_STATUS,
            {"product": {"id": link.product_gid, "status": status}},
        )
        receipt = Receipt(applied=True)
        receipt.record(ops.SET_PRODUCT_STATUS.name, product=link.product_gid)
        receipt.detail = {"status": status}
        return receipt

    async def set_inventory(
        self, sku: str, *, quantity: int, expected_from: int, reference: str
    ) -> Receipt:
        """Set units on the shelf to an exact number, refusing a stale expectation.

        ``expected_from`` is Shopify's ``changeFromQuantity``: the store rejects
        the call when the location no longer holds that quantity, which is the
        only protection against overwriting a sale that landed between the read
        and the write.
        """
        link = await self.link(sku)
        await ops.execute(
            self._api,
            ops.SET_INVENTORY_QUANTITY,
            {
                "input": {
                    "reason": "correction",
                    "name": "available",
                    "referenceDocumentUri": reference,
                    "quantities": [
                        {
                            "inventoryItemId": link.inventory_item_gid,
                            "locationId": link.location_gid,
                            "quantity": int(quantity),
                            "changeFromQuantity": int(expected_from),
                        }
                    ],
                },
                "key": reference,
            },
        )
        receipt = Receipt(applied=True)
        receipt.record(ops.SET_INVENTORY_QUANTITY.name, inventory_item=link.inventory_item_gid)
        receipt.detail = {"quantity": int(quantity), "change_from": int(expected_from)}
        return receipt

    async def adjust_inventory(
        self, sku: str, *, delta: int, expected_from: int, reason: str, reference: str
    ) -> Receipt:
        """Move units on the shelf by a delta (a recount, damage, a write-off).

        ``expected_from`` is required by the Admin API for the same reason the
        absolute set requires it: the delta is applied only if the location
        still holds the quantity the caller reasoned about.
        """
        link = await self.link(sku)
        await ops.execute(
            self._api,
            ops.ADJUST_INVENTORY_QUANTITY,
            {
                "input": {
                    "reason": reason,
                    "name": "available",
                    "referenceDocumentUri": reference,
                    "changes": [
                        {
                            "delta": int(delta),
                            "changeFromQuantity": int(expected_from),
                            "inventoryItemId": link.inventory_item_gid,
                            "locationId": link.location_gid,
                        }
                    ],
                },
                "key": reference,
            },
        )
        receipt = Receipt(applied=True)
        receipt.record(ops.ADJUST_INVENTORY_QUANTITY.name, inventory_item=link.inventory_item_gid)
        receipt.detail = {"delta": int(delta), "change_from": int(expected_from), "reason": reason}
        return receipt

    # -- shipping ----------------------------------------------------------

    async def set_free_shipping_threshold(self, threshold: float, *, starts_at: str) -> Receipt:
        """Point the store's one Margvia free-shipping discount at a new subtotal."""
        existing = await self._find_automatic_discount(FREE_SHIPPING_TITLE)
        discount = {
            "title": FREE_SHIPPING_TITLE,
            "startsAt": starts_at,
            "minimumRequirement": {
                "subtotal": {"greaterThanOrEqualToSubtotal": f"{threshold:.2f}"}
            },
            "combinesWith": {"orderDiscounts": True, "productDiscounts": True},
        }
        receipt = Receipt(applied=True)
        if existing:
            await ops.execute(
                self._api,
                ops.UPDATE_FREE_SHIPPING_DISCOUNT,
                {"id": existing, "discount": discount},
            )
            receipt.record(ops.UPDATE_FREE_SHIPPING_DISCOUNT.name, discount=existing)
        else:
            payload = await ops.execute(
                self._api, ops.CREATE_FREE_SHIPPING_DISCOUNT, {"discount": discount}
            )
            created = (payload.get("automaticDiscountNode") or {}).get("id", "")
            receipt.record(ops.CREATE_FREE_SHIPPING_DISCOUNT.name, discount=created)
        receipt.detail = {"threshold": threshold}
        return receipt

    # -- storefront copy ---------------------------------------------------

    async def set_shop_metafield(self, key: str, value: str) -> Receipt:
        """Store one piece of storefront copy where the theme can read it."""
        shop_gid = await self._shop_gid()
        await ops.execute(
            self._api,
            ops.SET_SHOP_METAFIELD,
            {
                "metafields": [
                    {
                        "ownerId": shop_gid,
                        "namespace": METAFIELD_NAMESPACE,
                        "key": key,
                        "type": "single_line_text_field",
                        "value": value,
                    }
                ]
            },
        )
        receipt = Receipt(applied=True)
        receipt.record(ops.SET_SHOP_METAFIELD.name, shop=shop_gid)
        receipt.detail = {"key": key}
        return receipt

    # -- storefront order --------------------------------------------------

    async def reorder_featured(self, skus: list[str]) -> Receipt:
        """Lead the storefront with these products, in this order.

        Every link is resolved before the first mutation: the switch of the
        collection's sort order to MANUAL is a one-way change to the
        merchant's own arrangement, and made ahead of a link that then turns
        out to be missing it would leave the store moved under a call the
        executor reports as having mutated nothing.
        """
        if not skus:
            # A rollback restoring a storefront that led with nothing. There
            # is no order to set, and the switch to MANUAL would be a change
            # to the merchant's arrangement an empty order never asked for.
            return Receipt(applied=False, detail={"reason": "empty order"})
        collection = await self._collection(FEATURED_COLLECTION_HANDLE)
        if collection is None:
            return Receipt(applied=False, detail={"reason": "no frontpage collection"})
        collection_gid, sort_order = collection
        product_gids = []
        for sku in skus:
            link = await self.link(sku)
            product_gids.append(link.product_gid)
        receipt = Receipt(applied=True)
        if sort_order != "MANUAL":
            await ops.execute(
                self._api,
                ops.SET_COLLECTION_SORT_MANUAL,
                {"collection": {"id": collection_gid, "sortOrder": "MANUAL"}},
            )
            receipt.record(ops.SET_COLLECTION_SORT_MANUAL.name, collection=collection_gid)
        # A product can only be moved inside a collection it belongs to.
        for gid in product_gids:
            await ops.execute(
                self._api,
                ops.SET_PRODUCT_COLLECTIONS,
                {"product": {"id": gid, "collectionsToJoin": [collection_gid]}},
            )
        receipt.record(ops.SET_PRODUCT_COLLECTIONS.name, collection=collection_gid)
        moves = [
            {"id": gid, "newPosition": str(position)} for position, gid in enumerate(product_gids)
        ]
        if moves:
            await ops.execute(
                self._api,
                ops.REORDER_COLLECTION_PRODUCTS,
                {"id": collection_gid, "moves": moves},
            )
            receipt.record(ops.REORDER_COLLECTION_PRODUCTS.name, collection=collection_gid)
        receipt.detail = {"order": skus}
        return receipt

    # -- marketing ---------------------------------------------------------

    async def upsert_campaign(
        self,
        campaign_id: str,
        *,
        title: str,
        active: bool,
        daily_budget: float,
        currency: str = "USD",
    ) -> Receipt:
        """Create or update the campaign, addressed by Margvia's own id.

        ``remoteId`` is the Margvia campaign id, which makes this operation
        idempotent in the store: a redelivered create updates the same activity
        rather than opening a second one.
        """
        payload = await ops.execute(
            self._api,
            ops.UPSERT_MARKETING_ACTIVITY,
            {
                "input": {
                    "title": title,
                    "remoteId": campaign_id,
                    "status": "ACTIVE" if active else "PAUSED",
                    "remoteUrl": f"https://margvia.local/campaigns/{campaign_id}",
                    "tactic": "AD",
                    "marketingChannelType": "DISPLAY",
                    # Shopify rejects a non-hierarchical activity with neither
                    # UTM parameters nor a URL parameter value.
                    "utm": {
                        "campaign": campaign_id,
                        "medium": "display",
                        "source": "margvia",
                    },
                    "budget": {
                        "budgetType": "DAILY",
                        "total": {"amount": f"{daily_budget:.2f}", "currencyCode": currency},
                    },
                }
            },
        )
        receipt = Receipt(applied=True)
        activity = (payload.get("marketingActivity") or {}).get("id", "")
        receipt.record(ops.UPSERT_MARKETING_ACTIVITY.name, marketing_activity=activity)
        receipt.detail = {"status": "ACTIVE" if active else "PAUSED", "daily_budget": daily_budget}
        return receipt

    async def delete_campaign(self, campaign_id: str) -> Receipt:
        """Remove a campaign the agent created."""
        await ops.execute(
            self._api, ops.DELETE_MARKETING_ACTIVITY, {"remoteId": campaign_id}
        )
        receipt = Receipt(applied=True)
        receipt.record(ops.DELETE_MARKETING_ACTIVITY.name)
        return receipt

    # -- bundles -----------------------------------------------------------

    async def create_bundle_discount(
        self, bundle_id: str, *, skus: list[str], discount_pct: float, starts_at: str
    ) -> Receipt:
        """Express a Margvia bundle as a buy-X-get-Y automatic discount.

        The discount is looked up by its title before it is created, the way
        the free-shipping discount is: a lost reply after a create still fails
        the tool, but the next execution finds the discount it left behind and
        offers it the requested members at the requested depth instead of
        adding a second one to the storefront. That reuse only ADDS members —
        a leftover carrying others keeps them, which is right for the retry
        the lookup exists for (same bundle, same members) and nothing else.
        """
        if len(skus) < 2:
            return Receipt(applied=False, detail={"reason": "a bundle needs at least two products"})
        title = f"{BUNDLE_TITLE_PREFIX} {bundle_id}"
        existing = await self._find_automatic_discount(title)
        if existing:
            # With no previous members every member is offered to its side;
            # Shopify ignores a product already in the set.
            receipt = await self.update_bundle_discount(
                existing, skus_before=[], skus_after=list(skus), discount_pct=discount_pct
            )
            receipt.detail["reused"] = True
            return receipt
        gids = []
        for sku in skus:
            link = await self.link(sku)
            gids.append(link.product_gid)
        payload = await ops.execute(
            self._api,
            ops.CREATE_BXGY_DISCOUNT,
            {
                "discount": {
                    "title": title,
                    "startsAt": starts_at,
                    "customerBuys": {
                        "value": {"quantity": "1"},
                        "items": {"products": {"productsToAdd": gids[:-1]}},
                    },
                    "customerGets": {
                        "value": {
                            "discountOnQuantity": {
                                "quantity": "1",
                                "effect": {"percentage": round(discount_pct, 4)},
                            }
                        },
                        "items": {"products": {"productsToAdd": gids[-1:]}},
                    },
                    "combinesWith": {"orderDiscounts": True, "shippingDiscounts": True},
                }
            },
        )
        created = (payload.get("automaticDiscountNode") or {}).get("id", "")
        receipt = Receipt(applied=True)
        receipt.record(ops.CREATE_BXGY_DISCOUNT.name, discount=created)
        receipt.detail = {"skus": skus, "discount_pct": discount_pct}
        return receipt

    async def update_bundle_discount(
        self,
        discount_gid: str,
        *,
        skus_before: list[str],
        skus_after: list[str],
        discount_pct: float,
    ) -> Receipt:
        """Move the bundle's discount to new members, keeping the depth honest.

        The buy side is every member but the last, the get side the last
        member; a swap keeps the substitute in the old member's position, so
        it changes exactly one side. Only the sides that changed are sent:
        Shopify treats an omitted ``items`` as untouched. The depth travels with every update because a swap that
        changes the members' combined price changes what the bundle price
        saves (``margvia_tools.bundle_pricing``).
        """
        before = [(await self.link(sku)).product_gid for sku in skus_before]
        after = [(await self.link(sku)).product_gid for sku in skus_after]
        buys: dict[str, Any] = {"value": {"quantity": "1"}}
        gets: dict[str, Any] = {
            "value": {
                "discountOnQuantity": {
                    "quantity": "1",
                    "effect": {"percentage": round(discount_pct, 4)},
                }
            }
        }
        buy_delta = _member_delta(before[:-1], after[:-1])
        if buy_delta:
            buys["items"] = {"products": buy_delta}
        get_delta = _member_delta(before[-1:], after[-1:])
        if get_delta:
            gets["items"] = {"products": get_delta}
        await ops.execute(
            self._api,
            ops.UPDATE_BXGY_DISCOUNT,
            {"id": discount_gid, "discount": {"customerBuys": buys, "customerGets": gets}},
        )
        receipt = Receipt(applied=True)
        receipt.record(ops.UPDATE_BXGY_DISCOUNT.name, discount=discount_gid)
        receipt.detail = {"skus": list(skus_after), "discount_pct": discount_pct}
        return receipt

    async def set_discount_active(self, discount_gid: str, *, active: bool) -> Receipt:
        """Turn one of the agent's discounts on or off without losing it."""
        operation = ops.SET_DISCOUNT_ACTIVE if active else ops.SET_DISCOUNT_INACTIVE
        await ops.execute(self._api, operation, {"id": discount_gid})
        receipt = Receipt(applied=True)
        receipt.record(operation.name, discount=discount_gid)
        return receipt

    # -- restock -----------------------------------------------------------

    async def create_transfer(self, sku: str, *, units: int, reference: str) -> Receipt:
        """Open a stock transfer so the merchant sees the units on the way."""
        link = await self.link(sku)
        payload = await ops.execute(
            self._api,
            ops.CREATE_INVENTORY_TRANSFER,
            {
                "input": {
                    "destinationLocationId": link.location_gid,
                    "referenceName": reference,
                    "note": f"Margvia restock of {sku}",
                    "lineItems": [
                        {"inventoryItemId": link.inventory_item_gid, "quantity": int(units)}
                    ],
                },
                "key": reference,
            },
        )
        transfer = (payload.get("inventoryTransfer") or {}).get("id", "")
        receipt = Receipt(applied=True)
        receipt.record(ops.CREATE_INVENTORY_TRANSFER.name, transfer=transfer)
        receipt.detail = {"units": int(units)}
        return receipt

    async def delete_transfer(self, transfer_gid: str) -> Receipt:
        """Withdraw the transfer a restock opened.

        Expected to succeed only while the transfer is still a DRAFT: once the
        merchant has marked it in transit or received, the goods are moving and
        the store's refusal is the honest outcome of the rollback (the live
        probe pending in :mod:`.operations` settles what the docs say).
        """
        await ops.execute(self._api, ops.DELETE_INVENTORY_TRANSFER, {"id": transfer_gid})
        receipt = Receipt(applied=True)
        receipt.record(ops.DELETE_INVENTORY_TRANSFER.name, transfer=transfer_gid)
        return receipt

    # -- reads used to address what already exists -------------------------

    async def _shop_gid(self) -> str:
        data = await ops.fetch(self._api, "read_shop", SHOP_QUERY)
        return str((data.get("shop") or {}).get("id") or "")

    async def _collection(self, handle: str) -> tuple[str, str] | None:
        data = await ops.fetch(
            self._api, "read_collection", COLLECTION_QUERY, {"query": f"handle:{handle}"}
        )
        nodes = (data.get("collections") or {}).get("nodes") or []
        if not nodes:
            return None
        return str(nodes[0]["id"]), str(nodes[0].get("sortOrder") or "")

    async def _find_automatic_discount(self, title: str) -> str | None:
        """The id of the automatic discount carrying exactly ``title``, whatever its type.

        The title is read through one fragment per automatic discount type
        (:data:`AUTOMATIC_DISCOUNTS_QUERY`). The search is paged until Shopify
        has no more to say — a title search is a filter the store applies
        loosely, and the exact match can sit past the first page.
        """
        after: str | None = None
        while True:
            data = await ops.fetch(
                self._api,
                "read_automatic_discounts",
                AUTOMATIC_DISCOUNTS_QUERY,
                {"query": f"title:'{title}'", "after": after},
            )
            connection = data.get("automaticDiscountNodes") or {}
            for node in connection.get("nodes") or []:
                if ((node.get("automaticDiscount") or {}).get("title") or "") == title:
                    return str(node["id"])
            page = connection.get("pageInfo") or {}
            after = page.get("endCursor")
            if not page.get("hasNextPage") or not after:
                return None


def _member_delta(old: list[str], new: list[str]) -> dict[str, list[str]]:
    """What one side of a buy-X-get-Y discount must add and remove to become ``new``."""
    delta: dict[str, list[str]] = {}
    add = [gid for gid in new if gid not in old]
    remove = [gid for gid in old if gid not in new]
    if add:
        delta["productsToAdd"] = add
    if remove:
        delta["productsToRemove"] = remove
    return delta
