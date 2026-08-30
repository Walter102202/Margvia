"""Deterministic aggregate state maintenance for the signal worker (PRD 12.4, 13).

The worker recomputes the :class:`~margvia_domain.BusinessSnapshot` aggregates
from the source-of-truth commerce collections (orders, sessions, checkouts,
campaigns, inventory, products) on every ingested event instead of applying
incremental per-event deltas. Recomputation is idempotent by construction
(replaying an event can never double-count state) and automatically covers
seeded history that never flowed through the event bus.

Evaluation instant
------------------
Every aggregate window is anchored at the ingested event's ``occurred_at``
(scenario / virtual time), never at the wall clock, so accelerated Scenario
Lab runs and replays produce identical snapshots.

Windows (worker-internal demo configuration, recorded in ``snapshot.extras``):

- rolling revenue / COGS / margin: 7 days
- per-SKU recent velocity: 7 days
- same-weekday baseline: the 8 same-weekday dates within the previous 60 days
  (the current date excluded, so the baseline stays historical)
- conversion / checkout current window: 24 hours; baseline: the 7 days
  immediately before the current window
- order-basket affinity: 60 days

Snapshot documents
------------------
The latest snapshot is kept in ``business_snapshots/current_{store_id}``
(the pointer document the dashboard reads, WF3 addendum item 3); every update
also writes an immutable history document keyed by its ``snap_*`` id.
Worker-internal window metadata lives in the model's ``extras`` field (the
``BusinessSnapshot`` escape hatch), so the persisted document is exactly the
model dump.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from itertools import combinations
from typing import Any

from margvia_detectors import AffinityPair, DetectorConfig
from margvia_domain import (
    BusinessSnapshot,
    CampaignSnapshot,
    CheckoutWindow,
    ConversionWindow,
    GoalContract,
    GoalStatus,
    Incident,
    InventoryAuthority,
    InventoryItem,
    OrderItem,
    SkuStock,
    SkuVelocity,
    new_id,
    project_inventory,
)
from margvia_forecasting import (
    campaign_incremental_profit,
    checkout_completion_rate,
    cogs,
    conversion_rate,
    forecast_daily_demand,
    gross_margin_pct,
    net_revenue,
)
from margvia_platform.ports import DocumentStore
from pydantic import BaseModel, ValidationError

# --- Collections (PRD section 20) ----------------------------------------------------------------

BUSINESS_SNAPSHOTS = "business_snapshots"
DETECTOR_RUNS = "detector_runs"
SIGNALS = "signals"
INCIDENTS = "incidents"
EVENTS = "events"
GOALS = "goals"
STORES = "stores"
PRODUCTS = "products"
INVENTORY = "inventory"
ORDERS = "orders"
SESSIONS = "sessions"
CHECKOUTS = "checkouts"
CAMPAIGNS = "campaigns"

# --- Aggregate windows (worker-internal demo configuration) --------------------------------------

REVENUE_WINDOW_DAYS = 7
VELOCITY_WINDOW_DAYS = 7
WEEKDAY_BASELINE_DAYS = 60
#: Same-weekday dates inside the previous 60 days, current date excluded: always 8.
WEEKDAY_OCCURRENCES = WEEKDAY_BASELINE_DAYS // 7
RATE_WINDOW_HOURS = 24
RATE_BASELINE_DAYS = 7
AFFINITY_WINDOW_DAYS = 60

POINTER_PREFIX = "current_"

def pointer_doc_id(store_id: str) -> str:
    """Document id of the snapshot pointer doc (WF3 addendum item 3)."""
    return f"{POINTER_PREFIX}{store_id}"


# --- Parsing helpers ------------------------------------------------------------------------------


def as_utc(value: Any) -> datetime | None:
    """Coerce an ISO string or datetime to an aware UTC datetime (``None`` if unparseable)."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def parse_model[M: BaseModel](model_cls: type[M], doc: Mapping[str, Any]) -> M:
    """Validate a stored document against a strict model, dropping foreign keys.

    Stored documents carry store-managed metadata (``_version``,
    ``_updated_at``) and possibly other services' namespaced fields; domain
    models forbid extras, so only declared model fields are passed through.
    """
    allowed = model_cls.model_fields.keys()
    return model_cls.model_validate({key: value for key, value in doc.items() if key in allowed})


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# --- Source documents -----------------------------------------------------------------------------


@dataclass
class SourceDocs:
    """Raw commerce documents one snapshot computation reads."""

    products: list[dict] = field(default_factory=list)
    inventory: list[dict] = field(default_factory=list)
    orders: list[dict] = field(default_factory=list)
    sessions: list[dict] = field(default_factory=list)
    checkouts: list[dict] = field(default_factory=list)
    campaigns: list[dict] = field(default_factory=list)


async def load_source_docs(store: DocumentStore, store_id: str) -> SourceDocs:
    """Load every commerce collection for ``store_id`` (read-only)."""
    scoped = [("store_id", "==", store_id)]
    products, inventory, orders, sessions, checkouts, campaigns = await asyncio.gather(
        store.query(PRODUCTS, scoped),
        store.query(INVENTORY, scoped),
        store.query(ORDERS, scoped),
        store.query(SESSIONS, scoped),
        store.query(CHECKOUTS, scoped),
        store.query(CAMPAIGNS, scoped),
    )
    return SourceDocs(
        products=products,
        inventory=inventory,
        orders=orders,
        sessions=sessions,
        checkouts=checkouts,
        campaigns=campaigns,
    )


def _parsed_orders(source: SourceDocs) -> list[tuple[datetime, list[OrderItem]]]:
    """Non-cancelled orders as ``(occurred_at, items)``; unparseable docs are skipped."""
    orders: list[tuple[datetime, list[OrderItem]]] = []
    for doc in source.orders:
        if doc.get("status") == "cancelled":
            continue
        occurred = as_utc(doc.get("occurred_at"))
        if occurred is None:
            continue
        try:
            items = [parse_model(OrderItem, item) for item in doc.get("items") or []]
        except ValidationError:
            continue
        orders.append((occurred, items))
    return orders


# --- Snapshot computation --------------------------------------------------------------------------


def compute_snapshot(
    source: SourceDocs,
    *,
    store_id: str,
    state_version: int,
    now: datetime,
    inventory_authority: InventoryAuthority = "simulated",
) -> BusinessSnapshot:
    """Compute the full deterministic aggregate snapshot at instant ``now``.

    Pure function of the source documents and ``now``; every formula comes
    from :mod:`margvia_forecasting` (PRD section 11).
    """
    anchored = as_utc(now)
    assert anchored is not None
    now = anchored
    orders = _parsed_orders(source)

    # Rolling 7-day revenue / COGS / margin.
    revenue_start = now - timedelta(days=REVENUE_WINDOW_DAYS)
    window_items: list[OrderItem] = []
    orders_in_window = 0
    for occurred, items in orders:
        if revenue_start < occurred <= now:
            window_items.extend(items)
            orders_in_window += 1
    net = round(float(net_revenue(window_items)), 2)
    cogs_value = round(float(cogs(window_items)), 2)
    margin = gross_margin_pct(net, cogs_value) if net > 0 else None

    # Per-SKU velocities: 7-day recent velocity + same-weekday 60-day baseline.
    velocity_start = now - timedelta(days=VELOCITY_WINDOW_DAYS)
    weekday_dates: set[date] = {
        now.date() - timedelta(days=offset)
        for offset in range(1, WEEKDAY_BASELINE_DAYS + 1)
        if (now.date() - timedelta(days=offset)).weekday() == now.date().weekday()
    }
    recent_units: Counter[str] = Counter()
    weekday_units: Counter[str] = Counter()
    for occurred, items in orders:
        in_velocity = velocity_start < occurred <= now
        on_weekday = occurred.date() in weekday_dates
        if not in_velocity and not on_weekday:
            continue
        for item in items:
            if in_velocity:
                recent_units[item.sku] += item.quantity
            if on_weekday:
                weekday_units[item.sku] += item.quantity

    skus = set(recent_units) | set(weekday_units)
    skus.update(doc.get("sku") for doc in source.products if doc.get("sku"))
    skus.update(doc.get("sku") for doc in source.inventory if doc.get("sku"))
    sku_velocity: dict[str, SkuVelocity] = {}
    for sku in sorted(skus):
        recent = recent_units.get(sku, 0) / float(VELOCITY_WINDOW_DAYS)
        baseline = weekday_units.get(sku, 0) / float(WEEKDAY_OCCURRENCES)
        sku_velocity[sku] = SkuVelocity(
            recent_daily_velocity=recent,
            same_weekday_baseline=baseline,
            adjusted_daily_forecast=forecast_daily_demand(recent, baseline),
        )

    # Inventory positions and ages.
    stock: dict[str, SkuStock] = {}
    for doc in sorted(source.inventory, key=lambda item: str(item.get("sku"))):
        sku = doc.get("sku")
        if not sku:
            continue
        try:
            item = parse_model(InventoryItem, doc)
        except ValidationError:
            continue
        projection = project_inventory(item, now, authority=inventory_authority)
        stocked_at = item.stocked_at
        age_days = max((now.date() - stocked_at.date()).days, 0) if stocked_at else 0
        stock[sku] = SkuStock(
            on_hand=projection.effective_on_hand,
            reserved=projection.reserved,
            available=projection.available,
            safety_stock=projection.safety_stock,
            inbound=list(projection.future_inbound),
            age_days=age_days,
        )

    # Conversion window (current 24h vs the 7 days before it).
    current_start = now - timedelta(hours=RATE_WINDOW_HOURS)
    baseline_start = current_start - timedelta(days=RATE_BASELINE_DAYS)
    sessions_current = sessions_baseline = converted_current = converted_baseline = 0
    for doc in source.sessions:
        started = as_utc(doc.get("started_at"))
        if started is None:
            continue
        converted = 1 if doc.get("converted") else 0
        if current_start < started <= now:
            sessions_current += 1
            converted_current += converted
        elif baseline_start < started <= current_start:
            sessions_baseline += 1
            converted_baseline += converted
    conversion = ConversionWindow(
        sessions=sessions_current,
        orders=converted_current,
        conversion_rate=conversion_rate(converted_current, sessions_current),
        baseline_conversion_rate=conversion_rate(converted_baseline, sessions_baseline),
    )

    # Checkout window + abandon-reason counts (current window only).
    started_current = started_baseline = completed_current = completed_baseline = 0
    abandon_reasons: Counter[str] = Counter()
    for doc in source.checkouts:
        started = as_utc(doc.get("started_at"))
        if started is None:
            continue
        status = doc.get("status")
        if current_start < started <= now:
            started_current += 1
            if status == "completed":
                completed_current += 1
            elif status == "abandoned" and doc.get("abandon_reason"):
                abandon_reasons[str(doc["abandon_reason"])] += 1
        elif baseline_start < started <= current_start:
            started_baseline += 1
            if status == "completed":
                completed_baseline += 1
    checkout = CheckoutWindow(
        started=started_current,
        completed=completed_current,
        completion_rate=checkout_completion_rate(completed_current, started_current),
        baseline_completion_rate=checkout_completion_rate(completed_baseline, started_baseline),
        abandon_reasons=dict(sorted(abandon_reasons.items())),
    )

    # Campaign metrics + total marketing spend. Spend counts for every campaign
    # (budget already consumed); per-campaign metrics only for active ones so a
    # paused campaign cannot re-trigger the underperformance detector.
    campaigns: dict[str, CampaignSnapshot] = {}
    marketing_spend_total = 0.0
    for doc in sorted(source.campaigns, key=lambda item: str(item.get("campaign_id"))):
        campaign_id = doc.get("campaign_id")
        if not campaign_id:
            continue
        spend = _as_float(doc.get("spend"))
        marketing_spend_total += spend
        if doc.get("status") != "active":
            continue
        started_at = as_utc(doc.get("started_at"))
        hours_active = (
            max((now - started_at).total_seconds() / 3600.0, 0.0) if started_at else 0.0
        )
        recipients = _as_int(doc.get("recipients"))
        conversions = _as_int(doc.get("conversions"))
        attributable_revenue = _as_float(doc.get("attributable_revenue"))
        incremental_profit = (
            float(campaign_incremental_profit(attributable_revenue, margin, spend))
            if margin is not None
            else None
        )
        campaigns[campaign_id] = CampaignSnapshot(
            campaign_id=campaign_id,
            spend=spend,
            attributable_revenue=attributable_revenue,
            recipients=recipients,
            conversions=conversions,
            conversion_rate=conversion_rate(conversions, recipients),
            baseline_conversion_rate=conversion.baseline_conversion_rate,
            incremental_profit=incremental_profit,
            hours_active=hours_active,
        )

    # Projected weekly revenue: adjusted daily forecast x 7 x effective price per SKU.
    prices = build_sku_prices(source)
    projected_weekly_revenue = round(
        sum(
            (velocity.adjusted_daily_forecast or 0.0) * 7.0 * prices.get(sku, 0.0)
            for sku, velocity in sku_velocity.items()
        ),
        2,
    )

    return BusinessSnapshot(
        snapshot_id=new_id("snap"),
        store_id=store_id,
        state_version=state_version,
        as_of=now,
        rolling_7d_net_revenue=net,
        rolling_7d_cogs=cogs_value,
        rolling_7d_gross_margin_pct=margin,
        projected_weekly_revenue=projected_weekly_revenue,
        marketing_spend_total=round(marketing_spend_total, 2),
        sku_velocity=sku_velocity,
        stock=stock,
        conversion=conversion,
        checkout=checkout,
        campaigns=campaigns,
        extras={
            "windows": {
                "revenue_days": REVENUE_WINDOW_DAYS,
                "velocity_days": VELOCITY_WINDOW_DAYS,
                "weekday_baseline_days": WEEKDAY_BASELINE_DAYS,
                "weekday_occurrences": WEEKDAY_OCCURRENCES,
                "rate_window_hours": RATE_WINDOW_HOURS,
                "rate_baseline_days": RATE_BASELINE_DAYS,
                "affinity_days": AFFINITY_WINDOW_DAYS,
            },
            "orders_in_revenue_window": orders_in_window,
        },
    )


def realized_net_revenue(source: SourceDocs, start: datetime, end: datetime) -> float:
    """Net revenue realized in ``(start, end]`` from non-cancelled orders (PRD 9.3)."""
    items: list[OrderItem] = []
    for occurred, order_items in _parsed_orders(source):
        if start < occurred <= end:
            items.extend(order_items)
    return round(float(net_revenue(items)), 2)


# --- Detector-context inputs ------------------------------------------------------------------------


def build_sku_prices(source: SourceDocs) -> dict[str, float]:
    """Effective selling price per SKU: ``price x (1 - discount_pct)``."""
    prices: dict[str, float] = {}
    for doc in source.products:
        sku = doc.get("sku")
        if not sku:
            continue
        price = _as_float(doc.get("price"))
        discount = _as_float(doc.get("discount_pct"))
        prices[sku] = round(price * (1.0 - discount), 4)
    return prices


def build_sku_unit_costs(source: SourceDocs) -> dict[str, float]:
    """Unit cost per SKU from the product documents."""
    return {
        doc["sku"]: _as_float(doc.get("unit_cost"))
        for doc in source.products
        if doc.get("sku")
    }


def build_off_sale_skus(source: SourceDocs) -> frozenset[str]:
    """SKUs whose product is off sale (``products.active`` false).

    A product off sale sells nothing; the detectors read it as zero demand and
    never name it as a stockout or an overstock candidate — the same rule the
    simulator and the verifier apply to a pause the agent made. A product
    without the flag counts as on sale.
    """
    return frozenset(
        str(doc["sku"])
        for doc in source.products
        if doc.get("sku") and doc.get("active", True) is False
    )


def build_affinity_pairs(source: SourceDocs, now: datetime) -> list[AffinityPair]:
    """Directed order-basket co-occurrence counts over the affinity window (PRD 14.5)."""
    anchored = as_utc(now)
    assert anchored is not None
    start = anchored - timedelta(days=AFFINITY_WINDOW_DAYS)
    baskets: list[list[str]] = []
    for occurred, items in _parsed_orders(source):
        if not (start < occurred <= anchored):
            continue
        skus = sorted({item.sku for item in items})
        if skus:
            baskets.append(skus)

    total_orders = len(baskets)
    orders_with: Counter[str] = Counter()
    orders_with_both: Counter[tuple[str, str]] = Counter()
    for skus in baskets:
        for sku in skus:
            orders_with[sku] += 1
        for sku_a, sku_b in combinations(skus, 2):
            orders_with_both[(sku_a, sku_b)] += 1

    pairs: list[AffinityPair] = []
    for (sku_a, sku_b), both in sorted(orders_with_both.items()):
        pairs.append(
            AffinityPair(
                sku_a=sku_a,
                sku_b=sku_b,
                orders_with_a=orders_with[sku_a],
                orders_with_b=orders_with[sku_b],
                orders_with_both=both,
                total_orders=total_orders,
            )
        )
        pairs.append(
            AffinityPair(
                sku_a=sku_b,
                sku_b=sku_a,
                orders_with_a=orders_with[sku_b],
                orders_with_b=orders_with[sku_a],
                orders_with_both=both,
                total_orders=total_orders,
            )
        )
    return pairs


# --- Config / goal / incident / cooldown loaders ----------------------------------------------------


async def load_detector_config(store: DocumentStore, store_id: str) -> DetectorConfig:
    """Detector thresholds from ``stores/{store_id}.detector_config``, else defaults."""
    doc = await store.get(STORES, store_id)
    config = (doc or {}).get("detector_config")
    if isinstance(config, Mapping):
        try:
            return DetectorConfig.model_validate(dict(config))
        except ValidationError:
            return DetectorConfig()
    return DetectorConfig()


async def load_active_goal_doc(store: DocumentStore, store_id: str) -> dict | None:
    """The raw active-goal document, if any.

    The document carries service-side fields the strict ``GoalContract`` drops —
    ``baseline_weekly_revenue`` and ``marketing_spend_baseline``, both frozen at
    activation — so anything that needs a goal-scoped baseline reads this, not
    the parsed contract.
    """
    docs = await store.query(
        GOALS,
        [("store_id", "==", store_id), ("status", "==", GoalStatus.ACTIVE.value)],
        limit=1,
    )
    return docs[0] if docs else None


def parse_goal_doc(doc: Mapping[str, Any] | None) -> GoalContract | None:
    """Parse a goal document into its contract (``None`` when absent or invalid)."""
    if doc is None:
        return None
    try:
        return parse_model(GoalContract, doc)
    except ValidationError:
        return None


async def load_active_goal(store: DocumentStore, store_id: str) -> GoalContract | None:
    """The single active goal for the store, if any (PRD section 8: one active goal)."""
    return parse_goal_doc(await load_active_goal_doc(store, store_id))


async def load_incident_docs(store: DocumentStore, store_id: str) -> list[dict]:
    """Every incident document for the store (raw; includes terminal statuses)."""
    return await store.query(INCIDENTS, [("store_id", "==", store_id)])


def parse_open_incidents(
    docs: list[dict], include_incident_id: str | None = None
) -> list[Incident]:
    """Non-terminal incidents parsed as domain models (unparseable docs skipped)."""
    incidents: list[Incident] = []
    for doc in docs:
        try:
            incident = parse_model(Incident, doc)
        except ValidationError:
            continue
        if not incident.is_terminal or incident.incident_id == include_incident_id:
            incidents.append(incident)
    incidents.sort(key=lambda incident: incident.incident_id)
    return incidents


async def load_cooldowns(store: DocumentStore, store_id: str) -> dict[str, datetime]:
    """Cooldown registry read back from persisted signal documents (PRD 13.4).

    Every emitted signal carries ``cooldown_until``; the registry keeps the
    latest expiry per deduplication key. Expired entries are harmless: the
    detector gate compares against the evaluation instant.
    """
    docs = await store.query(SIGNALS, [("store_id", "==", store_id)])
    cooldowns: dict[str, datetime] = {}
    for doc in docs:
        key = doc.get("deduplication_key")
        until = as_utc(doc.get("cooldown_until"))
        if not key or until is None:
            continue
        current = cooldowns.get(key)
        if current is None or until > current:
            cooldowns[key] = until
    return cooldowns
