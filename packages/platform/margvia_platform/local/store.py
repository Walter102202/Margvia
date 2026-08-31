"""In-memory document store adapter (Firestore-equivalent for local mode)."""

from __future__ import annotations

import asyncio
import copy
from collections import defaultdict
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, TypeVar

from ..ports import FILTER_OPS, Clock, VersionConflictError
from .clock import SystemClock

T = TypeVar("T")

_MISSING = object()


def _resolve_field(doc: dict, field: str) -> Any:
    """Resolve a (possibly dotted) field path; returns ``_MISSING`` when absent."""
    current: Any = doc
    for part in field.split("."):
        if not isinstance(current, dict) or part not in current:
            return _MISSING
        current = current[part]
    return current


def _matches(doc: dict, field: str, op: str, value: Any) -> bool:
    if op not in FILTER_OPS:
        raise ValueError(f"unsupported filter operator: {op!r}")
    actual = _resolve_field(doc, field)
    if actual is _MISSING:
        # Firestore semantics: documents missing the field never match.
        return False
    match op:
        case "==":
            return bool(actual == value)
        case "!=":
            return bool(actual != value)
        case "<":
            return bool(actual < value)
        case "<=":
            return bool(actual <= value)
        case ">":
            return bool(actual > value)
        case ">=":
            return bool(actual >= value)
        case "in":
            return actual in value
        case "array_contains":
            return isinstance(actual, list) and value in actual
    raise ValueError(f"unsupported filter operator: {op!r}")  # pragma: no cover


class InMemoryDocumentStore:
    """Per-collection dict store with optimistic concurrency.

    ``_version`` starts at 1 on the first write of a document and increments
    on every subsequent write; ``_updated_at`` is set to the clock's ISO-8601
    UTC timestamp. ``expected_version`` mismatches raise
    :class:`VersionConflictError` (a missing document counts as version 0).
    Transactions serialize on a global asyncio lock and buffer writes that
    are committed atomically, or discarded when the function raises.
    """

    def __init__(self, clock: Clock | None = None) -> None:
        self._collections: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
        self._txn_lock = asyncio.Lock()
        self._clock: Clock = clock or SystemClock()

    # -- helpers ---------------------------------------------------------

    def _current(self, collection: str, doc_id: str) -> dict | None:
        return self._collections[collection].get(doc_id)

    def _check_version(
        self, collection: str, doc_id: str, current: dict | None, expected_version: int | None
    ) -> int:
        current_version = int(current["_version"]) if current is not None else 0
        if expected_version is not None and current_version != expected_version:
            raise VersionConflictError(
                f"{collection}/{doc_id}: expected version {expected_version}, "
                f"found {current_version}"
            )
        return current_version

    def _build_doc(self, data: dict, new_version: int) -> dict:
        doc = copy.deepcopy(data)
        doc["_version"] = new_version
        doc["_updated_at"] = self._clock.now().isoformat()
        return doc

    async def clear(self) -> None:
        """Remove every document from every collection (Scenario Lab reset).

        Async only to match the port: the Firestore adapter has to delete over
        the network, and one signature for both keeps the call site identical
        in local and GCP mode.
        """
        self._collections.clear()

    # -- DocumentStore port ----------------------------------------------

    async def get(self, collection: str, doc_id: str) -> dict | None:
        doc = self._current(collection, doc_id)
        return copy.deepcopy(doc) if doc is not None else None

    async def put(
        self, collection: str, doc_id: str, data: dict, *, expected_version: int | None = None
    ) -> int:
        current = self._current(collection, doc_id)
        current_version = self._check_version(collection, doc_id, current, expected_version)
        new_version = current_version + 1
        self._collections[collection][doc_id] = self._build_doc(data, new_version)
        return new_version

    async def patch(
        self, collection: str, doc_id: str, fields: dict, *, expected_version: int | None = None
    ) -> int:
        current = self._current(collection, doc_id)
        if current is None:
            raise KeyError(f"{collection}/{doc_id} does not exist")
        current_version = self._check_version(collection, doc_id, current, expected_version)
        new_version = current_version + 1
        merged = {**current, **fields}
        self._collections[collection][doc_id] = self._build_doc(merged, new_version)
        return new_version

    async def query(
        self,
        collection: str,
        filters: Sequence[tuple[str, str, Any]] = (),
        *,
        order_by: str | None = None,
        descending: bool = False,
        limit: int | None = None,
    ) -> list[dict]:
        docs = [copy.deepcopy(doc) for doc in self._collections[collection].values()]
        for field, op, value in filters:
            docs = [doc for doc in docs if _matches(doc, field, op, value)]
        if order_by is not None:
            # Firestore semantics: documents missing the order-by field are excluded.
            docs = [doc for doc in docs if _resolve_field(doc, order_by) is not _MISSING]
            docs.sort(key=lambda doc: _resolve_field(doc, order_by), reverse=descending)
        if limit is not None:
            docs = docs[:limit]
        return docs

    async def run_transaction(self, fn: Callable[[Any], Awaitable[T]]) -> T:
        async with self._txn_lock:
            txn = _MemoryTxn(self)
            result = await fn(txn)  # an exception discards the buffer (rollback)
            txn.commit()
            return result


class _MemoryTxn:
    """Buffered transactional view over an :class:`InMemoryDocumentStore`."""

    def __init__(self, store: InMemoryDocumentStore) -> None:
        self._store = store
        self._buffer: dict[tuple[str, str], dict] = {}

    def _read(self, collection: str, doc_id: str) -> dict | None:
        key = (collection, doc_id)
        if key in self._buffer:
            return self._buffer[key]
        return self._store._current(collection, doc_id)

    async def get(self, collection: str, doc_id: str) -> dict | None:
        doc = self._read(collection, doc_id)
        return copy.deepcopy(doc) if doc is not None else None

    async def put(
        self, collection: str, doc_id: str, data: dict, *, expected_version: int | None = None
    ) -> int:
        current = self._read(collection, doc_id)
        current_version = self._store._check_version(
            collection, doc_id, current, expected_version
        )
        new_version = current_version + 1
        self._buffer[(collection, doc_id)] = self._store._build_doc(data, new_version)
        return new_version

    async def patch(
        self, collection: str, doc_id: str, fields: dict, *, expected_version: int | None = None
    ) -> int:
        current = self._read(collection, doc_id)
        if current is None:
            raise KeyError(f"{collection}/{doc_id} does not exist")
        current_version = self._store._check_version(
            collection, doc_id, current, expected_version
        )
        new_version = current_version + 1
        merged = {**current, **fields}
        self._buffer[(collection, doc_id)] = self._store._build_doc(merged, new_version)
        return new_version

    def commit(self) -> None:
        for (collection, doc_id), doc in self._buffer.items():
            self._store._collections[collection][doc_id] = doc
        self._buffer.clear()
