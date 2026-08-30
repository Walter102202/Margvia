"""Business clock: one virtual "now" derived from the active scenario run.

The clock is the coherence layer between the Scenario Lab (which compresses a
7-day week into minutes via ``time_scale``) and everything merchant-facing:
charts, goal horizon, event stamping. Pure function of the run doc + the real
clock, so commerce_api, signal_worker and agent_runtime all compute the exact
same instant from the shared store.
"""

from datetime import UTC, datetime, timedelta, timezone

from margvia_domain.business_clock import (
    OPEN_HOUR,
    business_day_date,
    business_day_index,
    business_day_open,
    business_day_start,
    business_now_from_run,
    compute_business_clock,
    utc_day_start,
)

REAL_NOW = datetime(2026, 8, 22, 17, 0, 0, tzinfo=UTC)
VIRTUAL_START = datetime(2026, 8, 22, 13, 0, 0, tzinfo=UTC)


def _run(**overrides) -> dict:
    base = {
        "scenario_run_id": "scn_test",
        "scenario_id": "weekly_autopilot",
        "status": "running",
        "time_scale": 100.0,
        "total_virtual_days": 7,
        "virtual_start": VIRTUAL_START.isoformat(),
        "virtual_now": VIRTUAL_START.isoformat(),
        "next_virtual_at": (VIRTUAL_START + timedelta(hours=12)).isoformat(),
        "virtual_end_at": (VIRTUAL_START + timedelta(days=7)).isoformat(),
        "clock_anchor_at": REAL_NOW.isoformat(),
    }
    base.update(overrides)
    return base


def test_no_run_is_real_time():
    clock = compute_business_clock(None, REAL_NOW)
    assert clock["mode"] == "real"
    assert clock["now"] == REAL_NOW.isoformat()
    assert clock["day"] is None
    assert clock["total_days"] is None
    assert clock["speed"] == 1.0
    assert clock["scenario_run_id"] is None


def test_ready_run_freezes_at_virtual_start_and_announces_the_scale():
    """Before play, business time IS day 0 00:00: the goal activated here starts
    where the timeline starts, not hours "after" the morning's events."""
    clock = compute_business_clock(_run(status="ready"), REAL_NOW)
    assert clock["mode"] == "ready"
    assert clock["now"] == VIRTUAL_START.isoformat()
    assert business_now_from_run(_run(status="ready"), REAL_NOW) == VIRTUAL_START
    assert clock["day"] is None
    assert clock["total_days"] == 7
    assert clock["speed"] == 100.0
    assert clock["scenario_id"] == "weekly_autopilot"


def test_running_interpolates_from_the_anchor_at_time_scale():
    anchor = REAL_NOW - timedelta(seconds=30)
    clock = compute_business_clock(_run(clock_anchor_at=anchor.isoformat()), REAL_NOW)
    assert clock["mode"] == "running"
    # 30 real seconds x 100 = 3000 virtual seconds past virtual_now.
    assert clock["now"] == (VIRTUAL_START + timedelta(seconds=3000)).isoformat()
    assert clock["day"] == 1


def test_running_never_outruns_the_next_timeline_entry():
    anchor = REAL_NOW - timedelta(hours=1)  # would be +100 virtual hours
    clock = compute_business_clock(_run(clock_anchor_at=anchor.isoformat()), REAL_NOW)
    assert clock["now"] == (VIRTUAL_START + timedelta(hours=12)).isoformat()


def test_running_exposes_the_interpolation_cap_as_until():
    clock = compute_business_clock(_run(), REAL_NOW)
    # Clients must not extrapolate past the entry playback is sleeping toward,
    # or the next poll snaps their display backwards.
    assert clock["until"] == (VIRTUAL_START + timedelta(hours=12)).isoformat()


def test_running_with_no_next_entry_caps_at_virtual_end():
    anchor = REAL_NOW - timedelta(hours=48)
    clock = compute_business_clock(
        _run(clock_anchor_at=anchor.isoformat(), next_virtual_at=None), REAL_NOW
    )
    assert clock["now"] == (VIRTUAL_START + timedelta(days=7)).isoformat()
    assert clock["day"] == 7
    assert clock["until"] == (VIRTUAL_START + timedelta(days=7)).isoformat()


def test_paused_is_frozen_at_virtual_now():
    frozen = VIRTUAL_START + timedelta(days=2, hours=3)
    clock = compute_business_clock(
        _run(status="paused", virtual_now=frozen.isoformat()), REAL_NOW
    )
    assert clock["mode"] == "paused"
    assert clock["now"] == frozen.isoformat()
    assert clock["day"] == 3


def test_completed_is_frozen_where_the_engine_left_it():
    end = VIRTUAL_START + timedelta(days=7)
    clock = compute_business_clock(
        _run(status="completed", virtual_now=end.isoformat(), next_virtual_at=None),
        REAL_NOW,
    )
    assert clock["mode"] == "completed"
    assert clock["now"] == end.isoformat()
    assert clock["day"] == 7


def test_failed_freezes_like_paused():
    clock = compute_business_clock(_run(status="failed"), REAL_NOW)
    assert clock["mode"] == "paused"
    assert clock["now"] == VIRTUAL_START.isoformat()


def test_extended_advances_uncapped_beyond_the_week():
    end = VIRTUAL_START + timedelta(days=7)
    anchor = REAL_NOW - timedelta(hours=1)  # +100 virtual hours past the end
    clock = compute_business_clock(
        _run(
            status="extended",
            virtual_now=end.isoformat(),
            next_virtual_at=None,
            clock_anchor_at=anchor.isoformat(),
        ),
        REAL_NOW,
    )
    assert clock["mode"] == "extended"
    assert clock["now"] == (end + timedelta(hours=100)).isoformat()
    assert clock["day"] == 12  # 7 days + 100h; the day counter keeps counting
    assert clock["total_days"] == 7
    assert clock["until"] is None  # extended advances uncapped


def test_until_is_null_for_every_non_running_mode():
    for overrides in (
        {"status": "ready"},
        {"status": "paused"},
        {"status": "failed"},
        {"status": "completed", "next_virtual_at": None},
    ):
        assert compute_business_clock(_run(**overrides), REAL_NOW)["until"] is None
    assert compute_business_clock(None, REAL_NOW)["until"] is None


def test_ready_clock_uses_virtual_now_advanced_by_manual_step():
    stepped = VIRTUAL_START + timedelta(hours=15)
    run = _run(status="ready", virtual_now=stepped.isoformat())

    assert business_now_from_run(run, REAL_NOW) == stepped
    assert compute_business_clock(run, REAL_NOW)["now"] == stepped.isoformat()


def test_day_is_clamped_to_total_days_for_non_extended_modes():
    beyond = VIRTUAL_START + timedelta(days=9)
    clock = compute_business_clock(
        _run(status="completed", virtual_now=beyond.isoformat()), REAL_NOW
    )
    assert clock["day"] == 7


def test_legacy_run_doc_without_clock_fields_degrades_safely():
    run = _run()
    for field in ("virtual_now", "next_virtual_at", "virtual_end_at", "clock_anchor_at"):
        run.pop(field)
    clock = compute_business_clock(run, REAL_NOW)
    assert clock["mode"] == "running"
    # virtual_now falls back to virtual_start; no anchor means no interpolation.
    assert clock["now"] == VIRTUAL_START.isoformat()


def test_naive_timestamps_are_treated_as_utc():
    clock = compute_business_clock(
        _run(virtual_now="2026-08-24T13:00:00", status="paused"), REAL_NOW
    )
    assert clock["now"] == datetime(2026, 8, 24, 13, 0, 0, tzinfo=UTC).isoformat()
    assert clock["day"] == 3


def test_business_now_from_run_returns_the_same_instant_as_datetime():
    anchor = REAL_NOW - timedelta(seconds=10)
    run = _run(clock_anchor_at=anchor.isoformat())
    now = business_now_from_run(run, REAL_NOW)
    assert now == VIRTUAL_START + timedelta(seconds=1000)
    assert business_now_from_run(None, REAL_NOW) == REAL_NOW


def test_utc_day_start_is_midnight_utc_of_the_real_day():
    assert utc_day_start(REAL_NOW) == datetime(2026, 8, 22, tzinfo=UTC)
    # A run is anchored where the shop opens, so a business day runs 08:00 -> 08:00.
    assert business_day_open(REAL_NOW) == datetime(2026, 8, 22, OPEN_HOUR, tzinfo=UTC)
    # Naive datetimes are read as UTC; aware ones are converted first.
    assert utc_day_start(datetime(2026, 8, 22, 23, 59)) == datetime(2026, 8, 22, tzinfo=UTC)
    minus_three = datetime(2026, 8, 22, 22, 30, tzinfo=timezone(timedelta(hours=-3)))
    assert utc_day_start(minus_three) == datetime(2026, 8, 23, tzinfo=UTC)


# --- business days (not UTC calendar days) ----------------------------------------------------


def test_business_day_starts_at_the_run_time_of_day_not_utc_midnight():
    """A lab reset at 13:00 makes 13:00 the boundary of every business day."""
    run = _run()
    inside = VIRTUAL_START + timedelta(hours=20)  # 09:00 the NEXT calendar day
    assert business_day_start(run, inside) == VIRTUAL_START
    assert business_day_date(run, inside) == "2026-08-22"
    # ...and the boundary itself opens the next business day.
    boundary = VIRTUAL_START + timedelta(days=1)
    assert business_day_start(run, boundary) == boundary
    assert business_day_date(run, boundary) == "2026-08-23"


def test_business_day_without_a_run_is_the_utc_calendar_day():
    assert business_day_start(None, REAL_NOW) == datetime(2026, 8, 22, tzinfo=UTC)
    assert business_day_date(None, REAL_NOW) == "2026-08-22"
    # A run that has not started yet is still real time.
    assert business_day_date(_run(status="ready"), REAL_NOW) == "2026-08-22"


def test_business_day_index_counts_whole_days_since_the_run_started():
    run = _run()
    assert business_day_index(run, VIRTUAL_START) == 0
    assert business_day_index(run, VIRTUAL_START + timedelta(hours=23)) == 0
    # Review N fires exactly at virtual_start + N days and reviews day N.
    assert business_day_index(run, VIRTUAL_START + timedelta(days=3)) == 3
    assert business_day_index(None, REAL_NOW) is None


def test_business_day_survives_a_frozen_or_finished_run():
    """Pause/complete freeze the clock; the day boundary is still virtual_start."""
    for status in ("paused", "completed", "extended", "failed"):
        run = _run(status=status)
        at = VIRTUAL_START + timedelta(days=2, hours=15)
        assert business_day_date(run, at) == "2026-08-24"
