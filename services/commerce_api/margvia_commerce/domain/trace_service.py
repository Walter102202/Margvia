"""Incident timeline assembly (PRD sections 22.3, 24.9).

Builds the ordered business trace of one incident across every audit
collection: raw events, detector runs, signal, incident, agent runs + model
calls, candidate plans (with embedded simulation/policy data when present),
executed actions, the events those actions generated, and verification runs.

Entries follow the PRD 22.3 stage sequence; inside a stage they order by
timestamp. Every entry carries ``trace_id``/``span_id`` references where the
source artifact recorded them, so the Console can deep-link the technical
trace next to the business trace (three-layer architecture, PRD 24.2).
"""

from __future__ import annotations

from typing import Any

from margvia_obs import business_span
from margvia_platform.ports import DocumentStore

EVENTS = "events"
DETECTOR_RUNS = "detector_runs"
SIGNALS = "signals"
INCIDENTS = "incidents"
AGENT_RUNS = "agent_runs"
MODEL_CALLS = "model_calls"
PLANS = "plans"
ACTIONS = "actions"
VERIFICATIONS = "verifications"

#: PRD 22.3 stage sequence (agent_run inserted per build plan Task 3.1 scope).
STAGE_ORDER: tuple[str, ...] = (
    "raw_event",
    "state_updated",
    "detector_run",
    "signal",
    "incident_opened",
    "agent_run",
    "plans_generated",
    "plan_simulated",
    "policy_evaluated",
    "plan_selected",
    "tool_executed",
    "event_generated",
    "verification_scheduled",
    "verification_result",
    "terminal_decision",
)

_STAGE_RANK = {stage: rank for rank, stage in enumerate(STAGE_ORDER)}

#: Incident statuses that make the timeline show a terminal-decision entry.
TERMINAL_STATUSES = frozenset({"RESOLVED", "ROLLED_BACK", "FAILED", "POLICY_BLOCKED"})


def _entry(
    stage: str,
    occurred_at: Any,
    artifact_type: str,
    artifact_id: Any,
    data: dict | None = None,
    *,
    trace_id: Any = None,
    span_id: Any = None,
) -> dict[str, Any]:
    return {
        "stage": stage,
        "occurred_at": str(occurred_at) if occurred_at is not None else "",
        "artifact_type": artifact_type,
        "artifact_id": artifact_id,
        "data": data or {},
        "trace_id": trace_id,
        "span_id": span_id,
    }


async def _get_many(store: DocumentStore, collection: str, ids: list[str]) -> list[dict]:
    docs: list[dict] = []
    seen: set[str] = set()
    for doc_id in ids:
        if not doc_id or doc_id in seen:
            continue
        seen.add(doc_id)
        doc = await store.get(collection, doc_id)
        if doc is not None:
            docs.append(doc)
    return docs


async def assemble_incident_trace(
    store: DocumentStore, incident_id: str
) -> dict[str, Any] | None:
    """Return the complete ordered PRD 22.3 timeline for ``incident_id`` (None if absent)."""
    incident = await store.get(INCIDENTS, incident_id)
    if incident is None:
        return None

    with business_span("incident.trace", {"incident_id": incident_id}):
        correlation_id = str(incident.get("correlation_id", ""))

        signals = await store.query(SIGNALS, [("incident_id", "==", incident_id)])
        if not signals and incident.get("signal_id"):
            signals = await _get_many(store, SIGNALS, [str(incident["signal_id"])])

        detector_run_ids = [str(s.get("detector_run_id", "")) for s in signals]
        detector_runs = await _get_many(store, DETECTOR_RUNS, detector_run_ids)
        if correlation_id:
            for doc in await store.query(
                DETECTOR_RUNS, [("correlation_id", "==", correlation_id)]
            ):
                if doc.get("detector_run_id") not in {
                    d.get("detector_run_id") for d in detector_runs
                }:
                    detector_runs.append(doc)

        input_event_ids: list[str] = []
        if incident.get("root_trigger_id"):
            input_event_ids.append(str(incident["root_trigger_id"]))
        for run in detector_runs:
            input_event_ids.extend(str(eid) for eid in run.get("input_event_ids", []))
        input_events = await _get_many(store, EVENTS, input_event_ids)

        agent_runs = await store.query(
            AGENT_RUNS, [("incident_id", "==", incident_id)], order_by="started_at"
        )
        model_calls = await store.query(
            MODEL_CALLS, [("incident_id", "==", incident_id)], order_by="started_at"
        )
        plans = await store.query(PLANS, [("incident_id", "==", incident_id)])
        actions = await store.query(
            ACTIONS, [("incident_id", "==", incident_id)], order_by="started_at"
        )
        generated_event_ids: list[str] = []
        for action in actions:
            generated_event_ids.extend(
                str(eid) for eid in action.get("generated_event_ids", [])
            )
        generated_events = await _get_many(store, EVENTS, generated_event_ids)
        verifications = await store.query(
            VERIFICATIONS, [("incident_id", "==", incident_id)]
        )

        timeline = _build_timeline(
            incident=incident,
            input_events=input_events,
            detector_runs=detector_runs,
            signals=signals,
            agent_runs=agent_runs,
            model_calls=model_calls,
            plans=plans,
            actions=actions,
            generated_events=generated_events,
            verifications=verifications,
        )

        trace_refs = _collect_trace_refs(
            input_events + generated_events,
            agent_runs,
            model_calls,
            actions,
            verifications,
        )

        return {
            "incident_id": incident_id,
            "correlation_id": correlation_id,
            "root_trigger_id": incident.get("root_trigger_id"),
            "goal_id": incident.get("goal_id"),
            "status": incident.get("status"),
            "timeline": timeline,
            "artifacts": {
                "incident": incident,
                "events": input_events,
                "detector_runs": detector_runs,
                "signals": signals,
                "agent_runs": agent_runs,
                "model_calls": model_calls,
                "plans": plans,
                "actions": actions,
                "generated_events": generated_events,
                "verifications": verifications,
            },
            "trace_refs": trace_refs,
        }


def _build_timeline(
    *,
    incident: dict,
    input_events: list[dict],
    detector_runs: list[dict],
    signals: list[dict],
    agent_runs: list[dict],
    model_calls: list[dict],
    plans: list[dict],
    actions: list[dict],
    generated_events: list[dict],
    verifications: list[dict],
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []

    for event in input_events:
        trace = event.get("trace_context") or {}
        entries.append(
            _entry(
                "raw_event",
                event.get("occurred_at"),
                "event",
                event.get("event_id"),
                event,
                trace_id=trace.get("trace_id"),
                span_id=trace.get("span_id"),
            )
        )

    for run in detector_runs:
        entries.append(
            _entry(
                "state_updated",
                run.get("evaluated_at"),
                "detector_run",
                run.get("detector_run_id"),
                {"state_version": run.get("input_state_version")},
            )
        )
        entries.append(
            _entry(
                "detector_run",
                run.get("evaluated_at"),
                "detector_run",
                run.get("detector_run_id"),
                run,
            )
        )

    for signal in signals:
        entries.append(
            _entry(
                "signal", signal.get("detected_at"), "signal", signal.get("signal_id"), signal
            )
        )

    entries.append(
        _entry(
            "incident_opened",
            incident.get("opened_at"),
            "incident",
            incident.get("incident_id"),
            incident,
        )
    )

    calls_by_run: dict[str, list[dict]] = {}
    for call in model_calls:
        calls_by_run.setdefault(str(call.get("workflow_run_id")), []).append(call)
    selected_plan_ids = {
        str(run.get("selected_plan_id"))
        for run in agent_runs
        if run.get("selected_plan_id")
    }
    for run in agent_runs:
        run_id = str(run.get("workflow_run_id"))
        entries.append(
            _entry(
                "agent_run",
                run.get("started_at"),
                "agent_run",
                run_id,
                {**run, "model_calls": calls_by_run.get(run_id, [])},
                trace_id=run.get("trace_id"),
            )
        )

    for plan in plans:
        plan_id = plan.get("plan_id")
        when = plan.get("created_at") or plan.get("_updated_at")
        entries.append(_entry("plans_generated", when, "plan", plan_id, plan))
        simulation = plan.get("simulation") or plan.get("simulation_result")
        if simulation:
            entries.append(
                _entry("plan_simulated", when, "plan", plan_id, {"simulation": simulation})
            )
        policy = plan.get("policy") or plan.get("policy_result")
        if policy:
            entries.append(
                _entry("policy_evaluated", when, "plan", plan_id, {"policy": policy})
            )
        if plan.get("selected") or str(plan_id) in selected_plan_ids:
            entries.append(_entry("plan_selected", when, "plan", plan_id, {"selected": True}))

    for action in actions:
        entries.append(
            _entry(
                "tool_executed",
                action.get("started_at"),
                "action",
                action.get("action_id"),
                action,
                trace_id=action.get("trace_id"),
                span_id=action.get("span_id"),
            )
        )

    for event in generated_events:
        entries.append(
            _entry(
                "event_generated",
                event.get("occurred_at"),
                "event",
                event.get("event_id"),
                event,
            )
        )

    last_verification_at: Any = None
    next_decision: Any = None
    for verification in verifications:
        ver_id = verification.get("verification_run_id")
        entries.append(
            _entry(
                "verification_scheduled",
                verification.get("scheduled_for") or verification.get("_updated_at"),
                "verification",
                ver_id,
                verification,
                trace_id=verification.get("trace_id"),
                span_id=verification.get("span_id"),
            )
        )
        if verification.get("outcome"):
            entries.append(
                _entry(
                    "verification_result",
                    verification.get("evaluated_at"),
                    "verification",
                    ver_id,
                    {
                        "outcome": verification.get("outcome"),
                        "next_decision": verification.get("next_decision"),
                        "observed_value": verification.get("observed_value"),
                        "baseline_value": verification.get("baseline_value"),
                    },
                    trace_id=verification.get("trace_id"),
                )
            )
            last_verification_at = verification.get("evaluated_at")
            next_decision = verification.get("next_decision") or next_decision

    status = str(incident.get("status", ""))
    if status in TERMINAL_STATUSES or next_decision:
        entries.append(
            _entry(
                "terminal_decision",
                incident.get("resolved_at")
                or last_verification_at
                or incident.get("_updated_at"),
                "incident",
                incident.get("incident_id"),
                {"status": status, "next_decision": next_decision},
            )
        )

    entries.sort(key=lambda e: (_STAGE_RANK[e["stage"]], e["occurred_at"]))
    return entries


def _collect_trace_refs(*artifact_lists: list[dict]) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for artifacts in artifact_lists:
        for doc in artifacts:
            trace_id = doc.get("trace_id") or (doc.get("trace_context") or {}).get("trace_id")
            if not trace_id:
                continue
            artifact_id = str(
                doc.get("event_id")
                or doc.get("action_id")
                or doc.get("workflow_run_id")
                or doc.get("model_call_id")
                or doc.get("verification_run_id")
                or ""
            )
            key = (str(trace_id), artifact_id)
            if key in seen:
                continue
            seen.add(key)
            refs.append({"trace_id": trace_id, "artifact_id": artifact_id})
    return refs
