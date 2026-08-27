"""A confirmed goal revision reruns deterministic detectors on current state."""

import base64
import json

import httpx
from margvia_events import new_child_event
from margvia_signals.app import create_app

from .conftest import INTERNAL_TOKEN, NOW, STORE_ID, incident_doc, make_goal

AUTH = {"X-Margvia-Internal": INTERNAL_TOKEN}


async def test_amendment_reevaluates_current_state_and_reuses_terminal_incident(
    platform,
) -> None:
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
    amendment_id = "gamend_reevaluate"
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
            "goal_amendment_id": amendment_id,
        },
        source="merchant_console",
        producer_service="commerce-api",
        producer_version="test",
        occurred_at=NOW,
        causation=("goal_amendment", amendment_id),
    )
    await platform.store.put("events", event.event_id, event.model_dump(mode="json"))
    await platform.store.put(
        "goal_amendments",
        amendment_id,
        {
            "goal_amendment_id": amendment_id,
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
    app = create_app(platform)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://signal-worker"
    ) as client:
        generic = await client.post(
            "/internal/events/push",
            json={
                "message": {
                    "data": base64.b64encode(
                        json.dumps(event.model_dump(mode="json")).encode()
                    ).decode(),
                    "attributes": {},
                }
            },
            headers=AUTH,
        )
        assert generic.status_code == 200
        assert generic.json()["status"] == "DEFERRED_TO_AMENDMENT_TASK"
        response = await client.post(
            f"/internal/goals/amendments/{amendment_id}/reevaluate",
            json={"event_id": event.event_id, "attempt": 0},
            headers=AUTH,
        )

    assert response.status_code == 200, response.text
    runs = await platform.store.query(
        "detector_runs", [("root_trigger_id", "==", event.root_trigger_id)]
    )
    assert len(runs) == 7
    assert {run["goal_version"] for run in runs} == {2}
    incidents = await platform.store.query(
        "incidents", [("deduplication_key", "==", incident["deduplication_key"])]
    )
    assert [item["incident_id"] for item in incidents] == [incident["incident_id"]]
    amendment = await platform.store.get("goal_amendments", amendment_id)
    assert amendment["status"] == "CONFIRMED"
