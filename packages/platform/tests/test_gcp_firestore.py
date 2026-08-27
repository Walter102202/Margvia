"""Unit tests for the Firestore adapter using fake clients (no network)."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from margvia_platform import Settings, VersionConflictError
from margvia_platform.gcp.firestore_store import FirestoreDocumentStore


class FakeSnapshot:
    def __init__(self, data: dict | None) -> None:
        self._data = data

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> dict | None:
        return copy.deepcopy(self._data) if self._data is not None else None


class FakeDocumentRef:
    def __init__(self, db: FakeFirestoreClient, collection: str, doc_id: str) -> None:
        self._db = db
        self.collection_id = collection
        self.id = doc_id

    async def get(self, transaction: Any = None) -> FakeSnapshot:
        if transaction is not None and transaction.wrote:
            raise RuntimeError("Firestore transactions require all reads before writes")
        data = self._db.data.get(self.collection_id, {}).get(self.id)
        return FakeSnapshot(copy.deepcopy(data) if data is not None else None)


class FakeQuery:
    """Records query construction and streams the collection's documents."""

    def __init__(self, db: FakeFirestoreClient, collection: str) -> None:
        self._db = db
        self._collection = collection
        self.filters: list[Any] = []
        self.order: tuple[str, str] | None = None
        self.limit_n: int | None = None

    def where(self, filter: Any = None) -> FakeQuery:  # noqa: A002 - firestore kwarg name
        self.filters.append(filter)
        return self

    def order_by(self, field: str, direction: str = "ASCENDING") -> FakeQuery:
        self.order = (field, direction)
        return self

    def limit(self, n: int) -> FakeQuery:
        self.limit_n = n
        return self

    def stream(self):
        docs = list(self._db.data.get(self._collection, {}).values())
        if self.limit_n is not None:
            docs = docs[: self.limit_n]

        async def _gen():
            for doc in docs:
                yield FakeSnapshot(copy.deepcopy(doc))

        return _gen()


class FakeCollection(FakeQuery):
    def document(self, doc_id: str) -> FakeDocumentRef:
        return FakeDocumentRef(self._db, self._collection, doc_id)


class FakeTransaction:
    def __init__(self) -> None:
        self.writes: list[tuple[str, FakeDocumentRef, dict]] = []
        self.wrote = False

    def set(self, ref: FakeDocumentRef, doc: dict) -> None:
        self.wrote = True
        self.writes.append(("set", ref, copy.deepcopy(doc)))

    def update(self, ref: FakeDocumentRef, fields: dict) -> None:
        self.wrote = True
        self.writes.append(("update", ref, copy.deepcopy(fields)))


class FakeFirestoreClient:
    def __init__(self) -> None:
        self.data: dict[str, dict[str, dict]] = {}
        self.queries: list[FakeCollection] = []

    def collection(self, name: str) -> FakeCollection:
        query = FakeCollection(self, name)
        self.queries.append(query)
        return query


def make_runner(client: FakeFirestoreClient):
    """Fake native-transaction runner: commits buffered writes on success only."""

    async def runner(fn):
        transaction = FakeTransaction()
        result = await fn(transaction)  # exceptions propagate; nothing committed
        for op, ref, payload in transaction.writes:
            collection = client.data.setdefault(ref.collection_id, {})
            if op == "set":
                collection[ref.id] = payload
            else:
                collection.setdefault(ref.id, {}).update(payload)
        return result

    return runner


@pytest.fixture
def fake_client() -> FakeFirestoreClient:
    return FakeFirestoreClient()


@pytest.fixture
def store(fake_client, settings, fixed_clock) -> FirestoreDocumentStore:
    return FirestoreDocumentStore(
        settings,
        client=fake_client,
        transaction_runner=make_runner(fake_client),
        clock=fixed_clock,
    )


async def test_put_new_document_version_1(store, fake_client, fixed_clock):
    version = await store.put("products", "p1", {"store_id": "demo_store", "name": "Soap"})
    assert version == 1
    stored = fake_client.data["products"]["p1"]
    assert stored["_version"] == 1
    assert stored["_updated_at"] == fixed_clock.at.isoformat()
    assert stored["name"] == "Soap"


async def test_put_increments_version(store, fake_client):
    await store.put("products", "p1", {"name": "a"})
    assert await store.put("products", "p1", {"name": "b"}) == 2
    assert fake_client.data["products"]["p1"]["_version"] == 2


async def test_put_expected_version_mismatch_raises_without_write(store, fake_client):
    await store.put("products", "p1", {"name": "a"})
    with pytest.raises(VersionConflictError):
        await store.put("products", "p1", {"name": "b"}, expected_version=9)
    assert fake_client.data["products"]["p1"]["name"] == "a"
    assert fake_client.data["products"]["p1"]["_version"] == 1


async def test_patch_merges_and_bumps_version(store, fake_client):
    await store.put("products", "p1", {"name": "a", "price": 10})
    assert await store.patch("products", "p1", {"price": 12}, expected_version=1) == 2
    stored = fake_client.data["products"]["p1"]
    assert stored["name"] == "a"
    assert stored["price"] == 12
    assert stored["_version"] == 2


async def test_patch_missing_raises_keyerror(store):
    with pytest.raises(KeyError):
        await store.patch("products", "ghost", {"price": 1})


async def test_get_roundtrip_and_missing(store):
    assert await store.get("products", "nope") is None
    await store.put("products", "p1", {"name": "a"})
    doc = await store.get("products", "p1")
    assert doc["name"] == "a"
    assert doc["_version"] == 1


async def test_query_translates_filters_order_and_limit(store, fake_client):
    from google.cloud.firestore_v1.base_query import FieldFilter

    await store.put("orders", "o1", {"total": 10})
    results = await store.query(
        "orders",
        [("store_id", "==", "demo_store"), ("total", ">=", 5)],
        order_by="total",
        descending=True,
        limit=7,
    )
    assert [doc["total"] for doc in results] == [10]
    query = fake_client.queries[-1]
    assert len(query.filters) == 2
    assert all(isinstance(f, FieldFilter) for f in query.filters)
    first, second = query.filters
    assert (first.field_path, first.op_string, first.value) == ("store_id", "==", "demo_store")
    assert (second.field_path, second.op_string, second.value) == ("total", ">=", 5)
    assert query.order == ("total", "DESCENDING")
    assert query.limit_n == 7


async def test_query_default_direction_ascending(store, fake_client):
    await store.query("orders", order_by="occurred_at")
    assert fake_client.queries[-1].order == ("occurred_at", "ASCENDING")


async def test_query_unsupported_operator_raises(store):
    with pytest.raises(ValueError, match="unsupported filter operator"):
        await store.query("orders", [("total", "like", 1)])


async def test_run_transaction_commits(store, fake_client):
    await store.put("inventory", "sku1", {"on_hand": 10})

    async def txn_fn(txn):
        doc = await txn.get("inventory", "sku1")
        return await txn.put("inventory", "sku1", {"on_hand": doc["on_hand"] - 4})

    assert await store.run_transaction(txn_fn) == 2
    assert fake_client.data["inventory"]["sku1"]["on_hand"] == 6
    assert fake_client.data["inventory"]["sku1"]["_version"] == 2


async def test_run_transaction_rollback_on_exception(store, fake_client):
    await store.put("inventory", "sku1", {"on_hand": 10})

    async def txn_fn(txn):
        await txn.put("inventory", "sku1", {"on_hand": 0})
        raise RuntimeError("abort")

    with pytest.raises(RuntimeError, match="abort"):
        await store.run_transaction(txn_fn)
    assert fake_client.data["inventory"]["sku1"]["on_hand"] == 10


async def test_run_transaction_reads_own_writes_and_patch(store, fake_client):
    async def txn_fn(txn):
        await txn.put("goals", "g1", {"status": "draft", "budget": 100})
        doc = await txn.get("goals", "g1")
        assert doc["status"] == "draft"
        return await txn.patch("goals", "g1", {"status": "active"}, expected_version=1)

    assert await store.run_transaction(txn_fn) == 2
    stored = fake_client.data["goals"]["g1"]
    assert stored["status"] == "active"
    assert stored["budget"] == 100


async def test_run_transaction_reuses_explicit_reads_after_first_write(store, fake_client):
    await store.put("inventory", "sku1", {"on_hand": 10})

    async def txn_fn(txn):
        inventory = await txn.get("inventory", "sku1")
        assert await txn.get("orders", "ord_1") is None
        assert await txn.get("events", "evt_1") is None

        await txn.put("orders", "ord_1", {"sku": "sku1"}, expected_version=0)
        await txn.patch(
            "inventory",
            "sku1",
            {"on_hand": 8},
            expected_version=inventory["_version"],
        )
        return await txn.put(
            "events",
            "evt_1",
            {"event_type": "order.created"},
            expected_version=0,
        )

    assert await store.run_transaction(txn_fn) == 1
    assert fake_client.data["orders"]["ord_1"]["sku"] == "sku1"
    assert fake_client.data["inventory"]["sku1"]["on_hand"] == 8
    assert fake_client.data["events"]["evt_1"]["event_type"] == "order.created"


async def test_txn_expected_version_conflict(store, fake_client):
    await store.put("goals", "g1", {"status": "draft"})

    async def txn_fn(txn):
        await txn.put("goals", "g1", {"status": "active"}, expected_version=5)

    with pytest.raises(VersionConflictError):
        await store.run_transaction(txn_fn)
    assert fake_client.data["goals"]["g1"]["status"] == "draft"


def test_emulator_host_defaults_project(monkeypatch):
    """With FIRESTORE_EMULATOR_HOST set the real client builds without credentials."""
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "localhost:8681")
    settings = Settings(_env_file=None, google_cloud_project=None)
    store = FirestoreDocumentStore(settings)
    assert store._client.project == "margvia-local"


def test_explicit_project_wins_over_emulator_default(monkeypatch):
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "localhost:8681")
    settings = Settings(_env_file=None, google_cloud_project="margvia-demo")
    store = FirestoreDocumentStore(settings)
    assert store._client.project == "margvia-demo"
