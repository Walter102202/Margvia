"""The goal's deadline bounds the observation window (PRD 9.5).

A plan names the window it would like to be measured over, and the schema
bounds it only from below. Nothing stopped a plan from asking to be measured a
full week after an action taken mid-week: the verdict then arrives after the
goal it serves has ended, the incident never leaves ``MONITORING``, and —
because the ``HARMFUL`` rollback branch hangs off the same timer — a damaging
change is never reversed either. Observed on a real weekly run: three of four
plans chose a 7-day window against a 7-day goal, and only the plan with a
2-day window ever closed its loop.
"""

from datetime import UTC, datetime, timedelta

import httpx
from margvia_agents.verifier import (
    MINIMUM_WINDOW_SECONDS,
    SECONDS_PER_DAY,
    SECONDS_PER_HOUR,
    horizon_bounded_window,
)
from margvia_platform.ports import Platform

from .conftest import AUTH, GOAL_ID, RecordingTaskQueue, signal_trigger_payload
from .test_business_stamps import VIRTUAL_NOW, freeze_business_clock
from .test_verifier import (
    VER_ID,
    run_verification,
    seed_monitoring_incident,
    seed_verification,
)

NOW = datetime(2026, 8, 26, 9, 0, 0, tzinfo=UTC)


# ------------------------------------------------------------------ pure unit


def test_a_window_that_fits_the_horizon_is_left_alone() -> None:
    two_days = 2 * SECONDS_PER_DAY
    assert (
        horizon_bounded_window(
            two_days, horizon_end=NOW + timedelta(days=5), business_now=NOW
        )
        == two_days
    )


def test_a_window_outliving_the_horizon_shrinks_to_what_is_left() -> None:
    # The exact shape of the observed defect: a 7-day window on a goal with
    # 2 days to run. The verdict must land inside those 2 days.
    assert horizon_bounded_window(
        7 * SECONDS_PER_DAY, horizon_end=NOW + timedelta(days=2), business_now=NOW
    ) == 2 * SECONDS_PER_DAY


def test_the_last_moments_of_a_horizon_still_buy_a_usable_window() -> None:
    # Bounding literally would leave a 60-second observation, which measures
    # nothing and can only return INCONCLUSIVE. The floor wins, and the verdict
    # lands a little past the deadline rather than never.
    assert (
        horizon_bounded_window(
            SECONDS_PER_DAY, horizon_end=NOW + timedelta(seconds=60), business_now=NOW
        )
        == MINIMUM_WINDOW_SECONDS
    )


def test_a_closed_horizon_still_schedules_a_verdict() -> None:
    # Never leave the loop open: an incident with no verification pending sits
    # in MONITORING forever and can never be rolled back.
    assert (
        horizon_bounded_window(
            SECONDS_PER_DAY, horizon_end=NOW - timedelta(days=1), business_now=NOW
        )
        == MINIMUM_WINDOW_SECONDS
    )


def test_without_a_horizon_the_plan_keeps_its_window() -> None:
    # Strategic runs carry no goal horizon; there is nothing to bound against.
    assert (
        horizon_bounded_window(
            3 * SECONDS_PER_DAY, horizon_end=None, business_now=NOW
        )
        == 3 * SECONDS_PER_DAY
    )


def test_a_naive_horizon_does_not_raise_against_an_aware_clock() -> None:
    # Goal documents have carried naive stamps; comparing them to an aware
    # business clock must bound, not crash mid-run.
    naive_end = datetime(2026, 8, 27, 9, 0, 0)
    assert horizon_bounded_window(
        7 * SECONDS_PER_DAY, horizon_end=naive_end, business_now=NOW
    ) == SECONDS_PER_DAY


# ---------------------------------------------------------------- integration


#: How far before the frozen business clock the goal is made to start. The
#: shared fixture anchors ``start_at`` to the REAL clock, and a horizon end
#: pinned to ``VIRTUAL_NOW`` drifts past it as calendar days go by, until the
#: contract's 3-14 day span rule rejects the goal outright. Pinning both ends
#: to the frozen clock keeps every span below inside that rule on any date.
_HORIZON_LEAD = timedelta(days=4)


async def _shrink_horizon_to(platform: Platform, *, hours: float) -> None:
    """Leave the active goal exactly ``hours`` of business time to run."""
    goal = await platform.store.get("goals", GOAL_ID)
    horizon = dict(goal["horizon"])
    horizon["start_at"] = (VIRTUAL_NOW - _HORIZON_LEAD).isoformat()
    horizon["end_at"] = (VIRTUAL_NOW + timedelta(hours=hours)).isoformat()
    await platform.store.patch("goals", GOAL_ID, {"horizon": horizon})


async def test_a_scheduled_verification_cannot_outlive_its_goal(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await freeze_business_clock(platform)
    await _shrink_horizon_to(platform, hours=6)

    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["status"] == "SUCCESS"

    verifications = await platform.store.query(
        "verifications", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert len(verifications) == 1
    verification = verifications[0]

    # The plan asked for whole days; six hours of goal remained.
    assert verification["window_type"] == "days"
    assert verification["window_value"] >= 1
    assert verification["effective_window_seconds"] == 6 * SECONDS_PER_HOUR
    assert verification["window_shortened"] is True

    # And the merchant can be told when the answer is due — not merely that a
    # window exists somewhere.
    due_at = datetime.fromisoformat(verification["business_due_at"])
    assert due_at == VIRTUAL_NOW + timedelta(hours=6)
    assert due_at <= datetime.fromisoformat(
        (await platform.store.get("goals", GOAL_ID))["horizon"]["end_at"]
    )


async def test_the_one_allowed_extension_is_bounded_too(
    client: httpx.AsyncClient, platform: Platform, task_queue: RecordingTaskQueue
) -> None:
    # An INCONCLUSIVE read re-runs the window once (PRD 9.5). Re-running it
    # unbounded would push a verdict that was already late another full window
    # past the deadline — the extension is exactly where a stuck incident
    # becomes a permanently stuck one.
    await freeze_business_clock(platform)
    await _shrink_horizon_to(platform, hours=2)
    await seed_monitoring_incident(platform)
    await seed_verification(platform, metric="unsupported_metric")  # -> INCONCLUSIVE

    assert (await run_verification(client))["outcome"] == "INCONCLUSIVE"

    doc = await platform.store.get("verifications", VER_ID)
    assert doc["extension_count"] == 1
    # Seeded at a 6-hour window; two hours of goal remained.
    assert doc["effective_window_seconds"] == 2 * SECONDS_PER_HOUR
    assert doc["window_shortened"] is True

    re_enqueued = [
        task
        for task in task_queue.tasks
        if task["target_url"].endswith(f"/internal/verifications/{VER_ID}/run")
    ]
    assert len(re_enqueued) == 1
    assert re_enqueued[0]["delay_seconds"] == 2 * SECONDS_PER_HOUR


async def test_a_window_that_fits_is_scheduled_unchanged(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await freeze_business_clock(platform)
    # Five days of room: longer than any window the planner proposes, and the
    # whole span still inside the contract's 3-14 day rule.
    await _shrink_horizon_to(platform, hours=24 * 5)

    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    assert response.status_code == 200, response.text
    verifications = await platform.store.query(
        "verifications", [("workflow_run_id", "==", response.json()["workflow_run_id"])]
    )
    assert len(verifications) == 1
    verification = verifications[0]

    requested = verification["window_value"] * SECONDS_PER_DAY
    assert verification["effective_window_seconds"] == requested
    assert verification["window_shortened"] is False
    assert datetime.fromisoformat(
        verification["business_due_at"]
    ) == VIRTUAL_NOW + timedelta(seconds=requested)
