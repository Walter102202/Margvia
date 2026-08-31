"""Typed platform ports (hexagonal architecture).

Every infrastructure dependency (document store, event bus, task queue,
clock) sits behind one of these protocols. Local adapters live in
``margvia_platform.local``; GCP adapters (Firestore, Pub/Sub, Cloud Tasks)
live in ``margvia_platform.gcp`` and are imported lazily so local mode
never imports ``google.cloud`` libraries.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, TypeVar

from .settings import Settings

T = TypeVar("T")

#: Filter operators supported by ``DocumentStore.query``.
FILTER_OPS: frozenset[str] = frozenset({"==", "!=", "<", "<=", ">", ">=", "in", "array_contains"})


class VersionConflictError(Exception):
    """Raised when an optimistic-concurrency ``expected_version`` check fails."""


class Txn(Protocol):
    """Transactional view of a :class:`DocumentStore`.

    Exposes the same ``get``/``put``/``patch`` operations bound to the
    transaction: reads observe the transaction's own buffered writes and
    writes are committed atomically when the transaction function returns.
    """

    async def get(self, collection: str, doc_id: str) -> dict | None: ...

    async def put(
        self, collection: str, doc_id: str, data: dict, *, expected_version: int | None = None
    ) -> int: ...

    async def patch(
        self, collection: str, doc_id: str, fields: dict, *, expected_version: int | None = None
    ) -> int: ...


class DocumentStore(Protocol):
    """Document database port (Firestore-equivalent).

    Every stored document carries ``store_id``, ``_version: int`` (optimistic
    concurrency, managed by the store) and ``_updated_at`` (ISO-8601 UTC).
    ``put``/``patch`` return the new document version.
    """

    async def get(self, collection: str, doc_id: str) -> dict | None: ...

    async def put(
        self, collection: str, doc_id: str, data: dict, *, expected_version: int | None = None
    ) -> int: ...

    async def patch(
        self, collection: str, doc_id: str, fields: dict, *, expected_version: int | None = None
    ) -> int: ...

    async def query(
        self,
        collection: str,
        filters: Sequence[tuple[str, str, Any]] = (),
        *,
        order_by: str | None = None,
        descending: bool = False,
        limit: int | None = None,
    ) -> list[dict]: ...

    async def run_transaction(self, fn: Callable[[Txn], Awaitable[T]]) -> T: ...

    async def clear(self) -> None:
        """Remove every document this store holds for the configured store.

        The Scenario Lab reset rebuilds the demo world from seed, and it can
        only do that if the old world is gone first. This is a port method, not
        a capability a service may probe for with ``getattr``: an adapter that
        cannot clear is an adapter the Lab cannot run on, and that should be a
        type error at wiring time, not a 409 discovered in production.
        """
        ...


class EventBus(Protocol):
    """Topic-based publish port (Pub/Sub-equivalent).

    ``attributes`` always include ``correlation_id``, ``root_trigger_id`` and
    ``event_type`` (or signal type), plus ``traceparent``/``tracestate`` when
    a trace is active (PRD section 19.6).
    """

    async def publish(self, topic: str, payload: dict, attributes: dict[str, str]) -> None: ...


class TaskQueue(Protocol):
    """Deferred HTTP task port (Cloud Tasks-equivalent).

    Both adapters divide ``delay_seconds`` by ``settings.time_scale`` (the
    Scenario Lab acceleration): the local one before sleeping, the Cloud Tasks
    one when computing ``schedule_time``. Returns an adapter-specific task id.
    """

    async def enqueue(
        self,
        queue: str,
        target_url: str,
        payload: dict,
        delay_seconds: float,
        headers: dict[str, str],
        task_name: str | None = None,
    ) -> str: ...


class Clock(Protocol):
    """Time source returning a timezone-aware UTC ``datetime``."""

    def now(self) -> datetime: ...


@dataclass
class Platform:
    """Bundle of the selected adapters plus the settings that selected them."""

    settings: Settings
    store: DocumentStore
    bus: EventBus
    tasks: TaskQueue
    clock: Clock


def __getattr__(name: str) -> Any:
    # Lazy re-export so ``from margvia_platform.ports import build_platform``
    # works without creating an import cycle with the factory module.
    if name == "build_platform":
        from .factory import build_platform

        return build_platform
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
