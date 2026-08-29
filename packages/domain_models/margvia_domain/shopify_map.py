"""The canonical Margvia <-> Shopify field map (one registry, both directions).

Margvia's documents and a Shopify store describe the same commerce reality in
different vocabularies. Two independent code paths translate between them —
the inbound catalog sync and webhook bridge (Shopify -> Margvia) and the Tool
Gateway's Shopify operations (Margvia -> Shopify) — and when those two
translations disagree the store and the agent's model of it drift silently,
which is the worst failure this system can have: every forecast, detector
threshold and verification metric is computed from the Margvia side.

So the translation lives here ONCE, as data, and both directions are derived
from it. The module is pure data with no imports beyond the standard library:
the inbound sync, the outbound operations, the docs and
``tests/test_shopify_map.py`` all read the same rows.

Reading a row
-------------

``margvia`` is ``<collection>.<field>`` in Margvia's document store; ``shopify``
is the Admin API type and field. ``read_path`` is where the inbound sync finds
the value in a GraphQL response; ``write_op`` names the outbound operation in
:mod:`margvia_tools.shopify.operations` that writes it. ``transform`` states
the exact arithmetic — not a paraphrase — because that is where the two
directions silently disagree.

The list-price trap
-------------------

Shopify's ``ProductVariant.price`` is what the customer pays. Margvia's
``products.price`` is the LIST price, because Margvia carries the markdown
separately in ``products.discount_pct`` and every consumer computes
``effective = price * (1 - discount_pct)``
(:mod:`margvia_sim.effects`, ``update_product_discount``). A variant on sale in
Shopify therefore maps to TWO Margvia fields, and reading ``price`` straight
across while also deriving ``discount_pct`` from ``compareAtPrice`` applies the
markdown twice. The pair of rows below is the single source of truth for that.
"""

from dataclasses import dataclass
from typing import Final, Literal

Direction = Literal["both", "inbound", "outbound", "margvia_only"]


@dataclass(frozen=True)
class FieldMap:
    """One field, in both directions, with the exact transformation."""

    margvia: str
    shopify: str | None
    direction: Direction
    transform: str
    read_path: str | None = None
    write_op: str | None = None


#: Every field Margvia and Shopify share, plus every Margvia field that has no
#: Shopify counterpart (``direction="margvia_only"``, ``shopify=None``) with the
#: rule that invents it. Ordered by collection, then by field.
SHOPIFY_FIELD_MAP: Final[tuple[FieldMap, ...]] = (
    # -- products ----------------------------------------------------------
    FieldMap(
        margvia="products.sku",
        shopify="ProductVariant.sku",
        direction="both",
        transform=(
            "identity when the Shopify SKU is non-empty and unique in the store; "
            "otherwise a synthetic 'SHOPIFY-{variant_id_tail}' stands in, so a "
            "blank or duplicated SKU can never collide two products into one"
        ),
        read_path="product.variants.nodes[].sku",
        write_op=None,  # identity is assigned at catalog time, never rewritten
    ),
    FieldMap(
        margvia="products.name",
        shopify="Product.title",
        direction="inbound",
        transform=(
            "identity; falls back to 'Shopify variant {id_tail}' when absent. Read "
            "only: how a product is called to customers is the merchant's own copy, "
            "not a lever the agent pulls — no incident is resolved by renaming a "
            "product, and a rename Margvia did not intend would be the loudest, "
            "least reversible change it could make to a storefront"
        ),
        read_path="product.title",
        write_op=None,
    ),
    FieldMap(
        margvia="products.category",
        shopify="Product.productType",
        direction="both",
        transform="lowercased; defaults to 'general' when the product type is blank",
        read_path="product.productType",
        write_op=None,
    ),
    FieldMap(
        margvia="products.price",
        shopify="ProductVariant.compareAtPrice ?? ProductVariant.price",
        direction="both",
        transform=(
            "LIST price. Inbound: compareAtPrice when it exceeds price (the variant "
            "is marked down), else price. Outbound: written together with "
            "discount_pct — Shopify price = margvia price * (1 - discount_pct) and "
            "compareAtPrice = margvia price when discount_pct > 0, else null. "
            "Reading compareAtPrice into discount_pct while also reading price into "
            "this field applies the markdown twice"
        ),
        read_path="product.variants.nodes[].compareAtPrice ?? .price",
        write_op="set_variant_price",
    ),
    FieldMap(
        margvia="products.discount_pct",
        shopify="1 - ProductVariant.price / ProductVariant.compareAtPrice",
        direction="both",
        transform=(
            "fraction in [0, 1). Inbound: derived from the pair, 0.0 when "
            "compareAtPrice is absent or not above price. Outbound: expressed as the "
            "price/compareAtPrice pair, never as a Shopify discount object — an "
            "automatic discount would stack on top of the markdown at checkout"
        ),
        read_path="product.variants.nodes[].compareAtPrice + .price",
        write_op="set_variant_price",
    ),
    FieldMap(
        margvia="products.unit_cost",
        shopify="InventoryItem.unitCost.amount",
        direction="inbound",
        transform=(
            "identity when Shopify carries a cost; otherwise price * 0.6 "
            "(DEFAULT_COST_RATIO) so margin math has a defined value. A defaulted "
            "cost makes every margin figure an estimate — the merchant entering real "
            "costs in Shopify is what makes the margin floor trustworthy. Read only: "
            "what a unit costs the business is the merchant's cost accounting, an "
            "input Margvia reasons FROM. Writing it back would let the agent move the "
            "margin floor it is measured against, and Margvia's guess (the 0.6 "
            "default) would overwrite the merchant's books as if it were a fact"
        ),
        read_path="product.variants.nodes[].inventoryItem.unitCost.amount",
        write_op=None,
    ),
    FieldMap(
        margvia="products.active",
        shopify="Product.status",
        direction="both",
        transform="active == (status == ACTIVE); outbound writes ACTIVE or DRAFT (never ARCHIVED, which is not reversible in one call)",
        read_path="product.status",
        write_op="set_product_status",
    ),
    FieldMap(
        margvia="products.elasticity",
        shopify=None,
        direction="margvia_only",
        transform=(
            "price elasticity of demand; Shopify has no such concept. Defaults to "
            "-1.5 (DEFAULT_ELASTICITY, the simulator's own default) and is preserved "
            "across resyncs so a merchant-tuned value is never overwritten"
        ),
    ),
    # -- inventory ---------------------------------------------------------
    FieldMap(
        margvia="inventory.on_hand",
        shopify="InventoryLevel.quantities(names: ['available'])",
        direction="both",
        transform=(
            "identity, at the single location named by MARGVIA_SHOPIFY_LOCATION_ID. "
            "Inbound writes an ABSOLUTE value under the document's expected version; "
            "outbound sets it with changeFromQuantity so a concurrent change at the "
            "location is rejected rather than silently overwritten"
        ),
        read_path="inventoryItem.inventoryLevel.quantities[].quantity",
        write_op="set_inventory_quantity",
    ),
    FieldMap(
        margvia="inventory.inbound",
        shopify="InventoryTransfer / InventoryShipment line quantities",
        direction="outbound",
        transform=(
            "units on the way. Margvia books them when a restock is requested; "
            "outbound creates the matching Shopify inventory transfer so the "
            "merchant sees the same expected delivery. Not read back inbound — the "
            "arrival lands as an ordinary available-quantity change"
        ),
        write_op="create_inventory_transfer",
    ),
    FieldMap(
        margvia="inventory.reserved",
        shopify=None,
        direction="margvia_only",
        transform=(
            "units committed to open orders. Shopify tracks this as a separate "
            "'committed' quantity name, but Margvia's available projection already "
            "subtracts it from on_hand, so mirroring it would subtract twice"
        ),
    ),
    FieldMap(
        margvia="inventory.safety_stock",
        shopify=None,
        direction="margvia_only",
        transform=(
            "buffer below which the plan is at risk; a policy choice, not a store "
            "fact. Defaults to DEFAULT_SAFETY_STOCK and survives every resync"
        ),
    ),
    FieldMap(
        margvia="inventory.stocked_at",
        shopify=None,
        direction="margvia_only",
        transform=(
            "when the current stock arrived, in business time. Drives the overstock "
            "detector's minimum-age gate. Shopify does not expose it; set to the "
            "business clock's now at first sync"
        ),
    ),
    # -- storefront (stores/{store_id}.storefront) --------------------------
    FieldMap(
        margvia="stores.storefront.featured_ids",
        shopify="Collection(handle: 'frontpage').products",
        direction="outbound",
        transform=(
            "the featured collection's manual order. Outbound joins the products to "
            "the frontpage collection and reorders them with collectionReorderProducts, "
            "which requires the collection's sortOrder to be MANUAL"
        ),
        write_op="reorder_collection_products",
    ),
    FieldMap(
        margvia="stores.storefront.free_shipping_threshold",
        shopify="DiscountAutomaticFreeShipping.minimumRequirement.subtotal",
        direction="outbound",
        transform=(
            "the order subtotal above which shipping is free. Outbound keeps ONE "
            "automatic free-shipping discount identified by the title "
            "'Margvia free shipping' and updates its minimum subtotal, so repeated "
            "changes never accumulate competing discounts. The first change in a "
            "store creates that discount (create_free_shipping_discount); every "
            "later one updates it"
        ),
        write_op="update_free_shipping_discount",
    ),
    FieldMap(
        margvia="stores.storefront.checkout_message",
        shopify="Shop.metafield(namespace: 'margvia', key: 'checkout_message')",
        direction="outbound",
        transform=(
            "the copy shown at checkout. Stored as a shop metafield the theme reads; "
            "Shopify has no first-class checkout-message field outside Plus scripts"
        ),
        write_op="set_shop_metafield",
    ),
    # -- campaigns ---------------------------------------------------------
    FieldMap(
        margvia="campaigns.campaign_id",
        shopify="MarketingActivity.remoteId",
        direction="outbound",
        transform=(
            "Margvia's campaign id IS the Shopify remoteId, which makes "
            "marketingActivityUpsertExternal idempotent: re-running a create with the "
            "same id updates the same activity instead of duplicating it"
        ),
        write_op="upsert_marketing_activity",
    ),
    FieldMap(
        margvia="campaigns.status",
        shopify="MarketingActivity.status",
        direction="outbound",
        transform="ACTIVE / PAUSED, one-to-one with MarketingActivityExternalStatus",
        write_op="upsert_marketing_activity",
    ),
    FieldMap(
        margvia="campaigns.daily_budget",
        shopify="MarketingActivity.budget.total (budgetType: DAILY)",
        direction="outbound",
        transform="identity, in the shop's currency",
        write_op="upsert_marketing_activity",
    ),
    FieldMap(
        margvia="campaigns.spend",
        shopify="MarketingEngagement.adSpend",
        direction="outbound",
        transform=(
            "spend to date, reported per engagement day so the merchant's Shopify "
            "marketing report matches Margvia's cost accounting"
        ),
        write_op="report_marketing_engagement",
    ),
    # -- bundles -----------------------------------------------------------
    FieldMap(
        margvia="bundles.bundle_id",
        shopify="DiscountAutomaticNode.id (buy-X-get-Y)",
        direction="outbound",
        transform=(
            "a Margvia bundle is expressed as an automatic buy-X-get-Y discount over "
            "the member products; the Shopify discount id is stored back on the "
            "bundle document as external_discount_id so pause can address it"
        ),
        write_op="create_bxgy_discount",
    ),
    FieldMap(
        margvia="bundles.active",
        shopify="DiscountAutomaticNode status",
        direction="outbound",
        transform="pausing a bundle deactivates the discount; it is never deleted, so the same id can be reactivated",
        write_op="set_discount_active",
    ),
    FieldMap(
        margvia="bundles.product_skus",
        shopify="DiscountAutomaticBxgy customerBuys.items / customerGets.items",
        direction="outbound",
        transform=(
            "every member but the last is on the buy side, the last member on the get side; "
            "a swap sends productsToAdd/productsToRemove on the side(s) that changed and the "
            "depth is recomputed from the new members (margvia_tools.bundle_pricing)"
        ),
        write_op="update_bxgy_discount",
    ),
    # -- orders / checkouts (inbound only: the store is the source) --------
    FieldMap(
        margvia="orders.order_id",
        shopify="Order.id",
        direction="inbound",
        transform="'ord_shop_{numeric id}' — the natural key that makes a webhook redelivery idempotent",
        read_path="webhook orders/create|orders/paid .id",
    ),
    FieldMap(
        margvia="orders.revenue",
        shopify="Order.totalPrice (financial_status: paid)",
        direction="inbound",
        transform="identity, and ONLY for fully paid orders; a partially paid order would book revenue that has not arrived",
        read_path="webhook orders/paid .total_price",
    ),
    FieldMap(
        margvia="checkouts.checkout_id",
        shopify="Checkout.token",
        direction="inbound",
        transform="'chk_shop_{token}'; the official checkouts/create payload carries token, not id",
        read_path="webhook checkouts/create .token",
    ),
)

#: Rows a tool may write, indexed by the outbound operation that writes them.
WRITE_OPS: Final[dict[str, tuple[FieldMap, ...]]] = {}
for _row in SHOPIFY_FIELD_MAP:
    if _row.write_op is not None:
        WRITE_OPS.setdefault(_row.write_op, ())
        WRITE_OPS[_row.write_op] += (_row,)

#: Margvia fields with no Shopify counterpart, by document path.
MARGVIA_ONLY: Final[tuple[str, ...]] = tuple(
    row.margvia for row in SHOPIFY_FIELD_MAP if row.direction == "margvia_only"
)


def to_shopify_price(list_price: float, discount_pct: float) -> tuple[str, str | None]:
    """Margvia's (list price, markdown) as Shopify's (price, compareAtPrice).

    ``compareAtPrice`` is returned as ``None`` rather than omitted when there is
    no markdown: Shopify keeps the previous compare-at until it is explicitly
    cleared, so omitting it would leave a strikethrough advertising a discount
    that no longer exists.
    """
    effective = round(list_price * (1.0 - discount_pct), 2)
    compare_at = f"{list_price:.2f}" if discount_pct > 0 else None
    return f"{effective:.2f}", compare_at


def from_shopify_price(price: float, compare_at: float | None) -> tuple[float, float]:
    """Shopify's (price, compareAtPrice) as Margvia's (list price, markdown).

    The exact inverse of :func:`to_shopify_price`. Reading ``price`` into the
    list price while also deriving the markdown from ``compareAtPrice`` — the
    obvious-looking translation — makes every consumer apply the discount a
    second time, because Margvia's effective price is
    ``price * (1 - discount_pct)``.
    """
    if compare_at is not None and compare_at > price > 0:
        return float(compare_at), round(1.0 - price / compare_at, 4)
    return float(price), 0.0


def field_map(margvia_path: str) -> FieldMap:
    """The row for ``<collection>.<field>``; raises when the field is unmapped."""
    for row in SHOPIFY_FIELD_MAP:
        if row.margvia == margvia_path:
            return row
    raise KeyError(
        f"{margvia_path!r} is not in the Shopify field map: add the row before "
        "reading or writing it across the boundary"
    )
