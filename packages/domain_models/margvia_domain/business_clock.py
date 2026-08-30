"""The business clock: one virtual "now" shared by every service (PRD 23).

The Scenario Lab compresses a multi-day timeline into minutes via
``time_scale``. Everything merchant-facing (charts, goal horizon, event
stamping, "next review") must follow that same virtual clock or the console
mixes two timelines. This module derives the single business instant as a
pure function of the persisted scenario-run document plus the real clock, so
commerce_api, signal_worker and agent_runtime all agree bit-for-bit reading
the shared store. Without a run (production / GCP mode / evals) the clock
degrades to the real clock — same code path, identity behavior.

Clock bookkeeping on the run doc (maintained by the scenario engine):

- ``virtual_now``      — virtual instant of the last processed timeline entry
                         (or wherever a pause froze the clock);
- ``next_virtual_at``  — virtual instant of the next pending entry (interpolation
                         cap while playback sleeps; ``None`` when exhausted);
- ``virtual_end_at``   — virtual instant of the final timeline entry;
- ``clock_anchor_at``  — REAL instant at which ``virtual_now`` was current;
- ``total_virtual_days`` — timeline span in whole days (7 for the weekly).

Run status drives the mode: ``ready`` freezes at ``virtual_start`` (the
week has not begun), ``running`` interpolates from the anchor at
``time_scale`` speed (capped at the next entry), ``paused``/``failed`` freeze,
``completed`` freezes where the engine left it, and ``extended`` — the
post-week "play" state — advances uncapped with no timeline left.

``virtual_start`` is a business-day boundary: the engine anchors every run at
:func:`business_day_open` — 08:00 UTC of the real day the reset happened, the
hour the shop opens (``OPEN_HOUR``) — so timeline offsets count from opening
(offset 0 is 08:00 on the console, whatever the wall clock said at reset), a
trading day that runs 08:00–02:00 never straddles a day boundary, and the goal
activated in ``ready`` starts exactly when day 0 opens. The seed history is
shifted to :func:`utc_day_start` instead, so its own hours survive the move.

The API payload additionally exposes the interpolation cap as ``until``: for
mode ``running`` it is the instant clients must not extrapolate past
(``next_virtual_at``, falling back to ``virtual_end_at``), so a client ticking
ahead of the polls can never overshoot the server clock and jump backwards on
the next poll. Every other mode carries ``until: None`` (``extended``
deliberately advances uncapped).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

#: Collection holding scenario-run documents (owned by the commerce_api engine).
SCENARIO_RUNS_COLLECTION = "scenario_runs"

_FROZEN_STATUSES = frozenset({"paused", "failed"})


class _QueryableStore(Protocol):
    async def query(
        self,
        collection: str,
        filters: list[tuple[str, str, Any]],
        *,
        order_by: str | None = ...,
        descending: bool = ...,
        limit: int | None = ...,
    ) -> list[dict]: ...


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


#: Hour (UTC) at which a business day opens: where ``reset`` anchors a run's
#: ``virtual_start``, the origin of every timeline ``at_offset_s`` (see
#: ``scenarios/intraday.py``) and the hour the morning brief becomes visible.
OPEN_HOUR = 8


def utc_day_start(real_now: datetime) -> datetime:
    """00:00 UTC of ``real_now``'s day: the anchor of the seed-history shift.

    Goal horizons carry ``timezone: "UTC"``, so the shifted history, the run
    and the goal's day boundaries stay on one calendar. This reads the REAL
    clock; once a run exists, ``business_day_start(run, at)`` answers "which
    business day is this instant in?" from the run's own anchor.
    """
    return _as_utc(real_now).replace(hour=0, minute=0, second=0, microsecond=0)


def business_day_open(real_now: datetime) -> datetime:
    """``OPEN_HOUR``:00 UTC of ``real_now``'s day: where ``reset`` anchors a run.

    Every business day of the run then opens at this hour, so a scenario's
    trading day (08:00–02:00) sits inside one business day and every surface
    that buckets by day — Lab cards, Console daily sales, the morning brief's
    identity — agrees on which day an order at 01:00 belongs to.
    """
    return utc_day_start(real_now) + timedelta(hours=OPEN_HOUR)


def business_now_from_run(run: dict | None, real_now: datetime) -> datetime:
    """The current business instant as a datetime (see module docstring)."""
    real_now = _as_utc(real_now)
    if run is None:
        return real_now
    status = str(run.get("status") or "")
    if status == "":
        return real_now
    virtual_now = _parse_dt(run.get("virtual_now")) or _parse_dt(run.get("virtual_start"))
    if virtual_now is None:
        return real_now
    if status == "ready":
        # A freshly reset run freezes at virtual_start. Manual stepping keeps
        # the status ready but advances virtual_now entry by entry, so business
        # artifacts created while processing a step must see that new instant.
        return virtual_now
    if status in _FROZEN_STATUSES or status == "completed":
        return virtual_now
    anchor = _parse_dt(run.get("clock_anchor_at"))
    if anchor is None:
        return virtual_now
    try:
        speed = float(run.get("time_scale") or 1.0)
    except (TypeError, ValueError):
        speed = 1.0
    advanced = virtual_now + timedelta(
        seconds=max((real_now - anchor).total_seconds(), 0.0) * speed
    )
    if status == "extended":
        return advanced
    # running: never outrun the entry playback is still sleeping toward.
    cap = _parse_dt(run.get("next_virtual_at")) or _parse_dt(run.get("virtual_end_at"))
    return min(advanced, cap) if cap is not None else advanced


def business_day_start(run: dict | None, business_at: datetime) -> datetime:
    """The instant at which the business day containing ``business_at`` began.

    A Scenario Lab day is the run's day: playback anchors every day boundary on
    the run's ``virtual_start`` (``reset`` places it at ``business_day_open``,
    08:00 UTC of the reset day, so a business day runs 08:00 → 08:00; a run
    anchored elsewhere would move every boundary with it) and
    ``compute_business_clock``'s ``day`` counts from that same boundary. Anything asking "which business day is
    this?" — the morning brief's identity, the console's "today" — must ask it
    here; a plain ``.date()`` flips at UTC midnight, in the middle of the day
    the merchant is living. Without a run (production, GCP mode, evals) the
    business day IS the UTC calendar day and this is the identity answer.
    """
    business_at = _as_utc(business_at)
    status = str((run or {}).get("status") or "")
    virtual_start = _parse_dt((run or {}).get("virtual_start"))
    if virtual_start is None or status in ("", "ready"):
        return business_at.replace(hour=0, minute=0, second=0, microsecond=0)
    elapsed_days = int((business_at - virtual_start).total_seconds() // 86_400)
    return virtual_start + timedelta(days=elapsed_days)


def business_day_date(run: dict | None, business_at: datetime) -> str:
    """``YYYY-MM-DD`` of the business day containing ``business_at``."""
    return business_day_start(run, business_at).date().isoformat()


def business_day_index(run: dict | None, business_at: datetime) -> int | None:
    """Whole business days elapsed since the run started (``None`` without one).

    This is the Scenario Lab's ``virtual_day`` — the day a review fired at
    ``business_at`` reviews — and not ``compute_business_clock``'s 1-based
    ``day``, which numbers the day that is *starting*. Review N fires exactly
    at ``virtual_start + N days``, so the two differ by one at that instant.
    """
    virtual_start = _parse_dt((run or {}).get("virtual_start"))
    status = str((run or {}).get("status") or "")
    if virtual_start is None or status in ("", "ready"):
        return None
    return int((_as_utc(business_at) - virtual_start).total_seconds() // 86_400)


def compute_business_clock(run: dict | None, real_now: datetime) -> dict[str, Any]:
    """JSON-ready clock payload for API responses (all instants ISO-8601 UTC)."""
    real_now = _as_utc(real_now)
    now = business_now_from_run(run, real_now)
    status = str(run.get("status") or "") if run else ""
    if run is None or status == "":
        mode = "real"
    elif status == "ready":
        mode = "ready"
    elif status in _FROZEN_STATUSES:
        mode = "paused"
    elif status in ("completed", "extended", "running"):
        mode = status
    else:
        mode = "real"

    try:
        speed = float(run.get("time_scale") or 1.0) if run else 1.0
    except (TypeError, ValueError):
        speed = 1.0
    total_days_raw = run.get("total_virtual_days") if run else None
    total_days = int(total_days_raw) if total_days_raw else None

    day: int | None = None
    virtual_start = _parse_dt(run.get("virtual_start")) if run else None
    if mode not in ("real", "ready") and virtual_start is not None:
        day = max(1, int((now - virtual_start).total_seconds() // 86_400) + 1)
        if total_days is not None and mode != "extended":
            day = min(day, total_days)

    # The client-side extrapolation cap: while running, the display must never
    # tick past the entry playback is sleeping toward (mirrors the cap inside
    # business_now_from_run); every other mode advances uncapped or not at all.
    until: datetime | None = None
    if mode == "running" and run is not None:
        until = _parse_dt(run.get("next_virtual_at")) or _parse_dt(run.get("virtual_end_at"))

    return {
        "mode": mode,
        "now": now.isoformat(),
        "until": until.isoformat() if until is not None else None,
        "day": day,
        "total_days": total_days,
        "speed": speed if mode != "real" else 1.0,
        "scenario_id": (run or {}).get("scenario_id"),
        "scenario_run_id": (run or {}).get("scenario_run_id"),
        "virtual_start": virtual_start.isoformat() if virtual_start else None,
    }


async def latest_scenario_run(store: _QueryableStore, store_id: str) -> dict | None:
    """Most recent scenario run for the store (any scenario, any status)."""
    docs = await store.query(
        SCENARIO_RUNS_COLLECTION,
        [("store_id", "==", store_id)],
        order_by="virtual_start",
        descending=True,
        limit=1,
    )
    return docs[0] if docs else None


async def business_now(store: _QueryableStore, store_id: str, real_now: datetime) -> datetime:
    """Fetch-and-compute convenience for event stamping (PRD 12.5 emitters)."""
    return business_now_from_run(await latest_scenario_run(store, store_id), real_now)
