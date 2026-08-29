"""Commerce-event ingestion: the write path for raw operational events (PRD sections 12, 21).

Every commerce POST endpoint follows the same pipeline:

1. validate the typed payload;
2. idempotency guard — a client-supplied ``event_id`` already present in the
   immutable ``events`` log short-circuits to ``{"deduplicated": true}`` with
   no second mutation (PRD section 12.4);
3. apply the domain mutation to the document store (shapes documented in
   ``margvia_tools.tools.common``);
4. persist the :class:`margvia_events.RawEvent` (root event unless the payload
   carries causal fields) to the ``events`` collection;
5. publish it on ``settings.topic_commerce_events`` with the causal envelope
   attributes plus the active trace context (``attrs_inject``).

Raw events never invoke the model directly (PRD section 33.7): they only feed
the signal worker through the bus.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from typing import Any, Literal

from margvia_domain.business_clock import business_now
from margvia_domain.entities import (
    Checkout,
    InventoryItem,
    Order,
    OrderItem,
    WebSession,
)
from margvia_domain.ids import new_id
from margvia_domain.inventory import apply_inventory_delta
from margvia_events.envelope import RawEvent
from margvia_events.factory import (
    envelope_attributes,
    new_child_event,
    new_root_event,
)
from margvia_events.types import EventType
from margvia_forecasting import net_revenue
from margvia_obs import attrs_inject, bind_log_context, business_span
from margvia_platform.ports import Platform
from pydantic import BaseModel, ConfigDict, Field, ValidationError

logger = logging.getLogger(__name__)

EVENTS_COLLECTION = "events"
ORDERS = "orders"
INVENTORY = "inventory"
PRODUCTS = "products"
SESSIONS = "sessions"
CHECKOUTS = "checkouts"
CAMPAIGNS = "campaigns"
GOALS = "goals"

PRODUCER_SERVICE = "commerce-api"
DEFAULT_SOURCE = "storefront"

CHECKOUT_EVENT_TYPES: dict[str, EventType] = {
    "started": "checkout.started",
    "completed": "checkout.completed",
    "abandoned": "checkout.abandoned",
}


class EventIngestError(Exception):
    """A commerce-event payload cannot be applied; carries the HTTP status to use."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


# --- request payload models (strict; extra keys rejected) ----------------------------------------


class CausationRefIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_type: str
    artifact_id: str


class EventEnvelopeIn(BaseModel):
    """Optional causal-envelope fields any commerce event POST may carry.

    When ``correlation_id`` and ``root_trigger_id`` are both present the event
    joins an existing decision path (child event); otherwise it starts a new
    one (root event). A client-supplied ``event_id`` makes the POST replayable
    (PRD section 12.4 idempotency).
    """

    model_config = ConfigDict(extra="forbid")

    event_id: str | None = None
    occurred_at: datetime | None = None
    correlation_id: str | None = None
    root_trigger_id: str | None = None
    causation_ref: CausationRefIn | None = None
    source: str = DEFAULT_SOURCE
    source_context: dict[str, Any] = Field(default_factory=dict)


class OrderItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: str = Field(min_length=1)
    quantity: int = Field(ge=1)
    unit_price: float | None = Field(default=None, ge=0)
    unit_cost: float | None = Field(default=None, ge=0)
    item_discount: float = Field(default=0.0, ge=0)


class OrderIn(EventEnvelopeIn):
    order_id: str | None = None
    session_id: str | None = None
    campaign_id: str | None = None
    status: Literal["created", "cancelled"] = "created"
    items: list[OrderItemIn] = Field(default_factory=list)


class InventoryAdjustmentIn(EventEnvelopeIn):
    sku: str = Field(min_length=1)
    delta: int
    # Same public ingress: a short snake_case token, never free text (PRD 26).
    reason: str = Field(default="adjustment", max_length=64, pattern=r"^[a-z][a-z0-9_]*$")


class InventorySnapshotIn(EventEnvelopeIn):
    """An absolute inventory fact from an authoritative external system."""

    sku: str = Field(min_length=1)
    on_hand: int = Field(ge=0)
    source_updated_at: datetime
    location_id: str = Field(min_length=1)


class InventoryInboundIn(EventEnvelopeIn):
    sku: str = Field(min_length=1)
    quantity: int = Field(gt=0)
    eta: date | None = None


class CostChangeIn(EventEnvelopeIn):
    new_unit_cost: float = Field(ge=0)


class SessionIn(EventEnvelopeIn):
    session_id: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    viewed_product_ids: list[str] = Field(default_factory=list)
    cart_updates: int = Field(default=0, ge=0)
    converted: bool = False
    order_id: str | None = None
    segment_id: str | None = None


class CheckoutIn(EventEnvelopeIn):
    checkout_id: str | None = None
    session_id: str | None = None
    status: Literal["started", "completed", "abandoned"] = "started"
    cart_value: float = Field(default=0.0, ge=0)
    # Public, unauthenticated ingress (PRD 26): the reason becomes a Counter key
    # in the checkout-friction detector evidence and travels into LLM context, so
    # it is constrained to a short snake_case token here rather than free text.
    abandon_reason: str | None = Field(
        default=None, max_length=64, pattern=r"^[a-z][a-z0-9_]*$"
    )
    order_id: str | None = None


class CampaignMetricsIn(EventEnvelopeIn):
    spend: float | None = Field(default=None, ge=0)
    attributable_revenue: float | None = Field(default=None, ge=0)
    recipients: int | None = Field(default=None, ge=0)
    conversions: int | None = Field(default=None, ge=0)


# --- shared event helpers -------------------------------------------------------------------------


async def persist_and_publish(
    platform: Platform, event: RawEvent, *, publish: bool = True
) -> None:
    """Append ``event`` to the immutable log, then publish it on commerce-events.

    Publishing is bus-decoupled: local delivery failures are logged by the bus
    adapter and never surface here (Pub/Sub semantics).

    ``publish=False`` records the store's past: the event joins the log with
    its causal envelope but never reaches the signal worker, exactly like the
    seed loader's direct write. The detectors read the collections, not the
    bus — publishing a back-dated order would wake them on history.
    """
    doc = event.model_dump(mode="json")
    await platform.store.put(EVENTS_COLLECTION, event.event_id, doc)
    if not publish:
        return
    attributes = attrs_inject(envelope_attributes(event))
    await platform.bus.publish(platform.settings.topic_commerce_events, doc, attributes)


class EventService:
    """Applies commerce mutations and records/publishes their raw events."""

    def __init__(self, platform: Platform, producer_version: str) -> None:
        self._platform = platform
        self._store = platform.store
        self._settings = platform.settings
        self._clock = platform.clock
        self._producer_version = producer_version

    # -- envelope plumbing -------------------------------------------------

    async def _occurred_at(self, env: EventEnvelopeIn) -> datetime:
        """Client-supplied instant, else the business clock (never the raw wall clock).

        During a Scenario Lab run the event timeline is virtual; a storefront
        purchase made mid-simulation must land on the simulated "today". With
        no scenario run the business clock IS the real clock.
        """
        value = env.occurred_at
        if value is None:
            value = await business_now(
                self._store, self._settings.store_id, self._clock.now()
            )
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    async def _deduplicated(self, env: EventEnvelopeIn) -> dict | None:
        """Return the replay response when the client-supplied event_id already exists."""
        if env.event_id is None:
            return None
        existing = await self._store.get(EVENTS_COLLECTION, env.event_id)
        if existing is None:
            return None
        return {"event_id": env.event_id, "deduplicated": True}

    def _build_event(
        self,
        env: EventEnvelopeIn,
        event_type: EventType,
        entity_ids: list[str],
        payload: dict[str, Any],
        occurred_at: datetime,
    ) -> RawEvent:
        if env.correlation_id and env.root_trigger_id:
            causation = (
                (env.causation_ref.artifact_type, env.causation_ref.artifact_id)
                if env.causation_ref
                else ("event", env.root_trigger_id)
            )
            event = new_child_event(
                {
                    "correlation_id": env.correlation_id,
                    "root_trigger_id": env.root_trigger_id,
                },
                event_type,
                self._settings.store_id,
                entity_ids,
                payload,
                source=env.source,
                producer_service=PRODUCER_SERVICE,
                producer_version=self._producer_version,
                occurred_at=occurred_at,
                causation=causation,
            )
        else:
            event = new_root_event(
                event_type,
                self._settings.store_id,
                entity_ids,
                payload,
                source=env.source,
                producer_service=PRODUCER_SERVICE,
                producer_version=self._producer_version,
                occurred_at=occurred_at,
            )
        update: dict[str, Any] = {}
        if env.event_id is not None:
            update["event_id"] = env.event_id
            if event.root_trigger_id == event.event_id:
                # Root events must keep root_trigger_id == event_id (PRD 12.3).
                update["root_trigger_id"] = env.event_id
        if env.source_context:
            update["source_context"] = dict(env.source_context)
        return event.model_copy(update=update) if update else event

    def build_root_event(
        self,
        event_type: EventType,
        entity_ids: list[str],
        payload: dict[str, Any],
        *,
        occurred_at: datetime,
        source: str,
        source_context: dict[str, Any] | None = None,
        event_id: str | None = None,
        correlation_id: str | None = None,
    ) -> RawEvent:
        """Build one server-owned root event with optional pre-minted causal IDs."""
        event = new_root_event(
            event_type,
            self._settings.store_id,
            entity_ids,
            payload,
            source=source,
            producer_service=PRODUCER_SERVICE,
            producer_version=self._producer_version,
            occurred_at=occurred_at,
        )
        update: dict[str, Any] = {}
        if event_id is not None:
            update.update({"event_id": event_id, "root_trigger_id": event_id})
        if correlation_id is not None:
            update["correlation_id"] = correlation_id
        if source_context:
            update["source_context"] = dict(source_context)
        return event.model_copy(update=update) if update else event

    async def publish_event(
        self,
        event: RawEvent,
        *,
        attributes: dict[str, str] | None = None,
    ) -> None:
        """Publish an already-persisted event using captured or current trace attributes."""
        publish_attributes = (
            dict(attributes)
            if attributes is not None
            else attrs_inject(envelope_attributes(event))
        )
        await self._platform.bus.publish(
            self._settings.topic_commerce_events,
            event.model_dump(mode="json"),
            publish_attributes,
        )

    async def _record(
        self,
        env: EventEnvelopeIn,
        event_type: EventType,
        entity_ids: list[str],
        payload: dict[str, Any],
        occurred_at: datetime | None = None,
        *,
        publish: bool = True,
    ) -> RawEvent:
        if occurred_at is None:
            occurred_at = await self._occurred_at(env)
        event = self._build_event(env, event_type, entity_ids, payload, occurred_at)
        bind_log_context(
            store_id=self._settings.store_id,
            correlation_id=event.correlation_id,
            root_trigger_id=event.root_trigger_id,
        )
        await persist_and_publish(self._platform, event, publish=publish)
        return event

    # -- goal.daily_review_due (PRD 9.3) ------------------------------------

    async def emit_daily_review_due(
        self,
        *,
        occurred_at: datetime,
        source: str,
        virtual_day: int | None = None,
        require_active_goal: bool = False,
    ) -> RawEvent | None:
        """Emit the ``goal.daily_review_due`` root event (PRD 9.3).

        The single emission path shared by both producers of the daily review:
        the Scenario Lab's ``advance_day`` playback (``source="scenario_lab"``)
        and the Cloud Scheduler route ``POST /internal/reviews/daily-due``
        (``source="scheduler"``), so the event shape and causality fields stay
        identical and the signal worker's deterministic daily-review gate is
        always what decides whether the agent runs.

        With ``require_active_goal`` (the scheduler route) no event is emitted
        when the store has no active goal — the daily review only exists to
        steer a goal, and production crons fire regardless. The engine keeps
        emitting with ``goal_id = None`` (playback without a goal is already
        refused up front; the override that allows it exists to demonstrate
        gate suppression itself).
        """
        goals = await self._store.query(
            GOALS,
            [("store_id", "==", self._settings.store_id), ("status", "==", "active")],
            limit=1,
        )
        goal_id = str(goals[0]["goal_id"]) if goals else None
        if goal_id is None and require_active_goal:
            return None
        event = new_root_event(
            "goal.daily_review_due",
            self._settings.store_id,
            [goal_id] if goal_id else [],
            {"goal_id": goal_id, "virtual_day": virtual_day},
            source=source,
            producer_service=PRODUCER_SERVICE,
            producer_version=self._producer_version,
            occurred_at=occurred_at,
        )
        await persist_and_publish(self._platform, event)
        return event

    # -- POST /v1/orders ----------------------------------------------------

    async def ingest_order(
        self, body: OrderIn, *, adjust_inventory: bool = True, publish: bool = True
    ) -> dict:
        """Apply an order; ``publish=False`` states history without waking the detectors."""
        with business_span(
            "commerce.ingest_order", {"store_id": self._settings.store_id}
        ):
            if body.status == "cancelled":
                return await self._cancel_order(
                    body, adjust_inventory=adjust_inventory, publish=publish
                )
            return await self._create_order(
                body, adjust_inventory=adjust_inventory, publish=publish
            )

    async def _create_order(
        self, body: OrderIn, *, adjust_inventory: bool, publish: bool
    ) -> dict:
        if not body.items:
            raise EventIngestError(422, "an order.created payload requires at least one item")
        replay = await self._deduplicated(body)
        if replay is not None:
            return replay

        order_id = body.order_id or new_id("ord")
        existing = await self._store.get(ORDERS, order_id)
        if existing is not None:
            # Natural-key idempotency: replaying the same order never mutates twice.
            return {"order_id": order_id, "event_id": None, "deduplicated": True}

        occurred_at = await self._occurred_at(body)
        items = [await self._resolve_item(item) for item in body.items]
        order = Order(
            order_id=order_id,
            store_id=self._settings.store_id,
            session_id=body.session_id,
            campaign_id=body.campaign_id,
            items=items,
            occurred_at=occurred_at,
            status="created",
        )
        await self._store.put(ORDERS, order_id, order.model_dump(mode="json"))
        if adjust_inventory:
            for item in items:
                await self._shift_on_hand(item.sku, -item.quantity, occurred_at)
        if body.session_id:
            await self._mark_session_converted(body.session_id, order_id)

        revenue = float(net_revenue(items))
        event = await self._record(
            body,
            "order.created",
            [order_id, *sorted({item.sku for item in items})],
            {
                "order_id": order_id,
                "session_id": body.session_id,
                "campaign_id": body.campaign_id,
                "net_revenue": revenue,
                "items": [item.model_dump(mode="json") for item in items],
            },
            occurred_at=occurred_at,
            publish=publish,
        )
        return {"order_id": order_id, "event_id": event.event_id, "deduplicated": False}

    async def _cancel_order(
        self, body: OrderIn, *, adjust_inventory: bool, publish: bool
    ) -> dict:
        if body.order_id is None:
            raise EventIngestError(422, "an order.cancelled payload requires order_id")
        replay = await self._deduplicated(body)
        if replay is not None:
            return replay
        order = await self._store.get(ORDERS, body.order_id)
        if order is None:
            raise EventIngestError(404, f"order {body.order_id!r} does not exist")
        if order.get("status") == "cancelled":
            return {"order_id": body.order_id, "event_id": None, "deduplicated": True}
        occurred_at = await self._occurred_at(body)
        await self._store.patch(ORDERS, body.order_id, {"status": "cancelled"})
        if adjust_inventory:
            for item in order.get("items", []):
                await self._shift_on_hand(
                    str(item["sku"]),
                    int(item["quantity"]),
                    occurred_at,
                )
        event = await self._record(
            body,
            "order.cancelled",
            [body.order_id],
            {"order_id": body.order_id},
            occurred_at=occurred_at,
            publish=publish,
        )
        return {"order_id": body.order_id, "event_id": event.event_id, "deduplicated": False}

    async def _resolve_item(self, item: OrderItemIn) -> OrderItem:
        """Fill missing unit price/cost from the product document (by SKU)."""
        unit_price, unit_cost = item.unit_price, item.unit_cost
        if unit_price is None or unit_cost is None:
            docs = await self._store.query(
                PRODUCTS,
                [("store_id", "==", self._settings.store_id), ("sku", "==", item.sku)],
                limit=1,
            )
            if not docs:
                raise EventIngestError(
                    422,
                    f"order item sku {item.sku!r} is not a known product; "
                    "supply unit_price and unit_cost explicitly",
                )
            product = docs[0]
            if unit_price is None:
                unit_price = float(product["price"]) * (
                    1.0 - float(product.get("discount_pct", 0.0))
                )
            if unit_cost is None:
                unit_cost = float(product["unit_cost"])
        return OrderItem(
            sku=item.sku,
            quantity=item.quantity,
            unit_price=unit_price,
            unit_cost=unit_cost,
            item_discount=item.item_discount,
        )

    async def _shift_on_hand(self, sku: str, delta: int, as_of: datetime) -> None:
        """Apply a simulated stock delta without materializing matured inbound."""
        doc = await self._store.get(INVENTORY, sku)
        if doc is None:
            return
        allowed = InventoryItem.model_fields.keys()
        try:
            item = InventoryItem.model_validate(
                {key: value for key, value in doc.items() if key in allowed}
            )
        except ValidationError:
            return
        changed = apply_inventory_delta(item, delta=delta, as_of=as_of)
        await self._store.patch(
            INVENTORY,
            sku,
            {
                "on_hand": changed.on_hand,
                "inbound": [lot.model_dump(mode="json") for lot in changed.inbound],
            },
            expected_version=int(doc["_version"]),
        )

    async def _mark_session_converted(self, session_id: str, order_id: str) -> None:
        doc = await self._store.get(SESSIONS, session_id)
        if doc is not None:
            await self._store.patch(
                SESSIONS, session_id, {"converted": True, "order_id": order_id}
            )

    # -- POST /v1/inventory/adjustments --------------------------------------

    async def ingest_inventory_adjustment(self, body: InventoryAdjustmentIn) -> dict:
        with business_span(
            "commerce.ingest_inventory_adjustment",
            {"store_id": self._settings.store_id, "sku": body.sku},
        ):
            replay = await self._deduplicated(body)
            if replay is not None:
                return replay
            occurred_at = await self._occurred_at(body)
            doc = await self._store.get(INVENTORY, body.sku)
            before = int(doc.get("on_hand", 0)) if doc else 0
            if doc is None:
                after = max(0, body.delta)
                item = InventoryItem(
                    sku=body.sku, store_id=self._settings.store_id, on_hand=after
                )
                await self._store.put(INVENTORY, body.sku, item.model_dump(mode="json"))
            else:
                allowed = InventoryItem.model_fields.keys()
                try:
                    item = InventoryItem.model_validate(
                        {key: value for key, value in doc.items() if key in allowed}
                    )
                except ValidationError as exc:
                    raise EventIngestError(
                        422,
                        f"inventory sku {body.sku!r} is invalid",
                    ) from exc
                changed = apply_inventory_delta(
                    item,
                    delta=body.delta,
                    as_of=occurred_at,
                )
                after = changed.on_hand
                await self._store.patch(
                    INVENTORY,
                    body.sku,
                    {
                        "on_hand": after,
                        "inbound": [
                            lot.model_dump(mode="json") for lot in changed.inbound
                        ],
                    },
                    expected_version=int(doc["_version"]),
                )
            event = await self._record(
                body,
                "inventory.adjusted",
                [body.sku],
                {
                    "sku": body.sku,
                    "delta": body.delta,
                    "reason": body.reason,
                    "on_hand_before": before,
                    "on_hand_after": after,
                },
                occurred_at=occurred_at,
            )
            return {"sku": body.sku, "event_id": event.event_id, "deduplicated": False}

    async def ingest_inventory_snapshot(self, body: InventorySnapshotIn) -> dict:
        """Apply a monotonic absolute inventory snapshot and emit its derived delta."""
        replay = await self._deduplicated(body)
        if replay is not None:
            return {"sku": body.sku, "applied": False, **replay}

        source_updated_at = body.source_updated_at
        if source_updated_at.tzinfo is None:
            source_updated_at = source_updated_at.replace(tzinfo=UTC)
        source_updated_at = source_updated_at.astimezone(UTC)

        async def apply_snapshot(txn) -> tuple[int, int, bool]:
            doc = await txn.get(INVENTORY, body.sku)
            if doc is None:
                raise EventIngestError(404, f"inventory sku {body.sku!r} does not exist")
            before = int(doc.get("on_hand", 0))
            stored_raw = doc.get("shopify_updated_at")
            stored_updated_at = datetime.fromisoformat(str(stored_raw)) if stored_raw else None
            if stored_updated_at is not None:
                if stored_updated_at.tzinfo is None:
                    stored_updated_at = stored_updated_at.replace(tzinfo=UTC)
                stored_updated_at = stored_updated_at.astimezone(UTC)
                if source_updated_at <= stored_updated_at:
                    return before, before, False

            metadata = {
                "shopify_updated_at": source_updated_at.isoformat(),
                "shopify_location_id": body.location_id,
            }
            if before == body.on_hand:
                await txn.patch(
                    INVENTORY,
                    body.sku,
                    metadata,
                    expected_version=int(doc["_version"]),
                )
                return before, before, False
            await txn.patch(
                INVENTORY,
                body.sku,
                {"on_hand": body.on_hand, **metadata},
                expected_version=int(doc["_version"]),
            )
            return before, body.on_hand, True

        before, after, applied = await self._store.run_transaction(apply_snapshot)
        if not applied:
            return {
                "sku": body.sku,
                "applied": False,
                "event_id": None,
                "deduplicated": False,
                "before": before,
                "after": after,
            }

        event = await self._record(
            body,
            "inventory.adjusted",
            [body.sku],
            {
                "sku": body.sku,
                "delta": after - before,
                "reason": "shopify_snapshot",
                "on_hand_before": before,
                "on_hand_after": after,
            },
        )
        return {
            "sku": body.sku,
            "applied": True,
            "event_id": event.event_id,
            "deduplicated": False,
            "before": before,
            "after": after,
        }

    # -- POST /v1/inventory/inbound -------------------------------------------

    async def ingest_inventory_inbound(self, body: InventoryInboundIn) -> dict:
        with business_span(
            "commerce.ingest_inventory_inbound",
            {"store_id": self._settings.store_id, "sku": body.sku},
        ):
            replay = await self._deduplicated(body)
            if replay is not None:
                return replay
            eta = body.eta or (await self._occurred_at(body)).date()
            doc = await self._store.get(INVENTORY, body.sku)
            if doc is None:
                item = InventoryItem(
                    sku=body.sku,
                    store_id=self._settings.store_id,
                    on_hand=0,
                    inbound=[{"eta": eta, "quantity": body.quantity}],  # type: ignore[list-item]
                )
                await self._store.put(INVENTORY, body.sku, item.model_dump(mode="json"))
            else:
                inbound = list(doc.get("inbound", []))
                inbound.append({"eta": eta.isoformat(), "quantity": body.quantity})
                await self._store.patch(
                    INVENTORY,
                    body.sku,
                    {"inbound": inbound},
                    expected_version=int(doc["_version"]),
                )
            event = await self._record(
                body,
                "inventory.inbound_confirmed",
                [body.sku],
                {"sku": body.sku, "quantity": body.quantity, "eta": eta.isoformat()},
            )
            return {"sku": body.sku, "event_id": event.event_id, "deduplicated": False}

    # -- POST /v1/products/{product_id}/cost -----------------------------------

    async def ingest_cost_change(self, product_id: str, body: CostChangeIn) -> dict:
        with business_span(
            "commerce.ingest_cost_change",
            {"store_id": self._settings.store_id, "product_id": product_id},
        ):
            replay = await self._deduplicated(body)
            if replay is not None:
                return replay
            product = await self._store.get(PRODUCTS, product_id)
            if product is None:
                raise EventIngestError(404, f"product {product_id!r} does not exist")
            old_cost = float(product.get("unit_cost", 0.0))
            await self._store.patch(
                PRODUCTS,
                product_id,
                {"unit_cost": body.new_unit_cost},
                expected_version=int(product["_version"]),
            )
            event = await self._record(
                body,
                "product.cost_changed",
                [product_id, str(product.get("sku", ""))],
                {
                    "product_id": product_id,
                    "sku": product.get("sku"),
                    "old_unit_cost": old_cost,
                    "new_unit_cost": body.new_unit_cost,
                },
            )
            return {
                "product_id": product_id,
                "event_id": event.event_id,
                "deduplicated": False,
            }

    # -- POST /v1/sessions ------------------------------------------------------

    async def ingest_session(self, body: SessionIn, *, publish: bool = True) -> dict:
        with business_span(
            "commerce.ingest_session", {"store_id": self._settings.store_id}
        ):
            replay = await self._deduplicated(body)
            if replay is not None:
                return replay
            occurred_at = await self._occurred_at(body)
            session_id = body.session_id or new_id("ses")
            session = WebSession(
                session_id=session_id,
                store_id=self._settings.store_id,
                started_at=body.started_at or occurred_at,
                completed_at=body.completed_at or occurred_at,
                viewed_product_ids=body.viewed_product_ids,
                cart_updates=body.cart_updates,
                converted=body.converted,
                order_id=body.order_id,
                segment_id=body.segment_id,
            )
            await self._store.put(SESSIONS, session_id, session.model_dump(mode="json"))
            event = await self._record(
                body,
                "session.completed",
                [session_id],
                {
                    "session_id": session_id,
                    "converted": body.converted,
                    "order_id": body.order_id,
                    "viewed_product_ids": body.viewed_product_ids,
                    "cart_updates": body.cart_updates,
                    "segment_id": body.segment_id,
                },
                occurred_at=occurred_at,
                publish=publish,
            )
            return {"session_id": session_id, "event_id": event.event_id, "deduplicated": False}

    # -- POST /v1/checkouts -------------------------------------------------------

    async def ingest_checkout(self, body: CheckoutIn, *, publish: bool = True) -> dict:
        with business_span(
            "commerce.ingest_checkout", {"store_id": self._settings.store_id}
        ):
            replay = await self._deduplicated(body)
            if replay is not None:
                return replay
            occurred_at = await self._occurred_at(body)
            checkout_id = body.checkout_id or new_id("chk")
            abandon_reason = body.abandon_reason
            if body.status == "abandoned" and abandon_reason is None:
                abandon_reason = "unknown"
            existing = await self._store.get(CHECKOUTS, checkout_id)
            if existing is None:
                checkout = Checkout(
                    checkout_id=checkout_id,
                    store_id=self._settings.store_id,
                    session_id=body.session_id,
                    started_at=occurred_at,
                    status=body.status,
                    completed_at=occurred_at if body.status != "started" else None,
                    abandon_reason=abandon_reason,
                    order_id=body.order_id,
                    cart_value=body.cart_value,
                )
                await self._store.put(
                    CHECKOUTS, checkout_id, checkout.model_dump(mode="json")
                )
            else:
                fields: dict[str, Any] = {"status": body.status}
                if body.status != "started":
                    fields["completed_at"] = occurred_at.isoformat()
                if abandon_reason is not None:
                    fields["abandon_reason"] = abandon_reason
                if body.order_id is not None:
                    fields["order_id"] = body.order_id
                if body.cart_value:
                    fields["cart_value"] = body.cart_value
                await self._store.patch(CHECKOUTS, checkout_id, fields)
            event = await self._record(
                body,
                CHECKOUT_EVENT_TYPES[body.status],
                [checkout_id],
                {
                    "checkout_id": checkout_id,
                    "session_id": body.session_id,
                    "status": body.status,
                    "cart_value": body.cart_value,
                    "abandon_reason": abandon_reason,
                    "order_id": body.order_id,
                },
                occurred_at=occurred_at,
                publish=publish,
            )
            return {
                "checkout_id": checkout_id,
                "event_id": event.event_id,
                "deduplicated": False,
            }

    # -- POST /v1/campaigns/{campaign_id}/metrics -----------------------------------

    async def ingest_campaign_metrics(
        self, campaign_id: str, body: CampaignMetricsIn
    ) -> dict:
        with business_span(
            "commerce.ingest_campaign_metrics",
            {"store_id": self._settings.store_id, "campaign_id": campaign_id},
        ):
            replay = await self._deduplicated(body)
            if replay is not None:
                return replay
            campaign = await self._store.get(CAMPAIGNS, campaign_id)
            if campaign is None:
                raise EventIngestError(404, f"campaign {campaign_id!r} does not exist")
            updated: dict[str, Any] = {}
            previous: dict[str, Any] = {}
            for field in ("spend", "attributable_revenue", "recipients", "conversions"):
                value = getattr(body, field)
                if value is not None:
                    updated[field] = value
                    previous[field] = campaign.get(field)
            if not updated:
                raise EventIngestError(422, "campaign metrics payload updates no field")
            await self._store.patch(
                CAMPAIGNS, campaign_id, updated, expected_version=int(campaign["_version"])
            )
            event = await self._record(
                body,
                "campaign.metrics_updated",
                [campaign_id],
                {"campaign_id": campaign_id, "updated": updated, "previous": previous},
            )
            return {
                "campaign_id": campaign_id,
                "event_id": event.event_id,
                "deduplicated": False,
            }
