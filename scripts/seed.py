"""Seed the Margvia document store from ``scenarios/seed_store/data`` (build plan Task 4.1).

Loads the committed seed files through the SAME
:class:`margvia_commerce.domain.scenario_engine.SeedLoader` the Scenario Lab uses
for ``reset`` — one loader, one contract — into whichever store the ``MARGVIA_*``
environment selects:

- **Default** (``MARGVIA_STORE=memory``): builds an in-memory platform, loads the
  full seed into it and prints per-collection counts. Because the process exits
  afterwards this is a *validation pass* — it proves the committed files parse,
  match the loader's expectations and produce the documented counts. The running
  local stack (``scripts/dev_all.py``) seeds itself through the Scenario Lab
  ``reset`` endpoint instead, which reuses this exact loader.
- **Firestore** (``MARGVIA_STORE=firestore``): the same loader writes every
  document into Firestore. Requires ``GOOGLE_CLOUD_PROJECT`` (or
  ``MARGVIA_GOOGLE_CLOUD_PROJECT``) with application-default credentials, or
  ``FIRESTORE_EMULATOR_HOST`` for the emulator. Nothing is published on the bus:
  seeding is a direct store write, history events land straight in the immutable
  ``events`` log (PRD section 12).

Usage (from the repo root)::

    uv run python scripts/seed.py                       # validate into memory
    MARGVIA_STORE=firestore uv run python scripts/seed.py   # seed Firestore

Options::

    --data-dir PATH   Seed directory (default: scenarios/seed_store/data;
                      MARGVIA_SCENARIOS_DIR/seed_store/data when that env is set).

The committed seed history is anchored at 2026-08-19T00:00:00Z; regenerate with
``uv run python scenarios/seed_store/generate.py --anchor <now>`` first when the
demo needs baselines relative to the current date.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from margvia_commerce.domain.scenario_engine import (
    ScenarioError,
    SeedLoader,
    default_scenarios_dir,
)
from margvia_platform.factory import build_platform
from margvia_platform.settings import Settings

PRODUCER_VERSION = os.environ.get("MARGVIA_PRODUCER_VERSION", "local-dev")


def default_data_dir() -> Path:
    """``<scenarios dir>/seed_store/data`` (honors ``MARGVIA_SCENARIOS_DIR``)."""
    return default_scenarios_dir() / "seed_store" / "data"


async def run(data_dir: Path) -> int:
    settings = Settings()
    platform = build_platform(settings)
    loader = SeedLoader(data_dir)
    try:
        counts = await loader.load(platform, PRODUCER_VERSION)
    except ScenarioError as exc:
        print(f"seed failed: {exc.detail}", file=sys.stderr)
        return 1
    target = f"{settings.store} store (store_id={settings.store_id})"
    print(f"Seeded {target} from {data_dir}:")
    for collection in sorted(counts):
        print(f"  {collection}: {counts[collection]}")
    if settings.store == "memory":
        print(
            "Note: the in-memory store lives only in this process — this run validated "
            "the seed files. The local stack seeds itself via the Scenario Lab reset "
            "endpoint using the same SeedLoader."
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Seed data directory (default: scenarios/seed_store/data).",
    )
    args = parser.parse_args(argv)
    data_dir = args.data_dir or default_data_dir()
    return asyncio.run(run(data_dir))


if __name__ == "__main__":
    raise SystemExit(main())
