"""Shared plumbing for tool implementations: apply I/O shapes and document shapes.

Commerce document shapes (read and written by the gateway; the ``commerce_api``
service reads the same shapes)
================================================================================

``products/{product_id}``
    :class:`margvia_domain.entities.Product` dump: ``{product_id, store_id, sku,
    name, category, unit_cost, price, discount_pct, elasticity, active,
    schema_version}`` plus store-managed ``_version`` / ``_updated_at``.

``inventory/{sku}``
    :class:`margvia_domain.entities.InventoryItem` dump: ``{sku, store_id,
    on_hand, reserved, safety_stock, inbound, stocked_at, schema_version}``.
    ``available = on_hand - reserved``.

``bundles/{bundle_id}``
    :class:`margvia_domain.entities.Bundle` dump: ``{bundle_id, store_id, name,
    product_skus, bundle_price, status ("active"|"paused"), created_at,
    schema_version}``, plus ``external_discount_id`` when the bundle was created
    in real-store mode: the global id of the Shopify buy-X-get-Y discount that
    expresses it, which is the only way ``pause_bundle`` can address that
    discount later.

``campaigns/{campaign_id}``
    :class:`margvia_domain.entities.Campaign` dump: ``{campaign_id, store_id,
    name, segment_id, status, budget, spend, attributable_revenue, recipients,
    conversions, started_at, paused_at, offer, schema_version}``. The gateway
    stores the campaign configuration under ``offer``:
    ``{product_or_bundle_id, offer_pct, daily_budget}`` and mirrors
    ``daily_budget`` into ``budget``.

``stores/{store_id}``
    Store configuration document::

        {
            "store_id": str,
            "storefront": {
                "featured_ids": [product_id, ...],        # promoted, shown first
                "product_order": [product_id, ...],       # full display order
                "featured_product_id": str | None,        # hero product
                "free_shipping_threshold": float | None,
                "checkout_message": str,
                "checkout_message_template_id": str | None,
            },
            "shipping_threshold_range": {"min": float, "max": float},
            "approved_checkout_templates": [str, ...],
            "segments": [
                {"segment_id": str, "name": str, "allowlisted": bool, "size": int},
                ...
            ],
            "schema_version": int,
        }

    ``shipping_threshold_range`` defaults to ``{0.0, 500.0}`` and
    ``approved_checkout_templates`` to :data:`DEFAULT_APPROVED_TEMPLATES` when
    the fields are absent. Customer segments live on the store document because
    PRD section 20 defines no dedicated segments collection.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from margvia_domain import InventoryAuthority, InventoryItem, project_inventory
from margvia_platform.ports import Clock, DocumentStore
from pydantic import BaseModel, ValidationError

from ..shopify.writer import Receipt, ShopifyWriter

logger = logging.getLogger(__name__)

PRODUCTS = "products"
INVENTORY = "inventory"
BUNDLES = "bundles"
CAMPAIGNS = "campaigns"
STORES = "stores"

DEFAULT_APPROVED_TEMPLATES: tuple[str, ...] = (
    "free_shipping_nudge",
    "low_stock_urgency",
    "bundle_promo",
    "reassurance",
    "seasonal_offer",
    "default",
)
"""Approved checkout-copy template family (PRD section 17 `update_checkout_message`)."""

DEFAULT_SHIPPING_THRESHOLD_RANGE: dict[str, float] = {"min": 0.0, "max": 500.0}
"""Configured free-shipping threshold range used when the store document has none."""


class PreconditionError(Exception):
    """A PRD section 17 tool precondition failed; no state was mutated.

    ``check`` names the failed precondition (e.g. ``PRODUCT_ACTIVE``) and
    ``evaluation`` carries the observed values so the ledger records why the
    call was rejected.
    """

    def __init__(self, check: str, message: str, evaluation: dict[str, Any] | None = None):
        super().__init__(message)
        self.check = check
        self.message = message
        self.evaluation = evaluation or {}


@dataclass
class EventDraft:
    """One child event a tool wants emitted after a successful mutation."""

    event_type: str
    entity_ids: list[str]
    payload: dict[str, Any]


@dataclass
class ApplyInput:
    """Everything a tool implementation needs to read and mutate state."""

    store: DocumentStore
    clock: Clock
    store_id: str
    params: BaseModel
    expected_resource_version: int | None = None
    inventory_authority: InventoryAuthority = "simulated"
    #: Present only in real-store mode. ``None`` is the simulated store, and a
    #: tool that ignores it behaves exactly as it did before Shopify existed —
    #: which is what keeps flag-off byte-identical.
    shopify: ShopifyWriter | None = None
    #: Stable URI for the action being executed, sent to Shopify as the
    #: reference document / idempotency key so a change in the store can be
    #: traced back to the decision that made it.
    action_uri: str | None = None


@dataclass
class ApplyOutput:
    """Result of a successful tool mutation, consumed by the executor."""

    before_state: dict[str, Any]
    after_state: dict[str, Any]
    resource_version: int
    rollback_payload: dict[str, Any]
    events: list[EventDraft]
    constraint_evaluation: dict[str, Any] = field(default_factory=dict)


async def write_through(
    inp: ApplyInput,
    apply_external: Callable[[ShopifyWriter], Awaitable[Receipt]],
) -> dict[str, Any] | None:
    """Apply the change in the real store BEFORE committing it locally.

    Order matters, and this is the whole argument for it. Shopify is the
    likeliest thing to refuse a change — a stale quantity, a missing scope, a
    price the store rejects — and refusing first means nothing happened
    anywhere: the tool fails cleanly and the action ledger's row is true. The
    reverse order would leave the store changed while the ledger recorded a
    failure, which is the one outcome an audit trail must never produce.

    Returns the receipt to record on the action, or ``None`` in simulated mode
    where the local write is the only write.
    """
    if inp.shopify is None:
        return None
    receipt = await apply_external(inp.shopify)
    return receipt.as_dict()


async def commit(
    inp: ApplyInput,
    collection: str,
    doc_id: str,
    data: dict[str, Any],
    expected_version: int,
    *,
    undo_external: Callable[[ShopifyWriter], Awaitable[Receipt]] | None = None,
) -> int:
    """Commit the local document, undoing the external write if the commit fails.

    The window between the external write and this commit is small but real,
    and two things can close it the wrong way. Another actor can bump the
    document's version in it (``VersionConflictError``); and the document
    store itself can refuse the write — on GCP, a transient Firestore error,
    arriving as whatever the adapter raised. In both the store has already
    changed, so the external change is reversed before the failure
    propagates, whatever its type: the executor files the row ``FAILED``
    either way, and a ``FAILED`` row over a live store change is the one
    outcome the write order exists to prevent. The original failure is what
    propagates; an undo that itself fails (the same outage, a 429 that
    outlived the retry) is logged AND written on the propagating error as
    ``shopify`` — ``{"store_keeps_the_change": True, "undo_failed": ...}`` —
    which the executor copies onto the ledger row: a store that kept a change
    the ledger calls ``FAILED`` is a divergence the row must state, the way
    the rollback path states one (``StoreReversedConflict``).
    """
    try:
        return await inp.store.put(collection, doc_id, data, expected_version=expected_version)
    except Exception as exc:
        if undo_external is not None and inp.shopify is not None:
            try:
                await undo_external(inp.shopify)
            except Exception as undo_exc:  # the commit failure is the error worth reporting
                logger.exception(
                    "could not reverse the Shopify write after a failed local commit",
                    extra={"collection": collection, "doc_id": doc_id},
                )
                exc.shopify = {  # type: ignore[attr-defined]
                    "store_keeps_the_change": True,
                    "undo_failed": f"{type(undo_exc).__name__}: {undo_exc}",
                }
        raise


async def read_back(
    inp: ApplyInput, collection: str, doc_id: str, data: dict[str, Any], version: int
) -> dict[str, Any]:
    """The document as committed: re-read when the store answers, rebuilt when it does not.

    This runs after :func:`commit` landed, so the change is applied in the
    store and in the document; a transient failure of the read must never
    fail the call. It would file ``FAILED`` over a change applied everywhere,
    with no rollback payload — a row nothing could reverse through the
    gateway (a redelivery re-executes and fails its precondition; a rollback
    refuses a row that is not ``SUCCESS``). The fallback is the data the
    commit wrote plus the version it returned, which is what the read would
    have answered.
    """
    try:
        doc = await inp.store.get(collection, doc_id)
    except Exception:  # the change landed; the read-back is a courtesy
        logger.exception(
            "could not read the committed document back; answering from the write",
            extra={"collection": collection, "doc_id": doc_id},
        )
        doc = None
    return doc or {**data, "_version": version}


def require(
    condition: bool, check: str, message: str, **evaluation: Any
) -> None:
    """Raise :class:`PreconditionError` with observed values unless ``condition`` holds."""
    if not condition:
        raise PreconditionError(check, message, evaluation)


def doc_version(doc: dict[str, Any] | None) -> int:
    """Current optimistic-concurrency version of ``doc`` (0 for a missing document)."""
    if doc is None:
        return 0
    return int(doc.get("_version", 0))


def resolve_expected_version(current: dict[str, Any] | None, requested: int | None) -> int:
    """Version to assert on write: the caller's expectation, else the version just read."""
    return requested if requested is not None else doc_version(current)


async def get_product_by_sku(
    store: DocumentStore, store_id: str, sku: str
) -> dict[str, Any] | None:
    """Look up a product document by SKU (documents are keyed by ``product_id``)."""
    docs = await store.query(
        PRODUCTS, [("store_id", "==", store_id), ("sku", "==", sku)], limit=1
    )
    return docs[0] if docs else None


async def require_active_product_by_sku(
    store: DocumentStore, store_id: str, sku: str
) -> dict[str, Any]:
    """Return the active product for ``sku`` or raise a precondition error."""
    product = await get_product_by_sku(store, store_id, sku)
    require(product is not None, "PRODUCT_EXISTS", f"no product with sku {sku!r}", sku=sku)
    assert product is not None
    require(
        bool(product.get("active")),
        "PRODUCT_ACTIVE",
        f"product {sku!r} is not active",
        sku=sku,
        active=product.get("active"),
    )
    return product


async def available_stock(
    store: DocumentStore,
    sku: str,
    *,
    as_of: date | datetime,
    authority: InventoryAuthority = "simulated",
) -> int:
    """Projected available units for ``sku`` (0 for missing or invalid data)."""
    inventory = await store.get(INVENTORY, sku)
    if inventory is None:
        return 0
    allowed = InventoryItem.model_fields.keys()
    try:
        item = InventoryItem.model_validate(
            {key: value for key, value in inventory.items() if key in allowed}
        )
    except ValidationError:
        return 0
    return project_inventory(item, as_of, authority=authority).available


def default_storefront() -> dict[str, Any]:
    """Default ``storefront`` section for a store document that has none."""
    return {
        "featured_ids": [],
        "product_order": [],
        "featured_product_id": None,
        "free_shipping_threshold": None,
        "checkout_message": "",
        "checkout_message_template_id": None,
    }


def default_store_doc(store_id: str) -> dict[str, Any]:
    """Skeleton ``stores/{store_id}`` document (see module docstring for the shape)."""
    return {
        "store_id": store_id,
        "storefront": default_storefront(),
        "shipping_threshold_range": dict(DEFAULT_SHIPPING_THRESHOLD_RANGE),
        "approved_checkout_templates": list(DEFAULT_APPROVED_TEMPLATES),
        "segments": [],
        "schema_version": 1,
    }


async def load_store_doc(store: DocumentStore, store_id: str) -> dict[str, Any]:
    """Load ``stores/{store_id}``, filling in defaults for missing storefront keys.

    A missing document yields the default skeleton (version 0), so storefront
    tools work against a freshly seeded store without a separate bootstrap step.
    """
    doc = await store.get(STORES, store_id)
    if doc is None:
        return default_store_doc(store_id)
    storefront = {**default_storefront(), **(doc.get("storefront") or {})}
    return {**doc, "storefront": storefront}
