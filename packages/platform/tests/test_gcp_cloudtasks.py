"""Unit tests for the Cloud Tasks adapter using a fake client (no network)."""

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from google.api_core.exceptions import AlreadyExists
from margvia_platform.gcp.cloudtasks_queue import CloudTasksQueue


class FakeTasksClient:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.names: set[str] = set()

    def queue_path(self, project: str, location: str, queue: str) -> str:
        return f"projects/{project}/locations/{location}/queues/{queue}"

    async def create_task(self, request: dict) -> SimpleNamespace:
        self.requests.append(request)
        requested_name = request["task"].get("name")
        if requested_name in self.names:
            raise AlreadyExists(requested_name)
        if requested_name:
            self.names.add(requested_name)
        index = len(self.requests)
        return SimpleNamespace(
            name=requested_name or f"{request['parent']}/tasks/task-{index}"
        )


@pytest.fixture
def gcp_settings(settings):
    return settings.model_copy(
        update={"google_cloud_project": "margvia-demo", "google_cloud_location": "us-central1"}
    )


@pytest.fixture
def fake_client() -> FakeTasksClient:
    return FakeTasksClient()


@pytest.fixture
def queue(gcp_settings, fake_client, fixed_clock) -> CloudTasksQueue:
    return CloudTasksQueue(gcp_settings, client=fake_client, clock=fixed_clock)


async def test_enqueue_builds_http_task(queue, fake_client, fixed_clock):
    from google.cloud import tasks_v2

    payload = {"verification_id": "ver_1"}
    headers = {"X-Margvia-Correlation": "corr_1"}
    task_id = await queue.enqueue(
        "verification-tasks",
        "https://agent-runtime.example/internal/verifications/ver_1/run",
        payload,
        600.0,
        headers,
    )

    assert task_id == (
        "projects/margvia-demo/locations/us-central1/queues/verification-tasks/tasks/task-1"
    )
    request = fake_client.requests[0]
    assert request["parent"] == (
        "projects/margvia-demo/locations/us-central1/queues/verification-tasks"
    )
    http_request = request["task"]["http_request"]
    assert http_request["http_method"] == tasks_v2.HttpMethod.POST
    assert http_request["url"] == (
        "https://agent-runtime.example/internal/verifications/ver_1/run"
    )
    assert http_request["headers"]["Content-Type"] == "application/json"
    assert http_request["headers"]["X-Margvia-Correlation"] == "corr_1"
    assert json.loads(http_request["body"].decode("utf-8")) == payload


async def test_oidc_token_audience_is_target_url(queue, fake_client):
    target = "https://agent-runtime.example/internal/verifications/ver_2/run"
    await queue.enqueue("verification-tasks", target, {}, 0.0, {})
    oidc = fake_client.requests[0]["task"]["http_request"]["oidc_token"]
    assert oidc["audience"] == target
    assert "service_account_email" not in oidc


async def test_named_task_replays_as_the_same_cloud_task(queue, fake_client):
    first = await queue.enqueue(
        "verification-tasks", "https://x.example/run", {}, 0.0, {}, "ver-1-attempt-0"
    )
    second = await queue.enqueue(
        "verification-tasks", "https://x.example/run", {}, 0.0, {}, "ver-1-attempt-0"
    )

    assert first == second
    assert first.endswith("/tasks/ver-1-attempt-0")


async def test_oidc_service_account_email_included_when_configured(
    gcp_settings, fake_client, fixed_clock
):
    """The Cloud Tasks API requires the SA for HTTP-target OIDC (audience stays)."""
    target = "https://agent-runtime.example/internal/verifications/ver_3/run"
    queue = CloudTasksQueue(
        gcp_settings,
        client=fake_client,
        clock=fixed_clock,
        service_account_email="agent-runtime@margvia-demo.iam.gserviceaccount.com",
    )
    await queue.enqueue("retry-tasks", target, {}, 0.0, {})
    oidc = fake_client.requests[0]["task"]["http_request"]["oidc_token"]
    assert oidc == {
        "audience": target,
        "service_account_email": "agent-runtime@margvia-demo.iam.gserviceaccount.com",
    }


async def test_oidc_token_omits_service_account_email_when_not_configured(
    queue, fake_client
):
    """Unconfigured stays byte-for-byte the pre-existing audience-only token."""
    target = "https://agent-runtime.example/internal/verifications/ver_4/run"
    await queue.enqueue("retry-tasks", target, {}, 0.0, {})
    assert fake_client.requests[0]["task"]["http_request"]["oidc_token"] == {
        "audience": target
    }


async def test_schedule_time_is_now_plus_delay_at_unit_time_scale(
    queue, fake_client, fixed_clock
):
    """time_scale 1.0 (the default) schedules at the real requested delay."""
    await queue.enqueue("verification-tasks", "https://x.example/run", {}, 600.0, {})
    schedule_time = fake_client.requests[0]["task"]["schedule_time"]
    assert schedule_time == fixed_clock.at + timedelta(seconds=600)


async def test_time_scale_divides_delay(gcp_settings, fake_client, fixed_clock):
    """Scenario Lab parity with LocalTaskQueue: a 4-day window must compress.

    Without this, PRD section 25 items 18-21 (verification -> outcome ->
    terminal incident state) are unobservable on the deployed stack.
    """
    accelerated = gcp_settings.model_copy(update={"time_scale": 4000.0})
    queue = CloudTasksQueue(accelerated, client=fake_client, clock=fixed_clock)
    await queue.enqueue("verification-tasks", "https://x.example/run", {}, 345_600.0, {})
    schedule_time = fake_client.requests[0]["task"]["schedule_time"]
    assert schedule_time == fixed_clock.at + timedelta(seconds=86.4)


async def test_non_positive_time_scale_schedules_immediately(
    gcp_settings, fake_client, fixed_clock
):
    """Mirrors LocalTaskQueue._scaled_delay: scale <= 0 means "no delay"."""
    queue = CloudTasksQueue(
        gcp_settings.model_copy(update={"time_scale": 0.0}),
        client=fake_client,
        clock=fixed_clock,
    )
    await queue.enqueue("verification-tasks", "https://x.example/run", {}, 600.0, {})
    assert fake_client.requests[0]["task"]["schedule_time"] == fixed_clock.at


async def test_negative_delay_clamps_to_now(queue, fake_client, fixed_clock):
    await queue.enqueue("retry-tasks", "https://x.example/run", {}, -5.0, {})
    assert fake_client.requests[0]["task"]["schedule_time"] == fixed_clock.at


def test_missing_project_raises(settings, fake_client):
    assert settings.google_cloud_project is None
    with pytest.raises(ValueError, match="google_cloud_project"):
        CloudTasksQueue(settings, client=fake_client)
