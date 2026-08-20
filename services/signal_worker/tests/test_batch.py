"""PRD section 25 Monitoring: 1,000 events, zero model calls, bounded latency."""

from __future__ import annotations

import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

from margvia_signals.ingest import handle

from .conftest import NOW, inventory_doc, make_event, product_doc, seed

#: PRD-derived budget (build plan Task 3.2): < 5 seconds of evaluation per event.
MAX_SECONDS_PER_EVENT = 5.0

BATCH_SIZE = 1000

LLM_MODULES = ("google.adk", "google.genai", "vertexai", "margvia_agents")


async def test_thousand_event_batch_is_fast_and_llm_free(platform):
    await seed(
        platform.store,
        "products",
        [
            product_doc("sku_a", price=50.0, unit_cost=30.0),
            product_doc("sku_b", price=20.0, unit_cost=8.0),
        ],
        "product_id",
    )
    await seed(platform.store, "inventory", [inventory_doc("sku_a", on_hand=100)], "sku")

    started = time.perf_counter()
    for index in range(BATCH_SIZE):
        result = await handle(
            platform, make_event("cart.updated", occurred_at=NOW + timedelta(seconds=index))
        )
        assert result.status == "PROCESSED"
    elapsed = time.perf_counter() - started

    assert elapsed / BATCH_SIZE < MAX_SECONDS_PER_EVENT

    # Every evaluation persisted a DetectorRun; no signal engine LLM involvement.
    runs = await platform.store.query("detector_runs")
    assert len(runs) == 7 * BATCH_SIZE
    assert await platform.store.query("model_calls") == []
    assert platform.bus.published == []  # no goal -> nothing material to publish

    pointer = await platform.store.get("business_snapshots", "current_demo_store")
    assert pointer["state_version"] == BATCH_SIZE


def test_worker_is_structurally_llm_free():
    """The worker imports no model SDK: 1,000 events can never mean 1,000 Gemini calls.

    Runs in a fresh interpreter: the shared pytest process may legitimately
    hold ADK modules imported by other services' test suites.
    """
    check = (
        "import sys; import margvia_signals, margvia_signals.app, "
        "margvia_signals.ingest, margvia_signals.state, margvia_signals.pipeline; "
        f"mods = {LLM_MODULES!r}; "
        "bad = [n for n in sys.modules if any(n == m or n.startswith(m + '.') for m in mods)]; "
        "assert not bad, f'signal worker must not import: {bad}'"
    )
    subprocess.run([sys.executable, "-c", check], check=True, timeout=120)

    pyproject = (
        Path(__file__).resolve().parents[1] / "pyproject.toml"
    ).read_text(encoding="utf-8")
    for forbidden in ("google-adk", "google-genai", "margvia-agents", "vertexai"):
        assert forbidden not in pyproject
