"""Storefront click through the deterministic gate and bounded fake-LLM workflow."""

from __future__ import annotations

import httpx
from margvia_agents.llm.fake import FakeGeminiLlm
from margvia_commerce.domain.scenario_engine import SeedLoader
from margvia_platform.local.bus import LocalEventBus
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.local.tasks import LocalTaskQueue
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings

from ._harness import (
    ANCHOR,
    GOAL_TEXT,
    INTERNAL_TOKEN,
    SEED_DATA_DIR,
    STORE_ID,
    FixedClock,
    RouterTransport,
    build_apps,
)

PRODUCT_ID = "prod_hair_oil"
SKU = "HAIR-OIL-100"
FIRST_PURCHASE_ID = "00000000-0000-4000-8000-000000000001"


class FailFirstPurchaseBus:
    """Fail only the first storefront delivery; every other topic delegates normally."""

    def __init__(self, delegate: LocalEventBus) -> None:
        self._delegate = delegate
        self.failed = False
        self.purchase_attempts = 0

    async def publish(
        self,
        topic: str,
        payload: dict,
        attributes: dict[str, str],
    ) -> None:
        context = payload.get("source_context") or {}
        if context.get("surface") == "product_detail":
            self.purchase_attempts += 1
            if not self.failed:
                self.failed = True
                raise RuntimeError("injected first storefront delivery failure")
        await self._delegate.publish(topic, payload, attributes)


def purchase_id(sequence: int) -> str:
    return f"00000000-0000-4000-8000-{sequence:012d}"


async def test_storefront_purchases_recover_then_cross_the_existing_agent_gate() -> None:
    settings = Settings(
        _env_file=None,
        mode="local",
        store="memory",
        bus="local",
        tasks="local",
        model_backend="litellm",
        telemetry="off",
        time_scale=1_000_000.0,
        store_id=STORE_ID,
        internal_token=INTERNAL_TOKEN,
    )
    transport = RouterTransport()

    def client_factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport)

    clock = FixedClock(ANCHOR)
    delegate_bus = LocalEventBus(settings, client_factory)
    purchase_bus = FailFirstPurchaseBus(delegate_bus)
    platform = Platform(
        settings=settings,
        store=InMemoryDocumentStore(clock=clock),
        bus=purchase_bus,
        tasks=LocalTaskQueue(settings, client_factory),
        clock=clock,
    )
    commerce_app, _signals_app, _agents_app = build_apps(
        platform,
        transport,
        client_factory,
        agent_model=FakeGeminiLlm(),
    )
    counts = await SeedLoader(SEED_DATA_DIR).load(platform, "integration-tests")
    assert counts["products"] == 12

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=commerce_app),
        base_url=settings.commerce_api_url,
    ) as client:
        compiled = await client.post(
            "/v1/goals/compile",
            json={"source_text": GOAL_TEXT},
        )
        assert compiled.status_code == 200, compiled.text
        created = await client.post("/v1/goals", json=compiled.json())
        assert created.status_code == 201, created.text
        goal_id = str(created.json()["goal_id"])
        activated = await client.post(f"/v1/goals/{goal_id}/activate")
        assert activated.status_code == 200, activated.text

        first_body = {
            "purchase_id": FIRST_PURCHASE_ID,
            "product_id": PRODUCT_ID,
            "quantity": 1,
        }
        first = await client.post("/v1/storefront/purchases", json=first_body)
        assert first.status_code == 201, first.text
        first_result = first.json()
        first_event = await platform.store.get("events", first_result["event_id"])
        assert first_event is not None
        assert "signal_worker" not in first_event
        assert purchase_bus.purchase_attempts == 1

        recovered = await client.post("/v1/storefront/purchases", json=first_body)
        assert recovered.status_code == 200, recovered.text
        assert recovered.json()["deduplicated"] is True
        assert recovered.json()["available_after"] == first_result["available_after"]
        assert purchase_bus.purchase_attempts == 2

        first_runs = await platform.store.query(
            "detector_runs",
            [("input_event_ids", "array_contains", first_result["event_id"])],
        )
        assert first_runs
        assert await platform.store.query("agent_runs", [("trigger_type", "==", "signal")]) == []

        processed_replay = await client.post(
            "/v1/storefront/purchases",
            json=first_body,
        )
        assert processed_replay.status_code == 200
        assert purchase_bus.purchase_attempts == 2
        assert len(
            await platform.store.query(
                "detector_runs",
                [("input_event_ids", "array_contains", first_result["event_id"])],
            )
        ) == len(first_runs)

        purchase_event_ids = [first_result["event_id"]]
        threshold_event_id: str | None = None
        for sequence in range(2, 9):
            response = await client.post(
                "/v1/storefront/purchases",
                json={
                    "purchase_id": purchase_id(sequence),
                    "product_id": PRODUCT_ID,
                    "quantity": 5,
                },
            )
            assert response.status_code == 201, response.text
            threshold_event_id = str(response.json()["event_id"])
            purchase_event_ids.append(threshold_event_id)
            if await platform.store.query("signals"):
                break

    signals = await platform.store.query("signals")
    assert len(signals) == 1
    signal = signals[0]
    assert signal["type"] == "inventory_plan_at_risk"
    assert threshold_event_id is not None
    assert signal["root_trigger_id"] == threshold_event_id

    incidents = await platform.store.query("incidents")
    assert len(incidents) == 1
    incident = incidents[0]
    assert incident["root_trigger_id"] == threshold_event_id
    assert incident["signal_id"] == signal["signal_id"]

    signal_runs = await platform.store.query(
        "agent_runs",
        [("trigger_type", "==", "signal")],
    )
    assert len(signal_runs) == 1
    agent_run = signal_runs[0]
    assert agent_run["incident_id"] == incident["incident_id"]
    assert agent_run["root_trigger_id"] == threshold_event_id
    model_calls = await platform.store.query(
        "model_calls",
        [("workflow_run_id", "==", agent_run["workflow_run_id"])],
    )
    assert model_calls

    for event_id in purchase_event_ids:
        detector_runs = await platform.store.query(
            "detector_runs",
            [("input_event_ids", "array_contains", event_id)],
        )
        assert detector_runs, event_id
    assert (await platform.store.get("inventory", SKU))["on_hand"] < 58

    await platform.tasks.drain()
