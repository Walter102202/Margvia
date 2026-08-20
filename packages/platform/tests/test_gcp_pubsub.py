"""Unit tests for the Pub/Sub adapter using a fake publisher (no network)."""

from __future__ import annotations

import json
import logging

import pytest
from margvia_platform.gcp.pubsub_bus import PubSubEventBus


class FakeFuture:
    def __init__(self, message_id: str = "msg_1") -> None:
        self.message_id = message_id
        self.result_calls = 0

    def result(self, timeout: float | None = None) -> str:
        self.result_calls += 1
        return self.message_id


class FakePublisher:
    def __init__(self) -> None:
        self.published: list[tuple[str, bytes, dict, FakeFuture]] = []

    def topic_path(self, project: str, topic: str) -> str:
        return f"projects/{project}/topics/{topic}"

    def publish(self, topic_path: str, data: bytes, **attributes: str) -> FakeFuture:
        future = FakeFuture()
        self.published.append((topic_path, data, attributes, future))
        return future


@pytest.fixture
def gcp_settings(settings):
    return settings.model_copy(update={"google_cloud_project": "margvia-demo"})


async def test_publish_sends_json_bytes_with_attributes(gcp_settings):
    publisher = FakePublisher()
    bus = PubSubEventBus(gcp_settings, publisher=publisher)
    payload = {"event_id": "evt_1", "event_type": "order.created"}
    attributes = {
        "correlation_id": "corr_1",
        "root_trigger_id": "evt_1",
        "event_type": "order.created",
        "traceparent": "00-abc-def-01",
    }

    await bus.publish("commerce-events", payload, attributes)

    assert len(publisher.published) == 1
    topic_path, data, attrs, future = publisher.published[0]
    assert topic_path == "projects/margvia-demo/topics/commerce-events"
    assert json.loads(data.decode("utf-8")) == payload
    assert attrs == attributes
    assert future.result_calls == 1  # publish awaits confirmation


async def test_publish_uses_topic_name_verbatim(gcp_settings):
    publisher = FakePublisher()
    bus = PubSubEventBus(gcp_settings, publisher=publisher)
    await bus.publish("business-signals", {"signal_id": "sig_1"}, {})
    assert publisher.published[0][0].endswith("/topics/business-signals")


def test_missing_project_raises(settings):
    assert settings.google_cloud_project is None
    with pytest.raises(ValueError, match="google_cloud_project"):
        PubSubEventBus(settings, publisher=FakePublisher())


async def test_publisher_errors_are_logged_not_raised(gcp_settings, caplog):
    """Port parity with the local bus: publishers never see delivery failures."""

    class ExplodingPublisher(FakePublisher):
        def publish(self, topic_path, data, **attributes):
            raise ConnectionError("pubsub unavailable")

    bus = PubSubEventBus(gcp_settings, publisher=ExplodingPublisher())
    with caplog.at_level(logging.ERROR, logger="margvia_platform.gcp.pubsub_bus"):
        assert await bus.publish("commerce-events", {}, {}) is None
    assert "publish to topic 'commerce-events' failed" in caplog.text


async def test_future_result_errors_are_logged_not_raised(gcp_settings, caplog):
    """A failed publish future (the real GCP failure mode) is swallowed too."""

    class FailingFuture(FakeFuture):
        def result(self, timeout: float | None = None) -> str:
            raise RuntimeError("publish timed out")

    class FailingFuturePublisher(FakePublisher):
        def publish(self, topic_path, data, **attributes):
            future = FailingFuture()
            self.published.append((topic_path, data, attributes, future))
            return future

    publisher = FailingFuturePublisher()
    bus = PubSubEventBus(gcp_settings, publisher=publisher)
    with caplog.at_level(logging.ERROR, logger="margvia_platform.gcp.pubsub_bus"):
        assert await bus.publish("commerce-events", {"event_id": "evt_1"}, {}) is None
    assert len(publisher.published) == 1
    assert "publish to topic 'commerce-events' failed" in caplog.text
