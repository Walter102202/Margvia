"""Tests for SystemClock and the build_platform adapter factory."""

from datetime import UTC, datetime

from margvia_platform import Platform, build_platform
from margvia_platform.local.bus import LocalEventBus
from margvia_platform.local.clock import SystemClock
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.local.tasks import LocalTaskQueue

from .conftest import ASGIRecorder, asgi_client_factory


def test_system_clock_returns_timezone_aware_utc():
    clock = SystemClock()
    now = clock.now()
    assert now.tzinfo is UTC
    assert abs((now - datetime.now(UTC)).total_seconds()) < 5
    assert clock.now() >= now


def test_build_platform_local_defaults(settings):
    platform = build_platform(settings)
    assert isinstance(platform, Platform)
    assert platform.settings is settings
    assert isinstance(platform.store, InMemoryDocumentStore)
    assert isinstance(platform.bus, LocalEventBus)
    assert isinstance(platform.tasks, LocalTaskQueue)
    assert isinstance(platform.clock, SystemClock)


def test_build_platform_without_settings_reads_environment(monkeypatch, tmp_path):
    for name in ("MARGVIA_MODE", "MARGVIA_STORE", "MARGVIA_BUS", "MARGVIA_TASKS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)  # no .env file here
    platform = build_platform()
    assert platform.settings.mode == "local"
    assert isinstance(platform.store, InMemoryDocumentStore)


async def test_build_platform_threads_http_client_factory_into_bus_and_tasks(settings):
    app = ASGIRecorder()
    platform = build_platform(settings, http_client_factory=asgi_client_factory(app))

    await platform.bus.publish(
        "commerce-events",
        {"event_id": "evt_1"},
        {"correlation_id": "corr_1", "root_trigger_id": "evt_1", "event_type": "order.created"},
    )
    await platform.tasks.enqueue("verification-tasks", "http://x/run", {"a": 1}, 0.0, {})
    await platform.tasks.drain()

    paths = [request["path"] for request in app.requests]
    assert "/internal/events/push" in paths
    assert "/run" in paths


def test_build_platform_selects_gcp_adapters(monkeypatch, settings):
    """Selection logic only: the adapter classes are replaced with recorders."""

    class FakeAdapter:
        def __init__(self, settings, **kwargs):
            self.settings = settings
            self.kwargs = kwargs

    monkeypatch.setattr(
        "margvia_platform.gcp.firestore_store.FirestoreDocumentStore", FakeAdapter
    )
    monkeypatch.setattr("margvia_platform.gcp.pubsub_bus.PubSubEventBus", FakeAdapter)
    monkeypatch.setattr("margvia_platform.gcp.cloudtasks_queue.CloudTasksQueue", FakeAdapter)

    gcp_settings = settings.model_copy(
        update={
            "mode": "gcp",
            "store": "firestore",
            "bus": "pubsub",
            "tasks": "cloudtasks",
            "google_cloud_project": "margvia-demo",
        }
    )
    platform = build_platform(gcp_settings)
    assert isinstance(platform.store, FakeAdapter)
    assert isinstance(platform.bus, FakeAdapter)
    assert isinstance(platform.tasks, FakeAdapter)
    assert platform.store.settings is gcp_settings
    assert isinstance(platform.clock, SystemClock)


class RecordingQueue:
    """Stand-in for CloudTasksQueue capturing the kwargs the factory passes."""

    def __init__(self, settings, **kwargs):
        self.settings = settings
        self.kwargs = kwargs


def test_build_platform_threads_tasks_service_account_email(monkeypatch, settings):
    """The Cloud Tasks OIDC service account comes from settings (PRD 19.1 / iam.tf)."""
    monkeypatch.setattr(
        "margvia_platform.gcp.cloudtasks_queue.CloudTasksQueue", RecordingQueue
    )
    gcp_settings = settings.model_copy(
        update={
            "mode": "gcp",
            "tasks": "cloudtasks",
            "google_cloud_project": "margvia-demo",
            "tasks_service_account_email": (
                "margvia-agent-runtime@margvia-demo.iam.gserviceaccount.com"
            ),
        }
    )
    platform = build_platform(gcp_settings)
    assert platform.tasks.kwargs["service_account_email"] == (
        "margvia-agent-runtime@margvia-demo.iam.gserviceaccount.com"
    )
    assert platform.tasks.kwargs["clock"] is platform.clock


def test_build_platform_passes_no_service_account_when_unset(monkeypatch, settings):
    """Default (unset) keeps the adapter's audience-only OIDC token."""
    monkeypatch.setattr(
        "margvia_platform.gcp.cloudtasks_queue.CloudTasksQueue", RecordingQueue
    )
    gcp_settings = settings.model_copy(
        update={"mode": "gcp", "tasks": "cloudtasks", "google_cloud_project": "margvia-demo"}
    )
    assert gcp_settings.tasks_service_account_email is None
    platform = build_platform(gcp_settings)
    assert platform.tasks.kwargs["service_account_email"] is None


def test_local_task_queue_receives_no_service_account_kwarg(settings):
    """Local mode is untouched: LocalTaskQueue has no service-account seam."""
    platform = build_platform(settings)
    assert isinstance(platform.tasks, LocalTaskQueue)
    assert not hasattr(platform.tasks, "_service_account_email")


def test_ports_module_reexports_build_platform():
    from margvia_platform import ports

    assert ports.build_platform is build_platform
