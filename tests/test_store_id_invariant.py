"""Every stored document carries ``store_id`` (the DocumentStore port's invariant).

This is not decoration. The Firestore adapter's ``clear()`` — the Scenario Lab
reset in GCP mode — deletes by ``store_id == <this store>``, because a public
route must not be able to wipe a whole Firestore database. A document written
without a ``store_id`` would therefore *survive* a reset: the store would look
seeded but carry a ghost from the previous world, and nothing would error.

So the invariant is pinned here rather than trusted from a docstring. If this
fails, the offending write is the bug, not this test.
"""

from __future__ import annotations

import pathlib

from margvia_commerce.domain.scenario_engine import SeedLoader
from margvia_platform.factory import build_platform
from margvia_platform.settings import Settings

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SEED_DIR = REPO_ROOT / "scenarios" / "seed_store" / "data"


async def test_every_seeded_document_carries_store_id():
    platform = build_platform(Settings(_env_file=None))
    await SeedLoader(SEED_DIR).load(platform, "test")

    offenders = {
        f"{collection}/{doc_id}"
        for collection, docs in platform.store._collections.items()
        for doc_id, doc in docs.items()
        if "store_id" not in doc
    }
    assert not offenders, f"documents without store_id would survive a Lab reset: {offenders}"


async def test_the_seed_is_not_trivially_small():
    """Guards the test above: an empty store satisfies the invariant vacuously."""
    platform = build_platform(Settings(_env_file=None))
    await SeedLoader(SEED_DIR).load(platform, "test")

    total = sum(len(docs) for docs in platform.store._collections.values())
    assert total > 5000, total
