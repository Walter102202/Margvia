"""Shared fixtures for the root-level seed and scenario tests (build plan Task 4.1).

The seed history is anchored at ``ANCHOR`` (2026-08-19T00:00:00Z); every window
computation in these tests evaluates at that instant, mirroring how the signal
worker anchors aggregates at the ingested event's ``occurred_at``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings

REPO_ROOT = Path(__file__).resolve().parents[1]
SCENARIOS_DIR = REPO_ROOT / "scenarios"
SEED_DATA_DIR = SCENARIOS_DIR / "seed_store" / "data"
GENERATOR_PATH = SCENARIOS_DIR / "seed_store" / "generate.py"

ANCHOR = datetime(2026, 8, 19, 0, 0, tzinfo=UTC)
STORE_ID = "demo_store"

GOAL_TEXT = (
    "Maximize revenue this week while maintaining gross margin above 30%, "
    "spending no more than $300 on marketing, and avoiding stockouts."
)

SCENARIO_IDS = [
    "bundle_opportunity",
    "campaign_failure",
    "checkout_friction",
    "conversion_drop",
    "inventory_risk",
    "margin_risk",
    "overstock",
    "weekly_autopilot",
]

SEED_FILE_NAMES = [
    "campaigns_history.json",
    "checkouts_60d.json",
    "detector_config.json",
    "inventory.json",
    "orders_60d.json",
    "products.json",
    "seed_meta.json",
    "segments.json",
    "sessions_60d.json",
    "simulation_config.json",
    "storefront.json",
]


_TESTS_DIR = Path(__file__).resolve().parent


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark the root suites by location (markers registered in pytest.ini).

    Location is the source of truth, so a new test file can never forget its
    marker: ``tests/e2e`` -> ``e2e`` + ``slow``, ``tests/integration`` ->
    ``integration``, and the evals-runner subprocess test -> ``slow``.
    ``uv run pytest -m "not slow"`` is the quick loop.
    """
    for item in items:
        try:
            rel = Path(item.path).resolve().relative_to(_TESTS_DIR)
        except ValueError:  # an item outside tests/ (hook runs repo-wide when rootdir collects)
            continue
        if rel.parts[0] == "e2e":
            item.add_marker(pytest.mark.e2e)
            item.add_marker(pytest.mark.slow)
        elif rel.parts[0] == "integration":
            item.add_marker(pytest.mark.integration)
        elif rel.name == "test_evals_runner.py":
            item.add_marker(pytest.mark.slow)


def load_seed_file(name: str) -> Any:
    return json.loads((SEED_DATA_DIR / name).read_text(encoding="utf-8"))


def load_scenario_file(scenario_id: str) -> dict[str, Any]:
    path = SCENARIOS_DIR / scenario_id / "scenario.json"
    return json.loads(path.read_text(encoding="utf-8"))


class FixedClock:
    """Deterministic clock pinned at the seed anchor."""

    def __init__(self, now: datetime = ANCHOR) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now


class RecordingBus:
    """EventBus fake recording publishes instead of delivering them."""

    def __init__(self) -> None:
        self.published: list[tuple[str, dict, dict[str, str]]] = []

    async def publish(self, topic: str, payload: dict, attributes: dict[str, str]) -> None:
        self.published.append((topic, payload, dict(attributes)))


class RecordingTaskQueue:
    """TaskQueue fake; nothing in these tests enqueues tasks."""

    def __init__(self) -> None:
        self.enqueued: list[dict[str, Any]] = []

    async def enqueue(
        self,
        queue: str,
        target_url: str,
        payload: dict,
        delay_seconds: float,
        headers: dict[str, str],
        task_name: str | None = None,
    ) -> str:
        self.enqueued.append({"queue": queue, "target_url": target_url, "payload": payload})
        return f"task_{len(self.enqueued)}"


@pytest.fixture
def platform() -> Platform:
    """In-memory platform with the clock pinned at the seed anchor."""
    settings = Settings(
        # Hermetic: never layer the developer's .env over these pins (see the
        # commerce_api conftest for the failure this prevents).
        _env_file=None,
        mode="local",
        store="memory",
        bus="local",
        tasks="local",
        model_backend="litellm",
        telemetry="off",
        store_id=STORE_ID,
    )
    return Platform(
        settings=settings,
        store=InMemoryDocumentStore(),
        bus=RecordingBus(),
        tasks=RecordingTaskQueue(),
        clock=FixedClock(),
    )
