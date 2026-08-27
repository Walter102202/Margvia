"""High-value transaction and response boundaries for storefront purchases."""

from __future__ import annotations

import asyncio
import copy
import json
from typing import Any

import pytest
from margvia_commerce.domain.event_service import EventService
from margvia_commerce.domain.storefront_purchase_service import (
    StorefrontPurchaseIn,
    StorefrontPurchaseService,
)
from margvia_platform.gcp.firestore_store import FirestoreDocumentStore
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.ports import Platform, Txn

from .conftest import RecordingBus, RecordingTaskQueue, seed_commerce

PURCHASE_ID = "9664b9e4-2a85-4c66-a1eb-3427146b0564"
ORDER_ID = "ord_9e6ccf7cb616"
EVENT_ID = "evt_9e6ccf7cb616"


class FailEventWriteTxn:
    """Delegate every operation except the purchase transaction's final event write."""

    def __init__(self, delegate: Txn) -> None:
        self._delegate = delegate

    async def get(self, collection: str, doc_id: str) -> dict | None:
        return await self._delegate.get(collection, doc_id)

    async def put(
        self,
        collection: str,
        doc_id: str,
        data: dict,
        *,
        expected_version: int | None = None,
    ) -> int:
        if collection == "events":
            raise RuntimeError("injected event write failure")
        return await self._delegate.put(
            collection,
            doc_id,
            data,
            expected_version=expected_version,
        )

    async def patch(
        self,
        collection: str,
        doc_id: str,
        fields: dict,
        *,
        expected_version: int | None = None,
    ) -> int:
        return await self._delegate.patch(
            collection,
            doc_id,
            fields,
            expected_version=expected_version,
        )


class FailEventWriteStore(InMemoryDocumentStore):
    async def run_transaction(self, fn):
        async def wrapped(txn: Txn):
            return await fn(FailEventWriteTxn(txn))

        return await super().run_transaction(wrapped)


class BlockingBus:
    """Hold publication open so the ASGI response ordering is observable."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.published: list[tuple[str, dict, dict[str, str]]] = []

    async def publish(
        self,
        topic: str,
        payload: dict,
        attributes: dict[str, str],
    ) -> None:
        self.published.append((topic, payload, dict(attributes)))
        self.started.set()
        await self.release.wait()


class StrictSnapshot:
    def __init__(self, data: dict | None) -> None:
        self._data = data

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> dict | None:
        return copy.deepcopy(self._data)


class StrictDocumentRef:
    def __init__(self, client: StrictFirestoreClient, collection: str, doc_id: str) -> None:
        self._client = client
        self.collection_id = collection
        self.id = doc_id

    async def get(self, transaction: Any = None) -> StrictSnapshot:
        if transaction is not None and transaction.wrote:
            raise RuntimeError("Firestore transactions require all reads before writes")
        data = self._client.data.get(self.collection_id, {}).get(self.id)
        return StrictSnapshot(copy.deepcopy(data) if data is not None else None)


class StrictCollection:
    def __init__(self, client: StrictFirestoreClient, name: str) -> None:
        self._client = client
        self._name = name

    def document(self, doc_id: str) -> StrictDocumentRef:
        return StrictDocumentRef(self._client, self._name, doc_id)


class StrictFirestoreClient:
    def __init__(self) -> None:
        self.data: dict[str, dict[str, dict]] = {}

    def collection(self, name: str) -> StrictCollection:
        return StrictCollection(self, name)


class StrictNativeTransaction:
    def __init__(self) -> None:
        self.writes: list[tuple[StrictDocumentRef, dict]] = []
        self.wrote = False

    def set(self, ref: StrictDocumentRef, doc: dict) -> None:
        self.wrote = True
        self.writes.append((ref, copy.deepcopy(doc)))


def strict_runner(client: StrictFirestoreClient):
    async def runner(fn):
        transaction = StrictNativeTransaction()
        result = await fn(transaction)
        for ref, doc in transaction.writes:
            client.data.setdefault(ref.collection_id, {})[ref.id] = doc
        return result

    return runner


class PurchaseFirestoreStore(FirestoreDocumentStore):
    async def query(self, collection: str, *args, **kwargs) -> list[dict]:
        assert collection == "scenario_runs"
        return []


async def test_purchase_rolls_back_order_and_inventory_when_event_write_fails(
    platform,
) -> None:
    store = FailEventWriteStore(clock=platform.clock)
    bus = RecordingBus()
    failed_platform = Platform(
        settings=platform.settings,
        store=store,
        bus=bus,
        tasks=RecordingTaskQueue(),
        clock=platform.clock,
    )
    await seed_commerce(store)
    inventory_before = await store.get("inventory", "SKU-2")
    events = EventService(failed_platform, "boundary-tests")
    purchases = StorefrontPurchaseService(failed_platform, events)

    with pytest.raises(RuntimeError, match="injected event write failure"):
        await purchases.purchase(
            StorefrontPurchaseIn(
                purchase_id=PURCHASE_ID,
                product_id="p_soap",
                quantity=2,
            )
        )

    assert await store.get("orders", ORDER_ID) is None
    assert await store.get("events", EVENT_ID) is None
    assert await store.get("inventory", "SKU-2") == inventory_before
    assert bus.published == []


async def test_purchase_response_is_sent_before_blocked_background_dispatch(
    app,
    platform,
) -> None:
    await seed_commerce(platform.store)
    bus = BlockingBus()
    platform.bus = bus
    body = json.dumps(
        {
            "purchase_id": PURCHASE_ID,
            "product_id": "p_soap",
            "quantity": 2,
        }
    ).encode()
    scope: dict[str, Any] = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/storefront/purchases",
        "raw_path": b"/v1/storefront/purchases",
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"commerce"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ],
        "client": ("127.0.0.1", 50000),
        "server": ("commerce", 80),
    }
    request_delivered = False
    messages: list[dict[str, Any]] = []
    body_sent = asyncio.Event()

    async def receive() -> dict[str, Any]:
        nonlocal request_delivered
        if not request_delivered:
            request_delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            body_sent.set()

    request_task = asyncio.create_task(app(scope, receive, send))
    try:
        await asyncio.wait_for(body_sent.wait(), timeout=2.0)
        await asyncio.wait_for(bus.started.wait(), timeout=2.0)
        assert request_task.done() is False
        start = next(message for message in messages if message["type"] == "http.response.start")
        response_body = b"".join(
            message.get("body", b"")
            for message in messages
            if message["type"] == "http.response.body"
        )
        assert start["status"] == 201
        assert json.loads(response_body)["event_id"] == EVENT_ID
    finally:
        bus.release.set()
        await request_task

    assert len(bus.published) == 1


async def test_purchase_transaction_obeys_strict_firestore_read_before_write(
    platform,
) -> None:
    firestore_client = StrictFirestoreClient()
    store = PurchaseFirestoreStore(
        platform.settings,
        client=firestore_client,
        transaction_runner=strict_runner(firestore_client),
        clock=platform.clock,
    )
    bus = RecordingBus()
    firestore_platform = Platform(
        settings=platform.settings,
        store=store,
        bus=bus,
        tasks=RecordingTaskQueue(),
        clock=platform.clock,
    )
    await seed_commerce(store)
    events = EventService(firestore_platform, "boundary-tests")
    purchases = StorefrontPurchaseService(firestore_platform, events)

    prepared = await purchases.purchase(
        StorefrontPurchaseIn(
            purchase_id=PURCHASE_ID,
            product_id="p_soap",
            quantity=2,
        )
    )
    await purchases.dispatch(prepared.event, prepared.publish_attributes)

    assert prepared.result.order_id == ORDER_ID
    assert prepared.result.available_after == 78
    assert firestore_client.data["orders"][ORDER_ID]["items"][0]["quantity"] == 2
    assert firestore_client.data["inventory"]["SKU-2"]["on_hand"] == 78
    assert firestore_client.data["events"][EVENT_ID]["root_trigger_id"] == EVENT_ID
    assert len(bus.published) == 1
