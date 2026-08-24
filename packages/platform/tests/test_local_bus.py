"""Tests for the local HTTP-push event bus adapter."""

import base64
import json
import logging
import re
from pathlib import Path

import httpx
from margvia_platform.local.bus import (
    DELIVERY_TIMEOUT_SECONDS,
    LocalEventBus,
    _default_client_factory,
)

from .conftest import ASGIRecorder, asgi_client_factory

PAYLOAD = {"event_id": "evt_123", "event_type": "order.created", "amount": 42.5}
ATTRIBUTES = {
    "correlation_id": "corr_abc",
    "root_trigger_id": "evt_123",
    "event_type": "order.created",
}

REPO_ROOT = Path(__file__).resolve().parents[3]
_TERRAFORM_RESOURCE = re.compile(r'^resource "\w+" "(\w+)" \{(.*?)^\}', re.MULTILINE | re.DOTALL)


def _terraform_seconds(rel_path: str, resource_name: str, setting: str) -> float:
    """Read one seconds-valued setting out of a named Terraform resource block."""
    text = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
    for block in _TERRAFORM_RESOURCE.finditer(text):
        if block.group(1) != resource_name:
            continue
        value = re.search(
            rf'^\s*{setting}\s*=\s*"?(\d+)s?"?\s*(?:#.*)?$', block.group(2), re.MULTILINE
        )
        assert value, f"{rel_path}: resource {resource_name} no longer sets {setting}"
        return float(value.group(1))
    raise AssertionError(f"{rel_path}: resource {resource_name} not found — renamed or moved?")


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


async def test_delivery_timeout_matches_the_gcp_push_wait():
    """Local push delivery must not give up sooner than Pub/Sub push would.

    The local bus stands in for the ``business-signals`` push subscription. httpx's
    5s default aborted every delivery to the bounded agent run once a real model
    backend was in play — the handler kept running and finished, but the bus logged
    a delivery failure that never happened. Reading the two Terraform files keeps
    the three numbers from drifting apart silently.
    """
    ack_deadline = _terraform_seconds(
        "infra/terraform/pubsub.tf", "business_signals_to_agent_runtime", "ack_deadline_seconds"
    )
    run_timeout = _terraform_seconds("infra/terraform/run.tf", "agent_runtime", "timeout")
    assert ack_deadline == run_timeout, (
        "pubsub.tf ack deadline drifted from the agent_runtime Cloud Run request timeout"
    )
    assert DELIVERY_TIMEOUT_SECONDS == run_timeout, (
        "local bus timeout drifted from the Cloud Run request timeout it mirrors"
    )
    async with _default_client_factory() as client:
        assert client.timeout == httpx.Timeout(DELIVERY_TIMEOUT_SECONDS)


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
