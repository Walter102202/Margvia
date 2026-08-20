"""Tests for the local HTTP-push event bus adapter."""

import base64
import json
import logging

from margvia_platform.local.bus import LocalEventBus

from .conftest import ASGIRecorder, asgi_client_factory

PAYLOAD = {"event_id": "evt_123", "event_type": "order.created", "amount": 42.5}
ATTRIBUTES = {
    "correlation_id": "corr_abc",
    "root_trigger_id": "evt_123",
    "event_type": "order.created",
}


async def test_commerce_events_delivered_as_pubsub_push_envelope(settings):
    app = ASGIRecorder()
    bus = LocalEventBus(settings, asgi_client_factory(app))

    await bus.publish("commerce-events", PAYLOAD, ATTRIBUTES)

    assert len(app.requests) == 1
    request = app.requests[0]
    assert request["method"] == "POST"
    assert request["host"] == "signal-worker"
    assert request["path"] == "/internal/events/push"
    envelope = request["json"]
    assert envelope["subscription"] == "local"
    assert envelope["message"]["attributes"] == ATTRIBUTES
    decoded = json.loads(base64.b64decode(envelope["message"]["data"]))
    assert decoded == PAYLOAD


async def test_internal_token_header_included(settings):
    app = ASGIRecorder()
    bus = LocalEventBus(settings, asgi_client_factory(app))
    await bus.publish("commerce-events", PAYLOAD, ATTRIBUTES)
    assert app.requests[0]["headers"]["x-margvia-internal"] == "test-token"


async def test_business_signals_delivered_to_agent_runtime(settings):
    app = ASGIRecorder()
    bus = LocalEventBus(settings, asgi_client_factory(app))
    await bus.publish("business-signals", {"signal_id": "sig_1"}, {"type": "inventory_plan_at_risk"})
    request = app.requests[0]
    assert request["host"] == "agent-runtime"
    assert request["path"] == "/internal/agent-runs/push"


async def test_agent_run_events_has_no_subscriber_and_logs_debug(settings, caplog):
    app = ASGIRecorder()
    bus = LocalEventBus(settings, asgi_client_factory(app))
    with caplog.at_level(logging.DEBUG, logger="margvia_platform.local.bus"):
        await bus.publish("agent-run-events", {"run": 1}, {"event_type": "run.completed"})
    assert app.requests == []
    assert any(
        "no local subscriber" in record.message for record in caplog.records
    )


async def test_unknown_topic_logged_not_raised(settings, caplog):
    app = ASGIRecorder()
    bus = LocalEventBus(settings, asgi_client_factory(app))
    with caplog.at_level(logging.WARNING, logger="margvia_platform.local.bus"):
        await bus.publish("mystery-topic", {}, {})
    assert app.requests == []
    assert any("unknown topic" in record.message for record in caplog.records)


async def test_subscriber_exception_never_reaches_publisher(settings, caplog):
    app = ASGIRecorder(fail=True)
    bus = LocalEventBus(settings, asgi_client_factory(app))
    with caplog.at_level(logging.ERROR, logger="margvia_platform.local.bus"):
        await bus.publish("commerce-events", PAYLOAD, ATTRIBUTES)  # must not raise
    assert any("delivery" in record.message for record in caplog.records)


async def test_non_2xx_response_logged_not_raised(settings, caplog):
    app = ASGIRecorder(status_code=500)
    bus = LocalEventBus(settings, asgi_client_factory(app))
    with caplog.at_level(logging.ERROR, logger="margvia_platform.local.bus"):
        await bus.publish("commerce-events", PAYLOAD, ATTRIBUTES)  # must not raise
    assert any("HTTP 500" in record.getMessage() for record in caplog.records)


async def test_delivery_map_follows_settings_urls(settings):
    settings = settings.model_copy(
        update={"signal_worker_url": "http://sw.example:9999/"}
    )
    app = ASGIRecorder()
    bus = LocalEventBus(settings, asgi_client_factory(app))
    await bus.publish("commerce-events", PAYLOAD, ATTRIBUTES)
    request = app.requests[0]
    assert request["host"] == "sw.example:9999"
    assert request["path"] == "/internal/events/push"
