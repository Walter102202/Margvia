"""Shared fixtures for the signal worker suite: in-memory platform + doc builders."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from margvia_domain import (
    Campaign,
    Checkout,
    GoalContract,
    GoalStatus,
    Incident,
    IncidentPriority,
    IncidentStatus,
    InventoryItem,
    Order,
    Product,
    Severity,
    WebSession,
    new_id,
)
from margvia_events import RawEvent, new_root_event
from margvia_obs.logging import clear_log_context
from margvia_platform import Platform, Settings
from margvia_platform.local.bus import LocalEventBus
from margvia_platform.local.store import InMemoryDocumentStore
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

#: Frozen evaluation instant: Tuesday 2026-08-25 12:00 UTC.
NOW = datetime(2026, 8, 25, 12, 0, tzinfo=UTC)

STORE_ID = "demo_store"
INTERNAL_TOKEN = "test-internal-token"

_EXPORTER = InMemorySpanExporter()


def _install_in_memory_provider() -> None:
    """Attach an in-memory exporter to the process tracer provider (set-once API)."""
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
        provider = trace.get_tracer_provider()
    assert isinstance(provider, TracerProvider)
    provider.add_span_processor(SimpleSpanProcessor(_EXPORTER))


_install_in_memory_provider()


class RecordingBus:
    """EventBus stub that records every publish instead of delivering it."""

    def __init__(self) -> None:
        self.published: list[tuple[str, dict, dict[str, str]]] = []

    async def publish(self, topic: str, payload: dict, attributes: dict[str, str]) -> None:
        self.published.append((topic, payload, dict(attributes)))


class RecordingTasks:
    """TaskQueue stub recording enqueues (the worker never enqueues, but the port needs one)."""

    def __init__(self) -> None:
        self.enqueued: list[dict] = []

    async def enqueue(
        self,
        queue: str,
        target_url: str,
        payload: dict,
        delay_seconds: float,
        headers: dict[str, str],
        task_name: str | None = None,
    ) -> str:
        self.enqueued.append(
            {"queue": queue, "target_url": target_url, "payload": payload, "delay": delay_seconds}
        )
        return f"task_{len(self.enqueued)}"


class FixedClock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now


@pytest.fixture
def platform() -> Platform:
    settings = Settings(
        _env_file=None,
        mode="local",
        store="memory",
        bus="local",
        tasks="local",
        telemetry="off",
        internal_token=INTERNAL_TOKEN,
        store_id=STORE_ID,
    )
    clock = FixedClock(NOW)
    return Platform(
        settings=settings,
        store=InMemoryDocumentStore(clock=clock),
        bus=RecordingBus(),
        tasks=RecordingTasks(),
        clock=clock,
    )


@pytest.fixture
def span_exporter() -> InMemorySpanExporter:
    _EXPORTER.clear()
    return _EXPORTER


@pytest.fixture(autouse=True)
def _clean_log_context():
    clear_log_context()
    yield
    clear_log_context()


# --- Document builders (dumps of the real domain models) ---------------------------------------


def order_doc(
    items: list[dict[str, Any]],
    *,
    occurred_at: datetime,
    status: str = "created",
    order_id: str | None = None,
) -> dict:
    order = Order(
        order_id=order_id or new_id("ord"),
        store_id=STORE_ID,
        items=items,  # type: ignore[arg-type]
        occurred_at=occurred_at,
        status=status,  # type: ignore[arg-type]
    )
    return order.model_dump(mode="json")


def line(
    sku: str, quantity: int, unit_price: float, unit_cost: float, item_discount: float = 0.0
) -> dict[str, Any]:
    return {
        "sku": sku,
        "quantity": quantity,
        "unit_price": unit_price,
        "unit_cost": unit_cost,
        "item_discount": item_discount,
    }


def product_doc(
    sku: str, *, price: float, unit_cost: float, discount_pct: float = 0.0, active: bool = True
) -> dict:
    product = Product(
        product_id=f"prod_{sku}",
        store_id=STORE_ID,
        sku=sku,
        name=f"Product {sku}",
        category="hair",
        unit_cost=unit_cost,
        price=price,
        discount_pct=discount_pct,
        elasticity=-1.2,
        active=active,
    )
    return product.model_dump(mode="json")


def inventory_doc(
    sku: str,
    *,
    on_hand: int,
    reserved: int = 0,
    safety_stock: int = 0,
    stocked_at: datetime | None = None,
    inbound: list[dict] | None = None,
) -> dict:
    item = InventoryItem(
        sku=sku,
        store_id=STORE_ID,
        on_hand=on_hand,
        reserved=reserved,
        safety_stock=safety_stock,
        inbound=inbound or [],  # type: ignore[arg-type]
        stocked_at=stocked_at,
    )
    return item.model_dump(mode="json")


def session_doc(*, started_at: datetime, converted: bool = False) -> dict:
    session = WebSession(
        session_id=new_id("ses"),
        store_id=STORE_ID,
        started_at=started_at,
        converted=converted,
    )
    return session.model_dump(mode="json")


def checkout_doc(
    *, started_at: datetime, status: str = "started", abandon_reason: str | None = None
) -> dict:
    checkout = Checkout(
        checkout_id=new_id("chk"),
        store_id=STORE_ID,
        started_at=started_at,
        status=status,  # type: ignore[arg-type]
        abandon_reason=abandon_reason,
    )
    return checkout.model_dump(mode="json")


def campaign_doc(
    campaign_id: str,
    *,
    status: str = "active",
    spend: float = 0.0,
    attributable_revenue: float = 0.0,
    recipients: int = 0,
    conversions: int = 0,
    started_at: datetime | None = None,
    budget: float = 100.0,
) -> dict:
    campaign = Campaign(
        campaign_id=campaign_id,
        store_id=STORE_ID,
        name=f"Campaign {campaign_id}",
        segment_id="seg_all",
        status=status,  # type: ignore[arg-type]
        budget=budget,
        spend=spend,
        attributable_revenue=attributable_revenue,
        recipients=recipients,
        conversions=conversions,
        started_at=started_at,
    )
    return campaign.model_dump(mode="json")


def make_goal(
    *,
    goal_id: str = "goal_001",
    status: GoalStatus = GoalStatus.ACTIVE,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    minimum_gross_margin_pct: float = 0.30,
    maximum_marketing_spend: float = 300.0,
    allowed_actions: list[str] | None = None,
) -> GoalContract:
    start = start_at or datetime(2026, 8, 22, 0, 0, tzinfo=UTC)
    end = end_at or (start + timedelta(days=7))
    return GoalContract(
        goal_id=goal_id,
        store_id=STORE_ID,
        source_text="Maximize net revenue for 7 days with margin >= 30% and spend <= $300.",
        objective={"metric": "net_revenue", "direction": "maximize"},
        horizon={"start_at": start, "end_at": end, "timezone": "UTC"},
        hard_constraints={
            "minimum_gross_margin_pct": minimum_gross_margin_pct,
            "maximum_marketing_spend": maximum_marketing_spend,
        },
        risk_constraints={
            "maximum_price_change_pct_per_action": 0.15,
            "maximum_discount_pct": 0.25,
            "maximum_stockout_probability_after_action": 0.25,
            "maximum_expected_downside": 150.0,
            "minimum_plan_confidence": 0.55,
        },
        allowed_actions=(
            allowed_actions
            if allowed_actions is not None
            else [
                "update_product_price",
                "update_product_discount",
                "create_bundle",
                "pause_bundle",
                "replace_bundle_product",
                "reorder_storefront",
                "set_featured_product",
                "create_campaign",
                "pause_campaign",
                "update_free_shipping_threshold",
                "update_checkout_message",
                "rollback_action",
            ]
        ),
        status=status,
    )


def incident_doc(
    *,
    signal_type: str = "margin_floor_at_risk",
    deduplication_key: str | None = None,
    severity: Severity = Severity.HIGH,
    status: IncidentStatus = IncidentStatus.OPEN,
    goal_id: str = "goal_001",
) -> dict:
    incident = Incident(
        incident_id=new_id("inc"),
        store_id=STORE_ID,
        goal_id=goal_id,
        signal_type=signal_type,  # type: ignore[arg-type]
        severity=severity,
        status=status,
        priority=IncidentPriority.MARGIN_RISK,
        deduplication_key=deduplication_key or f"{signal_type}:{STORE_ID}",
        correlation_id="corr_000000000001",
        root_trigger_id="evt_000000000001",
        opened_at=NOW,
    )
    return incident.model_dump(mode="json")


async def seed(store, collection: str, docs: list[dict], id_field: str) -> None:
    for doc in docs:
        await store.put(collection, doc[id_field], doc)


def make_event(
    event_type: str,
    *,
    occurred_at: datetime = NOW,
    payload: dict | None = None,
    entity_ids: tuple[str, ...] = (),
) -> RawEvent:
    return new_root_event(
        event_type,  # type: ignore[arg-type]
        STORE_ID,
        list(entity_ids),
        payload or {},
        source="test",
        producer_service="commerce-api",
        producer_version="test",
        occurred_at=occurred_at,
    )


def push_envelope(event: RawEvent, attributes: dict[str, str] | None = None) -> dict:
    """Pub/Sub push envelope exactly as the local bus builds it."""
    return LocalEventBus.build_envelope(event.model_dump(mode="json"), attributes or {})
