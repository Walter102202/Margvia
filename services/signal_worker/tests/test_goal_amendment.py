"""A confirmed goal revision reruns deterministic detectors on current state."""

import asyncio
import base64
import json

import httpx
import margvia_signals.app as app_module
from margvia_events import new_child_event
from margvia_platform.ports import VersionConflictError
from margvia_signals.app import create_app

from .conftest import INTERNAL_TOKEN, NOW, STORE_ID, incident_doc, make_goal

AUTH = {"X-Margvia-Internal": INTERNAL_TOKEN}
AMENDMENT_ID = "gamend_reevaluate"


async def _seed_confirmed_amendment(platform) -> tuple[dict, dict]:
    """A goal at v2 whose amendment awaits reevaluation; returns (event, incident)."""
    goal = make_goal().model_copy(update={"version": 2})
    await platform.store.put("goals", goal.goal_id, goal.model_dump(mode="json"))
    incident = incident_doc(
        signal_type="margin_floor_at_risk",
        deduplication_key="margin_floor_at_risk:demo_store",
        status="NO_ACTION",
        goal_id=goal.goal_id,
    )
    incident["incident_id"] = "inc_original_amendment"
    incident["goal_version"] = 1
    await platform.store.put("incidents", incident["incident_id"], incident)
    event = new_child_event(
        {
            "correlation_id": "corr_amendment",
            "root_trigger_id": "evt_original_root",
        },
        "goal.amended",
        STORE_ID,
        [goal.goal_id],
        {
            "goal_id": goal.goal_id,
            "base_goal_version": 1,
            "goal_version": 2,
            "goal_amendment_id": AMENDMENT_ID,
        },
        source="merchant_console",
        producer_service="commerce-api",
        producer_version="test",
        occurred_at=NOW,
        causation=("goal_amendment", AMENDMENT_ID),
    )
    await platform.store.put("events", event.event_id, event.model_dump(mode="json"))
    await platform.store.put(
        "goal_amendments",
        AMENDMENT_ID,
        {
            "goal_amendment_id": AMENDMENT_ID,
            "store_id": STORE_ID,
            "goal_id": goal.goal_id,
            "incident_id": incident["incident_id"],
            "status": "CONFIRMED_PENDING_REEVALUATION",
            "amendment_event_id": event.event_id,
            "proposed_goal_version": 2,
            "resume_instruction_id": None,
            "correlation_id": event.correlation_id,
            "root_trigger_id": event.root_trigger_id,
        },
    )
    return event.model_dump(mode="json"), incident


def _client(platform) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=create_app(platform)),
        base_url="http://signal-worker",
    )


async def _assert_reevaluated_once(platform, event: dict, incident: dict) -> None:
    runs = await platform.store.query(
        "detector_runs", [("root_trigger_id", "==", event["root_trigger_id"])]
    )
    assert len(runs) == 7
    assert {run["goal_version"] for run in runs} == {2}
    incidents = await platform.store.query(
        "incidents", [("deduplication_key", "==", incident["deduplication_key"])]
    )
    assert [item["incident_id"] for item in incidents] == [incident["incident_id"]]
    amendment = await platform.store.get("goal_amendments", AMENDMENT_ID)
    assert amendment["status"] == "CONFIRMED"


async def test_amendment_reevaluates_current_state_and_reuses_terminal_incident(
    platform,
) -> None:
    event, incident = await _seed_confirmed_amendment(platform)
    async with _client(platform) as client:
        generic = await client.post(
            "/internal/events/push",
            json={
                "message": {
                    "data": base64.b64encode(json.dumps(event).encode()).decode(),
                    "attributes": {},
                }
            },
            headers=AUTH,
        )
        assert generic.status_code == 200
        assert generic.json()["status"] == "DEFERRED_TO_AMENDMENT_TASK"
        response = await client.post(
            f"/internal/goals/amendments/{AMENDMENT_ID}/reevaluate",
            json={"event_id": event["event_id"], "attempt": 0},
            headers=AUTH,
        )

    assert response.status_code == 200, response.text
    await _assert_reevaluated_once(platform, event, incident)


async def test_a_redelivered_reevaluation_meets_a_live_lease(platform, monkeypatch) -> None:
    # Cloud Tasks redelivers while the first delivery is still inside the
    # detector rerun. The amendment still reads CONFIRMED_PENDING_REEVALUATION,
    # so a status check alone would run the detectors twice; the lease answers
    # the redelivery 503 and it comes back after the winner has closed.
    event, incident = await _seed_confirmed_amendment(platform)
    original_handle = app_module.handle
    inside = asyncio.Event()
    release = asyncio.Event()

    async def held_handle(*args, **kwargs):
        inside.set()
        await release.wait()
        return await original_handle(*args, **kwargs)

    monkeypatch.setattr(app_module, "handle", held_handle)
    path = f"/internal/goals/amendments/{AMENDMENT_ID}/reevaluate"
    body = {"event_id": event["event_id"], "attempt": 0}
    async with _client(platform) as client:
        winner = asyncio.create_task(client.post(path, json=body, headers=AUTH))
        await inside.wait()
        redelivery = await client.post(path, json=body, headers=AUTH)
        assert redelivery.status_code == 503, redelivery.text
        assert redelivery.json() == {"status": "IN_PROGRESS", "duplicate": True}

        release.set()
        first = await winner
        assert first.status_code == 200, first.text

        late = await client.post(path, json=body, headers=AUTH)
        assert late.status_code == 200
        assert late.json()["duplicate"] is True

    await _assert_reevaluated_once(platform, event, incident)


async def test_a_lost_write_race_answers_409_and_the_retry_recovers(
    platform, monkeypatch
) -> None:
    # Someone else moved the incident between the handler's read and its
    # write. That is a retryable race, not a server error: the delivery must
    # answer 409, release its lease, and let the next delivery finish the job.
    event, incident = await _seed_confirmed_amendment(platform)
    original_patch = platform.store.patch
    raced = False

    async def racing_patch(collection, doc_id, data, *, expected_version=None):
        nonlocal raced
        if collection == "incidents" and not raced:
            raced = True
            raise VersionConflictError(collection, doc_id, expected_version)
        return await original_patch(collection, doc_id, data, expected_version=expected_version)

    monkeypatch.setattr(platform.store, "patch", racing_patch)
    path = f"/internal/goals/amendments/{AMENDMENT_ID}/reevaluate"
    body = {"event_id": event["event_id"], "attempt": 0}
    async with _client(platform) as client:
        first = await client.post(path, json=body, headers=AUTH)
        assert first.status_code == 409, first.text
        assert first.json() == {"error": "AMENDMENT_REEVALUATION_RACED"}

        retry = await client.post(path, json={**body, "attempt": 1}, headers=AUTH)
        assert retry.status_code == 200, retry.text
        assert "duplicate" not in retry.json()

    await _assert_reevaluated_once(platform, event, incident)
