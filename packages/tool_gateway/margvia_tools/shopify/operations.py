"""Atomic Shopify Admin operations — one per mutation, nothing bundled.

Each operation here is the smallest unit of change the Admin API accepts: one
mutation, its exact input shape, the access scope it needs and the inverse that
undoes it. Nothing in this module knows about incidents, plans or policy; a
tool composes operations, and the composition is the only place business
meaning lives. That split is what lets the agent's vocabulary grow without the
adapter growing: a new merchandising action is a new composition of operations
that already exist and are already proven against the store.

Every mutation and input shape in this module was verified against a live
Shopify store on API version 2026-07 (``docs/shopify-tools.md`` records the
probe), except the two marked *probe pending* below, which have not yet been
exercised against the store. Two of the probed ones are not what the docs
suggest and cost real time:

- ``inventorySetQuantities`` requires ``changeFromQuantity`` per entry AND the
  field-level ``@idempotent(key:)`` directive; without the directive the call is
  rejected outright.
- ``inventoryAdjustQuantities`` and ``inventoryTransferCreate`` carry the same
  two demands: every inventory change entry must state the quantity it expects
  to find (``changeFromQuantity``), and the mutation is refused without the
  ``@idempotent`` directive. The expected quantity is not ceremony — it is what
  makes a write reject a shelf that moved under it.
- ``marketingActivityUpsertExternal`` rejects a non-hierarchical activity that
  carries neither UTM parameters nor a URL parameter value, so every campaign
  operation sends UTM.

The Admin API has no request-level idempotency key. Where an operation is
naturally idempotent it is written that way instead (upsert by ``remoteId``,
absolute set with an expected-from quantity, a discount addressed by a stable
title), and the Tool Gateway's own idempotency ledger stops a redelivered plan
step from ever reaching this module twice.
"""

from dataclasses import dataclass
from typing import Any, Final

from .protocol import ShopifyGraphQL


class ShopifyWriteError(RuntimeError):
    """A Shopify mutation returned ``userErrors`` or an unusable payload."""

    def __init__(self, operation: str, detail: str) -> None:
        super().__init__(f"shopify operation {operation!r} failed: {detail}")
        self.operation = operation
        self.detail = detail


@dataclass(frozen=True)
class ShopifyOperation:
    """One Admin mutation: what it is called, what it needs, what it undoes."""

    #: Name used by ``margvia_domain.shopify_map`` rows and the action ledger.
    name: str
    #: The Admin GraphQL mutation this operation issues.
    mutation: str
    #: Access scope the custom app must have been granted.
    scope: str
    #: Top-level field of the mutation response that carries ``userErrors``.
    payload_key: str
    #: Name of the operation that reverses this one (None when self-inverse).
    inverse: str | None
    #: One line, in the vocabulary a merchant would use.
    summary: str


# -- products and variants -------------------------------------------------

SET_VARIANT_PRICE: Final = ShopifyOperation(
    name="set_variant_price",
    mutation="""
        mutation MargviaSetVariantPrice($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
          productVariantsBulkUpdate(productId: $productId, variants: $variants) {
            productVariants { id price compareAtPrice }
            userErrors { field message }
          }
        }
    """,
    scope="write_products",
    payload_key="productVariantsBulkUpdate",
    inverse="set_variant_price",
    summary="set what a variant costs the customer, and the struck-through price beside it",
)

SET_PRODUCT_STATUS: Final = ShopifyOperation(
    name="set_product_status",
    mutation="""
        mutation MargviaSetProductStatus($product: ProductUpdateInput!) {
          productUpdate(product: $product) {
            product { id status }
            userErrors { field message }
          }
        }
    """,
    scope="write_products",
    payload_key="productUpdate",
    inverse="set_product_status",
    summary="publish a product to the storefront or take it down",
)

SET_PRODUCT_COLLECTIONS: Final = ShopifyOperation(
    name="set_product_collections",
    mutation="""
        mutation MargviaSetProductCollections($product: ProductUpdateInput!) {
          productUpdate(product: $product) {
            product { id collections(first: 20) { nodes { id handle } } }
            userErrors { field message }
          }
        }
    """,
    scope="write_products",
    payload_key="productUpdate",
    inverse="set_product_collections",
    summary="put a product into a collection, or take it out",
)

# -- inventory -------------------------------------------------------------

SET_INVENTORY_QUANTITY: Final = ShopifyOperation(
    name="set_inventory_quantity",
    mutation="""
        mutation MargviaSetInventory($input: InventorySetQuantitiesInput!, $key: String!) {
          inventorySetQuantities(input: $input) @idempotent(key: $key) {
            inventoryAdjustmentGroup { createdAt reason }
            userErrors { field message }
          }
        }
    """,
    scope="write_inventory",
    payload_key="inventorySetQuantities",
    inverse="set_inventory_quantity",
    summary="set the units on the shelf at a location to an exact number",
)

ADJUST_INVENTORY_QUANTITY: Final = ShopifyOperation(
    name="adjust_inventory_quantity",
    mutation="""
        mutation MargviaAdjustInventory($input: InventoryAdjustQuantitiesInput!, $key: String!) {
          inventoryAdjustQuantities(input: $input) @idempotent(key: $key) {
            inventoryAdjustmentGroup { createdAt reason changes { name delta } }
            userErrors { field message }
          }
        }
    """,
    scope="write_inventory",
    payload_key="inventoryAdjustQuantities",
    inverse="adjust_inventory_quantity",
    summary="move the units on the shelf up or down by a delta",
)

CREATE_INVENTORY_TRANSFER: Final = ShopifyOperation(
    name="create_inventory_transfer",
    mutation="""
        mutation MargviaCreateTransfer($input: InventoryTransferCreateInput!, $key: String!) {
          inventoryTransferCreate(input: $input) @idempotent(key: $key) {
            inventoryTransfer { id status referenceName }
            userErrors { field message }
          }
        }
    """,
    scope="write_inventory_transfers",
    payload_key="inventoryTransferCreate",
    inverse="delete_inventory_transfer",
    summary="open a stock transfer so the merchant sees units on the way",
)

# Probe pending. ``inventoryTransferCreate`` opens a DRAFT; once the merchant
# marks it in transit or received, Shopify refuses the delete and the rollback
# fails with the store's own words — the goods are moving, and the honest
# record is that the local lot cannot be cancelled either.
DELETE_INVENTORY_TRANSFER: Final = ShopifyOperation(
    name="delete_inventory_transfer",
    mutation="""
        mutation MargviaDeleteTransfer($id: ID!) {
          inventoryTransferDelete(id: $id) {
            deletedId
            userErrors { field message }
          }
        }
    """,
    scope="write_inventory_transfers",
    payload_key="inventoryTransferDelete",
    inverse=None,
    summary="withdraw a stock transfer the merchant has not started moving",
)

# -- discounts -------------------------------------------------------------
#
# A discount the agent created is reversed by deactivating it, never by
# deleting it: the same id can then be reactivated, and the merchant keeps a
# record in their admin of what ran on their storefront. That is also the PRD
# section 17 reversal for a created resource
# (``margvia_tools.compensation``), so the inverse named below is the one a
# rollback can actually perform.

CREATE_FREE_SHIPPING_DISCOUNT: Final = ShopifyOperation(
    name="create_free_shipping_discount",
    mutation="""
        mutation MargviaCreateFreeShipping($discount: DiscountAutomaticFreeShippingInput!) {
          discountAutomaticFreeShippingCreate(freeShippingAutomaticDiscount: $discount) {
            automaticDiscountNode { id }
            userErrors { field message }
          }
        }
    """,
    scope="write_discounts",
    payload_key="discountAutomaticFreeShippingCreate",
    inverse="set_discount_inactive",
    summary="offer free shipping above an order subtotal",
)

UPDATE_FREE_SHIPPING_DISCOUNT: Final = ShopifyOperation(
    name="update_free_shipping_discount",
    mutation="""
        mutation MargviaUpdateFreeShipping($id: ID!, $discount: DiscountAutomaticFreeShippingInput!) {
          discountAutomaticFreeShippingUpdate(id: $id, freeShippingAutomaticDiscount: $discount) {
            automaticDiscountNode { id }
            userErrors { field message }
          }
        }
    """,
    scope="write_discounts",
    payload_key="discountAutomaticFreeShippingUpdate",
    inverse="update_free_shipping_discount",
    summary="move the order subtotal at which shipping becomes free",
)

CREATE_BXGY_DISCOUNT: Final = ShopifyOperation(
    name="create_bxgy_discount",
    mutation="""
        mutation MargviaCreateBxgy($discount: DiscountAutomaticBxgyInput!) {
          discountAutomaticBxgyCreate(automaticBxgyDiscount: $discount) {
            automaticDiscountNode { id }
            userErrors { field message }
          }
        }
    """,
    scope="write_discounts",
    payload_key="discountAutomaticBxgyCreate",
    inverse="set_discount_inactive",
    summary="bundle products: buy these, get that at a discount",
)

# Probe pending. Member changes travel as ``productsToAdd`` /
# ``productsToRemove`` on each side's ``items.products``; a side the input
# omits is left as it is.
UPDATE_BXGY_DISCOUNT: Final = ShopifyOperation(
    name="update_bxgy_discount",
    mutation="""
        mutation MargviaUpdateBxgy($id: ID!, $discount: DiscountAutomaticBxgyInput!) {
          discountAutomaticBxgyUpdate(id: $id, automaticBxgyDiscount: $discount) {
            automaticDiscountNode { id }
            userErrors { field message }
          }
        }
    """,
    scope="write_discounts",
    payload_key="discountAutomaticBxgyUpdate",
    inverse="update_bxgy_discount",
    summary="change which products a bundle covers, and how deep its saving is",
)

SET_DISCOUNT_ACTIVE: Final = ShopifyOperation(
    name="set_discount_active",
    mutation="""
        mutation MargviaActivateDiscount($id: ID!) {
          discountAutomaticActivate(id: $id) {
            automaticDiscountNode { id }
            userErrors { field message }
          }
        }
    """,
    scope="write_discounts",
    payload_key="discountAutomaticActivate",
    inverse="set_discount_inactive",
    summary="turn an existing discount back on",
)

SET_DISCOUNT_INACTIVE: Final = ShopifyOperation(
    name="set_discount_inactive",
    mutation="""
        mutation MargviaDeactivateDiscount($id: ID!) {
          discountAutomaticDeactivate(id: $id) {
            automaticDiscountNode { id }
            userErrors { field message }
          }
        }
    """,
    scope="write_discounts",
    payload_key="discountAutomaticDeactivate",
    inverse="set_discount_active",
    summary="turn a discount off without losing it",
)

# -- storefront layout -----------------------------------------------------

SET_COLLECTION_SORT_MANUAL: Final = ShopifyOperation(
    name="set_collection_sort_manual",
    mutation="""
        mutation MargviaCollectionManual($collection: CollectionUpdateInput!) {
          collectionUpdate(collection: $collection) {
            collection { id sortOrder }
            userErrors { field message }
          }
        }
    """,
    scope="write_products",
    payload_key="collectionUpdate",
    inverse="set_collection_sort_manual",
    summary="let the collection keep a hand-picked order",
)

REORDER_COLLECTION_PRODUCTS: Final = ShopifyOperation(
    name="reorder_collection_products",
    mutation="""
        mutation MargviaReorderCollection($id: ID!, $moves: [MoveInput!]!) {
          collectionReorderProducts(id: $id, moves: $moves) {
            job { id done }
            userErrors { field message }
          }
        }
    """,
    scope="write_products",
    payload_key="collectionReorderProducts",
    inverse="reorder_collection_products",
    summary="decide which products lead the storefront",
)

# -- shop configuration ----------------------------------------------------

SET_SHOP_METAFIELD: Final = ShopifyOperation(
    name="set_shop_metafield",
    mutation="""
        mutation MargviaSetMetafield($metafields: [MetafieldsSetInput!]!) {
          metafieldsSet(metafields: $metafields) {
            metafields { id namespace key value }
            userErrors { field message }
          }
        }
    """,
    scope="write_products",
    payload_key="metafieldsSet",
    inverse="set_shop_metafield",
    summary="store a piece of storefront copy the theme reads",
)

# -- marketing -------------------------------------------------------------

UPSERT_MARKETING_ACTIVITY: Final = ShopifyOperation(
    name="upsert_marketing_activity",
    mutation="""
        mutation MargviaUpsertActivity($input: MarketingActivityUpsertExternalInput!) {
          marketingActivityUpsertExternal(input: $input) {
            marketingActivity { id title status }
            userErrors { field message }
          }
        }
    """,
    scope="write_marketing_events",
    payload_key="marketingActivityUpsertExternal",
    inverse="upsert_marketing_activity",
    summary="create or update a campaign in the merchant's marketing report",
)

DELETE_MARKETING_ACTIVITY: Final = ShopifyOperation(
    name="delete_marketing_activity",
    mutation="""
        mutation MargviaDeleteActivity($remoteId: String!) {
          marketingActivityDeleteExternal(remoteId: $remoteId) {
            deletedMarketingActivityId
            userErrors { field message }
          }
        }
    """,
    scope="write_marketing_events",
    payload_key="marketingActivityDeleteExternal",
    inverse=None,
    summary="remove a campaign the agent created",
)

REPORT_MARKETING_ENGAGEMENT: Final = ShopifyOperation(
    name="report_marketing_engagement",
    mutation="""
        mutation MargviaReportEngagement($remoteId: String!, $engagement: MarketingEngagementInput!) {
          marketingEngagementCreate(remoteId: $remoteId, marketingEngagement: $engagement) {
            userErrors { field message }
          }
        }
    """,
    scope="write_marketing_events",
    payload_key="marketingEngagementCreate",
    inverse=None,
    summary="report a campaign's spend and results back to the merchant",
)


#: Every operation, by name. The registry a tool resolves against and the
#: registry ``tests/test_shopify_map.py`` checks the field map against.
OPERATIONS: Final[dict[str, ShopifyOperation]] = {
    op.name: op
    for op in (
        SET_VARIANT_PRICE,
        SET_PRODUCT_STATUS,
        SET_PRODUCT_COLLECTIONS,
        SET_INVENTORY_QUANTITY,
        ADJUST_INVENTORY_QUANTITY,
        CREATE_INVENTORY_TRANSFER,
        DELETE_INVENTORY_TRANSFER,
        CREATE_FREE_SHIPPING_DISCOUNT,
        UPDATE_FREE_SHIPPING_DISCOUNT,
        CREATE_BXGY_DISCOUNT,
        UPDATE_BXGY_DISCOUNT,
        SET_DISCOUNT_ACTIVE,
        SET_DISCOUNT_INACTIVE,
        SET_COLLECTION_SORT_MANUAL,
        REORDER_COLLECTION_PRODUCTS,
        SET_SHOP_METAFIELD,
        UPSERT_MARKETING_ACTIVITY,
        DELETE_MARKETING_ACTIVITY,
        REPORT_MARKETING_ENGAGEMENT,
    )
}

#: Scopes the operations collectively need, for the connection preflight.
REQUIRED_SCOPES: Final[frozenset[str]] = frozenset(op.scope for op in OPERATIONS.values())


async def execute(
    api: ShopifyGraphQL, operation: ShopifyOperation, variables: dict[str, Any]
) -> dict[str, Any]:
    """Run one operation and return its payload, raising on ``userErrors``.

    A Shopify ``userErrors`` entry is a rejected business change, not a
    transport failure: the store is unchanged and retrying the same input would
    be rejected the same way. It surfaces as :class:`ShopifyWriteError` so the
    calling tool fails its precondition rather than retrying.

    A transport-level failure is translated into the same exception here, at
    the one line that touches the connection. A missing access scope, an
    expired token or a query the Admin API refuses all arrive that way, and
    every one of them is the STORE refusing Margvia — reporting them as an
    internal fault would send the merchant looking for a bug instead of
    granting the scope. The translation happens in this module rather than in
    the gateway's exception handler because ``margvia_tools`` must never import
    ``margvia_platform.shopify`` to name its error type (see
    :mod:`margvia_tools.shopify.protocol`): the transport is known only
    structurally, so its failures are known only as "anything it raised".
    """
    try:
        data = await api.graphql(operation.mutation, variables)
    except ShopifyWriteError:
        # Margvia's own control flow (a wrapping transport that already
        # classified the failure) passes through with its detail intact.
        raise
    except Exception as exc:
        raise ShopifyWriteError(
            operation.name, f"the store did not answer the call: {type(exc).__name__}: {exc}"
        ) from exc
    payload = data.get(operation.payload_key)
    if payload is None:
        raise ShopifyWriteError(operation.name, f"no {operation.payload_key} in response: {data}")
    errors = payload.get("userErrors") or []
    if errors:
        detail = "; ".join(
            f"{'.'.join(e.get('field') or []) or 'input'}: {e.get('message')}" for e in errors
        )
        raise ShopifyWriteError(operation.name, detail)
    return payload


async def fetch(
    api: ShopifyGraphQL, purpose: str, query: str, variables: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Run one read query, translating a transport failure the same way.

    The reads a writer performs to address what already exists (which discount
    carries the agent's title, which collection is the front page) need their
    own access scopes, so they fail for exactly the reasons a mutation does. A
    read the store refuses must reach the merchant as a store refusal too,
    otherwise granting ``read_discounts`` never occurs to anyone.
    """
    try:
        return await api.graphql(query, variables)
    except ShopifyWriteError:
        raise
    except Exception as exc:
        raise ShopifyWriteError(
            purpose, f"the store did not answer the call: {type(exc).__name__}: {exc}"
        ) from exc
