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
    schema_version}``.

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

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from margvia_domain import InventoryAuthority, InventoryItem, project_inventory
from margvia_platform.ports import Clock, DocumentStore
from pydantic import BaseModel, ValidationError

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


@dataclass
class ApplyOutput:
    """Result of a successful tool mutation, consumed by the executor."""

    before_state: dict[str, Any]
    after_state: dict[str, Any]
    resource_version: int
    rollback_payload: dict[str, Any]
    events: list[EventDraft]
    constraint_evaluation: dict[str, Any] = field(default_factory=dict)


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
