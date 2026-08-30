"""Morning brief reads: the goal's audit trail and the dashboard's morning slot.

The window is business time, never real time: a Scenario Lab day starts at the
run's ``virtual_start`` (05:14, 20:00 — whatever instant the demo was reset at),
so these tests pin the business clock with a paused scenario run and move
``virtual_now`` around it.
"""

from datetime import UTC, datetime

import pytest
from margvia_commerce.domain.dashboard_service import (
    MORNING_BRIEF_REAL_FLOOR_SECONDS,
    morning_brief_view,
    morning_brief_window,
)

from .conftest import STORE_ID, make_contract

BUSINESS_DATE = "2026-08-22"
VIRTUAL_START = "2026-08-22T05:14:00+00:00"
#: A demo reset at 20:00 UTC: every business day of the run runs 20:00 -> 20:00.
EVENING_START = "2026-08-30T20:00:00+00:00"


def brief_doc(**overrides) -> dict:
    doc = {
        "brief_id": "brief_aaaaaaaaaaaa",
        "store_id": STORE_ID,
        "goal_id": "goal_placeholder",
        "goal_version": 1,
        "business_date": BUSINESS_DATE,
        "day_index": 3,
        "generated_business_at": VIRTUAL_START,
        "generated_at": VIRTUAL_START,
        "workflow_run_id": "run_aaaaaaaaaaaa",
        "gate_decision": "TRIGGERED",
        "headline": "Day 3: revenue is behind pace — $1,200 against $1,500 expected.",
        "paragraphs": ["Yesterday was slow.", "Margvia discounted one product."],
        "mentions": ["SKU-1"],
        "model_call_id": "llm_aaaaaaaaaaaa",
        "status": "SUCCESS",
        "schema_version": 1,
    }
    doc.update(overrides)
    return doc


async def _activate_goal(client) -> str:
    created = await client.post("/v1/goals", json=make_contract())
    goal_id = created.json()["goal_id"]
    await client.post(f"/v1/goals/{goal_id}/activate")
    return goal_id


async def _pin_business_clock(
    platform,
    virtual_now: str,
    *,
    speed: float = 300.0,
    virtual_start: str = VIRTUAL_START,
) -> None:
    await platform.store.put(
        "scenario_runs",
        "srun_brief",
        {
            "scenario_run_id": "srun_brief",
            "scenario_id": "weekly_autopilot",
            "store_id": STORE_ID,
            # paused freezes the business clock exactly at virtual_now.
            "status": "paused",
            "virtual_start": virtual_start,
            "virtual_now": virtual_now,
            "clock_anchor_at": virtual_now,
            "time_scale": speed,
            "total_virtual_days": 7,
        },
    )


def evening_run(virtual_now: str) -> dict:
    """A run reset at 20:00 — the case that used to lose the brief at midnight."""
    return {
        "scenario_run_id": "srun_evening",
        "store_id": STORE_ID,
        "status": "paused",
        "virtual_start": EVENING_START,
        "virtual_now": virtual_now,
        "clock_anchor_at": virtual_now,
        "time_scale": 300.0,
        "total_virtual_days": 7,
    }


# --- the window itself ------------------------------------------------------------------------


def test_window_opens_at_eight_on_the_business_date():
    opens_at, closes_at = morning_brief_window(brief_doc(), speed=1.0)
    assert opens_at == datetime(2026, 8, 22, 8, 0, tzinfo=UTC)
    # 1x: the business half hour is a real half hour and the floor is inert.
    assert (closes_at - opens_at).total_seconds() == 1800.0


def test_time_scale_stretches_the_window_to_ninety_real_seconds():
    """At 300x a business half hour is six real seconds — unreadable."""
    opens_at, closes_at = morning_brief_window(brief_doc(), speed=300.0)
    business_seconds = (closes_at - opens_at).total_seconds()
    assert business_seconds / 300.0 == pytest.approx(MORNING_BRIEF_REAL_FLOOR_SECONDS)


def test_a_review_that_fires_after_eight_opens_its_window_on_arrival():
    """A demo reset at 20:00 makes every review land in the evening of its date."""
    late = brief_doc(generated_business_at="2026-08-22T20:00:00+00:00")
    opens_at, _closes_at = morning_brief_window(late, speed=1.0)
    assert opens_at == datetime(2026, 8, 22, 20, 0, tzinfo=UTC)


def test_view_reports_todays_brief_even_once_the_window_has_closed():
    business_now = datetime(2026, 8, 22, 16, 0, tzinfo=UTC)
    visible, todays = morning_brief_view([brief_doc()], business_now, 1.0)
    assert visible is None
    assert todays == "brief_aaaaaaaaaaaa"


def test_view_ignores_briefs_from_other_business_dates():
    business_now = datetime(2026, 8, 23, 8, 10, tzinfo=UTC)
    visible, todays = morning_brief_view([brief_doc()], business_now, 1.0)
    assert (visible, todays) == (None, None)


def test_a_failed_brief_is_never_shown():
    business_now = datetime(2026, 8, 22, 8, 10, tzinfo=UTC)
    failed = brief_doc(status="FAILED_SCHEMA", headline="", paragraphs=[])
    visible, todays = morning_brief_view([failed], business_now, 1.0)
    assert visible is None
    assert todays == "brief_aaaaaaaaaaaa"


# --- the dashboard payload --------------------------------------------------------------------


async def test_dashboard_shows_the_brief_inside_its_window(platform, client):
    goal_id = await _activate_goal(client)
    await _pin_business_clock(platform, "2026-08-22T08:10:00+00:00")
    await platform.store.put(
        "daily_briefs", "brief_aaaaaaaaaaaa", brief_doc(goal_id=goal_id)
    )

    payload = (await client.get("/v1/dashboard")).json()
    assert payload["todays_brief_id"] == "brief_aaaaaaaaaaaa"
    brief = payload["morning_brief"]
    assert brief["day_index"] == 3
    assert brief["business_date"] == BUSINESS_DATE
    assert brief["headline"].startswith("Day 3")
    assert len(brief["paragraphs"]) == 2
    assert brief["visible_until"] == "2026-08-22T15:30:00+00:00"


async def test_dashboard_drops_the_brief_after_the_window(platform, client):
    goal_id = await _activate_goal(client)
    await _pin_business_clock(platform, "2026-08-22T18:00:00+00:00")
    await platform.store.put(
        "daily_briefs", "brief_aaaaaaaaaaaa", brief_doc(goal_id=goal_id)
    )

    payload = (await client.get("/v1/dashboard")).json()
    assert payload["morning_brief"] is None
    assert payload["todays_brief_id"] == "brief_aaaaaaaaaaaa"


async def test_dashboard_without_a_brief_reports_nulls(platform, client):
    await _activate_goal(client)
    await _pin_business_clock(platform, "2026-08-22T08:10:00+00:00")
    payload = (await client.get("/v1/dashboard")).json()
    assert payload["morning_brief"] is None
    assert payload["todays_brief_id"] is None


# --- the audit routes -------------------------------------------------------------------------


async def test_briefs_route_lists_newest_first(platform, client):
    goal_id = await _activate_goal(client)
    for index, business_date in enumerate(("2026-08-22", "2026-08-23", "2026-08-24")):
        await platform.store.put(
            "daily_briefs",
            f"brief_{index}",
            brief_doc(
                brief_id=f"brief_{index}",
                goal_id=goal_id,
                business_date=business_date,
                day_index=index + 1,
            ),
        )

    response = await client.get(f"/v1/goals/{goal_id}/briefs")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 3
    assert [brief["business_date"] for brief in body["briefs"]] == [
        "2026-08-24",
        "2026-08-23",
        "2026-08-22",
    ]
    assert all(not key.startswith("_") for brief in body["briefs"] for key in brief)


async def test_single_brief_route(platform, client):
    goal_id = await _activate_goal(client)
    await platform.store.put(
        "daily_briefs", "brief_aaaaaaaaaaaa", brief_doc(goal_id=goal_id)
    )

    found = await client.get(f"/v1/goals/{goal_id}/briefs/{BUSINESS_DATE}")
    assert found.status_code == 200
    assert found.json()["brief_id"] == "brief_aaaaaaaaaaaa"

    missing = await client.get(f"/v1/goals/{goal_id}/briefs/2026-01-01")
    assert missing.status_code == 404


async def test_briefs_routes_404_on_an_unknown_goal(client):
    assert (await client.get("/v1/goals/goal_nope/briefs")).status_code == 404
    assert (await client.get("/v1/goals/goal_nope/briefs/2026-08-22")).status_code == 404


# --- the business day is the run's, not the UTC calendar's -------------------------------------


def evening_brief(**overrides) -> dict:
    """The brief a review fired at the 20:00 day boundary writes."""
    return brief_doc(
        business_date="2026-08-31",
        day_index=1,
        generated_business_at="2026-08-31T20:00:00+00:00",
        **overrides,
    )


def test_the_window_survives_utc_midnight():
    """A 20:00 reset writes its brief at 20:00; the 90-real-second floor runs past 00:00.

    At 300x the floor is 27000 business seconds, so the window closes at 03:30
    the next calendar morning — still the same business day, which began at
    20:00 and ends at 20:00. Matching the brief against the calendar date used
    to drop it 48 real seconds after it was written.
    """
    run = evening_run("2026-09-01T00:00:00+00:00")
    business_now = datetime(2026, 9, 1, 0, 0, tzinfo=UTC)
    visible, todays = morning_brief_view([evening_brief()], business_now, 300.0, run=run)
    assert visible is not None
    assert visible["visible_until"] == "2026-09-01T03:30:00+00:00"
    assert todays == "brief_aaaaaaaaaaaa"


def test_todays_brief_id_lasts_the_whole_business_day():
    """After the window closes the link must still point at today's brief.

    Business day 2026-08-31 of this run runs to 2026-09-01T20:00; the next
    review (and the next brief) only arrives at its end.
    """
    run = evening_run("2026-09-01T10:00:00+00:00")
    business_now = datetime(2026, 9, 1, 10, 0, tzinfo=UTC)
    visible, todays = morning_brief_view([evening_brief()], business_now, 300.0, run=run)
    assert visible is None
    assert todays == "brief_aaaaaaaaaaaa"


def test_the_next_business_day_drops_yesterdays_brief():
    run = evening_run("2026-09-01T20:30:00+00:00")
    business_now = datetime(2026, 9, 1, 20, 30, tzinfo=UTC)
    visible, todays = morning_brief_view([evening_brief()], business_now, 300.0, run=run)
    assert (visible, todays) == (None, None)


async def test_dashboard_keeps_the_brief_across_utc_midnight(platform, client):
    goal_id = await _activate_goal(client)
    await _pin_business_clock(
        platform, "2026-09-01T00:00:00+00:00", virtual_start=EVENING_START
    )
    await platform.store.put(
        "daily_briefs", "brief_aaaaaaaaaaaa", evening_brief(goal_id=goal_id)
    )

    payload = (await client.get("/v1/dashboard")).json()
    assert payload["morning_brief"] is not None
    assert payload["morning_brief"]["business_date"] == "2026-08-31"
    assert payload["todays_brief_id"] == "brief_aaaaaaaaaaaa"


async def test_dashboard_keeps_the_link_after_the_window_across_midnight(platform, client):
    goal_id = await _activate_goal(client)
    await _pin_business_clock(
        platform, "2026-09-01T10:00:00+00:00", virtual_start=EVENING_START
    )
    await platform.store.put(
        "daily_briefs", "brief_aaaaaaaaaaaa", evening_brief(goal_id=goal_id)
    )

    payload = (await client.get("/v1/dashboard")).json()
    assert payload["morning_brief"] is None
    assert payload["todays_brief_id"] == "brief_aaaaaaaaaaaa"
