"""End-of-horizon goal summary (PRD 9.6) as a deterministic projection (PRD 24.10).

Every number here is read from a document some other component already
persisted — snapshots, detector runs, signals, incidents, plans, actions,
verifications, intervention requests, agent runs, model calls and events. The
projection makes no model call, invents no value and writes exactly one
document: ``goal_summaries/{goal_id}``, replaced on every recomputation.

Two honesty rules the merchant reads directly:

- ``autonomy.approvals_required`` is 0 by construction — once a goal is active
  Margvia never waits for approval to execute (PRD 9.1). It is a structural
  fact, not a count, and is reported separately from
  ``autonomy.review_requests_opened`` (intervention requests a POLICY_BLOCKED
  or failed incident opened for the merchant), which is a real count.
- ``partial`` is true while business time (``margvia_domain.business_clock``)
  has not reached ``horizon.end_at``; the closing snapshot is the last one
  whose ``as_of`` is inside the horizon — never the pointer doc and never
  ``clock.now()``, so the summary reads the same on any machine.
- ``autonomy.human_interventions`` counts every act a person took on the goal,
  each once: manual rollbacks (an ``actions`` record with a non-automated actor
  and the incident's ``human_interventions`` twin for the same ``action_id``
  are ONE click), incident records without an action twin, merchant messages
  (``merchant_instructions``, whatever became of them) and the goal amendments
  the merchant confirmed. A merchant who answered a review request without
  triggering a tool still intervened.

Firestore needs a composite index for each equality + range/order_by shape
issued here (``business_snapshots`` store_id + as_of, ``events`` store_id +
occurred_at, and the business clock's ``scenario_runs`` store_id +
virtual_start); ``infra/terraform/firestore.tf`` declares them and
``tests/test_registry_sync.py`` guards the three.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from margvia_domain.business_clock import business_now_from_run, latest_scenario_run
from margvia_domain.marketing_ledger import goal_marketing_spend
from margvia_domain.tracked_products import tracked_skus
from margvia_forecasting import days_of_supply
from margvia_obs import business_span
from margvia_platform.ports import DocumentStore, Platform

from .dashboard_service import (
    AGENT_RUNS,
    INCIDENTS,
    SNAPSHOTS,
    _stockout_risk,
    aggregate_goal_costs,
)

GOAL_SUMMARIES = "goal_summaries"
GOALS = "goals"
DETECTOR_RUNS = "detector_runs"
SIGNALS = "signals"
PLANS = "plans"
ACTIONS = "actions"
VERIFICATIONS = "verifications"
INTERVENTION_REQUESTS = "intervention_requests"
MERCHANT_INSTRUCTIONS = "merchant_instructions"
GOAL_AMENDMENTS = "goal_amendments"
EVENTS = "events"
CAMPAIGNS = "campaigns"
PRODUCTS = "products"

SCHEMA_VERSION = 1

#: Snapshots are one per event; only the newest in-horizon one matters, and the
#: descending query puts it first. The window absorbs the pointer twin and any
#: burst of same-second snapshots (state_version breaks those ties in Python).
CLOSING_SNAPSHOT_WINDOW = 50

#: Goal amendments the merchant actually confirmed (a distinct click from the
#: message that proposed them); DECLINED / STALE / INVALID changed nothing.
CONFIRMED_AMENDMENT_STATUSES = frozenset({"CONFIRMED", "CONFIRMED_PENDING_REEVALUATION"})

#: Detector decisions that produced or refreshed a signal (PRD 13.3).
MATERIAL_DECISIONS = frozenset({"TRIGGERED", "UPDATED_EXISTING_INCIDENT"})

#: Actors that are code or the agent, not a person. Anything else on an action
#: record (``merchant`` via POST /v1/actions/{id}/rollback) is a human intervention.
AUTOMATED_ACTORS = frozenset({"agent", "verifier", "gateway:compensation", "system"})

ROLLBACK_TOOL = "rollback_action"
TOOL_GATEWAY_SOURCE = "tool_gateway"


def _parse_utc(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _count_by(docs: list[dict], field: str) -> dict[str, int]:
    counter = Counter(str(doc.get(field)) for doc in docs if doc.get(field) is not None)
    return dict(sorted(counter.items()))


async def _closing_snapshot(
    store: DocumentStore, store_id: str, end_at: datetime
) -> dict | None:
    """The last snapshot whose ``as_of`` is inside the horizon (by as_of, then version).

    The store-side bound is padded by a second and re-checked in Python because
    persisted ``as_of`` strings mix ``Z`` and ``+00:00`` suffixes, which do not
    compare lexicographically at the exact boundary. The pointer doc duplicates
    its history twin, so candidates are keyed by ``snapshot_id``.
    """
    bound = (end_at + timedelta(seconds=1)).isoformat()
    docs = await store.query(
        SNAPSHOTS,
        [("store_id", "==", store_id), ("as_of", "<=", bound)],
        order_by="as_of",
        descending=True,
        limit=CLOSING_SNAPSHOT_WINDOW,
    )
    best: tuple[datetime, int, dict] | None = None
    seen: set[str] = set()
    for doc in docs:
        snapshot_id = str(doc.get("snapshot_id") or "")
        if snapshot_id in seen:
            continue
        as_of = _parse_utc(doc.get("as_of"))
        if as_of is None or as_of > end_at:
            continue
        seen.add(snapshot_id)
        key = (as_of, int(doc.get("state_version", 0)))
        if best is None or key > (best[0], best[1]):
            best = (as_of, key[1], doc)
    return best[2] if best else None


def _inventory_coverage_days_min(snapshot: dict) -> float | None:
    """Fewest days of supply across SKUs that sell (None when nothing sells)."""
    stock: dict[str, dict] = snapshot.get("stock") or {}
    velocity: dict[str, dict] = snapshot.get("sku_velocity") or {}
    coverage: list[float] = []
    for sku, position in stock.items():
        v = velocity.get(sku) or {}
        adjusted = v.get("adjusted_daily_forecast")
        if adjusted is None:
            adjusted = v.get("recent_daily_velocity", 0.0)
        if float(adjusted) <= 0:
            continue
        coverage.append(days_of_supply(int(position.get("available", 0)), float(adjusted)))
    return round(min(coverage), 2) if coverage else None


def _financials(
    goal: dict,
    snapshot: dict | None,
    campaigns: list[dict],
    products: list[dict],
) -> dict[str, Any]:
    hard = goal.get("hard_constraints") or {}
    minimum_margin = hard.get("minimum_gross_margin_pct")
    max_spend = hard.get("maximum_marketing_spend")
    if snapshot is None:
        return {
            "closing_snapshot_id": None,
            "closing_as_of": None,
            "revenue_realized": None,
            "baseline_forecast": None,
            "current_forecast": None,
            "revenue_lift": None,
            "revenue_vs_baseline_pct": None,
            "gross_margin_pct": None,
            "minimum_gross_margin_pct": minimum_margin,
            "marketing_spend": None,
            "maximum_marketing_spend": max_spend,
            "remaining_budget": None,
            "stockout": None,
            "inventory_coverage_days_min": None,
        }
    extras = snapshot.get("extras") or {}
    revenue_realized = float(snapshot.get("rolling_7d_net_revenue", 0.0))
    current_forecast = float(snapshot.get("projected_weekly_revenue", 0.0))
    # Same no-action baseline as the dashboard: frozen on the goal at activation.
    goal_baseline = goal.get("baseline_weekly_revenue")
    baseline = (
        float(goal_baseline)
        if goal_baseline is not None
        else float(extras.get("baseline_weekly_revenue", current_forecast))
    )
    # Goal-scoped, not the store's lifetime campaign spend: the summary
    # reports the constraint the merchant set (margvia_domain.marketing_ledger).
    spend = goal_marketing_spend(goal, campaigns)
    stock: dict[str, dict] = snapshot.get("stock") or {}
    stocked_out = sorted(
        sku for sku, position in stock.items() if int(position.get("available", 0)) <= 0
    )
    risk = _stockout_risk(snapshot, tracked_skus(products))
    closing_as_of = _parse_utc(snapshot.get("as_of"))
    return {
        "closing_snapshot_id": snapshot.get("snapshot_id"),
        "closing_as_of": closing_as_of.isoformat() if closing_as_of else None,
        "revenue_realized": revenue_realized,
        "baseline_forecast": baseline,
        "current_forecast": current_forecast,
        "revenue_lift": round(current_forecast - baseline, 6),
        "revenue_vs_baseline_pct": (
            round((revenue_realized - baseline) / baseline, 6) if baseline else None
        ),
        "gross_margin_pct": snapshot.get("rolling_7d_gross_margin_pct"),
        "minimum_gross_margin_pct": minimum_margin,
        "marketing_spend": spend,
        "maximum_marketing_spend": max_spend,
        "remaining_budget": (float(max_spend) - spend) if max_spend is not None else None,
        "stockout": {
            "stocked_out_skus": stocked_out,
            "stocked_out_count": len(stocked_out),
            "at_risk_count": risk["at_risk_count"],
            "at_risk_skus": risk["skus"],
        },
        "inventory_coverage_days_min": _inventory_coverage_days_min(snapshot),
    }


async def build_goal_summary(platform: Platform, goal_id: str) -> dict[str, Any] | None:
    """Project the PRD 9.6 summary for ``goal_id`` (``None`` when the goal does not exist)."""
    store = platform.store
    store_id = platform.settings.store_id
    goal = await store.get(GOALS, goal_id)
    if goal is None:
        return None

    with business_span("goal_summary.build", {"store_id": store_id, "goal_id": goal_id}):
        horizon = goal.get("horizon") or {}
        start_at = _parse_utc(horizon.get("start_at"))
        end_at = _parse_utc(horizon.get("end_at"))
        if start_at is None or end_at is None:
            raise ValueError(f"goal {goal_id!r} has no parseable horizon")
        total_days = max(1, round((end_at - start_at).total_seconds() / 86_400))

        latest_run = await latest_scenario_run(store, store_id)
        now = business_now_from_run(latest_run, platform.clock.now())
        partial = now < end_at
        elapsed_days = int((now - start_at).total_seconds() // 86_400) + 1
        day_index = min(max(elapsed_days, 1), total_days)

        by_goal = [("goal_id", "==", goal_id)]
        detector_runs = await store.query(DETECTOR_RUNS, by_goal)
        signals = await store.query(SIGNALS, by_goal)
        incidents = await store.query(INCIDENTS, by_goal)
        plans = await store.query(PLANS, by_goal)
        actions = await store.query(ACTIONS, by_goal)
        verifications = await store.query(VERIFICATIONS, by_goal)
        requests = await store.query(INTERVENTION_REQUESTS, by_goal)
        instructions = [
            doc
            for doc in await store.query(MERCHANT_INSTRUCTIONS, by_goal)
            if str(doc.get("actor_type") or "merchant") != "system"
        ]
        amendments = await store.query(GOAL_AMENDMENTS, by_goal)
        agent_runs = await store.query(AGENT_RUNS, by_goal)
        campaigns = await store.query(CAMPAIGNS, [("store_id", "==", store_id)])
        products = await store.query(PRODUCTS, [("store_id", "==", store_id)])
        events = await store.query(
            EVENTS,
            [
                ("store_id", "==", store_id),
                ("occurred_at", ">=", start_at.isoformat()),
                ("occurred_at", "<=", (end_at + timedelta(seconds=1)).isoformat()),
            ],
        )
        events = [
            e
            for e in events
            if (when := _parse_utc(e.get("occurred_at"))) is not None
            and start_at <= when <= end_at
        ]
        snapshot = await _closing_snapshot(store, store_id, end_at)
        costs = await aggregate_goal_costs(store, goal_id)

        decisions = _count_by(detector_runs, "decision")
        rollbacks = [
            a
            for a in actions
            if a.get("tool") == ROLLBACK_TOOL and a.get("status") == "SUCCESS"
        ]
        tool_events = sum(1 for e in events if e.get("source") == TOOL_GATEWAY_SOURCE)
        manual_action_ids = {
            str(a.get("action_id"))
            for a in actions
            if str(a.get("actor") or "agent") not in AUTOMATED_ACTORS
        }
        manual_actions = len(manual_action_ids)
        # POST /v1/actions/{id}/rollback writes the merchant action AND appends a
        # record to the incident: the same click, counted once (by action_id).
        incident_records = sum(
            1
            for i in incidents
            for record in i.get("human_interventions") or []
            if str(record.get("action_id") or "") not in manual_action_ids
        )
        amendments_confirmed = sum(
            1 for a in amendments if a.get("status") in CONFIRMED_AMENDMENT_STATUSES
        )
        verification_outcomes = _count_by(verifications, "outcome")
        agent_run_count = len(agent_runs)
        model_call_count = sum(int(r.get("model_call_count", 0) or 0) for r in agent_runs)

        return {
            "schema_version": SCHEMA_VERSION,
            "goal_id": goal_id,
            "store_id": store_id,
            "goal_version": int(goal.get("version", 1)),
            "goal_status": goal.get("status"),
            "computed_at": now.isoformat(),
            "horizon": {
                "start_at": horizon.get("start_at"),
                "end_at": horizon.get("end_at"),
                "days": total_days,
            },
            "partial": partial,
            "day_index": day_index,
            "total_days": total_days,
            "counts": {
                "events": {
                    "total": len(events),
                    "raw": len(events) - tool_events,
                    "tool_generated": tool_events,
                },
                "detector_runs": {
                    "total": len(detector_runs),
                    "material": sum(decisions.get(d, 0) for d in MATERIAL_DECISIONS),
                    "suppressed": decisions.get("SUPPRESSED", 0),
                    "by_decision": decisions,
                },
                "signals": len(signals),
                "incidents": {
                    "total": len(incidents),
                    "replans": sum(int(i.get("replan_count", 0) or 0) for i in incidents),
                    "by_status": _count_by(incidents, "status"),
                },
                "plans": {
                    "proposed": len(plans),
                    "executed": sum(1 for p in plans if p.get("status") == "EXECUTED"),
                    # PRD 9.6 "maintained": a SUCCESS verification keeps the plan (PRD 9.5).
                    "maintained": verification_outcomes.get("SUCCESS", 0),
                    "by_status": _count_by(plans, "status"),
                },
                "verifications": {
                    "total": len(verifications),
                    "pending": sum(1 for v in verifications if v.get("outcome") is None),
                    "by_outcome": verification_outcomes,
                },
                "rollbacks": {"total": len(rollbacks), "by_actor": _count_by(rollbacks, "actor")},
            },
            "financials": _financials(goal, snapshot, campaigns, products),
            "autonomy": {
                "approvals_required": 0,
                "review_requests_opened": {
                    "total": len(requests),
                    "by_status": _count_by(requests, "status"),
                },
                "human_interventions": {
                    "total": (
                        manual_actions
                        + incident_records
                        + len(instructions)
                        + amendments_confirmed
                    ),
                    "manual_actions": manual_actions,
                    "incident_records": incident_records,
                    "merchant_instructions": {
                        "total": len(instructions),
                        "by_status": _count_by(instructions, "status"),
                    },
                    "goal_amendments_confirmed": amendments_confirmed,
                },
                "actions_by_actor": _count_by(actions, "actor"),
            },
            "model_usage": {
                "agent_run_count": agent_run_count,
                "model_call_count": model_call_count,
                "event_count": len(events),
                "llm_runs_per_1000_events": (
                    round(agent_run_count / len(events) * 1000, 2) if events else None
                ),
                "cost": {
                    "total": costs["total"],
                    "by_stage": costs["by_stage"],
                    "by_day": costs["by_day"],
                },
            },
            "causation_ref": {"artifact_type": "goal", "artifact_id": goal_id},
        }


async def materialize_goal_summary(platform: Platform, goal_id: str) -> dict[str, Any] | None:
    """Compute the summary and replace ``goal_summaries/{goal_id}`` with it (idempotent).

    The console polls this projection; an unchanged recomputation is not
    re-written, so a viewer left open on a closed horizon causes no churn.
    """
    summary = await build_goal_summary(platform, goal_id)
    if summary is None:
        return None
    stored = await platform.store.get(GOAL_SUMMARIES, goal_id)
    if stored is not None:
        previous = {k: v for k, v in stored.items() if not k.startswith("_")}
        if previous == summary:
            return summary
    await platform.store.put(GOAL_SUMMARIES, goal_id, summary)
    return summary
