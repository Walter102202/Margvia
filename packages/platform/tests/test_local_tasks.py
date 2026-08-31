"""Tests for the local asyncio task queue adapter."""

import logging
import time

from margvia_platform.local.tasks import LocalTaskQueue, _default_client_factory

from .conftest import ASGIRecorder, asgi_client_factory


async def test_default_delivery_client_allows_bounded_verification_latency():
    client = _default_client_factory()
    try:
        assert client.timeout.connect == 5.0
        assert client.timeout.read == 120.0
        assert client.timeout.write == 120.0
        assert client.timeout.pool == 120.0
    finally:
        await client.aclose()


async def test_enqueue_returns_task_id_and_registers(settings):
    app = ASGIRecorder()
    queue = LocalTaskQueue(settings, asgi_client_factory(app))
    task_id = await queue.enqueue(
        "verification-tasks", "http://agent-runtime/internal/verifications/ver_1/run", {}, 0.0, {}
    )
    assert task_id.startswith("task_")
    assert task_id in queue.pending


async def test_named_task_is_enqueued_only_once(settings):
    app = ASGIRecorder()
    queue = LocalTaskQueue(settings, asgi_client_factory(app))

    first = await queue.enqueue(
        "verification-tasks", "http://x/run", {}, 0.01, {}, "ver-1-attempt-0"
    )
    second = await queue.enqueue(
        "verification-tasks", "http://x/run", {}, 0.01, {}, "ver-1-attempt-0"
    )

    assert first == second == "ver-1-attempt-0"
    assert list(queue.pending) == ["ver-1-attempt-0"]
    await queue.drain()
    assert queue.pending == {}


async def test_drain_delivers_payload_and_headers(settings):
    app = ASGIRecorder()
    queue = LocalTaskQueue(settings, asgi_client_factory(app))
    payload = {"verification_id": "ver_1", "action_id": "act_9"}
    await queue.enqueue(
        "verification-tasks",
        "http://agent-runtime/internal/verifications/ver_1/run",
        payload,
        0.0,
        {"X-Margvia-Correlation": "corr_abc"},
    )
    await queue.drain()

    assert len(app.requests) == 1
    request = app.requests[0]
    assert request["method"] == "POST"
    assert request["path"] == "/internal/verifications/ver_1/run"
    assert request["json"] == payload
    assert request["headers"]["x-margvia-internal"] == "test-token"
    assert request["headers"]["x-margvia-correlation"] == "corr_abc"


async def test_time_scale_divides_delay(settings):
    settings = settings.model_copy(update={"time_scale": 50.0})
    queue = LocalTaskQueue(settings)
    assert queue._scaled_delay(5.0) == 0.1
    assert queue._scaled_delay(0.0) == 0.0
    assert queue._scaled_delay(-1.0) == 0.0


async def test_time_scale_accelerates_real_delivery(settings):
    settings = settings.model_copy(update={"time_scale": 100.0})
    app = ASGIRecorder()
    queue = LocalTaskQueue(settings, asgi_client_factory(app))
    started = time.monotonic()
    await queue.enqueue("verification-tasks", "http://x/run", {"n": 1}, 2.0, {})
    await queue.drain()
    elapsed = time.monotonic() - started
    # 2s of virtual delay at scale 100 -> 0.02s of real sleep.
    assert elapsed < 1.0
    assert len(app.requests) == 1


async def test_zero_scale_guard_means_no_sleep(settings):
    settings = settings.model_copy(update={"time_scale": 0.0})
    queue = LocalTaskQueue(settings)
    assert queue._scaled_delay(60.0) == 0.0


async def test_delivery_failure_logged_not_raised(settings, caplog):
    app = ASGIRecorder(fail=True)
    queue = LocalTaskQueue(settings, asgi_client_factory(app))
    with caplog.at_level(logging.ERROR, logger="margvia_platform.local.tasks"):
        await queue.enqueue("retry-tasks", "http://x/run", {}, 0.0, {})
        await queue.drain()  # must not raise
    assert any("failed" in record.message for record in caplog.records)
    assert queue.pending == {}


async def test_non_2xx_response_logged_not_raised(settings, caplog):
    app = ASGIRecorder(status_code=503)
    queue = LocalTaskQueue(settings, asgi_client_factory(app))
    with caplog.at_level(logging.ERROR, logger="margvia_platform.local.tasks"):
        await queue.enqueue("retry-tasks", "http://x/run", {}, 0.0, {})
        await queue.drain()
    assert any("HTTP 503" in record.getMessage() for record in caplog.records)


async def test_drain_flushes_multiple_tasks(settings):
    app = ASGIRecorder()
    queue = LocalTaskQueue(settings, asgi_client_factory(app))
    ids = [
        await queue.enqueue("verification-tasks", f"http://x/run/{i}", {"i": i}, 0.0, {})
        for i in range(5)
    ]
    assert len(set(ids)) == 5
    await queue.drain()
    assert len(app.requests) == 5
    assert {request["json"]["i"] for request in app.requests} == {0, 1, 2, 3, 4}
