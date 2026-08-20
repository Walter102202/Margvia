"""Endpoint tests: push envelope handling, auth, trace propagation (ASGI transport)."""

from __future__ import annotations

import logging

import httpx
import pytest
from margvia_platform import Platform, Settings
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_signals.app import create_app
from margvia_signals.state import pointer_doc_id
from opentelemetry.trace import format_span_id, format_trace_id

from .conftest import (
    INTERNAL_TOKEN,
    NOW,
    STORE_ID,
    FixedClock,
    RecordingBus,
    RecordingTasks,
    make_event,
    make_goal,
    push_envelope,
)

AUTH = {"X-Margvia-Internal": INTERNAL_TOKEN}

TRACE_ID_HEX = "0af7651916cd43dd8448eb211c80319c"
SPAN_ID_HEX = "b7ad6b7169203331"
TRACEPARENT = f"00-{TRACE_ID_HEX}-{SPAN_ID_HEX}-01"


@pytest.fixture
def app(platform):
    return create_app(platform)


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://signal-worker") as client:
        yield client


async def test_push_requires_internal_token(client):
    response = await client.post("/internal/events/push", json=push_envelope(make_event("cart.updated")))
    assert response.status_code == 401


async def test_push_rejects_wrong_token(client):
    response = await client.post(
        "/internal/events/push",
        json=push_envelope(make_event("cart.updated")),
        headers={"X-Margvia-Internal": "wrong-token"},
    )
    assert response.status_code == 401


@pytest.fixture
def gcp_platform() -> Platform:
    """In-memory platform whose settings claim gcp mode (auth-branch tests only)."""
    settings = Settings(
        _env_file=None,
        mode="gcp",
        store="memory",
        bus="local",
        tasks="local",
        telemetry="off",
        internal_token=INTERNAL_TOKEN,
        store_id=STORE_ID,
    )
    clock = FixedClock(NOW)
    return Platform(
        settings=settings,
        store=InMemoryDocumentStore(clock=clock),
        bus=RecordingBus(),
        tasks=RecordingTasks(),
        clock=clock,
    )


@pytest.fixture
async def gcp_client(gcp_platform):
    transport = httpx.ASGITransport(app=create_app(gcp_platform))
    async with httpx.AsyncClient(transport=transport, base_url="http://signal-worker") as client:
        yield client


async def test_gcp_mode_accepts_oidc_bearer(gcp_client):
    """Pub/Sub push on GCP sends only ``Authorization: Bearer <OIDC>`` (validated upstream)."""
    response = await gcp_client.post(
        "/internal/events/push",
        json=push_envelope(make_event("cart.updated")),
        headers={"Authorization": "Bearer fake-oidc-token"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "PROCESSED"


async def test_gcp_mode_rejects_missing_credentials(gcp_client):
    response = await gcp_client.post(
        "/internal/events/push", json=push_envelope(make_event("cart.updated"))
    )
    assert response.status_code == 401


async def test_local_mode_rejects_bearer_only(client):
    """A bearer token never substitutes for the internal token outside gcp mode."""
    response = await client.post(
        "/internal/events/push",
        json=push_envelope(make_event("cart.updated")),
        headers={"Authorization": "Bearer fake-oidc-token"},
    )
    assert response.status_code == 401


async def test_healthz_open_get_and_post(client):
    for method in (client.get, client.post):
        response = await method("/healthz")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "service": "signal-worker"}


# Pub/Sub push acknowledges only 102/200/201/202/204; every other status is a
# nack that redelivers the message for the whole retention window. A message
# that can never decode must therefore be ACKED (204) after being logged.


async def test_push_acks_non_envelope_body(client):
    response = await client.post("/internal/events/push", json={"not": "an envelope"}, headers=AUTH)
    assert response.status_code == 204


async def test_push_acks_invalid_base64(client):
    envelope = {"message": {"data": "!!! not base64 !!!", "attributes": {}}, "subscription": "local"}
    response = await client.post("/internal/events/push", json=envelope, headers=AUTH)
    assert response.status_code == 204


async def test_push_acks_invalid_raw_event(client):
    envelope = push_envelope(make_event("cart.updated"))
    import base64
    import json

    broken = base64.b64encode(json.dumps({"event_id": "evt_x"}).encode()).decode()
    envelope["message"]["data"] = broken
    response = await client.post("/internal/events/push", json=envelope, headers=AUTH)
    assert response.status_code == 204


async def test_push_acks_non_json_body(client):
    response = await client.post(
        "/internal/events/push",
        content=b"not json at all",
        headers={**AUTH, "Content-Type": "application/json"},
    )
    assert response.status_code == 204


async def test_undecodable_push_is_logged_and_ingests_nothing(client, platform, caplog):
    """204 is an ack, not a silent success: the failure must still be visible."""
    with caplog.at_level(logging.ERROR, logger="margvia_signals.app"):
        response = await client.post(
            "/internal/events/push", json={"not": "an envelope"}, headers=AUTH
        )
    assert response.status_code == 204
    assert response.content == b""
    assert "push envelope dropped" in caplog.text
    assert await platform.store.query("detector_runs") == []


async def test_auth_failure_is_still_a_nack(client):
    """Missing credentials are retryable (config drift), so NOT a 2xx ack."""
    response = await client.post(
        "/internal/events/push", json=push_envelope(make_event("cart.updated"))
    )
    assert response.status_code == 401


async def test_valid_push_processes_event(client, platform):
    event = make_event("cart.updated")
    response = await client.post("/internal/events/push", json=push_envelope(event), headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "PROCESSED"
    assert body["event_id"] == event.event_id
    assert body["state_version"] == 1
    assert len(body["detector_run_ids"]) == 7
    pointer = await platform.store.get("business_snapshots", pointer_doc_id(STORE_ID))
    assert pointer is not None


async def test_replayed_push_is_duplicate(client, platform):
    envelope = push_envelope(make_event("cart.updated"))
    first = await client.post("/internal/events/push", json=envelope, headers=AUTH)
    second = await client.post("/internal/events/push", json=envelope, headers=AUTH)
    assert first.json()["status"] == "PROCESSED"
    assert second.json()["status"] == "DUPLICATE"
    runs = await platform.store.query("detector_runs")
    assert len(runs) == 7  # one detector set, not two (PRD section 25 Monitoring)


async def test_trace_context_extracted_from_attributes(client, platform, span_exporter):
    """The push continues the publisher's trace (PRD 19.6): same trace id, remote parent."""
    envelope = push_envelope(make_event("cart.updated"), {"traceparent": TRACEPARENT})
    response = await client.post("/internal/events/push", json=envelope, headers=AUTH)
    assert response.status_code == 200

    spans = {span.name: span for span in span_exporter.get_finished_spans()}
    ingest = spans["signal_worker.ingest"]
    assert format_trace_id(ingest.context.trace_id) == TRACE_ID_HEX
    assert ingest.parent is not None
    assert format_span_id(ingest.parent.span_id) == SPAN_ID_HEX
    # Nested deterministic stages join the same trace.
    assert format_trace_id(spans["signal_worker.state_update"].context.trace_id) == TRACE_ID_HEX
    assert format_trace_id(spans["signal_worker.detectors"].context.trace_id) == TRACE_ID_HEX


async def test_published_message_carries_trace_context(client, platform, span_exporter):
    """Trigger messages re-inject the active trace so agent_runtime continues it."""
    goal = make_goal()
    await platform.store.put("goals", goal.goal_id, goal.model_dump(mode="json"))
    event = make_event("goal.activated", payload={"goal_id": goal.goal_id})
    envelope = push_envelope(event, {"traceparent": TRACEPARENT})
    response = await client.post("/internal/events/push", json=envelope, headers=AUTH)
    assert response.status_code == 200
    assert response.json()["published_trigger_types"] == ["goal_activated"]

    topic, payload, attributes = platform.bus.published[0]
    assert payload["trigger_type"] == "goal_activated"
    assert "traceparent" in attributes
    assert TRACE_ID_HEX in attributes["traceparent"]


async def test_lifespan_starts_cleanly(app):
    async with app.router.lifespan_context(app):
        pass
