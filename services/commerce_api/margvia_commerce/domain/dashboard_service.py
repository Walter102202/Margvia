"""Dashboard aggregation and the model-cost ledger roll-ups (PRD sections 22.2, 24.7).

Cost aggregation reads the ``model_calls`` collection as the single source of
truth for every level (``call -> run -> incident -> goal``), so totals can
never double count: per-day, per-run and per-incident groups are partitions of
the same call set. ``agent_runs`` contributes run status/counters only.

The dashboard reads the ``business_snapshots/current_{store_id}`` pointer doc
maintained by the signal worker (WF3 addendum item 3) plus the active goal,
open incidents and the goal's cost aggregates.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from margvia_domain.business_clock import (
    OPEN_HOUR,
    business_day_date,
    business_day_start,
    business_now_from_run,
    compute_business_clock,
    latest_scenario_run,
)
from margvia_domain.marketing_ledger import goal_marketing_spend
from margvia_domain.tracked_products import tracked_skus
from margvia_forecasting import days_of_supply
from margvia_obs import business_span
from margvia_platform.ports import DocumentStore, Platform

from .causal_feed_service import GATE_DETECTOR_NAME
from .morning_brief_service import list_goal_briefs

MODEL_CALLS = "model_calls"
AGENT_RUNS = "agent_runs"
INCIDENTS = "incidents"
INTERVENTION_REQUESTS = "intervention_requests"
DETECTOR_RUNS = "detector_runs"
SNAPSHOTS = "business_snapshots"
SCENARIO_RUNS = "scenario_runs"
ORDERS = "orders"
PRODUCTS = "products"
CAMPAIGNS = "campaigns"

#: Gate facts the merchant reads: what the review compared, not how it queried.
#: ``reason`` carries the suppression cause ("no active goal", "goal horizon
#: ended"); without it the Console's suppressed wording would flatten every
#: suppression into "on track, no changes needed", which is false for both.
GATE_FACT_KEYS = (
    "realized_revenue",
    "target_pace",
    "underperforming",
    "remaining_budget",
    "reason",
)

PREFERRED_PRODUCT_CATEGORIES = ("hair", "skin", "body")
MAX_SALES_RANGE_DAYS = 366

USAGE_CATEGORIES = (
    "prompt_tokens",
    "candidate_tokens",
    "cached_content_tokens",
    "tool_use_prompt_tokens",
    "thought_tokens",
    "total_tokens",
)

#: Incident statuses shown as "active" on the dashboard (non-terminal work).
ACTIVE_INCIDENT_STATUSES = frozenset(
    {"OPEN", "PLANNING", "EXECUTING", "MONITORING", "REPLANNING", "ROLLING_BACK", "ROLLED_BACK"}
)

#: SKUs whose deterministic days-of-supply falls below this are flagged at risk.
STOCKOUT_RISK_DAYS = 7.0
OUTBOUND_NOTIFICATION_LIMIT = 20


def _outbound_notifications(incidents: list[dict], requests: list[dict]) -> list[dict]:
    deliveries: dict[str, dict[str, str]] = {}

    def add(*, incident_id: object, kind: object, sent_at: object, delivery: dict) -> None:
        raw_channel = delivery.get("channel")
        # Older failed announcement rows used the adapter class name. Keep
        # those durable outcomes visible while all new writers persist the
        # canonical channel name.
        channel = "telegram" if raw_channel == "TelegramChannel" else raw_channel
        status = delivery.get("status")
        if channel not in {"telegram", "console"}:
            return
        if status not in {"SENT", "FAILED", "AVAILABLE_IN_THREAD"}:
            return
        if not incident_id or not kind or not sent_at:
            return
        external_ref = delivery.get("external_ref")
        delivery_id = f"{incident_id}:{kind}:{external_ref or sent_at}"
        deliveries[delivery_id] = {
            "delivery_id": delivery_id,
            "incident_id": str(incident_id),
            "kind": str(kind),
            "channel": str(channel),
            "status": str(status),
            "sent_at": str(sent_at),
        }

    for incident in incidents:
        for notification in incident.get("notifications") or []:
            add(
                incident_id=incident.get("incident_id"),
                kind=notification.get("kind"),
                sent_at=notification.get("at"),
                delivery=notification,
            )

    for request in requests:
        delivery = request.get("channel_delivery") or {}
        add(
            incident_id=request.get("incident_id"),
            kind="POLICY_BLOCKED",
            sent_at=request.get("created_at"),
            delivery=delivery,
        )

    return sorted(
        deliveries.values(), key=lambda item: item["sent_at"], reverse=True
    )[:OUTBOUND_NOTIFICATION_LIMIT]


def business_as_of(snapshot: dict, fallback: datetime) -> datetime:
    """Normalize the shared dashboard/sales business timestamp to safe UTC."""
    fallback_utc = (
        fallback.replace(tzinfo=UTC)
        if fallback.tzinfo is None
        else fallback.astimezone(UTC)
    )
    raw_as_of = snapshot.get("as_of")
    if raw_as_of:
        try:
            as_of = datetime.fromisoformat(str(raw_as_of))
            if as_of.tzinfo is None:
                as_of = as_of.replace(tzinfo=UTC)
            as_of_utc = as_of.astimezone(UTC)
            if date.min + timedelta(days=29) <= as_of_utc.date() < date.max:
                return as_of_utc
        except (OverflowError, ValueError):
            pass
    return fallback_utc


def _zero_bucket() -> dict[str, Any]:
    return {
        "model_call_count": 0,
        "unpriced_call_count": 0,
        "estimated_cost_usd": Decimal("0"),
        "tokens": dict.fromkeys(USAGE_CATEGORIES, 0),
    }


def _accumulate(bucket: dict[str, Any], call: dict) -> None:
    bucket["model_call_count"] += 1
    cost = call.get("estimated_cost_usd")
    if cost is not None:
        bucket["estimated_cost_usd"] += Decimal(str(cost))
    else:
        bucket["unpriced_call_count"] += 1
    usage = call.get("usage") or {}
    for category in USAGE_CATEGORIES:
        bucket["tokens"][category] += int(usage.get(category, 0) or 0)


def _finalize(bucket: dict[str, Any]) -> dict[str, Any]:
    """A bucket where NO call could be priced reports cost ``None``, not "0".

    An unknown model (cost status ``NO_PRICING``) or missing usage metadata must
    never masquerade as a genuinely free run — a silent $0.00 in the console reads
    as a bug. Partially priced buckets still report the sum of the known costs,
    with ``unpriced_call_count`` flagging the undercount.
    """
    out = dict(bucket)
    if bucket["model_call_count"] > 0 and bucket["unpriced_call_count"] == bucket[
        "model_call_count"
    ]:
        out["estimated_cost_usd"] = None
    else:
        out["estimated_cost_usd"] = str(bucket["estimated_cost_usd"])
    return out


async def aggregate_goal_costs(store: DocumentStore, goal_id: str) -> dict[str, Any]:
    """Roll model-call usage/cost up to day, run, incident and goal level (PRD 24.7)."""
    calls = await store.query(
        MODEL_CALLS, [("goal_id", "==", goal_id)], order_by="started_at"
    )
    runs = await store.query(AGENT_RUNS, [("goal_id", "==", goal_id)])
    runs_by_id = {str(run.get("workflow_run_id")): run for run in runs}

    total = _zero_bucket()
    by_day: dict[str, dict[str, Any]] = {}
    by_run: dict[str, dict[str, Any]] = {}
    by_incident: dict[str | None, dict[str, Any]] = {}
    by_stage: dict[str, dict[str, Any]] = {}

    for call in calls:
        _accumulate(total, call)
        day = str(call.get("started_at", ""))[:10] or "unknown"
        _accumulate(by_day.setdefault(day, _zero_bucket()), call)
        run_id = str(call.get("workflow_run_id"))
        _accumulate(by_run.setdefault(run_id, _zero_bucket()), call)
        incident_id = call.get("incident_id")
        _accumulate(by_incident.setdefault(incident_id, _zero_bucket()), call)
        stage = str(call.get("agent_stage") or "unknown")
        _accumulate(by_stage.setdefault(stage, _zero_bucket()), call)

    day_rows = [{"date": day, **_finalize(bucket)} for day, bucket in sorted(by_day.items())]
    # PRD 9.6: "model calls by agent stage" — the fourth partition of the same call set.
    stage_rows = [
        {"agent_stage": stage, **_finalize(bucket)} for stage, bucket in sorted(by_stage.items())
    ]
    run_rows = []
    for run_id, bucket in sorted(by_run.items()):
        run = runs_by_id.get(run_id, {})
        run_rows.append(
            {
                "workflow_run_id": run_id,
                "incident_id": run.get("incident_id"),
                "status": run.get("status"),
                "trigger_type": run.get("trigger_type"),
                **_finalize(bucket),
            }
        )
    incident_rows = [
        {"incident_id": incident_id, **_finalize(bucket)}
        for incident_id, bucket in sorted(
            by_incident.items(), key=lambda pair: str(pair[0] or "")
        )
    ]

    return {
        "goal_id": goal_id,
        "total": {"agent_run_count": len(runs), **_finalize(total)},
        "by_day": day_rows,
        "by_run": run_rows,
        "by_incident": incident_rows,
        "by_stage": stage_rows,
    }


def _stockout_risk(snapshot: dict, active_skus: set[str]) -> dict[str, Any]:
    """Deterministic at-risk SKU summary from the snapshot's stock and velocity.

    ``tracked_count`` is the denominator the Console reads ("1 of 12 products at
    risk"): the SKUs in the snapshot's ``stock`` map that ``tracked_skus`` still
    counts, at risk or not. The goal's closing summary answers the same question
    from the same rule -- it lives in :mod:`margvia_domain.tracked_products`, not
    here, precisely so the two can never drift.
    """
    at_risk: list[dict[str, Any]] = []
    stock: dict[str, dict] = snapshot.get("stock") or {}
    velocity: dict[str, dict] = snapshot.get("sku_velocity") or {}
    tracked_stock = {sku: position for sku, position in stock.items() if sku in active_skus}
    for sku, position in sorted(tracked_stock.items()):
        available = int(position.get("available", 0))
        safety = int(position.get("safety_stock", 0))
        v = velocity.get(sku) or {}
        adjusted = v.get("adjusted_daily_forecast")
        if adjusted is None:
            adjusted = float(v.get("recent_daily_velocity", 0.0))
        dos = days_of_supply(available, float(adjusted))
        risky = available <= safety or (float(adjusted) > 0 and dos < STOCKOUT_RISK_DAYS)
        if risky:
            at_risk.append(
                {
                    "sku": sku,
                    "available": available,
                    "safety_stock": safety,
                    "days_of_supply": round(dos, 2),
                }
            )
    return {
        "at_risk_count": len(at_risk),
        "tracked_count": len(tracked_stock),
        "skus": at_risk,
    }


def _parse_utc(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _next_daily_review(goal: dict | None, now: datetime, run: dict | None) -> str | None:
    """Next daily strategic review on the business clock (None without an active goal).

    During a Scenario Lab run the reviews are not midnight crons: they fire as
    the timeline's ``advance_day`` entries land, at ``virtual_start + N days``
    (N = 1..total_virtual_days). While the run is playing (running/paused) the
    next review is the first such instant strictly after business-now that is
    still inside both the timeline and the goal horizon; once the timeline is
    exhausted (completed/extended) or the engine halted (failed) no review will
    fire again. Without a run, reviews fall on UTC midnights as in production.
    """
    if not goal or goal.get("status") != "active":
        return None
    now = now.astimezone(UTC)
    end_at = _parse_utc((goal.get("horizon") or {}).get("end_at"))

    status = str((run or {}).get("status") or "")
    if status in ("completed", "extended", "failed"):
        return None
    virtual_start = _parse_utc(run.get("virtual_start")) if run else None
    if status in ("running", "paused") and run is not None and virtual_start is not None:
        n = max(1, int((now - virtual_start).total_seconds() // 86_400) + 1)
        total_days_raw = run.get("total_virtual_days")
        if total_days_raw and n > int(total_days_raw):
            return None
        candidate = virtual_start + timedelta(days=n)
        virtual_end = _parse_utc(run.get("virtual_end_at"))
        if virtual_end is not None and candidate > virtual_end:
            return None
        if end_at is not None and candidate > end_at:
            return None
        return candidate.isoformat()

    next_midnight = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    if end_at is not None and next_midnight > end_at:
        return None
    return next_midnight.isoformat()


async def _last_daily_review(store: DocumentStore, store_id: str) -> dict[str, Any] | None:
    """The most recent PRD 9.3 daily-review decision, queried by detector name.

    The Console used to derive this line from ``GET /v1/detector-runs`` — the
    500 most recent rows across seven detectors — so the "Last review" line
    silently vanished about three business days into a run. One gate row exists
    per business day, so the whole set is a few dozen documents: two equality
    filters and an in-memory max, no ``order_by`` mixed with a filter and so no
    composite Firestore index (the read-model convention in
    ``causal_feed_service``).

    ``decision_id`` is the strategic run the gate triggered, so the merchant can
    open the review as a decision; ``None`` when the gate suppressed planning
    and no run exists.
    """
    rows = await store.query(
        DETECTOR_RUNS,
        [("store_id", "==", store_id), ("detector_name", "==", GATE_DETECTOR_NAME)],
    )
    if not rows:
        return None
    latest = max(rows, key=lambda row: str(row.get("evaluated_at") or ""))
    gate = latest.get("gate")
    gate = gate if isinstance(gate, dict) else {}
    facts: dict[str, Any] = {key: gate.get(key) for key in GATE_FACT_KEYS}
    facts["opportunities_count"] = len(gate.get("opportunities") or [])

    decision_id: str | None = None
    correlation_id = str(latest.get("correlation_id") or "")
    if latest.get("decision") == "TRIGGERED" and correlation_id:
        runs = await store.query(
            AGENT_RUNS,
            [("store_id", "==", store_id), ("correlation_id", "==", correlation_id)],
        )
        triggered = [
            run for run in runs if str(run.get("trigger_type") or "") == "daily_review"
        ]
        if triggered:
            newest = max(triggered, key=lambda run: str(run.get("started_at") or ""))
            decision_id = str(newest.get("workflow_run_id") or "") or None
    return {
        "evaluated_at": latest.get("evaluated_at"),
        "decision": latest.get("decision"),
        "reason_code": latest.get("reason_code"),
        "gate": facts,
        "decision_id": decision_id,
    }
# --- Morning brief visibility (design extension over PRD 9.3) --------------------------------

#: The brief owns the Operating Brief slot for the store's morning, then the
#: deterministic summary returns. 08:00 is a business-clock time of day, not a
#: real one: a Scenario Lab day starts at the run's ``virtual_start`` (05:14,
#: 20:00 — whatever real instant the demo was reset at), never UTC midnight, so
#: the window is anchored on the brief's own business date and never on an
#: assumed midnight boundary.
MORNING_BRIEF_OPENS_AT = time(OPEN_HOUR, 0)  # the shop's opening hour: a run day starts here
MORNING_BRIEF_BUSINESS_WINDOW = timedelta(minutes=30)
#: Real-time floor. At ``MARGVIA_TIME_SCALE=300`` a business half hour is six
#: real seconds — the brief would flash past before it could be read — so the
#: window is whichever is longer: half an hour of business time, or ninety real
#: seconds converted into business time at the clock's own speed. At 1x
#: (production, no scenario run) the half hour always wins and the floor is
#: inert.
MORNING_BRIEF_REAL_FLOOR_SECONDS = 90.0


def morning_brief_window(brief: dict, speed: float) -> tuple[datetime, datetime] | None:
    """``(opens_at, closes_at)`` of one brief, in business time.

    Opens at 08:00 of the brief's business date, or at the moment the brief was
    written when the review already fired after 08:00 — a demo reset at 20:00
    local makes every review land in the evening of its business date, and a
    brief nobody can ever see is worse than one that opens on arrival.
    """
    raw_date = brief.get("business_date")
    if not raw_date:
        return None
    try:
        business_date = date.fromisoformat(str(raw_date))
    except ValueError:
        return None
    opens_at = datetime.combine(business_date, MORNING_BRIEF_OPENS_AT, tzinfo=UTC)
    generated_at = _parse_utc(brief.get("generated_business_at"))
    if generated_at is not None and generated_at > opens_at:
        opens_at = generated_at
    span = max(
        MORNING_BRIEF_BUSINESS_WINDOW,
        timedelta(seconds=MORNING_BRIEF_REAL_FLOOR_SECONDS * max(speed, 1.0)),
    )
    return opens_at, opens_at + span


def morning_brief_view(
    briefs: list[dict], business_now: datetime, speed: float, *, run: dict | None = None
) -> tuple[dict | None, str | None]:
    """``(visible brief payload, today's brief id)`` for the dashboard.

    Two independent questions, deliberately not one loop over one date match:

    * *which brief is open right now* — purely its window. Stretched by the
      real-time floor, a window outlives the calendar date it opened on (a
      20:00 review at 300x closes at 03:30 the next morning), and truncating it
      at UTC midnight would defeat the very floor that makes it readable.
    * *which brief is today's* — the business day containing ``business_now``,
      whose boundary is the run's ``virtual_start`` and never UTC midnight;
      that is what the "Read today's morning brief" link points at for the rest
      of the day, once the slot has gone back to the deterministic summary.
    """
    today = business_day_date(run, business_now)
    todays_brief_id = next(
        (
            brief.get("brief_id")
            for brief in briefs
            if str(brief.get("business_date")) == today
        ),
        None,
    )
    for brief in briefs:  # newest business date first
        if not brief.get("headline"):
            continue  # a FAILED_SCHEMA brief is never shown
        window = morning_brief_window(brief, speed)
        if window is None:
            continue
        opens_at, closes_at = window
        if opens_at <= business_now < closes_at:
            return (
                {
                    "brief_id": brief.get("brief_id"),
                    "day_index": brief.get("day_index"),
                    "business_date": brief.get("business_date"),
                    "headline": brief.get("headline"),
                    "paragraphs": list(brief.get("paragraphs") or []),
                    "visible_until": closes_at.isoformat(),
                },
                todays_brief_id,
            )
    return None, todays_brief_id


def _money(value: Any) -> Decimal:
    return Decimal(str(value or 0))


def _to_cents(value: Decimal) -> int:
    quantized = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(quantized * 100)


def _order_business_day(run: dict | None, order: dict) -> date | None:
    raw = order.get("occurred_at")
    if not raw:
        return None
    try:
        occurred_at = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    return date.fromisoformat(business_day_date(run, occurred_at))


def business_day_opening(run: dict | None, day: date) -> datetime:
    """The instant the business day labelled ``day`` opens.

    During a run that is the run's own boundary (08:00 for a reset run, see
    ``business_clock.business_day_open``); without one, UTC midnight — the same
    rule ``business_day_date`` applies when labelling an instant, inverted.
    """
    midnight = datetime.combine(day, time.min, tzinfo=UTC)
    start = business_day_start(run, midnight)
    return start if start.date() == day else start + timedelta(days=1)


async def build_daily_sales(
    platform: Platform, start_date: date, end_date: date
) -> dict[str, Any]:
    """Aggregate order revenue by business day and product category.

    Days are cut where the run cuts them (``business_day_date``), so an order
    at 01:00 lands on the trading day it belongs to — the same day the Lab's
    cards and the morning brief count it in — not on the next calendar date.
    """
    store = platform.store
    store_id = platform.settings.store_id
    run = await latest_scenario_run(store, store_id)
    end_exclusive = end_date + timedelta(days=1)
    start_iso = business_day_opening(run, start_date).isoformat()
    end_iso = business_day_opening(run, end_exclusive).isoformat()

    products = await store.query(PRODUCTS, [("store_id", "==", store_id)])
    category_by_sku = {
        str(product.get("sku")): str(product.get("category") or "other")
        for product in products
        if product.get("sku")
    }
    category_set = set(category_by_sku.values())

    buckets: dict[date, dict[str, int]] = {}
    cursor = start_date
    while cursor <= end_date:
        buckets[cursor] = {}
        cursor += timedelta(days=1)

    orders = await store.query(
        ORDERS,
        [
            ("store_id", "==", store_id),
            ("occurred_at", ">=", start_iso),
            ("occurred_at", "<", end_iso),
        ],
        order_by="occurred_at",
        descending=True,
    )
    for order in orders:
        if order.get("store_id") != store_id or order.get("status") == "cancelled":
            continue
        day = _order_business_day(run, order)
        if day is None or day not in buckets:
            continue
        for item in order.get("items") or []:
            category = category_by_sku.get(str(item.get("sku")), "other")
            category_set.add(category)
            revenue = _money(item.get("unit_price")) * int(item.get("quantity", 0))
            revenue -= _money(item.get("item_discount"))
            buckets[day][category] = buckets[day].get(category, 0) + _to_cents(revenue)

    preferred = [category for category in PREFERRED_PRODUCT_CATEGORIES if category in category_set]
    categories = preferred + sorted(category_set.difference(preferred))
    rows = []
    for day, values in buckets.items():
        by_category_cents = {
            category: values.get(category, 0) for category in categories
        }
        rows.append(
            {
                "date": day.isoformat(),
                "total_cents": sum(by_category_cents.values()),
                "by_category_cents": by_category_cents,
            }
        )

    return {
        "currency": "USD",
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "categories": categories,
        "days": rows,
    }


#: How many of today's best-selling SKUs the pulse names.
TOP_SELLERS_LIMIT = 3


def _pulse_bucket() -> dict[str, Any]:
    return {"orders": 0, "units": 0, "revenue_cents": 0, "units_by_sku": {}}


def _pulse_add(bucket: dict[str, Any], order: dict) -> None:
    bucket["orders"] += 1
    for item in order.get("items") or []:
        quantity = int(item.get("quantity", 0))
        revenue = _money(item.get("unit_price")) * quantity
        revenue -= _money(item.get("item_discount"))
        bucket["units"] += quantity
        bucket["revenue_cents"] += _to_cents(revenue)
        sku = str(item.get("sku"))
        bucket["units_by_sku"][sku] = bucket["units_by_sku"].get(sku, 0) + quantity


async def build_today_pulse(platform: Platform) -> dict[str, Any]:
    """Today's trading so far, next to the same weekday one week earlier.

    "Today" is the business day containing the dashboard's ``as_of`` — cut where
    the run cuts it (``business_day_opening``), so an order at 01:30 belongs to
    the day that opened at 08:00 — and the window runs from that opening up to
    ``as_of`` inclusive. The comparison is the same window shifted back seven
    days: the same elapsed time of day, never a full day against a half day. It
    is ``None`` only when history does not reach back that far — no order in
    the shifted window and none before it either; a store that simply sold
    nothing last week at this hour reports zeros. Money follows the per-line
    rule ``build_daily_sales`` applies.
    """
    store = platform.store
    store_id = platform.settings.store_id
    run = await latest_scenario_run(store, store_id)
    snapshot = await store.get(SNAPSHOTS, f"current_{store_id}") or {}
    as_of = business_as_of(snapshot, platform.clock.now())
    business_date = date.fromisoformat(business_day_date(run, as_of))
    window_start = business_day_opening(run, business_date)
    last_week_start = window_start - timedelta(days=7)
    last_week_end = as_of - timedelta(days=7)

    # One range read over both windows (the same store_id + occurred_at
    # composite index ``build_daily_sales`` uses), bucketed in memory.
    orders = await store.query(
        ORDERS,
        [
            ("store_id", "==", store_id),
            ("occurred_at", ">=", last_week_start.isoformat()),
            ("occurred_at", "<=", as_of.isoformat()),
        ],
        order_by="occurred_at",
        descending=True,
    )
    today = _pulse_bucket()
    last_week = _pulse_bucket()
    for order in orders:
        if order.get("store_id") != store_id or order.get("status") == "cancelled":
            continue
        occurred_at = _parse_utc(order.get("occurred_at"))
        if occurred_at is None:
            continue
        if window_start <= occurred_at <= as_of:
            _pulse_add(today, order)
        elif last_week_start <= occurred_at <= last_week_end:
            _pulse_add(last_week, order)

    history_reaches_back = last_week["orders"] > 0
    if not history_reaches_back:
        earlier = await store.query(
            ORDERS,
            [
                ("store_id", "==", store_id),
                ("occurred_at", "<", last_week_start.isoformat()),
            ],
            order_by="occurred_at",
            descending=True,
            limit=1,
        )
        history_reaches_back = any(doc.get("store_id") == store_id for doc in earlier)

    products = await store.query(PRODUCTS, [("store_id", "==", store_id)])
    name_by_sku = {
        str(product.get("sku")): str(product.get("name") or product.get("sku"))
        for product in products
        if product.get("sku")
    }
    ranked = sorted(today["units_by_sku"].items(), key=lambda pair: (-pair[1], pair[0]))
    top_sellers = [
        {"sku": sku, "name": name_by_sku.get(sku, sku), "units": units}
        for sku, units in ranked[:TOP_SELLERS_LIMIT]
    ]

    return {
        "business_date": business_date.isoformat(),
        "window_start": window_start.isoformat(),
        "as_of": as_of.isoformat(),
        "orders": today["orders"],
        "units": today["units"],
        "revenue_cents": today["revenue_cents"],
        "top_sellers": top_sellers,
        "same_weekday_last_week": (
            {
                "business_date": (business_date - timedelta(days=7)).isoformat(),
                "orders": last_week["orders"],
                "units": last_week["units"],
                "revenue_cents": last_week["revenue_cents"],
            }
            if history_reaches_back
            else None
        ),
    }


async def build_dashboard(platform: Platform, goal: dict | None) -> dict[str, Any]:
    """Assemble the PRD 22.2 dashboard payload (all twelve items)."""
    store = platform.store
    store_id = platform.settings.store_id
    now = platform.clock.now()
    with business_span("dashboard.build", {"store_id": store_id}):
        latest_run = await latest_scenario_run(store, store_id)
        business_clock = compute_business_clock(latest_run, now)
        business_now = business_now_from_run(latest_run, now)
        snapshot = await store.get(SNAPSHOTS, f"current_{store_id}") or {}
        extras = snapshot.get("extras") or {}
        products = await store.query(PRODUCTS, [("store_id", "==", store_id)])
        active_skus = tracked_skus(products)

        revenue_realized = float(snapshot.get("rolling_7d_net_revenue", 0.0))
        current_forecast = float(snapshot.get("projected_weekly_revenue", 0.0))
        # No-action baseline: the projection frozen on the goal when the signal
        # worker ingests goal.activated, so the lift only moves when the live
        # projection diverges from the pre-intervention forecast.
        goal_baseline = (goal or {}).get("baseline_weekly_revenue")
        if goal_baseline is not None:
            baseline_forecast = float(goal_baseline)
        else:
            baseline_forecast = float(
                extras.get("baseline_weekly_revenue", current_forecast)
            )
        margin_current = snapshot.get("rolling_7d_gross_margin_pct")
        margin_projected = extras.get("projected_gross_margin_pct", margin_current)
        # Marketing spend the merchant is shown is the GOAL's spend, not the
        # store's lifetime campaign spend: the cap they set is "this week"
        # (margvia_domain.marketing_ledger). Without an active goal there is
        # nothing to scope it to, so the lifetime figure stands.
        campaigns = await store.query(CAMPAIGNS, [("store_id", "==", store_id)])
        if goal is not None:
            spend = goal_marketing_spend(goal, campaigns)
        else:
            spend = float(snapshot.get("marketing_spend_total", 0.0))

        remaining_budget: float | None = None
        if goal is not None:
            max_spend = (goal.get("hard_constraints") or {}).get("maximum_marketing_spend")
            if max_spend is not None:
                remaining_budget = float(max_spend) - spend

        last_daily_review = await _last_daily_review(store, store_id)
        incidents = await store.query(INCIDENTS, [("store_id", "==", store_id)])
        # The Overview polls this read model every two seconds. Bound the
        # global recent-delivery read using Firestore's automatic single-field
        # index, then retain this deployment's store rows in memory.
        recent_intervention_requests = await store.query(
            INTERVENTION_REQUESTS,
            [],
            order_by="created_at",
            descending=True,
            limit=OUTBOUND_NOTIFICATION_LIMIT,
        )
        intervention_requests = [
            request
            for request in recent_intervention_requests
            if request.get("store_id") == store_id
        ]
        active_incidents = [
            {
                "incident_id": doc.get("incident_id"),
                "signal_type": doc.get("signal_type"),
                "severity": doc.get("severity"),
                "status": doc.get("status"),
                "priority": doc.get("priority"),
                "opened_at": doc.get("opened_at"),
            }
            for doc in incidents
            if doc.get("status") in ACTIVE_INCIDENT_STATUSES
        ]
        active_incidents.sort(key=lambda item: str(item.get("opened_at") or ""))

        if goal is not None:
            costs = await aggregate_goal_costs(store, str(goal["goal_id"]))
            model_call_count = costs["total"]["model_call_count"]
            estimated_cost = costs["total"]["estimated_cost_usd"]
        else:
            model_call_count = 0
            estimated_cost = "0"

        morning_brief: dict[str, Any] | None = None
        todays_brief_id: str | None = None
        if goal is not None:
            morning_brief, todays_brief_id = morning_brief_view(
                await list_goal_briefs(store, str(goal["goal_id"])),
                business_now,
                float(business_clock.get("speed") or 1.0),
                run=latest_run,
            )

        # Live Scenario Lab run, so the console can mirror it — in particular
        # the degenerate "running without an active goal" state (PRD 13.2).
        lab = (
            {
                "scenario_run_id": latest_run.get("scenario_run_id"),
                "scenario_id": latest_run.get("scenario_id"),
                "status": latest_run.get("status"),
                "current_index": latest_run.get("current_index"),
                "total_entries": latest_run.get("total_entries"),
                "virtual_day": latest_run.get("virtual_day"),
            }
            if latest_run is not None and latest_run.get("status") in ("running", "extended")
            else None
        )

        return {
            "store_id": store_id,
            "as_of": business_as_of(snapshot, now).isoformat(),
            "business_clock": business_clock,
            "state_version": snapshot.get("state_version", 0),
            "revenue_realized": revenue_realized,
            "baseline_forecast": baseline_forecast,
            "current_forecast": current_forecast,
            "revenue_lift": round(current_forecast - baseline_forecast, 6),
            "gross_margin_current": margin_current,
            "gross_margin_projected": margin_projected,
            "marketing_spend": spend,
            "remaining_budget": remaining_budget,
            "stockout_risk": _stockout_risk(snapshot, active_skus),
            "autonomy": (
                {"mode": goal.get("autonomy_mode"), "goal_status": goal.get("status")}
                if goal
                else None
            ),
            "next_daily_review": _next_daily_review(goal, business_now, latest_run),
            "last_daily_review": last_daily_review,
            # The daily review's merchant-facing prose while its morning window
            # is open; the id stays available all day for the "Read today's
            # morning brief" link (design extension over PRD 9.3).
            "morning_brief": morning_brief,
            "todays_brief_id": todays_brief_id,
            "active_incidents": active_incidents,
            "active_incident_count": len(active_incidents),
            "outbound_notifications": _outbound_notifications(
                incidents, intervention_requests
            ),
            "goal": (
                {
                    "goal_id": goal.get("goal_id"),
                    "source_text": goal.get("source_text"),
                    "status": goal.get("status"),
                    "horizon": goal.get("horizon"),
                }
                if goal
                else None
            ),
            "model_call_count": model_call_count,
            "estimated_model_cost_usd": estimated_cost,
            "lab": lab,
        }
