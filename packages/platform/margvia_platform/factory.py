"""Adapter selection: builds a :class:`Platform` from :class:`Settings`.

GCP adapters are imported lazily inside the selection branches so that
local mode never imports ``google.cloud`` libraries.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from .local.bus import LocalEventBus
from .local.clock import SystemClock
from .local.store import InMemoryDocumentStore
from .local.tasks import LocalTaskQueue
from .ports import Clock, DocumentStore, EventBus, Platform, TaskQueue
from .settings import Settings

if TYPE_CHECKING:
    import httpx


def build_platform(
    settings: Settings | None = None,
    *,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> Platform:
    """Build the platform selected by ``settings`` (default: from the environment).

    ``http_client_factory`` lets tests inject an ASGI-transport client so the
    local bus and task queue deliver to in-process apps.
    """
    if settings is None:
        settings = Settings()
    clock: Clock = SystemClock()

    store: DocumentStore
    match settings.store:
        case "memory":
            store = InMemoryDocumentStore(clock=clock)
        case "firestore":
            from .gcp.firestore_store import FirestoreDocumentStore

            store = FirestoreDocumentStore(settings, clock=clock)

    bus: EventBus
    match settings.bus:
        case "local":
            bus = LocalEventBus(settings, http_client_factory)
        case "pubsub":
            from .gcp.pubsub_bus import PubSubEventBus

            bus = PubSubEventBus(settings)

    tasks: TaskQueue
    match settings.tasks:
        case "local":
            tasks = LocalTaskQueue(settings, http_client_factory)
        case "cloudtasks":
            from .gcp.cloudtasks_queue import CloudTasksQueue

            tasks = CloudTasksQueue(
                settings,
                clock=clock,
                service_account_email=settings.tasks_service_account_email,
            )

    return Platform(settings=settings, store=store, bus=bus, tasks=tasks, clock=clock)
