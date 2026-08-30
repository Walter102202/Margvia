"""Cross-service integration harness (build plan Task 5.1, PRD section 27).

ONE shared in-memory :class:`~margvia_platform.ports.Platform` is wired so the
real ``LocalEventBus`` and ``LocalTaskQueue`` deliver over an httpx ASGI client
to the three REAL service apps in-process — the exact ``scripts/dev_all.py``
topology (commerce_api :8001, signal_worker :8002, agent_runtime :8003) with
the process boundary replaced by :class:`RouterTransport`, an ASGI transport
that dispatches by URL host:port and records every request that crosses a
service boundary (so tests can assert the W3C trace context on the wire).

The reusable wiring (telemetry test mode, clock, transport, app construction)
lives in :mod:`tests.integration._harness`, shared with the scenario e2e suite
(Task 5.2); this conftest drives the Task 5.1 reactive chain on top of it.

The chain itself (session-scoped, driven once, asserted read-only):

1. seed the store through the real ``SeedLoader`` (``scenarios/seed_store/data``,
   anchor 2026-08-19T00:00:00Z, ``FixedClock`` pinned at the anchor);
2. compile -> create -> activate a goal through the public API (PRD 9.1);
3. POST the ``scenarios/inventory_risk`` raw events (six-order burst plus the
   damaged-shipment adjustment — the PRD 14.1 trigger arithmetic documented in
   the scenario notes) through the normal commerce endpoints;
4. ``await tasks.drain()`` so every deferred verification task delivers.

The real-valued settings contract is paired with an explicitly injected
``FakeGeminiLlm`` at the external-model test boundary.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import timedelta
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
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import format_span_id, format_trace_id

from ._harness import (
    ANCHOR,
    AUTH,
    GOAL_TEXT,
    INTERNAL_TOKEN,
    REPO_ROOT,
    SCENARIOS_DIR,
    SEED_DATA_DIR,
    SPAN_EXPORTER,
    STORE_ID,
    FixedClock,
    RecordedRequest,
    RouterTransport,
    build_apps,
    decode_push_envelope,
)

__all__ = [
    "ANCHOR",
    "AUTH",
    "GOAL_TEXT",
    "INTERNAL_TOKEN",
    "REPO_ROOT",
    "SCENARIOS_DIR",
    "SEED_DATA_DIR",
    "SPAN_EXPORTER",
    "STORE_ID",
    "FixedClock",
    "RecordedRequest",
    "RouterTransport",
    "decode_push_envelope",
]

PRODUCER_VERSION = "integration-tests"

#: PRD 14.1 / scenario note arithmetic for the seeded HAIR-OIL-100 baseline.
RISK_SKU = "HAIR-OIL-100"
SEED_ON_HAND = 58
BURST_UNITS = 26
DAMAGED_UNITS = 8
ACTIVATION_THRESHOLD = 0.65
RESOLVE_THRESHOLD = 0.40


@dataclass
class Chain:
    """Everything the reactive-chain drive produced, for read-only assertions."""

    platform: Platform
    settings: Settings
    transport: RouterTransport
    commerce_app: FastAPI
    signals_app: FastAPI
    agents_app: FastAPI
    seed_counts: dict[str, int]
    goal_id: str
    compile_draft: dict[str, Any]
    activation_event_id: str
    injected: list[dict[str, Any]] = field(default_factory=list)
    adjustment_event_id: str = ""
    spans: list[ReadableSpan] = field(default_factory=list)

    @property
    def store(self) -> InMemoryDocumentStore:
        assert isinstance(self.platform.store, InMemoryDocumentStore)
        return self.platform.store

    @property
    def requests(self) -> list[RecordedRequest]:
        return self.transport.requests

    def commerce_client(self) -> httpx.AsyncClient:
        """Fresh client bound to the commerce app (safe in the current test loop)."""
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.commerce_app),
            base_url=self.settings.commerce_api_url,
        )


async def _drive_chain() -> Chain:
    """Build the shared platform, seed it, and drive the full reactive chain."""
    settings = Settings(
        _env_file=None,
        mode="local",
        store="memory",
        bus="local",
        tasks="local",
        model_backend="litellm",
        telemetry="off",
        # Deferred verification windows (hours) must deliver within the test:
        # the local queue divides delay_seconds by time_scale before sleeping.
        time_scale=1_000_000.0,
        store_id=STORE_ID,
        internal_token=INTERNAL_TOKEN,
    )
    transport = RouterTransport()

    def client_factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport)

    clock = FixedClock(ANCHOR)
    # Same wiring build_platform(settings, http_client_factory=...) produces for
    # local mode, with the clock pinned at the seed anchor.
    platform = Platform(
        settings=settings,
        store=InMemoryDocumentStore(clock=clock),
        bus=LocalEventBus(settings, client_factory),
        tasks=LocalTaskQueue(settings, client_factory),
        clock=clock,
    )

    from margvia_commerce.domain.scenario_engine import SeedLoader

    commerce_app, signals_app, agents_app = build_apps(
        platform,
        transport,
        client_factory,
        agent_model=FakeGeminiLlm(),
    )

    seed_counts = await SeedLoader(SEED_DATA_DIR).load(platform, PRODUCER_VERSION)

    SPAN_EXPORTER.clear()
    async with httpx.AsyncClient(
        transport=transport, base_url=settings.commerce_api_url
    ) as client:
        # Goal lifecycle through the public API: compile -> create -> activate.
        compiled = await client.post("/v1/goals/compile", json={"source_text": GOAL_TEXT})
        assert compiled.status_code == 200, compiled.text
        draft = compiled.json()
        assert "error" not in draft, draft
        created = await client.post("/v1/goals", json=draft)
        assert created.status_code == 201, created.text
        goal_id = str(created.json()["goal_id"])
        activated = await client.post(f"/v1/goals/{goal_id}/activate")
        assert activated.status_code == 200, activated.text
        activation_event_id = str(activated.json()["activation_event_id"])

        # Reactive trigger: the scenario's raw events through the NORMAL
        # commerce ingestion endpoints (PRD 23 core rule), timestamped at the
        # scenario's anchor offsets.
        scenario = json.loads(
            (SCENARIOS_DIR / "inventory_risk" / "scenario.json").read_text("utf-8")
        )
        injected: list[dict[str, Any]] = []
        for entry in scenario["timeline"]:
            if entry.get("kind") != "event":
                continue
            payload = dict(entry["payload"])
            # Offsets count from the day's opening, exactly as the engine
            # anchors a run (business_clock.business_day_open).
            occurred_at = business_day_open(ANCHOR) + timedelta(
                seconds=float(entry.get("at_offset_s", 0.0))
            )
            # The real scenario engine publishes each entry's virtual instant
            # before ingestion. Mirror that clock contract here so LoadContext,
            # simulation and tools do not evaluate a 15:00 event at midnight.
            clock.advance_to(occurred_at)
            payload["occurred_at"] = occurred_at.isoformat()
            response = await client.post(entry["endpoint"], json=payload)
            assert response.status_code == 200, f"{entry['endpoint']}: {response.text}"
            body = response.json()
            assert body.get("deduplicated") is False
            injected.append(
                {
                    "endpoint": entry["endpoint"],
                    "event_id": body["event_id"],
                    "payload": payload,
                }
            )

    # Flush every deferred task (verification callbacks) to completion.
    await platform.tasks.drain()

    adjustment_event_id = next(
        item["event_id"]
        for item in injected
        if item["endpoint"] == "/v1/inventory/adjustments"
    )
    return Chain(
        platform=platform,
        settings=settings,
        transport=transport,
        commerce_app=commerce_app,
        signals_app=signals_app,
        agents_app=agents_app,
        seed_counts=seed_counts,
        goal_id=goal_id,
        compile_draft=draft,
        activation_event_id=activation_event_id,
        injected=injected,
        adjustment_event_id=adjustment_event_id,
        spans=list(SPAN_EXPORTER.get_finished_spans()),
    )


@pytest.fixture(scope="session")
def chain() -> Chain:
    """The full reactive chain, driven exactly once and asserted read-only."""
    return asyncio.run(_drive_chain())


# --- shared assertion helpers ---------------------------------------------------------------------


def spans_named(chain: Chain, name: str) -> list[ReadableSpan]:
    return [span for span in chain.spans if span.name == name]


def span_attr(span: ReadableSpan, key: str) -> Any:
    return (span.attributes or {}).get(f"margvia.{key}")


def span_trace_id(span: ReadableSpan) -> str:
    return format_trace_id(span.get_span_context().trace_id)


def span_span_id(span: ReadableSpan) -> str:
    return format_span_id(span.get_span_context().span_id)


def find_span(chain: Chain, name: str, **margvia_attrs: Any) -> ReadableSpan:
    """The unique span with ``name`` whose margvia.* attributes match."""
    matches = [
        span
        for span in spans_named(chain, name)
        if all(span_attr(span, key) == value for key, value in margvia_attrs.items())
    ]
    assert matches, f"no span {name!r} with {margvia_attrs}"
    return matches[0]


def requests_to(chain: Chain, path_suffix: str) -> list[RecordedRequest]:
    return [
        request
        for request in chain.requests
        if httpx.URL(request.url).path.endswith(path_suffix)
    ]


def traceparent_trace_id(carrier: dict[str, str]) -> str | None:
    """The 32-hex trace id from a W3C ``traceparent`` header/attribute, if any."""
    raw = carrier.get("traceparent")
    if not raw:
        return None
    parts = raw.split("-")
    return parts[1] if len(parts) == 4 else None


async def dump_all_documents(chain: Chain) -> dict[str, list[dict]]:
    """Every persisted document of every collection.

    Collection names come from the local adapter's registry (test-only
    introspection); documents are read through the public query API.
    """
    store = chain.store
    names = sorted(name for name in store._collections)
    return {name: await store.query(name) for name in names}


async def goal_agent_runs(chain: Chain) -> list[dict]:
    return await chain.store.query(
        "agent_runs", [("goal_id", "==", chain.goal_id)], order_by="started_at"
    )


async def reactive_incident(chain: Chain) -> dict:
    incidents = await chain.store.query("incidents")
    assert len(incidents) == 1, f"expected exactly one incident, got {len(incidents)}"
    return incidents[0]


async def reactive_signal(chain: Chain) -> dict:
    signals = await chain.store.query("signals")
    assert len(signals) == 1, f"expected exactly one signal, got {len(signals)}"
    return signals[0]


async def signal_run(chain: Chain) -> dict:
    """The bounded run triggered by the inventory signal."""
    runs = await chain.store.query("agent_runs", [("trigger_type", "==", "signal")])
    assert len(runs) == 1
    return runs[0]


async def incident_verification(chain: Chain) -> dict:
    incident = await reactive_incident(chain)
    docs = await chain.store.query(
        "verifications", [("incident_id", "==", incident["incident_id"])]
    )
    assert len(docs) == 1
    return docs[0]
