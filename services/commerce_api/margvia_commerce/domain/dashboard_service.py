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
    business_now_from_run,
    compute_business_clock,
    latest_scenario_run,
)
from margvia_forecasting import days_of_supply
from margvia_obs import business_span
from margvia_platform.ports import DocumentStore, Platform

MODEL_CALLS = "model_calls"
AGENT_RUNS = "agent_runs"
INCIDENTS = "incidents"
SNAPSHOTS = "business_snapshots"
SCENARIO_RUNS = "scenario_runs"
ORDERS = "orders"
PRODUCTS = "products"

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


def _stockout_risk(snapshot: dict) -> dict[str, Any]:
    """Deterministic at-risk SKU summary from the snapshot's stock and velocity."""
    at_risk: list[dict[str, Any]] = []
    stock: dict[str, dict] = snapshot.get("stock") or {}
    velocity: dict[str, dict] = snapshot.get("sku_velocity") or {}
    for sku, position in sorted(stock.items()):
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
    return {"at_risk_count": len(at_risk), "skus": at_risk}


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


def _money(value: Any) -> Decimal:
    return Decimal(str(value or 0))


def _to_cents(value: Decimal) -> int:
    quantized = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return int(quantized * 100)


def _order_date(order: dict) -> date | None:
    raw = order.get("occurred_at")
    if not raw:
        return None
    try:
        occurred_at = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    if occurred_at.tzinfo is None:
        occurred_at = occurred_at.replace(tzinfo=UTC)
    return occurred_at.astimezone(UTC).date()


async def build_daily_sales(
    platform: Platform, start_date: date, end_date: date
) -> dict[str, Any]:
    """Aggregate order revenue by UTC day and product category."""
    store = platform.store
    store_id = platform.settings.store_id
    end_exclusive = end_date + timedelta(days=1)
    start_iso = datetime.combine(start_date, time.min, tzinfo=UTC).isoformat()
    end_iso = datetime.combine(end_exclusive, time.min, tzinfo=UTC).isoformat()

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
        day = _order_date(order)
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
        spend = float(snapshot.get("marketing_spend_total", 0.0))

        remaining_budget: float | None = None
        if goal is not None:
            max_spend = (goal.get("hard_constraints") or {}).get("maximum_marketing_spend")
            if max_spend is not None:
                remaining_budget = float(max_spend) - spend

        incidents = await store.query(INCIDENTS, [("store_id", "==", store_id)])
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
            "stockout_risk": _stockout_risk(snapshot),
            "autonomy": (
                {"mode": goal.get("autonomy_mode"), "goal_status": goal.get("status")}
                if goal
                else None
            ),
            "next_daily_review": _next_daily_review(goal, business_now, latest_run),
            "active_incidents": active_incidents,
            "active_incident_count": len(active_incidents),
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
