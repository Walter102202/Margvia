"""POST /internal/reviews/daily-due — the Cloud Scheduler entry point (PRD 9.3).

The route emits the ``goal.daily_review_due`` root event through the same
emission path as the Scenario Lab's ``advance_day`` entries
(``EventService.emit_daily_review_due``), so the signal worker's deterministic
daily-review gate always decides whether the agent runs (deploy.md gap 4).
With no active goal the route is a documented 200 no-op.
"""

from datetime import datetime

from .conftest import STORE_ID, make_contract

DAILY_REVIEW_PATH = "/internal/reviews/daily-due"


async def _activate_goal(client) -> str:
    created = await client.post("/v1/goals", json=make_contract())
    assert created.status_code == 201, created.text
    goal_id = str(created.json()["goal_id"])
    activated = await client.post(f"/v1/goals/{goal_id}/activate")
    assert activated.status_code == 200, activated.text
    return goal_id


async def _daily_review_events(platform) -> list[dict]:
    return await platform.store.query(
        "events", [("event_type", "==", "goal.daily_review_due")]
    )


async def test_requires_internal_token(client):
    response = await client.post(DAILY_REVIEW_PATH)
    assert response.status_code == 401


async def test_no_active_goal_is_a_documented_no_op(client, platform, internal_headers):
    response = await client.post(DAILY_REVIEW_PATH, headers=internal_headers)
    assert response.status_code == 200
    assert response.json() == {
        "status": "skipped",
        "reason": "no_active_goal",
        "event_id": None,
        "goal_id": None,
    }
    assert await _daily_review_events(platform) == []
    assert platform.bus.published == []


async def test_emits_the_daily_review_due_root_event(client, platform, internal_headers):
    goal_id = await _activate_goal(client)
    published_before = len(platform.bus.published)

    response = await client.post(DAILY_REVIEW_PATH, headers=internal_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "emitted"
    assert body["goal_id"] == goal_id

    docs = await _daily_review_events(platform)
    assert len(docs) == 1
    doc = docs[0]
    assert doc["event_id"] == body["event_id"]
    # Root event (PRD 12.3): references itself, carries no causation.
    assert doc["root_trigger_id"] == doc["event_id"]
    assert doc["causation_ref"] is None
    assert doc["source"] == "scheduler"
    assert doc["entity_ids"] == [goal_id]
    assert doc["payload"]["goal_id"] == goal_id
    assert doc["payload"]["virtual_day"] is None

    new_publishes = platform.bus.published[published_before:]
    assert len(new_publishes) == 1
    topic, payload, attributes = new_publishes[0]
    assert topic == platform.settings.topic_commerce_events
    assert payload["event_id"] == body["event_id"]
    assert attributes["event_type"] == "goal.daily_review_due"


async def test_occurred_at_follows_the_business_clock(client, platform, internal_headers):
    """Mid-simulation the review is stamped on virtual time, not the wall clock."""
    await _activate_goal(client)
    virtual_now = "2026-08-25T09:30:00+00:00"
    await platform.store.put(
        "scenario_runs",
        "scn_clock",
        {
            "scenario_run_id": "scn_clock",
            "store_id": STORE_ID,
            "scenario_id": "weekly_autopilot",
            "status": "paused",
            "virtual_start": "2026-08-22T00:00:00+00:00",
            "virtual_now": virtual_now,
            "time_scale": 20000,
        },
    )

    response = await client.post(DAILY_REVIEW_PATH, headers=internal_headers)
    assert response.status_code == 200

    (doc,) = await _daily_review_events(platform)
    assert datetime.fromisoformat(doc["occurred_at"]) == datetime.fromisoformat(virtual_now)


async def test_second_call_emits_an_independent_root_event(client, platform, internal_headers):
    """Each scheduler tick starts its own decision path (fresh root, PRD 12.3)."""
    await _activate_goal(client)
    first = (await client.post(DAILY_REVIEW_PATH, headers=internal_headers)).json()
    second = (await client.post(DAILY_REVIEW_PATH, headers=internal_headers)).json()
    assert first["event_id"] != second["event_id"]
    docs = await _daily_review_events(platform)
    assert {doc["event_id"] for doc in docs} == {first["event_id"], second["event_id"]}
    assert len({doc["correlation_id"] for doc in docs}) == 2
