"""Firestore document store adapter.

All ``google.cloud`` imports are lazy: they happen inside the constructor
(only when no client is injected) or inside methods that need library
helpers, so importing this module never pulls Google Cloud libraries.

``_version`` optimistic concurrency is enforced with a read-check-write
sequence inside native Firestore transactions. The client library honors
``FIRESTORE_EMULATOR_HOST`` natively; when it is set and no project is
configured, a stable local project id is used.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, TypeVar

from ..ports import FILTER_OPS, Clock, VersionConflictError
from ..settings import Settings

T = TypeVar("T")

_EMULATOR_DEFAULT_PROJECT = "margvia-local"

#: Firestore's hard limit on operations in a single write batch.
_CLEAR_BATCH = 500

_ASCENDING = "ASCENDING"
_DESCENDING = "DESCENDING"


class FirestoreDocumentStore:
    """DocumentStore port backed by ``google.cloud.firestore.AsyncClient``.

    ``client`` and ``transaction_runner`` are injectable for unit tests.
    ``transaction_runner`` receives an async function taking the native
    transaction object and must run it transactionally; the default runner
    wraps the function with ``google.cloud.firestore.async_transactional``.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        client: Any | None = None,
        transaction_runner: Callable[[Callable[[Any], Awaitable[Any]]], Awaitable[Any]]
        | None = None,
        clock: Clock | None = None,
    ) -> None:
        if client is None:
            from google.cloud import firestore  # lazy: GCP mode only

            project = settings.google_cloud_project
            if project is None and os.environ.get("FIRESTORE_EMULATOR_HOST"):
                project = _EMULATOR_DEFAULT_PROJECT
            client = firestore.AsyncClient(project=project)
        self._client = client
        self._transaction_runner = transaction_runner
        self._store_id = settings.store_id
        if clock is None:
            from ..local.clock import SystemClock

            clock = SystemClock()
        self._clock: Clock = clock

    # -- helpers ---------------------------------------------------------

    def _ref(self, collection: str, doc_id: str) -> Any:
        return self._client.collection(collection).document(doc_id)

    def _now_iso(self) -> str:
        return self._clock.now().isoformat()

    async def _run_native(self, fn: Callable[[Any], Awaitable[T]]) -> T:
        """Run ``fn(transaction)`` inside a native Firestore transaction."""
        if self._transaction_runner is not None:
            return await self._transaction_runner(fn)
        from google.cloud.firestore import async_transactional  # lazy: GCP mode only

        transaction = self._client.transaction()
        return await async_transactional(fn)(transaction)

    @staticmethod
    async def _read_in_txn(ref: Any, transaction: Any) -> dict | None:
        snapshot = await ref.get(transaction=transaction)
        return snapshot.to_dict() if snapshot.exists else None

    @staticmethod
    def _check_version(
        collection: str, doc_id: str, current: dict | None, expected_version: int | None
    ) -> int:
        current_version = int(current.get("_version", 0)) if current is not None else 0
        if expected_version is not None and current_version != expected_version:
            raise VersionConflictError(
                f"{collection}/{doc_id}: expected version {expected_version}, "
                f"found {current_version}"
            )
        return current_version

    # -- DocumentStore port ----------------------------------------------

    async def get(self, collection: str, doc_id: str) -> dict | None:
        snapshot = await self._ref(collection, doc_id).get()
        return snapshot.to_dict() if snapshot.exists else None

    async def put(
        self, collection: str, doc_id: str, data: dict, *, expected_version: int | None = None
    ) -> int:
        ref = self._ref(collection, doc_id)

        async def _txn_put(transaction: Any) -> int:
            current = await self._read_in_txn(ref, transaction)
            current_version = self._check_version(collection, doc_id, current, expected_version)
            new_version = current_version + 1
            doc = {**data, "_version": new_version, "_updated_at": self._now_iso()}
            transaction.set(ref, doc)
            return new_version

        return await self._run_native(_txn_put)

    async def patch(
        self, collection: str, doc_id: str, fields: dict, *, expected_version: int | None = None
    ) -> int:
        ref = self._ref(collection, doc_id)

        async def _txn_patch(transaction: Any) -> int:
            current = await self._read_in_txn(ref, transaction)
            if current is None:
                raise KeyError(f"{collection}/{doc_id} does not exist")
            current_version = self._check_version(collection, doc_id, current, expected_version)
            new_version = current_version + 1
            doc = {**current, **fields, "_version": new_version, "_updated_at": self._now_iso()}
            transaction.set(ref, doc)
            return new_version

        return await self._run_native(_txn_patch)

    async def query(
        self,
        collection: str,
        filters: Sequence[tuple[str, str, Any]] = (),
        *,
        order_by: str | None = None,
        descending: bool = False,
        limit: int | None = None,
    ) -> list[dict]:
        query: Any = self._client.collection(collection)
        if filters:
            from google.cloud.firestore_v1.base_query import FieldFilter  # lazy

            for field, op, value in filters:
                if op not in FILTER_OPS:
                    raise ValueError(f"unsupported filter operator: {op!r}")
                query = query.where(filter=FieldFilter(field, op, value))
        if order_by is not None:
            direction = _DESCENDING if descending else _ASCENDING
            query = query.order_by(order_by, direction=direction)
        if limit is not None:
            query = query.limit(limit)
        return [snapshot.to_dict() async for snapshot in query.stream()]

    async def run_transaction(self, fn: Callable[[Any], Awaitable[T]]) -> T:
        async def _native(transaction: Any) -> T:
            txn = _FirestoreTxn(self, transaction)
            result = await fn(txn)
            txn.flush()
            return result

        return await self._run_native(_native)


    async def clear(self) -> None:
        """Delete every document belonging to this store (Scenario Lab reset).

        A Firestore database is not a per-process dict, and this runs behind a
        public route, so the delete is bounded twice over.

        The collections come from the database itself rather than a list in
        this file: a hardcoded list drifts the moment someone adds a collection
        and leaves a half-reset world that looks seeded but is not -- the worst
        failure mode for a demo, because nothing errors. Within each collection
        only documents carrying this store's ``store_id`` are touched; that is
        also the complete set, because every Margvia document carries one (the
        port's invariant, pinned by
        ``tests/test_store_id_invariant.py``).

        Deletes go in batches of ``_CLEAR_BATCH`` (Firestore's write-batch
        limit) and re-query instead of paginating: the documents just deleted
        are gone, so the same limited query walks each collection down to empty
        without a cursor that the deletes would invalidate.
        """
        from google.cloud.firestore_v1.base_query import FieldFilter  # lazy: GCP mode only

        async for collection in self._client.collections():
            while True:
                query = collection.where(
                    filter=FieldFilter("store_id", "==", self._store_id)
                ).limit(_CLEAR_BATCH)
                snapshots = [snapshot async for snapshot in query.stream()]
                if not snapshots:
                    break
                batch = self._client.batch()
                for snapshot in snapshots:
                    batch.delete(snapshot.reference)
                await batch.commit()
                if len(snapshots) < _CLEAR_BATCH:
                    break

class _FirestoreTxn:
    """Txn port bound to a native Firestore transaction.

    Keeps a local write buffer so reads observe the transaction's own writes.
    Native writes are flushed only after the callback completes because
    Firestore requires every read to happen before the first write.
    """

    def __init__(self, store: FirestoreDocumentStore, transaction: Any) -> None:
        self._store = store
        self._transaction = transaction
        self._buffer: dict[tuple[str, str], dict] = {}
        self._reads: dict[tuple[str, str], dict | None] = {}

    async def _read(self, collection: str, doc_id: str) -> dict | None:
        key = (collection, doc_id)
        if key in self._buffer:
            return dict(self._buffer[key])
        if key in self._reads:
            cached = self._reads[key]
            return dict(cached) if cached is not None else None
        ref = self._store._ref(collection, doc_id)
        value = await FirestoreDocumentStore._read_in_txn(ref, self._transaction)
        self._reads[key] = dict(value) if value is not None else None
        return dict(value) if value is not None else None

    async def get(self, collection: str, doc_id: str) -> dict | None:
        return await self._read(collection, doc_id)

    def flush(self) -> None:
        for (collection, doc_id), doc in self._buffer.items():
            self._transaction.set(self._store._ref(collection, doc_id), doc)

    async def put(
        self, collection: str, doc_id: str, data: dict, *, expected_version: int | None = None
    ) -> int:
        current = await self._read(collection, doc_id)
        current_version = FirestoreDocumentStore._check_version(
            collection, doc_id, current, expected_version
        )
        new_version = current_version + 1
        doc = {**data, "_version": new_version, "_updated_at": self._store._now_iso()}
        self._buffer[(collection, doc_id)] = doc
        return new_version

    async def patch(
        self, collection: str, doc_id: str, fields: dict, *, expected_version: int | None = None
    ) -> int:
        current = await self._read(collection, doc_id)
        if current is None:
            raise KeyError(f"{collection}/{doc_id} does not exist")
        current_version = FirestoreDocumentStore._check_version(
            collection, doc_id, current, expected_version
        )
        new_version = current_version + 1
        doc = {**current, **fields, "_version": new_version, "_updated_at": self._store._now_iso()}
        self._buffer[(collection, doc_id)] = doc
        return new_version
