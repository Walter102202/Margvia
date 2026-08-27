"""Delivery leases: one winner per at-least-once delivery."""

from datetime import timedelta

import pytest
from margvia_platform.leases import COMPLETED, FAILED, IN_PROGRESS, DeliveryLeases
from margvia_platform.local.store import InMemoryDocumentStore

from .conftest import FixedClock

COLLECTION = "deliveries"


@pytest.fixture
def clock(fixed_clock: FixedClock) -> FixedClock:
    return fixed_clock


@pytest.fixture
def leases(clock: FixedClock) -> DeliveryLeases:
    store = InMemoryDocumentStore(clock=clock)
    return DeliveryLeases(store, clock, COLLECTION, store_id="demo_store", lease_seconds=60)


async def test_the_first_delivery_wins_and_a_live_duplicate_is_deferred(leases):
    assert await leases.claim("k", {"phase": "x"}) is None
    standing = await leases.claim("k", {"phase": "x"})
    assert standing is not None
    assert standing["claim_status"] == IN_PROGRESS


async def test_a_late_duplicate_echoes_the_completed_result(leases):
    assert await leases.claim("k", {}) is None
    await leases.close("k", {"result": {"answer": 42}})
    standing = await leases.claim("k", {})
    assert standing["claim_status"] == COMPLETED
    assert standing["result"] == {"answer": 42}


async def test_a_failed_claim_is_taken_over_by_the_next_delivery(leases):
    assert await leases.claim("k", {}) is None
    await leases.fail("k")
    assert await leases.claim("k", {}) is None  # the retry wins


async def test_an_expired_claim_is_taken_over(leases, clock):
    assert await leases.claim("k", {}) is None
    clock.at += timedelta(seconds=61)
    assert await leases.claim("k", {}) is None


async def test_fail_never_raises_for_an_unknown_claim(leases):
    await leases.fail("never-claimed")


def test_failed_status_is_distinct_from_completed():
    assert FAILED != COMPLETED
