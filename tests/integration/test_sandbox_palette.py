"""Acceptance bar for the sandbox palette (PRD 23): every recipe at medium
intensity must actually trip its detector on the seeded store.

Wiring mirrors ``tests/integration/conftest.py``: one shared in-memory
platform, the three REAL service apps in-process behind ``RouterTransport``,
the clock pinned at the seed anchor. Each drive:

1. resets ``weekly_autopilot`` through the public API (seeds the store and
   opens a run in ``ready``);
2. compiles, creates and activates the goal through the public API;
3. moves the run doc to ``extended`` directly in the store — the post-week
   live-clock state the palette targets. Reaching it honestly means playing
   the whole weekly timeline, which is the e2e suite's job, not this one's;
   the sandbox only reads the run's status and clock bookkeeping;
4. POSTs the recipe through ``/v1/sandbox/perturbations/{recipe_id}`` and
   drains deferred tasks.

Two extra drives isolate the inventory recipes: both emit
``inventory_plan_at_risk`` and the detector reports only the worst SKU per
sweep, so sharing a store would let one recipe mask the other.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from margvia_agents.llm.fake import FakeGeminiLlm
from margvia_domain.business_clock import business_day_open
from margvia_platform.local.bus import LocalEventBus
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.local.tasks import LocalTaskQueue
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings

from ._harness import (
    ANCHOR,
    GOAL_TEXT,
    INTERNAL_TOKEN,
    STORE_ID,
    FixedClock,
    RouterTransport,
    build_apps,
)

PRODUCER_VERSION = "sandbox-acceptance-tests"


def _parse_dt(value: Any) -> datetime:
    parsed = datetime.fromisoformat(str(value))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


@dataclass
class SandboxDrive:
    """One driven stack plus everything the assertions read."""

    platform: Platform
    commerce_app: FastAPI
    run_id: str
    goal_id: str
    injections: dict[str, dict[str, Any]] = field(default_factory=dict)
    ready_status_code: int | None = None

    @property
    def store(self) -> InMemoryDocumentStore:
        assert isinstance(self.platform.store, InMemoryDocumentStore)
        return self.platform.store

    async def signals(self, signal_type: str) -> list[dict]:
        return await self.store.query("signals", [("type", "==", signal_type)])

    async def incidents(self, signal_type: str) -> list[dict]:
        return await self.store.query("incidents", [("signal_type", "==", signal_type)])


async def _build_stack() -> tuple[Platform, httpx.AsyncClient, FastAPI]:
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
    platform = Platform(
        settings=settings,
        store=InMemoryDocumentStore(clock=clock),
        bus=LocalEventBus(settings, client_factory),
        tasks=LocalTaskQueue(settings, client_factory),
        clock=clock,
    )
    commerce_app, _signals_app, _agents_app = build_apps(
        platform,
        transport,
        client_factory,
        agent_model=FakeGeminiLlm(),
    )
    client = httpx.AsyncClient(transport=transport, base_url=settings.commerce_api_url)
    return platform, client, commerce_app


async def _prepare_live_run(
    platform: Platform, client: httpx.AsyncClient, *, probe_ready_guard: bool = False
) -> tuple[str, str, int | None]:
    """Reset + activate the goal through the public API, then extend the run."""
    reset = await client.post("/v1/scenarios/weekly_autopilot/reset")
    assert reset.status_code == 200, reset.text
    run_id = str(reset.json()["scenario_run_id"])

    compiled = await client.post("/v1/goals/compile", json={"source_text": GOAL_TEXT})
    assert compiled.status_code == 200, compiled.text
    draft = compiled.json()
    assert "error" not in draft, draft
    created = await client.post("/v1/goals", json=draft)
    assert created.status_code == 201, created.text
    goal_id = str(created.json()["goal_id"])
    activated = await client.post(f"/v1/goals/{goal_id}/activate")
    assert activated.status_code == 200, activated.text

    ready_status_code: int | None = None
    if probe_ready_guard:
        refused = await client.post(
            "/v1/sandbox/perturbations/low_intent_traffic", json={"intensity": "small"}
        )
        ready_status_code = refused.status_code

    await platform.store.patch("scenario_runs", run_id, {"status": "extended"})
    return run_id, goal_id, ready_status_code


async def _inject(
    client: httpx.AsyncClient, recipe_id: str, target_id: str | None = None
) -> dict[str, Any]:
    body: dict[str, Any] = {"intensity": "medium"}
    if target_id is not None:
        body["target_id"] = target_id
    response = await client.post(f"/v1/sandbox/perturbations/{recipe_id}", json=body)
    assert response.status_code == 200, f"{recipe_id}: {response.text}"
    return response.json()


async def _drive(recipes: list[tuple[str, str | None]], *, probe_ready_guard: bool) -> SandboxDrive:
    platform, client, commerce_app = await _build_stack()
    async with client:
        run_id, goal_id, ready_status_code = await _prepare_live_run(
            platform, client, probe_ready_guard=probe_ready_guard
        )
        drive = SandboxDrive(
            platform=platform,
            commerce_app=commerce_app,
            run_id=run_id,
            goal_id=goal_id,
            ready_status_code=ready_status_code,
        )
        for recipe_id, target_id in recipes:
            drive.injections[recipe_id] = await _inject(client, recipe_id, target_id)
    await platform.tasks.drain()
    return drive


@pytest.fixture(scope="module")
def ambient_drive() -> SandboxDrive:
    """Campaign, checkout and traffic recipes share one store (disjoint windows)."""
    return asyncio.run(
        _drive(
            [
                ("campaign_burn", "cmp_active_skin_ritual"),
                ("checkout_errors", None),
                ("low_intent_traffic", None),
            ],
            probe_ready_guard=True,
        )
    )


@pytest.fixture(scope="module")
def spike_drive() -> SandboxDrive:
    return asyncio.run(_drive([("demand_spike", "prod_hair_oil")], probe_ready_guard=False))


@pytest.fixture(scope="module")
def shock_drive() -> SandboxDrive:
    return asyncio.run(
        _drive([("inventory_shock", "prod_skin_cleanser")], probe_ready_guard=False)
    )


# --- guard + stamping ------------------------------------------------------------------


def test_injection_refused_until_the_run_is_live(ambient_drive: SandboxDrive):
    # Probed after reset + goal activation but before the run went live.
    assert ambient_drive.ready_status_code == 409


async def test_injected_events_are_marked_and_business_time_stamped(
    ambient_drive: SandboxDrive,
):
    injection = ambient_drive.injections["checkout_errors"]
    assert injection["injected_events"] == 60
    # The run opens at 08:00 (business_day_open), and so does its first injection.
    assert _parse_dt(injection["business_time"]) == business_day_open(ANCHOR)
    for event_id in injection["event_ids"]:
        event = await ambient_drive.store.get("events", event_id)
        assert event is not None
        assert event["source"] == "sandbox"
        assert event["source_context"]["sandbox"] is True
        assert event["source_context"]["recipe_id"] == "checkout_errors"
        # Business clock (frozen at the anchor here), never the wall clock path.
        assert _parse_dt(event["occurred_at"]) == business_day_open(ANCHOR)


# --- acceptance: medium reliably trips the target detector -----------------------------


async def test_campaign_burn_medium_trips_campaign_underperforming(
    ambient_drive: SandboxDrive,
):
    signals = await ambient_drive.signals("campaign_underperforming")
    assert signals, "campaign_burn medium emitted no campaign_underperforming signal"
    signal = signals[0]
    assert signal["entity_ids"] == ["cmp_active_skin_ritual"]
    # Incremental profit flipped negative: observed < 0 against the 0.0 threshold.
    runs = await ambient_drive.store.query(
        "detector_runs", [("detector_run_id", "==", signal["detector_run_id"])]
    )
    assert runs and runs[0]["observed_value"] < 0
    assert await ambient_drive.incidents("campaign_underperforming")


async def test_checkout_errors_medium_trips_checkout_friction(ambient_drive: SandboxDrive):
    signals = await ambient_drive.signals("checkout_friction_detected")
    assert signals, "checkout_errors medium emitted no checkout_friction signal"
    evidence = signals[0]["evidence"]
    assert evidence["top_abandon_reason"] == "payment_failed"
    assert evidence["checkout_starts"] >= 50
    assert evidence["completion_drop_points"] >= 0.15
    assert await ambient_drive.incidents("checkout_friction_detected")


async def test_low_intent_traffic_medium_trips_conversion_drop(ambient_drive: SandboxDrive):
    signals = await ambient_drive.signals("conversion_drop_detected")
    assert signals, "low_intent_traffic medium emitted no conversion_drop signal"
    evidence = signals[0]["evidence"]
    assert evidence["sessions"] >= 100
    assert evidence["relative_drop"] >= 0.25
    assert await ambient_drive.incidents("conversion_drop_detected")


async def test_demand_spike_medium_trips_inventory_risk(spike_drive: SandboxDrive):
    signals = await spike_drive.signals("inventory_plan_at_risk")
    assert signals, "demand_spike medium emitted no inventory_plan_at_risk signal"
    signal = signals[0]
    assert signal["entity_ids"] == ["HAIR-OIL-100"]
    assert signal["evidence"]["stockout_probability"] > 0.65
    assert await spike_drive.incidents("inventory_plan_at_risk")


async def test_inventory_shock_medium_trips_inventory_risk(shock_drive: SandboxDrive):
    signals = await shock_drive.signals("inventory_plan_at_risk")
    assert signals, "inventory_shock medium emitted no inventory_plan_at_risk signal"
    signal = signals[0]
    assert signal["entity_ids"] == ["SKIN-CLEANSER-150"]
    assert signal["evidence"]["stockout_probability"] > 0.65
    assert await shock_drive.incidents("inventory_plan_at_risk")


# --- the sandbox feeds the ordinary pipeline, not the model ----------------------------


async def test_signals_trace_back_to_sandbox_root_events(ambient_drive: SandboxDrive):
    """Causality: each emitted signal's root trigger is a sandbox-marked raw event."""
    for signal_type in ("campaign_underperforming", "checkout_friction_detected"):
        signal = (await ambient_drive.signals(signal_type))[0]
        root = await ambient_drive.store.get("events", signal["root_trigger_id"])
        assert root is not None, signal_type
        assert root["source"] == "sandbox"


async def test_catalog_reflects_the_live_run_and_active_goal(ambient_drive: SandboxDrive):
    transport = httpx.ASGITransport(app=ambient_drive.commerce_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://commerce") as client:
        catalog = (await client.get("/v1/sandbox/perturbations")).json()
    assert catalog["can_inject"] is True
    assert catalog["run_status"] == "extended"
    assert catalog["goal_active"] is True
