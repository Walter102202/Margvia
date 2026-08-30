"""Scheduler entry point end to end: commerce_api -> bus -> signal_worker gate.

``POST /internal/reviews/daily-due`` is what Cloud Scheduler calls on GCP
(deploy.md gap 4, closed). This suite drives it on a fresh in-process stack —
the same RouterTransport topology as the session chain in ``conftest.py``, but
isolated so the extra daily-review artifacts cannot disturb the read-only
chain assertions — and verifies the emitted ``goal.daily_review_due`` event is
consumed by the signal worker's deterministic PRD 9.3 ``daily_review_gate``.
"""

from __future__ import annotations

import httpx
from margvia_agents.llm.fake import FakeGeminiLlm
from margvia_platform.local.bus import LocalEventBus
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.local.tasks import LocalTaskQueue
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings

from ._harness import (
    ANCHOR,
    AUTH,
    GOAL_TEXT,
    INTERNAL_TOKEN,
    STORE_ID,
    FixedClock,
    RouterTransport,
    build_apps,
)


def _build_stack() -> tuple[Settings, RouterTransport, Platform]:
    settings = Settings(
        _env_file=None,
        mode="local",
        store="memory",
        bus="local",
        tasks="local",
        model_backend="litellm",
        telemetry="off",
        time_scale=1_000_000.0,
        store_id=STORE_ID,
        internal_token=INTERNAL_TOKEN,
    )
    transport = RouterTransport()

    def client_factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport)

    clock = FixedClock(ANCHOR)
    platform = Platform(
        settings=settings,
        store=InMemoryDocumentStore(clock=clock),
        bus=LocalEventBus(settings, client_factory),
        tasks=LocalTaskQueue(settings, client_factory),
        clock=clock,
    )
    build_apps(
        platform,
        transport,
        client_factory,
        agent_model=FakeGeminiLlm(),
    )
    return settings, transport, platform


async def test_daily_due_route_feeds_the_signal_worker_gate():
    settings, transport, platform = _build_stack()
    async with httpx.AsyncClient(
        transport=transport, base_url=settings.commerce_api_url
    ) as client:
        compiled = await client.post("/v1/goals/compile", json={"source_text": GOAL_TEXT})
        assert compiled.status_code == 200, compiled.text
        created = await client.post("/v1/goals", json=compiled.json())
        assert created.status_code == 201, created.text
        goal_id = str(created.json()["goal_id"])
        activated = await client.post(f"/v1/goals/{goal_id}/activate")
        assert activated.status_code == 200, activated.text

        response = await client.post("/internal/reviews/daily-due", headers=AUTH)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "emitted"
        assert body["goal_id"] == goal_id
    await platform.tasks.drain()

    events = await platform.store.query(
        "events", [("event_type", "==", "goal.daily_review_due")]
    )
    assert [doc["event_id"] for doc in events] == [body["event_id"]]
    assert events[0]["source"] == "scheduler"

    # The gate consumed the event: one persisted daily_review_gate detector run
    # causally tied to the emitted root event (PRD 9.3, PRD 13.3).
    gates = await platform.store.query(
        "detector_runs", [("detector_name", "==", "daily_review_gate")]
    )
    assert len(gates) == 1
    gate = gates[0]
    assert gate["causation_ref"] == {
        "artifact_type": "event",
        "artifact_id": body["event_id"],
    }
    assert gate["root_trigger_id"] == body["event_id"]
    assert gate["goal_id"] == goal_id
    assert gate["input_event_ids"] == [body["event_id"]]
    # Deterministic outcome on this fixture: the goal horizon just started
    # (elapsed < 1 day) on an empty store, so the gate suppresses.
    assert gate["decision"] == "SUPPRESSED"
    assert gate["reason_code"] == "BELOW_THRESHOLD"

    # ... and the suppressed gate still produced the merchant's morning brief:
    # PRD 9.3 decides whether Margvia PLANS, not whether the merchant is told
    # how the store is doing (design extension, docs/reference.md).
    runs = await platform.store.query("agent_runs", [("trigger_type", "==", "daily_review")])
    assert len(runs) == 1
    assert runs[0]["status"] == "NO_ACTION"
    assert runs[0]["agents_visited"] == ["LoadContext", "MorningBriefWriter"]
    briefs = await platform.store.query("daily_briefs", [("goal_id", "==", goal_id)])
    assert len(briefs) == 1
    assert briefs[0]["status"] == "SUCCESS"
    assert briefs[0]["gate_decision"] == "SUPPRESSED"
    assert briefs[0]["headline"]
    assert briefs[0]["workflow_run_id"] == runs[0]["workflow_run_id"]
    # The brief is dated by the REVIEW's instant, carried on the trigger all
    # the way from the emitted root event — not by whatever the clock reads
    # once the run is over.
    assert briefs[0]["business_date"] == ANCHOR.date().isoformat()
    assert briefs[0]["generated_business_at"] == ANCHOR.isoformat()


async def test_daily_due_route_without_goal_reaches_no_gate():
    settings, transport, platform = _build_stack()
    async with httpx.AsyncClient(
        transport=transport, base_url=settings.commerce_api_url
    ) as client:
        response = await client.post("/internal/reviews/daily-due", headers=AUTH)
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "skipped"

    assert await platform.store.query("detector_runs") == []
    assert (
        await platform.store.query("events", [("event_type", "==", "goal.daily_review_due")])
        == []
    )
