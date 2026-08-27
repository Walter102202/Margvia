"""Delivery leases: one winner per at-least-once delivery (PRD section 26).

Cloud Tasks and Pub/Sub redeliver. A terminal-state check ("already done?
then no-op") only protects against the redelivery that arrives AFTER the
first delivery finished; the one that arrives WHILE it is still running
passes that check too and does the work twice. A lease closes that window:
the first delivery claims a marker keyed by the delivery's identity, a
concurrent duplicate meets the live claim and is told to come back later,
and a late duplicate reads the completed marker and echoes the result.

The marker is an ordinary document created with ``expected_version=0`` — the
store's optimistic concurrency is the mutual exclusion, so the guarantee is
identical on the in-memory store and on Firestore.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Final

from .ports import Clock, DocumentStore, VersionConflictError

#: How long a live claim stays authoritative before a redelivery may take it
#: over — the winner died without closing its claim.
DEFAULT_LEASE_SECONDS: Final[float] = 900.0

IN_PROGRESS: Final = "IN_PROGRESS"
COMPLETED: Final = "COMPLETED"
FAILED: Final = "FAILED"


def parse_claimed_at(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


class DeliveryLeases:
    """Claims stored in ``collection``; one document per ``claim_key``."""

    def __init__(
        self,
        store: DocumentStore,
        clock: Clock,
        collection: str,
        *,
        store_id: str,
        lease_seconds: float = DEFAULT_LEASE_SECONDS,
    ) -> None:
        self._store = store
        self._clock = clock
        self._collection = collection
        self._store_id = store_id
        self._lease_seconds = lease_seconds

    async def claim(self, claim_key: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        """Return ``None`` when this caller won the claim, else the standing claim.

        A standing claim is either ``COMPLETED`` (echo its result) or a live
        ``IN_PROGRESS`` one (defer). A ``FAILED`` or expired claim is taken
        over — that redelivery IS the retry.
        """
        claim = {
            "claim_key": claim_key,
            "store_id": self._store_id,
            "claim_status": IN_PROGRESS,
            "claimed_at": self._clock.now().isoformat(),
            **fields,
        }
        try:
            await self._store.put(self._collection, claim_key, claim, expected_version=0)
            return None
        except VersionConflictError:
            existing = await self._store.get(self._collection, claim_key) or {}
        if existing.get("claim_status") == COMPLETED:
            return existing
        claimed_at = parse_claimed_at(existing.get("claimed_at"))
        age = (
            (self._clock.now() - claimed_at).total_seconds()
            if claimed_at is not None
            else self._lease_seconds
        )
        if existing.get("claim_status") != FAILED and age < self._lease_seconds:
            return existing
        try:
            await self._store.put(
                self._collection,
                claim_key,
                claim,
                expected_version=int(existing.get("_version") or 0),
            )
            return None
        except VersionConflictError:
            return await self._store.get(self._collection, claim_key) or existing

    async def close(self, claim_key: str, echo: dict[str, Any]) -> None:
        """Mark the claim ``COMPLETED``; ``echo`` is what a late duplicate answers with."""
        await self._store.patch(
            self._collection,
            claim_key,
            {"claim_status": COMPLETED, "closed_at": self._clock.now().isoformat(), **echo},
        )

    async def fail(self, claim_key: str) -> None:
        """Release the claim so the next delivery retries. Never raises."""
        try:
            await self._store.patch(
                self._collection,
                claim_key,
                {"claim_status": FAILED, "closed_at": self._clock.now().isoformat()},
            )
        except Exception:  # a failed release only delays the retry to lease expiry
            pass
