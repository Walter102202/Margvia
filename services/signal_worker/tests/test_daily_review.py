"""Deterministic PRD section 9.3 daily-review gate tests."""

from __future__ import annotations

from datetime import timedelta

import pytest
from margvia_signals.ingest import handle

from .conftest import (
    NOW,
    STORE_ID,
    campaign_doc,
    incident_doc,
    inventory_doc,
    line,
    make_event,
    make_goal,
    order_doc,
    product_doc,
    seed,
)


async def put_goal(platform, **kwargs):
    goal = make_goal(**kwargs)
    await platform.store.put("goals", goal.goal_id, goal.model_dump(mode="json"))
    return goal


async def gate_runs(platform) -> list[dict]:
    runs = await platform.store.query(
        "detector_runs", [("detector_name", "==", "daily_review_gate")]
    )
    return sorted(runs, key=lambda run: run["evaluated_at"])


async def test_on_track_review_is_suppressed_and_recorded(platform):
    await put_goal(platform, start_at=NOW - timedelta(hours=6), end_at=NOW + timedelta(days=6))
    result = await handle(platform, make_event("goal.daily_review_due"))
    # The gate suppresses PLANNING, not the merchant's morning brief: the
    # trigger is published either way and carries the verdict that decides
    # which stages agent_runtime runs (design extension over PRD 9.3).
    assert result.published_trigger_types == ["daily_review"]
    _topic, payload, attributes = platform.bus.published[0]
    assert payload["gate_decision"] == "SUPPRESSED"
    assert payload["gate_reason_code"] == "BELOW_THRESHOLD"
    assert attributes["gate_decision"] == "SUPPRESSED"
    assert payload["gate"]["underperforming"] is False
    runs = await gate_runs(platform)
    assert len(runs) == 1
    run = runs[0]
    assert run["detector_name"] == "daily_review_gate"
    assert run["decision"] == "SUPPRESSED"
    assert run["reason_code"] == "BELOW_THRESHOLD"
    assert run["goal_id"] == "goal_001"
    assert run["input_event_ids"] == [result.event_id]
    # Only the gate record, never the seven detectors, on a daily review.
    all_runs = await platform.store.query("detector_runs")
    assert len(all_runs) == 1


async def test_underperforming_goal_triggers_daily_review(platform):
    # Velocity comes from a 40-unit order 3 days ago (before the goal started),
    # so projected weekly revenue is 1400 while realized-since-start is 0.
    await put_goal(platform, start_at=NOW - timedelta(days=2), end_at=NOW + timedelta(days=5))
    await seed(
        platform.store, "products", [product_doc("sku_a", price=50.0, unit_cost=30.0)], "product_id"
    )
    await seed(
        platform.store,
        "orders",
        [order_doc([line("sku_a", 40, 50.0, 30.0)], occurred_at=NOW - timedelta(days=3))],
        "order_id",
    )
    event = make_event("goal.daily_review_due")
    result = await handle(platform, event)
    assert result.published_trigger_types == ["daily_review"]
    topic, payload, _ = platform.bus.published[0]
    assert topic == "business-signals"
    gate_facts = payload.pop("gate")
    assert payload == {
        "trigger_type": "daily_review",
        "store_id": STORE_ID,
        "goal_id": "goal_001",
        "goal_version": 1,
        "signal_id": None,
        "incident_id": None,
        "correlation_id": event.correlation_id,
        "root_trigger_id": event.root_trigger_id,
        "occurred_at": NOW.isoformat(),
        "gate_decision": "TRIGGERED",
        "gate_reason_code": "THRESHOLD_EXCEEDED",
        "detector_run_id": result.detector_run_ids[0],
    }
    # The facts travel with the trigger so the morning brief and the "Last
    # review" line quote the same numbers the gate recorded.
    assert gate_facts["underperforming"] is True

    run = (await gate_runs(platform))[0]
    assert run["decision"] == "TRIGGERED"
    assert run["reason_code"] == "THRESHOLD_EXCEEDED"
    gate = run["gate"]
    # Hand-computed pace: PWR 1400 -> baseline daily 200 -> 2 elapsed days -> 400.
    assert gate["baseline_daily_revenue"] == pytest.approx(200.0)
    assert gate["target_pace"] == pytest.approx(400.0)
    assert gate["realized_revenue"] == pytest.approx(0.0)
    assert gate["underperforming"] is True
    assert gate["remaining_budget"] == pytest.approx(300.0)
    assert gate["elapsed_days"] == pytest.approx(2.0)


async def test_overstock_opportunity_triggers_daily_review(platform):
    await put_goal(platform, start_at=NOW - timedelta(hours=6), end_at=NOW + timedelta(days=6))
    await seed(
        platform.store, "products", [product_doc("sku_a", price=50.0, unit_cost=30.0)], "product_id"
    )
    await seed(
        platform.store,
        "inventory",
        [inventory_doc("sku_a", on_hand=500, stocked_at=NOW - timedelta(days=40))],
        "sku",
    )
    result = await handle(platform, make_event("goal.daily_review_due"))
    assert result.published_trigger_types == ["daily_review"]
    run = (await gate_runs(platform))[0]
    assert run["decision"] == "TRIGGERED"
    opportunities = run["gate"]["opportunities"]
    assert opportunities and opportunities[0]["kind"] == "overstock"
    assert opportunities[0]["sku"] == "sku_a"


async def test_policy_blocked_incident_triggers_daily_review(platform):
    await put_goal(platform, start_at=NOW - timedelta(hours=6), end_at=NOW + timedelta(days=6))
    blocked = incident_doc(status="POLICY_BLOCKED")  # type: ignore[arg-type]
    await platform.store.put("incidents", blocked["incident_id"], blocked)
    result = await handle(platform, make_event("goal.daily_review_due"))
    assert result.published_trigger_types == ["daily_review"]
    run = (await gate_runs(platform))[0]
    assert run["gate"]["revision_incident_ids"] == [blocked["incident_id"]]


async def test_review_without_active_goal_is_suppressed(platform):
    """No goal, no brief and no trigger: there is nothing to review or report."""
    result = await handle(platform, make_event("goal.daily_review_due"))
    assert result.published_trigger_types == []
    assert platform.bus.published == []
    run = (await gate_runs(platform))[0]
    assert run["decision"] == "SUPPRESSED"
    assert run["reason_code"] == "GOAL_NOT_AFFECTED"
    assert run["goal_id"] is None


async def test_gate_records_full_computation(platform):
    await put_goal(platform, start_at=NOW - timedelta(hours=6), end_at=NOW + timedelta(days=6))
    await handle(platform, make_event("goal.daily_review_due"))
    gate = (await gate_runs(platform))[0]["gate"]
    for key in (
        "elapsed_days",
        "remaining_days",
        "realized_revenue",
        "baseline_daily_revenue",
        "target_pace",
        "underperforming",
        "remaining_budget",
        "revision_incident_ids",
        "opportunities",
        "open_incident_count",
    ):
        assert key in gate


async def test_gate_budget_ignores_spend_the_goal_did_not_incur(platform):
    """The store's lifetime campaign spend is not the goal's budget consumption."""
    goal = await put_goal(platform, start_at=NOW - timedelta(hours=6), end_at=NOW + timedelta(days=6))
    doc = await platform.store.get("goals", goal.goal_id)
    doc["marketing_spend_baseline"] = {"cmp_ended": 45.0, "cmp_running": 18.0}
    await platform.store.put("goals", goal.goal_id, doc)
    await seed(
        platform.store,
        "campaigns",
        [
            campaign_doc("cmp_ended", status="ended", spend=45.0),
            campaign_doc("cmp_running", status="active", spend=60.0),
        ],
        "campaign_id",
    )

    await handle(platform, make_event("goal.daily_review_due"))

    gate = (await gate_runs(platform))[0]["gate"]
    # Lifetime spend is $105; only the $42 the running campaign spent since
    # activation is charged to the $300 cap.
    assert gate["remaining_budget"] == pytest.approx(258.0)


async def test_gate_budget_falls_back_to_lifetime_spend_without_a_baseline(platform):
    """A goal activated before the freeze existed keeps the previous behaviour."""
    await put_goal(platform, start_at=NOW - timedelta(hours=6), end_at=NOW + timedelta(days=6))
    await seed(
        platform.store,
        "campaigns",
        [campaign_doc("cmp_running", status="active", spend=60.0)],
        "campaign_id",
    )

    await handle(platform, make_event("goal.daily_review_due"))

    gate = (await gate_runs(platform))[0]["gate"]
    assert gate["remaining_budget"] == pytest.approx(240.0)
