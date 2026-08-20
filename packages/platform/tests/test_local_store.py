"""Tests for the in-memory document store adapter."""

import asyncio

import pytest
from margvia_platform import VersionConflictError
from margvia_platform.local.store import InMemoryDocumentStore

from .conftest import FixedClock


@pytest.fixture
def store(fixed_clock: FixedClock) -> InMemoryDocumentStore:
    return InMemoryDocumentStore(clock=fixed_clock)


# -- versioning ------------------------------------------------------------


async def test_first_write_gets_version_1(store):
    version = await store.put("products", "p1", {"store_id": "demo_store", "name": "Shampoo"})
    assert version == 1
    doc = await store.get("products", "p1")
    assert doc["_version"] == 1
    assert doc["name"] == "Shampoo"


async def test_version_increments_on_every_write(store):
    assert await store.put("products", "p1", {"name": "a"}) == 1
    assert await store.put("products", "p1", {"name": "b"}) == 2
    assert await store.patch("products", "p1", {"name": "c"}) == 3
    doc = await store.get("products", "p1")
    assert doc["_version"] == 3
    assert doc["name"] == "c"


async def test_updated_at_is_iso_utc(store, fixed_clock):
    await store.put("products", "p1", {"name": "a"})
    doc = await store.get("products", "p1")
    assert doc["_updated_at"] == fixed_clock.at.isoformat()
    assert doc["_updated_at"].endswith("+00:00")


async def test_expected_version_match_succeeds(store):
    await store.put("products", "p1", {"name": "a"})
    assert await store.put("products", "p1", {"name": "b"}, expected_version=1) == 2


async def test_expected_version_mismatch_raises_and_preserves_state(store):
    await store.put("products", "p1", {"name": "a"})
    with pytest.raises(VersionConflictError):
        await store.put("products", "p1", {"name": "hacked"}, expected_version=7)
    doc = await store.get("products", "p1")
    assert doc["name"] == "a"
    assert doc["_version"] == 1


async def test_expected_version_zero_means_must_not_exist(store):
    assert await store.put("products", "new", {"name": "n"}, expected_version=0) == 1
    with pytest.raises(VersionConflictError):
        await store.put("products", "new", {"name": "again"}, expected_version=0)


async def test_expected_version_on_missing_doc_raises(store):
    with pytest.raises(VersionConflictError):
        await store.put("products", "ghost", {"name": "x"}, expected_version=3)


# -- get / patch ------------------------------------------------------------


async def test_get_missing_returns_none(store):
    assert await store.get("products", "nope") is None


async def test_get_returns_copy(store):
    await store.put("products", "p1", {"tags": ["a"]})
    doc = await store.get("products", "p1")
    doc["tags"].append("mutated")
    assert (await store.get("products", "p1"))["tags"] == ["a"]


async def test_patch_merges_fields(store):
    await store.put("products", "p1", {"name": "a", "price": 10})
    await store.patch("products", "p1", {"price": 12})
    doc = await store.get("products", "p1")
    assert doc["name"] == "a"
    assert doc["price"] == 12
    assert doc["_version"] == 2


async def test_patch_missing_doc_raises_keyerror(store):
    with pytest.raises(KeyError):
        await store.patch("products", "ghost", {"price": 1})


async def test_patch_version_conflict(store):
    await store.put("products", "p1", {"price": 10})
    with pytest.raises(VersionConflictError):
        await store.patch("products", "p1", {"price": 99}, expected_version=5)


# -- query -------------------------------------------------------------------


@pytest.fixture
async def seeded(store):
    await store.put("orders", "o1", {"store_id": "s", "total": 10, "status": "paid", "skus": ["a"]})
    await store.put("orders", "o2", {"store_id": "s", "total": 25, "status": "paid", "skus": ["b"]})
    await store.put("orders", "o3", {"store_id": "s", "total": 40, "status": "open", "skus": ["a", "b"]})
    return store


async def test_query_eq(seeded):
    docs = await seeded.query("orders", [("status", "==", "paid")])
    assert {d["total"] for d in docs} == {10, 25}


async def test_query_neq(seeded):
    docs = await seeded.query("orders", [("status", "!=", "paid")])
    assert [d["total"] for d in docs] == [40]


async def test_query_comparisons(seeded):
    assert {d["total"] for d in await seeded.query("orders", [("total", "<", 25)])} == {10}
    assert {d["total"] for d in await seeded.query("orders", [("total", "<=", 25)])} == {10, 25}
    assert {d["total"] for d in await seeded.query("orders", [("total", ">", 25)])} == {40}
    assert {d["total"] for d in await seeded.query("orders", [("total", ">=", 25)])} == {25, 40}


async def test_query_in(seeded):
    docs = await seeded.query("orders", [("total", "in", [10, 40])])
    assert {d["total"] for d in docs} == {10, 40}


async def test_query_array_contains(seeded):
    docs = await seeded.query("orders", [("skus", "array_contains", "a")])
    assert {d["total"] for d in docs} == {10, 40}


async def test_query_combined_filters_order_limit(seeded):
    docs = await seeded.query(
        "orders",
        [("store_id", "==", "s")],
        order_by="total",
        descending=True,
        limit=2,
    )
    assert [d["total"] for d in docs] == [40, 25]


async def test_query_order_ascending(seeded):
    docs = await seeded.query("orders", order_by="total")
    assert [d["total"] for d in docs] == [10, 25, 40]


async def test_query_missing_field_never_matches(store):
    await store.put("orders", "o1", {"total": 10})
    await store.put("orders", "o2", {"other": 1})
    docs = await store.query("orders", [("total", ">=", 0)])
    assert len(docs) == 1


async def test_query_dotted_path(store):
    await store.put("incidents", "i1", {"evidence": {"severity": "high"}})
    await store.put("incidents", "i2", {"evidence": {"severity": "low"}})
    docs = await store.query("incidents", [("evidence.severity", "==", "high")])
    assert len(docs) == 1


async def test_query_unsupported_operator_raises(seeded):
    with pytest.raises(ValueError, match="unsupported filter operator"):
        await seeded.query("orders", [("total", "~=", 10)])


async def test_query_empty_collection(store):
    assert await store.query("nothing_here") == []


# -- transactions -------------------------------------------------------------


async def test_transaction_commits_buffered_writes(store):
    await store.put("inventory", "sku1", {"on_hand": 10})

    async def txn_fn(txn):
        doc = await txn.get("inventory", "sku1")
        return await txn.put("inventory", "sku1", {"on_hand": doc["on_hand"] - 3})

    version = await store.run_transaction(txn_fn)
    assert version == 2
    doc = await store.get("inventory", "sku1")
    assert doc["on_hand"] == 7
    assert doc["_version"] == 2


async def test_transaction_rollback_restores_state(store):
    await store.put("inventory", "sku1", {"on_hand": 10})

    async def txn_fn(txn):
        await txn.put("inventory", "sku1", {"on_hand": 0})
        await txn.put("inventory", "sku2", {"on_hand": 99})
        raise RuntimeError("business rule violated")

    with pytest.raises(RuntimeError, match="business rule violated"):
        await store.run_transaction(txn_fn)

    doc = await store.get("inventory", "sku1")
    assert doc["on_hand"] == 10
    assert doc["_version"] == 1
    assert await store.get("inventory", "sku2") is None


async def test_transaction_reads_its_own_writes(store):
    async def txn_fn(txn):
        await txn.put("counters", "c", {"n": 1})
        doc = await txn.get("counters", "c")
        assert doc["n"] == 1
        assert doc["_version"] == 1
        return await txn.put("counters", "c", {"n": doc["n"] + 1})

    assert await store.run_transaction(txn_fn) == 2
    assert (await store.get("counters", "c"))["n"] == 2


async def test_transaction_patch_and_version_check(store):
    await store.put("goals", "g1", {"status": "draft", "budget": 100})

    async def txn_fn(txn):
        return await txn.patch("goals", "g1", {"status": "active"}, expected_version=1)

    assert await store.run_transaction(txn_fn) == 2
    doc = await store.get("goals", "g1")
    assert doc["status"] == "active"
    assert doc["budget"] == 100


async def test_transaction_version_conflict_rolls_back(store):
    await store.put("goals", "g1", {"status": "draft"})

    async def txn_fn(txn):
        await txn.put("goals", "g2", {"status": "draft"})
        await txn.put("goals", "g1", {"status": "active"}, expected_version=99)

    with pytest.raises(VersionConflictError):
        await store.run_transaction(txn_fn)
    assert await store.get("goals", "g2") is None


async def test_concurrent_transactions_are_serialized(store):
    await store.put("counters", "c", {"n": 0})

    async def increment(txn):
        doc = await txn.get("counters", "c")
        await asyncio.sleep(0.01)  # force interleaving without the lock
        await txn.put("counters", "c", {"n": doc["n"] + 1})

    await asyncio.gather(
        store.run_transaction(increment),
        store.run_transaction(increment),
    )
    doc = await store.get("counters", "c")
    assert doc["n"] == 2
    assert doc["_version"] == 3
