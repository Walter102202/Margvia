"""Causal feed: the deterministic operations journal for one Scenario Lab run (PRD 23).

One chronological timeline where each entry is a causal cycle grouped by
``correlation_id``: raw business event -> what Margvia saw (detector runs,
observed vs threshold) -> the incident it opened -> the change applied -> the
measured result. Days where nothing was material collapse into one quiet
aggregate — evidence of continuous vigilance, never silence. Sandbox-injected
events (``source == "sandbox"``) are labeled merchant-caused.

This module is a pure read model: it never mutates anything — in particular it
never writes the scenario-run document, which the playback task patches
concurrently (a competing write here would race the engine).

Shared cycle semantics (mirrored by the /lab web client):

- a *cycle* is every detector run sharing one ``correlation_id``, excluding the
  hand-built ``daily_review_gate`` rows. One raw root event mints one
  correlation; tool-generated follow-on events REUSE the parent correlation
  (the loop closes on itself), so a cycle can span more than one event.
- a cycle is *material* when at least one of its detector runs decided
  ``TRIGGERED`` or ``UPDATED_EXISTING_INCIDENT``. The other two decision values
  (``SUPPRESSED`` and the far more common ``NO_MATERIAL_CHANGE``) are quiet.
- a ``daily_review_gate`` run that itself ``TRIGGERED`` (goal off track) makes
  its correlation a material cycle too, triggered by the ``goal.daily_review_due``
  event; suppressed gate runs only produce the day's ``daily_review`` entry.
- event counts include commerce events only (``goal.*`` types excluded);
  detector-run counts exclude the gate rows.
- the day of a cycle buckets the trigger event's ``occurred_at`` (already
  business time) against ``virtual_start`` — except the daily review, which
  fires at the NEXT day's 00:00 boundary but reviews the day that just closed:
  its day comes from the event ``payload.virtual_day``.

GCP-compatibility note: every query below uses a single equality filter on
``store_id`` (no ``order_by`` mixed with filters — no composite Firestore
indexes), fetching whole collections for the store and aggregating in memory.
Deliberate trade-off: the demo-scale read is ~4.6k events — the seeded 60-day
history (~4.3k order/session/checkout root events, which never become cycles:
no detector run references them) dominates the ~330 events a run produces —
plus ~2,400 detector runs, and this endpoint exists precisely to bypass the
500-row cap of /v1/detector-runs. If this read ever needs trimming, excluding
the seeded history from the events fetch is the first candidate.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from margvia_domain.business_clock import compute_business_clock
from margvia_domain.summaries import goal_relevance_wording
from margvia_platform.ports import Platform

EVENTS = "events"
DETECTOR_RUNS = "detector_runs"
INCIDENTS = "incidents"
SIGNALS = "signals"
ACTIONS = "actions"
VERIFICATIONS = "verifications"

GATE_DETECTOR_NAME = "daily_review_gate"
DAILY_REVIEW_EVENT_TYPE = "goal.daily_review_due"
GOAL_EVENT_PREFIX = "goal."
SANDBOX_SOURCE = "sandbox"

#: DetectorDecision values that make a cycle material (packages/domain_models
#: enums): the OTHER two are SUPPRESSED and the overwhelmingly common
#: NO_MATERIAL_CHANGE — never test for SUPPRESSED alone.
MATERIAL_DECISIONS = frozenset({"TRIGGERED", "UPDATED_EXISTING_INCIDENT"})

DAY_SECONDS = 86_400.0


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _business_moment(doc: dict, field: str) -> Any:
    """Prefer the merchant-facing ``business_<field>`` display stamp (see
    narrative_service): dual-stamped artifacts read on the virtual timeline."""
    return doc.get(f"business_{field}") or doc.get(field)


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _sort_stamp(value: Any) -> datetime:
    return _parse_dt(value) or datetime.max.replace(tzinfo=UTC)


def _is_commerce_event(event: dict) -> bool:
    return not str(event.get("event_type") or "").startswith(GOAL_EVENT_PREFIX)


def _is_sandbox_event(event: dict) -> bool:
    return str(event.get("source") or "") == SANDBOX_SOURCE


def _sandbox_label(event: dict) -> dict[str, Any] | None:
    """``{recipe_id, intensity}`` for a sandbox-injected trigger, else ``None``."""
    if not _is_sandbox_event(event):
        return None
    context = event.get("source_context") or {}
    if not isinstance(context, dict):
        context = {}
    return {
        "recipe_id": str(context.get("recipe_id") or ""),
        "intensity": str(context.get("intensity") or ""),
    }


def _goal_relevance(detector_run: dict) -> dict[str, Any] | None:
    """Goal-relevance wording for a triggered run, ``None`` without a goal.

    The detector run stamps ``goal_id`` only when a goal was active at
    evaluation time, so the run itself is the historical record of "a goal
    exists". Gate rows and unknown signal types carry no wording (``KeyError``
    guarded) rather than inventing copy.
    """
    if not detector_run.get("goal_id"):
        return None
    try:
        relationship, objective, explanation = goal_relevance_wording(
            str(detector_run.get("detector_name") or "")
        )
    except KeyError:
        return None
    return {
        "relationship": relationship,
        "objective_or_constraint": objective,
        "explanation": explanation,
    }


def _triggered_entry(detector_run: dict) -> dict[str, Any]:
    return {
        "detector_name": detector_run.get("detector_name"),
        "decision": detector_run.get("decision"),
        "reason_code": detector_run.get("reason_code"),
        "observed_value": _number(detector_run.get("observed_value")),
        "threshold_value": _number(detector_run.get("threshold_value")),
        "estimated_impact": _number(detector_run.get("estimated_impact")),
        "goal_relevance": _goal_relevance(detector_run),
    }


def _day_of(business_at: datetime | None, virtual_start: datetime | None) -> int:
    """1-based virtual day, min 1, NOT clamped above (extended mode goes past
    ``total_days``). Everything is day 1 while there is no ``virtual_start``."""
    if business_at is None or virtual_start is None:
        return 1
    bucket = int((business_at - virtual_start).total_seconds() // DAY_SECONDS) + 1
    return max(1, bucket)


def _authored_scenario_day(event: dict | None) -> int | None:
    """Server-authored trading day for a committed timeline event, if present."""
    context = (event or {}).get("source_context") or {}
    day = context.get("scenario_day")
    return day if isinstance(day, int) and day >= 1 else None


def _reviewed_day(event: dict | None, virtual_start: datetime | None) -> int:
    """The day a ``goal.daily_review_due`` event reviewed.

    The event fires at the NEXT day's 00:00 boundary but reviews the day that
    just closed: ``payload.virtual_day`` is authoritative, never ``occurred_at``
    bucketing. Fallback (older events without the payload field): the
    occurred_at bucket minus one, floored at day 1.
    """
    payload = (event or {}).get("payload") or {}
    virtual_day = payload.get("virtual_day")
    if isinstance(virtual_day, int) and virtual_day >= 1:
        return virtual_day
    occurred = _parse_dt((event or {}).get("occurred_at"))
    return max(1, _day_of(occurred, virtual_start) - 1)


async def assemble_causal_feed(platform: Platform, run: dict) -> dict[str, Any]:
    """Build the causal-feed response for one scenario run (pure read, no writes)."""
    store = platform.store
    store_id = platform.settings.store_id
    store_filter = [("store_id", "==", store_id)]
    # Whole-collection reads with one equality filter each (GCP-compat note in
    # the module docstring); everything below is in-memory aggregation.
    events, detector_runs, incidents, signals, actions, verifications = await asyncio.gather(
        store.query(EVENTS, store_filter),
        store.query(DETECTOR_RUNS, store_filter),
        store.query(INCIDENTS, store_filter),
        store.query(SIGNALS, store_filter),
        store.query(ACTIONS, store_filter),
        store.query(VERIFICATIONS, store_filter),
    )

    virtual_start = _parse_dt(run.get("virtual_start"))
    events_by_id = {str(e["event_id"]): e for e in events if e.get("event_id")}
    events_by_correlation: dict[str, list[dict]] = {}
    for event in events:
        correlation = str(event.get("correlation_id") or "")
        if correlation:
            events_by_correlation.setdefault(correlation, []).append(event)
    incidents_by_correlation: dict[str, list[dict]] = {}
    incidents_by_id: dict[str, dict] = {}
    for incident in incidents:
        correlation = str(incident.get("correlation_id") or "")
        if correlation:
            incidents_by_correlation.setdefault(correlation, []).append(incident)
        incident_id = str(incident.get("incident_id") or "")
        if incident_id:
            incidents_by_id[incident_id] = incident
    signals_by_correlation: dict[str, list[dict]] = {}
    for signal in signals:
        correlation = str(signal.get("correlation_id") or "")
        if correlation:
            signals_by_correlation.setdefault(correlation, []).append(signal)
    actions_by_correlation: dict[str, list[dict]] = {}
    for action in actions:
        correlation = str(action.get("correlation_id") or "")
        if correlation:
            actions_by_correlation.setdefault(correlation, []).append(action)
    verifications_by_correlation: dict[str, list[dict]] = {}
    for verification in verifications:
        correlation = str(verification.get("correlation_id") or "")
        if correlation:
            verifications_by_correlation.setdefault(correlation, []).append(verification)

    # Group every detector run by correlation; gate rows are held apart inside
    # the group so a triggered gate can still make its correlation material.
    ordinary_by_correlation: dict[str, list[dict]] = {}
    gates_by_correlation: dict[str, list[dict]] = {}
    for detector_run in detector_runs:
        correlation = str(detector_run.get("correlation_id") or "")
        if not correlation:
            continue
        if str(detector_run.get("detector_name") or "") == GATE_DETECTOR_NAME:
            gates_by_correlation.setdefault(correlation, []).append(detector_run)
        else:
            ordinary_by_correlation.setdefault(correlation, []).append(detector_run)

    days: dict[int, dict[str, Any]] = {}

    def _day_bucket(day: int) -> dict[str, Any]:
        return days.setdefault(
            day,
            {
                "day": day,
                "cycles": [],
                "_quiet_cycles": [],
                "daily_review": None,
            },
        )

    totals = {
        "events": 0,
        "detector_runs": 0,
        "cycles": 0,
        "material_cycles": 0,
        "merchant_caused_events": 0,
    }

    # --- daily_review entries (one per reviewed day, gate rows only) -----------------
    gate_runs = [g for group in gates_by_correlation.values() for g in group]
    gate_runs.sort(key=lambda g: _sort_stamp(g.get("evaluated_at")))
    for gate in gate_runs:
        trigger = events_by_id.get(str(gate.get("root_trigger_id") or ""))
        day = _reviewed_day(trigger, virtual_start)
        _day_bucket(day)["daily_review"] = {
            "decision": gate.get("decision"),
            "reason_code": gate.get("reason_code"),
            "gate": gate.get("gate") or {},
        }

    # --- cycles ----------------------------------------------------------------------
    correlations = set(ordinary_by_correlation) | {
        correlation
        for correlation, gates in gates_by_correlation.items()
        if any(str(g.get("decision")) in MATERIAL_DECISIONS for g in gates)
    }
    for correlation in correlations:
        ordinary = sorted(
            ordinary_by_correlation.get(correlation, []),
            key=lambda r: _sort_stamp(r.get("evaluated_at")),
        )
        material_gates = [
            g
            for g in gates_by_correlation.get(correlation, [])
            if str(g.get("decision")) in MATERIAL_DECISIONS
        ]
        cycle_runs = ordinary + material_gates
        root_trigger_id = str(
            next((r.get("root_trigger_id") for r in cycle_runs if r.get("root_trigger_id")), "")
        )
        trigger_event = events_by_id.get(root_trigger_id)
        if trigger_event is None:
            correlated = sorted(
                events_by_correlation.get(correlation, []),
                key=lambda e: _sort_stamp(e.get("occurred_at")),
            )
            trigger_event = correlated[0] if correlated else None

        business_at = (
            str(trigger_event.get("occurred_at"))
            if trigger_event is not None and trigger_event.get("occurred_at")
            else str(cycle_runs[0].get("evaluated_at") or "")
        )
        cycle_events = events_by_correlation.get(correlation, [])
        commerce_events = [e for e in cycle_events if _is_commerce_event(e)]
        merchant_caused_events = sum(1 for e in commerce_events if _is_sandbox_event(e))
        material = any(str(r.get("decision")) in MATERIAL_DECISIONS for r in cycle_runs)

        totals["events"] += len(commerce_events)
        totals["detector_runs"] += len(ordinary)
        totals["cycles"] += 1
        totals["merchant_caused_events"] += merchant_caused_events

        if (
            trigger_event is not None
            and str(trigger_event.get("event_type") or "") == DAILY_REVIEW_EVENT_TYPE
        ):
            day = _reviewed_day(trigger_event, virtual_start)
        else:
            day = _authored_scenario_day(trigger_event) or _day_of(
                _parse_dt(business_at), virtual_start
            )

        if not material:
            _day_bucket(day)["_quiet_cycles"].append(
                {
                    "events": len(commerce_events),
                    "detector_runs": len(ordinary),
                    "merchant_caused_events": merchant_caused_events,
                    "suppressed_reasons": Counter(
                        str(r.get("reason_code") or "") for r in ordinary
                    ),
                }
            )
            continue

        totals["material_cycles"] += 1
        triggered = [
            _triggered_entry(r)
            for r in cycle_runs
            if str(r.get("decision")) in MATERIAL_DECISIONS
        ]
        suppressed_reasons = Counter(
            str(r.get("reason_code") or "")
            for r in ordinary
            if str(r.get("decision")) not in MATERIAL_DECISIONS
        )

        # A TRIGGERED cycle's incident shares the trigger's correlation_id.
        # An UPDATED_EXISTING_INCIDENT cycle updated an incident minted by an
        # EARLIER correlation, but the cycle's own emitting signal still names
        # it: apply_signal (signal_worker pipeline) persists every signal with
        # THIS correlation_id and ``incident_id`` filled — so resolve through
        # the cycle's latest emitting signal before honestly falling back to
        # null (the contract's "null if unresolvable").
        cycle_incidents = sorted(
            incidents_by_correlation.get(correlation, []),
            key=lambda i: _sort_stamp(i.get("opened_at")),
        )
        incident = cycle_incidents[0] if cycle_incidents else None
        if incident is None:
            cycle_signals = sorted(
                signals_by_correlation.get(correlation, []),
                key=lambda s: _sort_stamp(s.get("detected_at")),
                reverse=True,
            )
            incident = next(
                (
                    incidents_by_id[str(s.get("incident_id"))]
                    for s in cycle_signals
                    if str(s.get("incident_id") or "") in incidents_by_id
                ),
                None,
            )

        cycle_actions = sorted(
            actions_by_correlation.get(correlation, []),
            key=lambda a: _sort_stamp(_business_moment(a, "started_at")),
        )
        # The cycle's verdict: outcome verifications only. A post-rollback
        # read (PRD 9.5 natural experiment) carries no outcome and would
        # otherwise win the "latest" pick with an empty verdict.
        cycle_verifications = [
            doc
            for doc in verifications_by_correlation.get(correlation, [])
            if doc.get("kind") != "post_rollback"
        ]
        verification = (
            max(
                cycle_verifications,
                key=lambda v: _sort_stamp(
                    _business_moment(v, "evaluated_at")
                    or _business_moment(v, "scheduled_for")
                ),
            )
            if cycle_verifications
            else None
        )

        _day_bucket(day)["cycles"].append(
            {
                "correlation_id": correlation,
                "root_trigger_id": root_trigger_id,
                "business_at": business_at,
                "merchant_caused": (
                    _is_sandbox_event(trigger_event) if trigger_event is not None else False
                ),
                "sandbox": (
                    _sandbox_label(trigger_event) if trigger_event is not None else None
                ),
                "trigger": {
                    "event_id": (
                        str(trigger_event.get("event_id"))
                        if trigger_event is not None
                        else root_trigger_id
                    ),
                    "event_type": (
                        str(trigger_event.get("event_type") or "")
                        if trigger_event is not None
                        else ""
                    ),
                    "entity_ids": [
                        str(entity)
                        for entity in ((trigger_event or {}).get("entity_ids") or [])
                    ],
                    "payload": (trigger_event or {}).get("payload") or {},
                },
                "detection": {
                    "evaluated_count": len(ordinary),
                    "triggered": triggered,
                    "suppressed_reasons": dict(suppressed_reasons),
                },
                "incident": (
                    {
                        "incident_id": incident.get("incident_id"),
                        "status": incident.get("status"),
                        "severity": incident.get("severity"),
                        "signal_type": incident.get("signal_type"),
                    }
                    if incident is not None
                    else None
                ),
                "decision_id": incident.get("incident_id") if incident is not None else None,
                "actions": [
                    {
                        "tool_name": action.get("tool"),
                        "status": action.get("status"),
                        "business_at": _business_moment(action, "started_at"),
                    }
                    for action in cycle_actions
                ],
                "verification": (
                    {
                        "metric": verification.get("primary_metric"),
                        "baseline_value": _number(verification.get("baseline_value")),
                        "observed_value": _number(verification.get("observed_value")),
                        "outcome": verification.get("outcome"),
                        "business_at": (
                            _business_moment(verification, "evaluated_at")
                            or _business_moment(verification, "scheduled_for")
                        ),
                    }
                    if verification is not None
                    else None
                ),
                "resolved_at": (
                    _business_moment(incident, "resolved_at") if incident is not None else None
                ),
            }
        )

    # --- assemble day list -----------------------------------------------------------
    day_entries: list[dict[str, Any]] = []
    for day in sorted(days):
        bucket = days[day]
        bucket["cycles"].sort(key=lambda c: _sort_stamp(c["business_at"]))
        quiet_cycles = bucket.pop("_quiet_cycles")
        quiet: dict[str, Any] | None = None
        if quiet_cycles:
            suppressed: Counter[str] = Counter()
            for cycle in quiet_cycles:
                suppressed.update(cycle["suppressed_reasons"])
            quiet = {
                "cycles": len(quiet_cycles),
                "events": sum(c["events"] for c in quiet_cycles),
                "detector_runs": sum(c["detector_runs"] for c in quiet_cycles),
                "merchant_caused_events": sum(
                    c["merchant_caused_events"] for c in quiet_cycles
                ),
                "suppressed_reasons": dict(suppressed),
            }
        date = (
            (virtual_start + timedelta(days=day - 1)).isoformat()
            if virtual_start is not None
            else None
        )
        day_entries.append(
            {
                "day": day,
                "date": date,
                "cycles": bucket["cycles"],
                "quiet": quiet,
                "daily_review": bucket["daily_review"],
            }
        )

    total_days_raw = run.get("total_virtual_days")
    return {
        "run_id": str(run.get("scenario_run_id") or ""),
        "scenario_id": str(run.get("scenario_id") or ""),
        "status": str(run.get("status") or ""),
        "virtual_start": virtual_start.isoformat() if virtual_start is not None else None,
        "total_days": int(total_days_raw) if total_days_raw else None,
        "business_clock": compute_business_clock(run, platform.clock.now()),
        "totals": totals,
        "days": day_entries,
    }
