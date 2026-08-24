"""Typed projection of authenticated Shopify webhooks into Margvia commerce facts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from margvia_platform.ports import Platform
from pydantic import BaseModel, ConfigDict, Field

from .event_service import (
    CheckoutIn,
    EventService,
    InventorySnapshotIn,
    OrderIn,
    OrderItemIn,
)
from .shopify_sync import ShopifyCatalogSync

SHOPIFY_ORDER_STATES = "shopify_order_states"
ORDERS = "orders"
SOURCE = "shopify"


def _id_tail(value: str | int) -> str:
    return str(value).rsplit("/", 1)[-1]


class ShopifyLineItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int | str | None = None
    variant_id: int | str | None = None
    sku: str | None = None
    quantity: int = Field(ge=1)
    price: float = Field(ge=0)
    total_discount: float = Field(default=0.0, ge=0)


class ShopifyOrderPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int | str
    financial_status: str | None = None
    updated_at: datetime | None = None
    line_items: list[ShopifyLineItem] = Field(default_factory=list)


class ShopifyCheckoutPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    token: str = Field(min_length=1)
    total_price: float = Field(default=0.0, ge=0)


class ShopifyInventoryLevelPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    inventory_item_id: int | str
    location_id: int | str
    available: int
    updated_at: datetime


@dataclass(frozen=True)
class ShopifyWebhookContext:
    topic: str
    webhook_id: str
    shop_domain: str


class ShopifyBridgeService:
    """Code-controlled Shopify state projection; raw payloads never reach domain services."""

    def __init__(self, platform: Platform, events: EventService) -> None:
        self._platform = platform
        self._store = platform.store
        self._settings = platform.settings
        self._events = events
        self._links = ShopifyCatalogSync(platform)

    async def handle(self, context: ShopifyWebhookContext, payload: dict[str, Any]) -> dict:
        if context.topic in {"orders/create", "orders/paid", "orders/cancelled"}:
            order = ShopifyOrderPayload.model_validate(payload)
            return await self._handle_order(context, order)
        if context.topic == "inventory_levels/update":
            inventory = ShopifyInventoryLevelPayload.model_validate(payload)
            return await self._handle_inventory(context, inventory)
        if context.topic == "checkouts/create":
            checkout = ShopifyCheckoutPayload.model_validate(payload)
            return await self._handle_checkout(context, checkout)
        return {"applied": False, "topic": context.topic, "detail": "topic not mapped"}

    def _envelope(
        self,
        context: ShopifyWebhookContext,
        payload_id: str,
        *,
        occurred_at: datetime | None = None,
    ) -> dict[str, Any]:
        return {
            "event_id": f"evt_shop_{context.webhook_id or payload_id}",
            "occurred_at": occurred_at,
            "source": SOURCE,
            "source_context": {
                "topic": context.topic,
                "shop_domain": context.shop_domain,
                "webhook_id": context.webhook_id,
            },
        }

    @staticmethod
    def _order_id(payload: ShopifyOrderPayload) -> str:
        return f"ord_shop_{_id_tail(payload.id)}"

    def _state_doc(
        self,
        context: ShopifyWebhookContext,
        payload: ShopifyOrderPayload,
        *,
        status: str,
        projection_applied: bool,
        cancellation_projected: bool = False,
    ) -> dict[str, Any]:
        updated_at = payload.updated_at or self._platform.clock.now()
        if updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=UTC)
        return {
            "order_id": self._order_id(payload),
            "upstream_order_id": _id_tail(payload.id),
            "store_id": self._settings.store_id,
            "status": status,
            "financial_status": (payload.financial_status or "").lower(),
            "shopify_updated_at": updated_at.astimezone(UTC).isoformat(),
            "last_webhook_id": context.webhook_id,
            "projection_applied": projection_applied,
            "cancellation_projected": cancellation_projected,
            "schema_version": 1,
        }

    async def _handle_order(
        self,
        context: ShopifyWebhookContext,
        payload: ShopifyOrderPayload,
    ) -> dict:
        order_id = self._order_id(payload)
        state = await self._store.get(SHOPIFY_ORDER_STATES, order_id)
        if state is not None and state.get("last_webhook_id") == context.webhook_id:
            effect_complete = state.get("status") != "cancelled" or state.get(
                "cancellation_projected", False
            )
            if effect_complete:
                return {
                    "applied": False,
                    "topic": context.topic,
                    "order_id": order_id,
                    "event_id": None,
                    "deduplicated": True,
                }

        if context.topic == "orders/cancelled":
            return await self._cancel_order(context, payload, state)

        if state is not None and state.get("status") == "cancelled":
            return {
                "applied": False,
                "topic": context.topic,
                "order_id": order_id,
                "detail": "order already cancelled",
                "deduplicated": False,
            }

        if state is not None and state.get("projection_applied"):
            updated = self._state_doc(
                context,
                payload,
                status="paid",
                projection_applied=True,
            )
            await self._store.put(SHOPIFY_ORDER_STATES, order_id, updated)
            return {
                "applied": False,
                "topic": context.topic,
                "order_id": order_id,
                "event_id": None,
                "deduplicated": True,
            }

        financial_status = (
            "paid" if context.topic == "orders/paid" else (payload.financial_status or "").lower()
        )
        if financial_status != "paid":
            await self._store.put(
                SHOPIFY_ORDER_STATES,
                order_id,
                self._state_doc(
                    context,
                    payload,
                    status="pending",
                    projection_applied=False,
                ),
            )
            return {
                "applied": False,
                "topic": context.topic,
                "order_id": order_id,
                "detail": "payment pending",
                "deduplicated": False,
            }

        items = await self._map_order_lines(payload.line_items)
        if items is None:
            await self._store.put(
                SHOPIFY_ORDER_STATES,
                order_id,
                self._state_doc(
                    context,
                    payload,
                    status="mapping_error",
                    projection_applied=False,
                ),
            )
            return {
                "applied": False,
                "topic": context.topic,
                "order_id": order_id,
                "detail": "order contains an unmapped line",
                "deduplicated": False,
            }

        result = await self._events.ingest_order(
            OrderIn(
                order_id=order_id,
                items=items,
                **self._envelope(
                    context,
                    _id_tail(payload.id),
                    occurred_at=payload.updated_at,
                ),
            ),
            adjust_inventory=False,
        )
        await self._store.put(
            SHOPIFY_ORDER_STATES,
            order_id,
            self._state_doc(
                context,
                payload,
                status="paid",
                projection_applied=True,
            ),
        )
        return {
            "applied": not result["deduplicated"],
            "topic": context.topic,
            **result,
        }

    async def _map_order_lines(
        self, lines: list[ShopifyLineItem]
    ) -> list[OrderItemIn] | None:
        if not lines:
            return None
        items: list[OrderItemIn] = []
        for line in lines:
            link = None
            if line.variant_id is not None:
                link = await self._links.link_for_variant(str(line.variant_id))
            if link is None and line.sku:
                link = await self._links.link_for_external_sku(line.sku)
            if link is None:
                return None
            items.append(
                OrderItemIn(
                    sku=str(link["sku"]),
                    quantity=line.quantity,
                    unit_price=line.price,
                    item_discount=line.total_discount,
                )
            )
        return items

    async def _cancel_order(
        self,
        context: ShopifyWebhookContext,
        payload: ShopifyOrderPayload,
        state: dict[str, Any] | None,
    ) -> dict:
        order_id = self._order_id(payload)
        local_order = await self._store.get(ORDERS, order_id)
        cancellation_projected = local_order is None or local_order.get("status") == "cancelled"
        await self._store.put(
            SHOPIFY_ORDER_STATES,
            order_id,
            self._state_doc(
                context,
                payload,
                status="cancelled",
                projection_applied=bool(state and state.get("projection_applied")),
                cancellation_projected=cancellation_projected,
            ),
        )
        if local_order is None:
            return {
                "applied": True,
                "topic": context.topic,
                "order_id": order_id,
                "event_id": None,
                "deduplicated": False,
                "pending_projection": True,
            }
        if local_order.get("status") == "cancelled":
            return {
                "applied": False,
                "topic": context.topic,
                "order_id": order_id,
                "event_id": None,
                "deduplicated": True,
            }

        result = await self._events.ingest_order(
            OrderIn(
                order_id=order_id,
                status="cancelled",
                **self._envelope(
                    context,
                    _id_tail(payload.id),
                    occurred_at=payload.updated_at,
                ),
            ),
            adjust_inventory=False,
        )
        final_state = await self._store.get(SHOPIFY_ORDER_STATES, order_id)
        assert final_state is not None
        await self._store.patch(
            SHOPIFY_ORDER_STATES,
            order_id,
            {"cancellation_projected": True},
            expected_version=int(final_state["_version"]),
        )
        return {"applied": not result["deduplicated"], "topic": context.topic, **result}

    async def _handle_inventory(
        self,
        context: ShopifyWebhookContext,
        payload: ShopifyInventoryLevelPayload,
    ) -> dict:
        configured_location = self._settings.shopify_location_id
        assert configured_location is not None
        if _id_tail(payload.location_id) != _id_tail(configured_location):
            return {
                "applied": False,
                "topic": context.topic,
                "detail": "location not configured",
                "deduplicated": False,
            }
        link = await self._links.link_for_inventory_item(str(payload.inventory_item_id))
        if link is None:
            return {
                "applied": False,
                "topic": context.topic,
                "detail": "unknown inventory_item_id (run the catalog sync first)",
                "deduplicated": False,
            }
        result = await self._events.ingest_inventory_snapshot(
            InventorySnapshotIn(
                sku=str(link["sku"]),
                on_hand=max(0, payload.available),
                source_updated_at=payload.updated_at,
                location_id=configured_location,
                **self._envelope(
                    context,
                    f"{payload.inventory_item_id}_{payload.available}",
                    occurred_at=payload.updated_at,
                ),
            )
        )
        return {"topic": context.topic, **result}

    async def _handle_checkout(
        self,
        context: ShopifyWebhookContext,
        payload: ShopifyCheckoutPayload,
    ) -> dict:
        checkout_id = f"chk_shop_{payload.token}"
        result = await self._events.ingest_checkout(
            CheckoutIn(
                checkout_id=checkout_id,
                status="started",
                cart_value=payload.total_price,
                **self._envelope(context, payload.token),
            )
        )
        return {
            "applied": not result["deduplicated"],
            "topic": context.topic,
            **result,
        }
