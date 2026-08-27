"""Atomic, server-controlled simulated purchases from the demo storefront."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from hashlib import sha256
from typing import Any
from uuid import UUID

from margvia_domain import (
    InventoryItem,
    Order,
    OrderItem,
    Product,
    consume_inventory,
    new_id,
    project_inventory,
)
from margvia_domain.business_clock import business_now
from margvia_events import RawEvent
from margvia_events.factory import envelope_attributes
from margvia_forecasting import net_revenue
from margvia_obs import attrs_inject, business_span
from margvia_platform.ports import Platform, Txn
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .event_service import EVENTS_COLLECTION, INVENTORY, ORDERS, PRODUCTS, EventService

logger = logging.getLogger(__name__)


class StorefrontPurchaseIn(BaseModel):
    """The complete browser-owned purchase input; all commerce facts are server-owned."""

    model_config = ConfigDict(extra="forbid")

    purchase_id: UUID
    product_id: str = Field(min_length=1)
    quantity: int = Field(ge=1, le=5)


class StorefrontPurchaseResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purchase_id: UUID
    order_id: str
    event_id: str
    product_id: str
    sku: str
    quantity: int
    unit_price: float
    total: float
    available_after: int
    deduplicated: bool


class StorefrontPurchaseError(Exception):
    """A purchase policy/stock check failed with a stable public error code."""

    def __init__(
        self,
        code: str,
        status_code: int,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.message = message
        self.details = details or {}

    def as_detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.details}


@dataclass(frozen=True, slots=True)
class PreparedPurchase:
    result: StorefrontPurchaseResult
    event: RawEvent
    publish_attributes: dict[str, str]
    should_dispatch: bool


@dataclass(frozen=True, slots=True)
class _TransactionResult:
    result: StorefrontPurchaseResult
    event: RawEvent
    should_dispatch: bool


def purchase_suffix(store_id: str, purchase_id: UUID) -> str:
    """Stable canonical suffix shared by the purchase's order and event IDs."""
    value = f"{store_id}:{str(purchase_id)}".encode()
    return sha256(value).hexdigest()[:12]


def _parse_model[TModel: BaseModel](model_type: type[TModel], doc: dict) -> TModel:
    allowed = model_type.model_fields.keys()
    return model_type.model_validate({key: value for key, value in doc.items() if key in allowed})


class StorefrontPurchaseService:
    """Validate and commit one purchase before preparing its post-response dispatch."""

    def __init__(self, platform: Platform, event_service: EventService) -> None:
        self._platform = platform
        self._store = platform.store
        self._settings = platform.settings
        self._clock = platform.clock
        self._events = event_service

    async def purchase(self, body: StorefrontPurchaseIn) -> PreparedPurchase:
        if self._settings.shopify_enabled:
            raise StorefrontPurchaseError(
                "PURCHASES_DISABLED",
                409,
                "Simulated purchases are disabled while Shopify is authoritative.",
            )

        store_id = self._settings.store_id
        occurred_at = await business_now(self._store, store_id, self._clock.now())
        suffix = purchase_suffix(store_id, body.purchase_id)
        order_id = f"ord_{suffix}"
        event_id = f"evt_{suffix}"
        correlation_id = new_id("corr")

        with business_span(
            "commerce.storefront_purchase",
            {
                "store_id": store_id,
                "product_id": body.product_id,
                "quantity": body.quantity,
                "event_id": event_id,
            },
        ):

            async def commit(txn: Txn) -> _TransactionResult:
                existing_event = await txn.get(EVENTS_COLLECTION, event_id)
                existing_order = await txn.get(ORDERS, order_id)
                product_doc = await txn.get(PRODUCTS, body.product_id)
                sku = str(product_doc.get("sku", "")) if product_doc else ""
                inventory_doc = await txn.get(INVENTORY, sku) if sku else None

                if existing_event is not None:
                    return self._replay(
                        body,
                        order_id=order_id,
                        event_id=event_id,
                        existing_event=existing_event,
                        existing_order=existing_order,
                    )
                if existing_order is not None:
                    raise self._conflict(body.purchase_id)

                product = self._product(product_doc, body.product_id, store_id)
                inventory = self._inventory(inventory_doc, store_id)
                available = (
                    project_inventory(inventory, occurred_at).available
                    if inventory is not None
                    else 0
                )
                if inventory is None or body.quantity > available:
                    raise StorefrontPurchaseError(
                        "INSUFFICIENT_STOCK",
                        409,
                        f"Only {available} units are available.",
                        details={"available": available},
                    )

                unit_price = round(product.price * (1.0 - product.discount_pct), 2)
                order_item = OrderItem(
                    sku=product.sku,
                    quantity=body.quantity,
                    unit_price=unit_price,
                    unit_cost=product.unit_cost,
                )
                changed_inventory = consume_inventory(
                    inventory,
                    quantity=body.quantity,
                    as_of=occurred_at,
                )
                available_after = project_inventory(
                    changed_inventory,
                    occurred_at,
                ).available
                total = round(float(net_revenue([order_item])), 2)
                order = Order(
                    order_id=order_id,
                    store_id=store_id,
                    items=[order_item],
                    occurred_at=occurred_at,
                )
                event = self._events.build_root_event(
                    "order.created",
                    [order_id, product.sku],
                    {
                        "order_id": order_id,
                        "session_id": None,
                        "campaign_id": None,
                        "net_revenue": total,
                        "inventory_available_after": available_after,
                        "items": [order_item.model_dump(mode="json")],
                    },
                    occurred_at=occurred_at,
                    source="storefront",
                    source_context={
                        "surface": "product_detail",
                        "purchase_id": str(body.purchase_id),
                        "product_id": product.product_id,
                        "quantity": body.quantity,
                    },
                    event_id=event_id,
                    correlation_id=correlation_id,
                )

                await txn.put(
                    ORDERS,
                    order_id,
                    order.model_dump(mode="json"),
                    expected_version=0,
                )
                await txn.patch(
                    INVENTORY,
                    product.sku,
                    {
                        "on_hand": changed_inventory.on_hand,
                        "inbound": [
                            lot.model_dump(mode="json")
                            for lot in changed_inventory.inbound
                        ],
                    },
                    expected_version=int(inventory_doc["_version"]),
                )
                await txn.put(
                    EVENTS_COLLECTION,
                    event_id,
                    event.model_dump(mode="json"),
                    expected_version=0,
                )
                return _TransactionResult(
                    result=StorefrontPurchaseResult(
                        purchase_id=body.purchase_id,
                        order_id=order_id,
                        event_id=event_id,
                        product_id=product.product_id,
                        sku=product.sku,
                        quantity=body.quantity,
                        unit_price=unit_price,
                        total=total,
                        available_after=available_after,
                        deduplicated=False,
                    ),
                    event=event,
                    should_dispatch=True,
                )

            committed = await self._store.run_transaction(commit)
            attributes = attrs_inject(envelope_attributes(committed.event))
            return PreparedPurchase(
                result=committed.result,
                event=committed.event,
                publish_attributes=attributes,
                should_dispatch=committed.should_dispatch,
            )

    async def dispatch(self, event: RawEvent, attributes: dict[str, str]) -> None:
        """Publish a committed purchase without changing its shopper result."""
        with business_span(
            "commerce.storefront_purchase.dispatch",
            {
                "store_id": event.store_id,
                "event_id": event.event_id,
                "correlation_id": event.correlation_id,
                "root_trigger_id": event.root_trigger_id,
            },
        ):
            try:
                await self._events.publish_event(event, attributes=attributes)
            except Exception:
                logger.exception(
                    "storefront purchase dispatch failed: event_id=%s correlation_id=%s",
                    event.event_id,
                    event.correlation_id,
                )

    @staticmethod
    def _product(product_doc: dict | None, product_id: str, store_id: str) -> Product:
        if product_doc is None or product_doc.get("store_id") != store_id:
            raise StorefrontPurchaseError(
                "PRODUCT_NOT_FOUND",
                404,
                f"Product {product_id!r} was not found.",
            )
        try:
            product = _parse_model(Product, product_doc)
        except ValidationError as exc:
            raise StorefrontPurchaseError(
                "PRODUCT_NOT_FOUND",
                404,
                f"Product {product_id!r} was not found.",
            ) from exc
        if not product.active:
            raise StorefrontPurchaseError(
                "PRODUCT_INACTIVE",
                409,
                f"Product {product_id!r} is not active.",
            )
        return product

    @staticmethod
    def _inventory(inventory_doc: dict | None, store_id: str) -> InventoryItem | None:
        if inventory_doc is None or inventory_doc.get("store_id") != store_id:
            return None
        try:
            return _parse_model(InventoryItem, inventory_doc)
        except ValidationError:
            return None

    @staticmethod
    def _conflict(purchase_id: UUID) -> StorefrontPurchaseError:
        return StorefrontPurchaseError(
            "IDEMPOTENCY_CONFLICT",
            409,
            f"Purchase id {purchase_id} is already associated with another payload.",
        )

    def _replay(
        self,
        body: StorefrontPurchaseIn,
        *,
        order_id: str,
        event_id: str,
        existing_event: dict,
        existing_order: dict | None,
    ) -> _TransactionResult:
        context = existing_event.get("source_context") or {}
        payload = existing_event.get("payload") or {}
        items = payload.get("items") or []
        matches = (
            existing_order is not None
            and str(context.get("purchase_id")) == str(body.purchase_id)
            and str(context.get("product_id")) == body.product_id
            and int(context.get("quantity", -1)) == body.quantity
            and str(payload.get("order_id")) == order_id
            and len(items) == 1
        )
        if not matches:
            raise self._conflict(body.purchase_id)
        try:
            event = _parse_model(RawEvent, existing_event)
            item = OrderItem.model_validate(items[0])
            result = StorefrontPurchaseResult(
                purchase_id=body.purchase_id,
                order_id=order_id,
                event_id=event_id,
                product_id=body.product_id,
                sku=item.sku,
                quantity=body.quantity,
                unit_price=item.unit_price,
                total=float(payload["net_revenue"]),
                available_after=int(payload["inventory_available_after"]),
                deduplicated=True,
            )
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            raise self._conflict(body.purchase_id) from exc
        return _TransactionResult(
            result=result,
            event=event,
            should_dispatch="signal_worker" not in existing_event,
        )
