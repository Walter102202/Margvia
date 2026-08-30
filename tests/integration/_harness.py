"""Shared in-process harness pieces for the integration and e2e suites.

Extracted from ``tests/integration/conftest.py`` (build plan Task 5.1) so the
scenario e2e runner (Task 5.2) reuses the exact same wiring instead of
duplicating it:

- margvia_obs test mode: an in-memory span exporter attached through the
  ``margvia_obs.telemetry`` seams (``_reset_state_for_tests`` +
  ``_ensure_provider`` + ``SafeSpanExporter``) at import time, before any app
  is built;
- :class:`FixedClock` — deterministic clock pinned at the seed anchor;
- :class:`RouterTransport` — the process-boundary stand-in that dispatches by
  URL host:port to the three real ASGI apps (dev_all topology) and records
  every cross-boundary request for wire-level assertions;
- :func:`build_apps` — the three real service apps mounted on one shared
  platform + transport;
- the shared constants (anchor, store id, internal token, PRD section 1 goal
  sentence).
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from google.adk.models.base_llm import BaseLlm
from margvia_obs import telemetry as obs_telemetry
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_DIR = REPO_ROOT / "scenarios"
SEED_DATA_DIR = SCENARIOS_DIR / "seed_store" / "data"

#: Seed history anchor (scenarios/seed_store, build plan Task 4.1).
ANCHOR = datetime(2026, 8, 19, 0, 0, tzinfo=UTC)
STORE_ID = "demo_store"
INTERNAL_TOKEN = "local-dev-token"
AUTH = {"X-Margvia-Internal": INTERNAL_TOKEN}

#: The PRD section 1 demo objective sentence (scenario goal_text).
GOAL_TEXT = (
    "Maximize revenue this week while maintaining gross margin above 30%, "
    "spending no more than $300 on marketing, and avoiding stockouts."
)

# --- margvia_obs test mode -----------------------------------------------------------------------
# telemetry.py test seams: ``_reset_state_for_tests()`` clears the setup
# idempotency flag, ``_ensure_provider()`` returns (installing if needed) the
# process SDK tracer provider, and ``SafeSpanExporter`` is the never-raise
# wrapper every Margvia exporter goes through (PRD section 26). The in-memory
# exporter is attached once at import time, before any app is built.
SPAN_EXPORTER = InMemorySpanExporter()
obs_telemetry._reset_state_for_tests()
_PROVIDER = obs_telemetry._ensure_provider("margvia-integration-tests")
_PROVIDER.add_span_processor(
    SimpleSpanProcessor(obs_telemetry.SafeSpanExporter(SPAN_EXPORTER))
)
obs_telemetry.setup_telemetry("margvia-integration-tests", mode="off")


class FixedClock:
    """Deterministic clock pinned at the seed anchor (like tests/conftest.py)."""

    def __init__(self, now: datetime = ANCHOR) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance_to(self, instant: datetime) -> None:
        """Advance monotonically to the business instant being exercised."""
        if instant < self._now:
            raise ValueError("the integration clock cannot move backwards")
        self._now = instant


@dataclass
class RecordedRequest:
    """One HTTP request that crossed an in-process service boundary."""

    method: str
    url: str
    headers: dict[str, str]
    content: bytes

    def json(self) -> Any:
        return json.loads(self.content.decode("utf-8"))


class RouterTransport(httpx.AsyncBaseTransport):
    """Routes outgoing HTTP by URL host:port to in-process ASGI apps.

    This is the process-boundary stand-in: the local bus, the local task queue
    and every service-to-service client factory share one instance, so the
    dev_all single-process topology is reproduced and every cross-service
    request (headers included) is recorded for wire-level assertions.
    """

    def __init__(self) -> None:
        self._routes: dict[str, httpx.ASGITransport] = {}
        self.requests: list[RecordedRequest] = []

    def mount(self, base_url: str, app: Any) -> None:
        url = httpx.URL(base_url)
        self._routes[f"{url.host}:{url.port or 80}"] = httpx.ASGITransport(app=app)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        key = f"{request.url.host}:{request.url.port or 80}"
        transport = self._routes.get(key)
        if transport is None:
            raise RuntimeError(f"no in-process app mounted for {key}")
        try:
            content = request.content
        except httpx.RequestNotRead:  # pragma: no cover - json bodies are eager
            content = await request.aread()
        self.requests.append(
            RecordedRequest(
                method=request.method,
                url=str(request.url),
                headers=dict(request.headers),
                content=content,
            )
        )
        return await transport.handle_async_request(request)

    async def aclose(self) -> None:
        # Shared across every short-lived client; never actually closes.
        return None


def build_apps(
    platform: Platform,
    transport: RouterTransport,
    client_factory: Any,
    *,
    agent_model: BaseLlm | str,
    scenarios_dir: Path = SCENARIOS_DIR,
) -> tuple[FastAPI, FastAPI, FastAPI]:
    """Build and mount the three real service apps on one shared platform."""
    from margvia_agents.app import _assemble_app as assemble_agents_app
    from margvia_commerce.app import create_app as create_commerce_app
    from margvia_signals.app import create_app as create_signals_app

    settings: Settings = platform.settings
    commerce_app = create_commerce_app(
        platform, http_client_factory=client_factory, scenarios_dir=scenarios_dir
    )
    signals_app = create_signals_app(platform)
    agents_app = assemble_agents_app(
        platform,
        agent_model,
        http_client_factory=client_factory,
    )
    transport.mount(settings.commerce_api_url, commerce_app)
    transport.mount(settings.signal_worker_url, signals_app)
    transport.mount(settings.agent_runtime_url, agents_app)
    return commerce_app, signals_app, agents_app


def decode_push_envelope(request: RecordedRequest) -> tuple[dict, dict[str, str]]:
    """Decode a recorded Pub/Sub-push-compatible envelope into (payload, attributes)."""
    envelope = request.json()
    message = envelope["message"]
    payload = json.loads(base64.b64decode(message["data"]).decode("utf-8"))
    return payload, dict(message.get("attributes") or {})
