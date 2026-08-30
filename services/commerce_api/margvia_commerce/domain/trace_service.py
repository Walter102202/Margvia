"""Incident timeline assembly (PRD sections 22.3, 24.9).

Builds the ordered business trace of one incident across every audit
collection: raw events, detector runs, signal, incident, agent runs + model
calls, candidate plans (with embedded simulation/policy data when present),
executed actions, the events those actions generated, and verification runs.

Entries follow the PRD 22.3 stage sequence; inside a stage they order by
timestamp. Every entry carries ``trace_id``/``span_id`` references where the
source artifact recorded them, so the Console can deep-link the technical
trace next to the business trace (three-layer architecture, PRD 24.2).

Timeline instants prefer the artifact's merchant-facing ``business_*`` display
stamp (written at artifact-creation time via ``margvia_domain.business_clock``)
over its real-clock twin, so during a Scenario Lab run the whole trace reads
on one virtual timeline; artifacts without a stamp fall back to real time.
"""

from __future__ import annotations

import asyncio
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
INTERVENTION_REQUESTS = "intervention_requests"
MERCHANT_INSTRUCTIONS = "merchant_instructions"
GOAL_AMENDMENTS = "goal_amendments"
GOAL_REVISIONS = "goal_revisions"

#: PRD 22.3 stage sequence (agent_run inserted per build plan Task 3.1 scope).
STAGE_ORDER: tuple[str, ...] = (
    "raw_event",
    "state_updated",
    "detector_run",
    "signal",
    "incident_opened",
    "intervention_requested",
    "merchant_instruction",
    "directive_compiled",
    "goal_amendment_proposed",
    "goal_amendment_confirmed",
    "goal_reevaluated",
    "agent_run",
    "plans_generated",
    "plan_simulated",
    "policy_evaluated",
    "plan_selected",
    "tool_executed",
    "event_generated",
    "verification_scheduled",
    "notification_sent",
    "verification_result",
    "merchant_terminal_decision",
    "terminal_decision",
)

_STAGE_RANK = {stage: rank for rank, stage in enumerate(STAGE_ORDER)}

#: Verification kind of the post-rollback read; absent on outcome verifications.
POST_ROLLBACK_KIND = "post_rollback"

#: Incident statuses that make the timeline show a terminal-decision entry.
TERMINAL_STATUSES = frozenset(
    {
        "RESOLVED",
        "ROLLED_BACK",
        "FAILED",
        "POLICY_BLOCKED",
        "NO_ACTION",
        "CLOSED_BY_MERCHANT",
    }
)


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


async def _query_by_values(
    store: DocumentStore,
    collection: str,
    field: str,
    values: list[str],
) -> list[dict]:
    """Query a field in Firestore-safe chunks instead of once per incident."""
    unique = list(dict.fromkeys(value for value in values if value))
    if not unique:
        return []
    chunks = [unique[index : index + 10] for index in range(0, len(unique), 10)]
    pages = await asyncio.gather(
        *(
            store.query(collection, [(field, "in", chunk)])
            for chunk in chunks
        )
    )
    return [doc for page in pages for doc in page]


_DOCUMENT_ID_FIELDS = (
    "event_id",
    "detector_run_id",
    "signal_id",
    "workflow_run_id",
    "model_call_id",
    "plan_id",
    "action_id",
    "verification_run_id",
    "intervention_request_id",
    "merchant_instruction_id",
    "goal_amendment_id",
    "goal_revision_id",
)


def _deduplicate_documents(documents: list[dict]) -> list[dict]:
    result: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for index, document in enumerate(documents):
        identity = next(
            (
                (field, str(document[field]))
                for field in _DOCUMENT_ID_FIELDS
                if document.get(field)
            ),
            ("row", str(index)),
        )
        if identity in seen:
            continue
        seen.add(identity)
        result.append(document)
    return result


def _group_by(documents: list[dict], field: str) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for document in documents:
        value = document.get(field)
        if value is not None:
            grouped.setdefault(str(value), []).append(document)
    return grouped


def _group_by_plan_owner(
    documents: list[dict], run_by_plan_id: dict[str, str]
) -> dict[str, list[dict]]:
    """Group plan-linked artifacts under the run that executed their plan."""
    grouped: dict[str, list[dict]] = {}
    for document in documents:
        run_id = run_by_plan_id.get(str(document.get("plan_id") or ""))
        if run_id:
            grouped.setdefault(run_id, []).append(document)
    return grouped


def _documents_for_stores(documents: list[dict], store_ids: set[str]) -> list[dict]:
    """Keep only artifacts explicitly owned by the store; every production
    writer stamps ``store_id``, so an unscoped document is dropped rather than
    trusted (CLAUDE.md: every read must be scoped by store_id)."""
    return [
        document for document in documents if str(document.get("store_id")) in store_ids
    ]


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
        intervention_requests = await store.query(
            INTERVENTION_REQUESTS, [("incident_id", "==", incident_id)]
        )
        merchant_instructions = await store.query(
            MERCHANT_INSTRUCTIONS, [("incident_id", "==", incident_id)]
        )
        goal_amendments = await store.query(
            GOAL_AMENDMENTS, [("incident_id", "==", incident_id)]
        )
        goal_revisions = (
            await store.query(GOAL_REVISIONS, [("goal_id", "==", incident.get("goal_id"))])
            if incident.get("goal_id")
            else []
        )

        owned_store_ids = {str(incident.get("store_id") or "")}
        signals = _documents_for_stores(signals, owned_store_ids)
        detector_runs = _documents_for_stores(detector_runs, owned_store_ids)
        input_events = _documents_for_stores(input_events, owned_store_ids)
        agent_runs = _documents_for_stores(agent_runs, owned_store_ids)
        model_calls = _documents_for_stores(model_calls, owned_store_ids)
        plans = _documents_for_stores(plans, owned_store_ids)
        actions = _documents_for_stores(actions, owned_store_ids)
        generated_events = _documents_for_stores(generated_events, owned_store_ids)
        verifications = _documents_for_stores(verifications, owned_store_ids)
        intervention_requests = _documents_for_stores(
            intervention_requests, owned_store_ids
        )
        merchant_instructions = _documents_for_stores(
            merchant_instructions, owned_store_ids
        )
        goal_amendments = _documents_for_stores(goal_amendments, owned_store_ids)
        goal_revisions = _documents_for_stores(goal_revisions, owned_store_ids)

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
            intervention_requests=intervention_requests,
            merchant_instructions=merchant_instructions,
            goal_amendments=goal_amendments,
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
                "intervention_requests": intervention_requests,
                "merchant_instructions": merchant_instructions,
                "goal_amendments": goal_amendments,
                "goal_revisions": sorted(
                    goal_revisions, key=lambda item: int(item.get("version", 0))
                ),
            },
            "trace_refs": trace_refs,
        }


async def assemble_incident_traces(
    store: DocumentStore,
    incidents: list[dict],
) -> dict[str, dict[str, Any]]:
    """Assemble many traces with collection-level reads instead of N+1 queries."""
    incident_ids = [
        str(incident["incident_id"])
        for incident in incidents
        if incident.get("incident_id")
    ]
    if not incident_ids:
        return {}
    owned_store_ids = {
        str(incident.get("store_id") or "") for incident in incidents
    }

    signal_ids = [
        str(incident["signal_id"])
        for incident in incidents
        if incident.get("signal_id")
    ]
    (
        incident_signals,
        referenced_signals,
        agent_runs,
        model_calls,
        plans,
        actions,
        verifications,
        intervention_requests,
        merchant_instructions,
        goal_amendments,
        goal_revisions,
    ) = await asyncio.gather(
        _query_by_values(store, SIGNALS, "incident_id", incident_ids),
        _query_by_values(store, SIGNALS, "signal_id", signal_ids),
        _query_by_values(store, AGENT_RUNS, "incident_id", incident_ids),
        _query_by_values(store, MODEL_CALLS, "incident_id", incident_ids),
        _query_by_values(store, PLANS, "incident_id", incident_ids),
        _query_by_values(store, ACTIONS, "incident_id", incident_ids),
        _query_by_values(store, VERIFICATIONS, "incident_id", incident_ids),
        _query_by_values(store, INTERVENTION_REQUESTS, "incident_id", incident_ids),
        _query_by_values(store, MERCHANT_INSTRUCTIONS, "incident_id", incident_ids),
        _query_by_values(store, GOAL_AMENDMENTS, "incident_id", incident_ids),
        _query_by_values(
            store,
            GOAL_REVISIONS,
            "goal_id",
            [str(item["goal_id"]) for item in incidents if item.get("goal_id")],
        ),
    )
    signals = _deduplicate_documents(
        _documents_for_stores(incident_signals + referenced_signals, owned_store_ids)
    )
    agent_runs = _documents_for_stores(agent_runs, owned_store_ids)
    model_calls = _documents_for_stores(model_calls, owned_store_ids)
    plans = _documents_for_stores(plans, owned_store_ids)
    actions = _documents_for_stores(actions, owned_store_ids)
    verifications = _documents_for_stores(verifications, owned_store_ids)
    intervention_requests = _documents_for_stores(
        intervention_requests, owned_store_ids
    )
    merchant_instructions = _documents_for_stores(
        merchant_instructions, owned_store_ids
    )
    goal_amendments = _documents_for_stores(goal_amendments, owned_store_ids)
    goal_revisions = _documents_for_stores(goal_revisions, owned_store_ids)
    signals_by_incident = _group_by(signals, "incident_id")
    signals_by_id = {
        str(signal["signal_id"]): signal for signal in signals if signal.get("signal_id")
    }

    correlations = [
        str(incident["correlation_id"])
        for incident in incidents
        if incident.get("correlation_id")
    ]
    detector_run_ids = [
        str(signal["detector_run_id"])
        for signal in signals
        if signal.get("detector_run_id")
    ]
    detector_by_id_rows, detector_by_correlation_rows = await asyncio.gather(
        _query_by_values(store, DETECTOR_RUNS, "detector_run_id", detector_run_ids),
        _query_by_values(store, DETECTOR_RUNS, "correlation_id", correlations),
    )
    detector_runs = _deduplicate_documents(
        _documents_for_stores(
            detector_by_id_rows + detector_by_correlation_rows,
            owned_store_ids,
        )
    )
    detector_runs_by_id = {
        str(run["detector_run_id"]): run
        for run in detector_runs
        if run.get("detector_run_id")
    }
    detector_runs_by_correlation = _group_by(detector_runs, "correlation_id")

    input_event_ids: list[str] = []
    for incident in incidents:
        if incident.get("root_trigger_id"):
            input_event_ids.append(str(incident["root_trigger_id"]))
    for run in detector_runs:
        input_event_ids.extend(str(event_id) for event_id in run.get("input_event_ids", []))
    generated_event_ids = [
        str(event_id)
        for action in actions
        for event_id in action.get("generated_event_ids", [])
    ]
    events = await _query_by_values(
        store,
        EVENTS,
        "event_id",
        input_event_ids + generated_event_ids,
    )
    events = _documents_for_stores(events, owned_store_ids)
    events_by_id = {
        str(event["event_id"]): event for event in events if event.get("event_id")
    }

    agent_runs_by_incident = _group_by(agent_runs, "incident_id")
    model_calls_by_incident = _group_by(model_calls, "incident_id")
    plans_by_incident = _group_by(plans, "incident_id")
    actions_by_incident = _group_by(actions, "incident_id")
    verifications_by_incident = _group_by(verifications, "incident_id")
    requests_by_incident = _group_by(intervention_requests, "incident_id")
    instructions_by_incident = _group_by(merchant_instructions, "incident_id")
    amendments_by_incident = _group_by(goal_amendments, "incident_id")
    revisions_by_goal = _group_by(goal_revisions, "goal_id")

    traces: dict[str, dict[str, Any]] = {}
    for incident in incidents:
        incident_id = str(incident.get("incident_id") or "")
        if not incident_id:
            continue
        incident_signals_for_trace = list(signals_by_incident.get(incident_id, []))
        referenced_signal = signals_by_id.get(str(incident.get("signal_id") or ""))
        if referenced_signal is not None and referenced_signal not in incident_signals_for_trace:
            incident_signals_for_trace.append(referenced_signal)

        trace_detector_runs: list[dict] = []
        for signal in incident_signals_for_trace:
            detector_run = detector_runs_by_id.get(str(signal.get("detector_run_id") or ""))
            if detector_run is not None and detector_run not in trace_detector_runs:
                trace_detector_runs.append(detector_run)
        correlation_id = str(incident.get("correlation_id") or "")
        for detector_run in detector_runs_by_correlation.get(correlation_id, []):
            if detector_run not in trace_detector_runs:
                trace_detector_runs.append(detector_run)

        trace_input_event_ids: list[str] = []
        if incident.get("root_trigger_id"):
            trace_input_event_ids.append(str(incident["root_trigger_id"]))
        for detector_run in trace_detector_runs:
            trace_input_event_ids.extend(
                str(event_id) for event_id in detector_run.get("input_event_ids", [])
            )
        input_events = [
            events_by_id[event_id]
            for event_id in dict.fromkeys(trace_input_event_ids)
            if event_id in events_by_id
        ]

        trace_agent_runs = sorted(
            agent_runs_by_incident.get(incident_id, []),
            key=lambda row: str(row.get("started_at") or ""),
        )
        trace_model_calls = sorted(
            model_calls_by_incident.get(incident_id, []),
            key=lambda row: str(row.get("started_at") or ""),
        )
        trace_plans = sorted(
            plans_by_incident.get(incident_id, []),
            key=lambda row: str(row.get("created_at") or row.get("_updated_at") or ""),
        )
        trace_actions = sorted(
            actions_by_incident.get(incident_id, []),
            key=lambda row: str(row.get("started_at") or ""),
        )
        trace_generated_events = [
            events_by_id[str(event_id)]
            for action in trace_actions
            for event_id in action.get("generated_event_ids", [])
            if str(event_id) in events_by_id
        ]
        trace_verifications = sorted(
            verifications_by_incident.get(incident_id, []),
            key=lambda row: str(
                row.get("evaluated_at") or row.get("scheduled_for") or ""
            ),
        )
        timeline = _build_timeline(
            incident=incident,
            input_events=input_events,
            detector_runs=trace_detector_runs,
            signals=incident_signals_for_trace,
            agent_runs=trace_agent_runs,
            model_calls=trace_model_calls,
            plans=trace_plans,
            actions=trace_actions,
            generated_events=trace_generated_events,
            verifications=trace_verifications,
            intervention_requests=requests_by_incident.get(incident_id, []),
            merchant_instructions=instructions_by_incident.get(incident_id, []),
            goal_amendments=amendments_by_incident.get(incident_id, []),
        )
        trace_refs = _collect_trace_refs(
            input_events + trace_generated_events,
            trace_agent_runs,
            trace_model_calls,
            trace_actions,
            trace_verifications,
        )
        traces[incident_id] = {
            "incident_id": incident_id,
            "correlation_id": correlation_id,
            "root_trigger_id": incident.get("root_trigger_id"),
            "goal_id": incident.get("goal_id"),
            "status": incident.get("status"),
            "timeline": timeline,
            "artifacts": {
                "incident": incident,
                "events": input_events,
                "detector_runs": trace_detector_runs,
                "signals": incident_signals_for_trace,
                "agent_runs": trace_agent_runs,
                "model_calls": trace_model_calls,
                "plans": trace_plans,
                "actions": trace_actions,
                "generated_events": trace_generated_events,
                "verifications": trace_verifications,
                "intervention_requests": requests_by_incident.get(incident_id, []),
                "merchant_instructions": instructions_by_incident.get(incident_id, []),
                "goal_amendments": amendments_by_incident.get(incident_id, []),
                "goal_revisions": sorted(
                    revisions_by_goal.get(str(incident.get("goal_id") or ""), []),
                    key=lambda item: int(item.get("version", 0)),
                ),
            },
            "trace_refs": trace_refs,
        }
    return traces


def _executed_plan_ids(runs: list[dict], plans: list[dict]) -> list[str]:
    """The plans these runs actually executed — the only ones with later artifacts.

    Every candidate plan's id would multiply the Firestore ``in`` chunks by the
    number of plans per run for nothing: only the selected plan ever grows an
    action ledger row or a verification.
    """
    plan_ids = [
        str(run["selected_plan_id"]) for run in runs if run.get("selected_plan_id")
    ]
    plan_ids.extend(
        str(plan["plan_id"])
        for plan in plans
        if plan.get("plan_id")
        and (plan.get("selected") is True or str(plan.get("status") or "") == "EXECUTED")
    )
    return list(dict.fromkeys(plan_ids))


async def assemble_run_traces(
    store: DocumentStore,
    runs: list[dict],
) -> dict[str, dict[str, Any]]:
    """Assemble the timeline of strategic runs that never opened an incident.

    A ``goal_activated`` / ``daily_review`` run (PRD 9.2 point 5, 9.3) executes a
    real plan without a detector signal or an incident, so every artifact it
    produced is reachable only by ``workflow_run_id`` — the incident-keyed
    assembly above finds nothing. Same stage vocabulary, same artifact envelope;
    the ``incident`` slot is an empty mapping and ``status`` is ``None`` because
    a strategic run has no incident state machine to report.

    What a run produced is keyed on the run; what happened to its decision
    AFTERWARDS is keyed on the plan — see ``_executed_plan_ids``.
    """
    run_ids = [
        str(run["workflow_run_id"]) for run in runs if run.get("workflow_run_id")
    ]
    if not run_ids:
        return {}
    owned_store_ids = {str(run.get("store_id") or "") for run in runs}
    correlations = [str(run.get("correlation_id") or "") for run in runs]
    goal_ids = [str(run.get("goal_id") or "") for run in runs]

    model_calls, plans, detector_rows, goal_revisions = await asyncio.gather(
        _query_by_values(store, MODEL_CALLS, "workflow_run_id", run_ids),
        _query_by_values(store, PLANS, "workflow_run_id", run_ids),
        _query_by_values(store, DETECTOR_RUNS, "correlation_id", correlations),
        _query_by_values(store, GOAL_REVISIONS, "goal_id", goal_ids),
    )
    model_calls = _documents_for_stores(model_calls, owned_store_ids)
    plans = _documents_for_stores(plans, owned_store_ids)
    detector_runs = _deduplicate_documents(
        _documents_for_stores(detector_rows, owned_store_ids)
    )
    goal_revisions = _documents_for_stores(goal_revisions, owned_store_ids)

    # An incident trace reaches an executed plan's LATER artifacts through
    # ``incident_id``. A strategic run has no incident, and its own
    # ``workflow_run_id`` cannot answer for them: a verification is evaluated by
    # its own bounded run (PRD 24.3), which rewrites the verification
    # document's ``workflow_run_id`` to that run's id, and the rollback it may
    # order is filed in the action ledger under that same verification run.
    # Keyed on the planning run, an evaluated verdict and the reversal it
    # triggered would both vanish — the merchant would read "Measuring results"
    # forever beside a change that had already been undone in the store. The
    # stable link is the plan the decision executed, which no later run rewrites.
    run_by_plan_id = {
        str(run["selected_plan_id"]): str(run.get("workflow_run_id") or "")
        for run in runs
        if run.get("selected_plan_id")
    }
    run_by_plan_id.update(
        {
            str(plan["plan_id"]): str(plan.get("workflow_run_id") or "")
            for plan in plans
            if plan.get("plan_id")
        }
    )
    executed_plan_ids = _executed_plan_ids(runs, plans)
    actions, verifications = await asyncio.gather(
        _query_by_values(store, ACTIONS, "plan_id", executed_plan_ids),
        _query_by_values(store, VERIFICATIONS, "plan_id", executed_plan_ids),
    )
    actions = _documents_for_stores(actions, owned_store_ids)
    verifications = _documents_for_stores(verifications, owned_store_ids)

    event_ids = [str(run.get("root_trigger_id") or "") for run in runs]
    for detector_run in detector_runs:
        event_ids.extend(str(value) for value in detector_run.get("input_event_ids", []))
    generated_event_ids = [
        str(event_id)
        for action in actions
        for event_id in action.get("generated_event_ids", [])
    ]
    events = _documents_for_stores(
        await _query_by_values(store, EVENTS, "event_id", event_ids + generated_event_ids),
        owned_store_ids,
    )
    events_by_id = {
        str(event["event_id"]): event for event in events if event.get("event_id")
    }

    calls_by_run = _group_by(model_calls, "workflow_run_id")
    plans_by_run = _group_by(plans, "workflow_run_id")
    actions_by_run = _group_by_plan_owner(actions, run_by_plan_id)
    verifications_by_run = _group_by_plan_owner(verifications, run_by_plan_id)
    detector_runs_by_correlation = _group_by(detector_runs, "correlation_id")
    revisions_by_goal = _group_by(goal_revisions, "goal_id")

    traces: dict[str, dict[str, Any]] = {}
    for run in runs:
        run_id = str(run.get("workflow_run_id") or "")
        if not run_id:
            continue
        correlation_id = str(run.get("correlation_id") or "")
        trace_detector_runs = list(detector_runs_by_correlation.get(correlation_id, []))
        trace_input_event_ids: list[str] = []
        if run.get("root_trigger_id"):
            trace_input_event_ids.append(str(run["root_trigger_id"]))
        for detector_run in trace_detector_runs:
            trace_input_event_ids.extend(
                str(event_id) for event_id in detector_run.get("input_event_ids", [])
            )
        input_events = [
            events_by_id[event_id]
            for event_id in dict.fromkeys(trace_input_event_ids)
            if event_id in events_by_id
        ]
        trace_model_calls = sorted(
            calls_by_run.get(run_id, []),
            key=lambda row: str(row.get("started_at") or ""),
        )
        trace_plans = sorted(
            plans_by_run.get(run_id, []),
            key=lambda row: str(row.get("created_at") or row.get("_updated_at") or ""),
        )
        trace_actions = sorted(
            actions_by_run.get(run_id, []),
            key=lambda row: str(row.get("started_at") or ""),
        )
        trace_generated_events = [
            events_by_id[str(event_id)]
            for action in trace_actions
            for event_id in action.get("generated_event_ids", [])
            if str(event_id) in events_by_id
        ]
        trace_verifications = sorted(
            verifications_by_run.get(run_id, []),
            key=lambda row: str(row.get("evaluated_at") or row.get("scheduled_for") or ""),
        )
        timeline = _build_timeline(
            incident=None,
            input_events=input_events,
            detector_runs=trace_detector_runs,
            signals=[],
            agent_runs=[run],
            model_calls=trace_model_calls,
            plans=trace_plans,
            actions=trace_actions,
            generated_events=trace_generated_events,
            verifications=trace_verifications,
        )
        traces[run_id] = {
            "incident_id": "",
            "workflow_run_id": run_id,
            "trigger_type": run.get("trigger_type"),
            "correlation_id": correlation_id,
            "root_trigger_id": run.get("root_trigger_id"),
            "goal_id": run.get("goal_id"),
            "status": None,
            "timeline": timeline,
            "artifacts": {
                "incident": {},
                "events": input_events,
                "detector_runs": trace_detector_runs,
                "signals": [],
                "agent_runs": [run],
                "model_calls": trace_model_calls,
                "plans": trace_plans,
                "actions": trace_actions,
                "generated_events": trace_generated_events,
                "verifications": trace_verifications,
                "intervention_requests": [],
                "merchant_instructions": [],
                "goal_amendments": [],
                "goal_revisions": sorted(
                    revisions_by_goal.get(str(run.get("goal_id") or ""), []),
                    key=lambda item: int(item.get("version", 0)),
                ),
            },
            "trace_refs": _collect_trace_refs(
                input_events + trace_generated_events,
                [run],
                trace_model_calls,
                trace_actions,
                trace_verifications,
            ),
        }
    return traces


async def assemble_run_trace(
    store: DocumentStore, workflow_run_id: str
) -> dict[str, Any] | None:
    """Return the timeline of one incident-less strategic run (None if absent)."""
    run = await store.get(AGENT_RUNS, workflow_run_id)
    if run is None:
        return None
    with business_span("agent_run.trace", {"workflow_run_id": workflow_run_id}):
        traces = await assemble_run_traces(store, [run])
    return traces.get(workflow_run_id)


def _build_timeline(
    *,
    incident: dict | None,
    input_events: list[dict],
    detector_runs: list[dict],
    signals: list[dict],
    agent_runs: list[dict],
    model_calls: list[dict],
    plans: list[dict],
    actions: list[dict],
    generated_events: list[dict],
    verifications: list[dict],
    intervention_requests: list[dict] | None = None,
    merchant_instructions: list[dict] | None = None,
    goal_amendments: list[dict] | None = None,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    intervention_requests = intervention_requests or []
    merchant_instructions = merchant_instructions or []
    goal_amendments = goal_amendments or []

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

    if incident is not None:
        entries.append(
            _entry(
                "incident_opened",
                incident.get("opened_at"),
                "incident",
                incident.get("incident_id"),
                incident,
            )
        )

    for request in intervention_requests:
        entries.append(
            _entry(
                "intervention_requested",
                request.get("created_at") or request.get("_updated_at"),
                "intervention_request",
                request.get("intervention_request_id"),
                request,
            )
        )

    for instruction in merchant_instructions:
        entries.append(
            _entry(
                "merchant_instruction",
                instruction.get("created_at") or instruction.get("_updated_at"),
                "merchant_instruction",
                instruction.get("merchant_instruction_id"),
                instruction,
            )
        )
        if instruction.get("compiled_at"):
            entries.append(
                _entry(
                    "directive_compiled",
                    instruction.get("compiled_at"),
                    "merchant_instruction",
                    instruction.get("merchant_instruction_id"),
                    {
                        "status": instruction.get("status"),
                        "directive": instruction.get("directive"),
                        "compiled_goal_version": instruction.get(
                            "compiled_goal_version"
                        ),
                    },
                )
            )

    for amendment in goal_amendments:
        entries.append(
            _entry(
                "goal_amendment_proposed",
                amendment.get("created_at") or amendment.get("_updated_at"),
                "goal_amendment",
                amendment.get("goal_amendment_id"),
                amendment,
            )
        )
        if amendment.get("confirmed_at"):
            entries.append(
                _entry(
                    "goal_amendment_confirmed",
                    amendment.get("confirmed_at"),
                    "goal_amendment",
                    amendment.get("goal_amendment_id"),
                    {
                        "from_version": amendment.get("base_goal_version"),
                        "to_version": amendment.get("proposed_goal_version"),
                        "effect": amendment.get("effect"),
                        "change": amendment.get("change"),
                    },
                )
            )
        if amendment.get("reevaluated_at"):
            entries.append(
                _entry(
                    "goal_reevaluated",
                    amendment.get("reevaluated_at"),
                    "goal_amendment",
                    amendment.get("goal_amendment_id"),
                    amendment.get("reevaluation_result") or {},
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
                run.get("business_started_at") or run.get("started_at"),
                "agent_run",
                run_id,
                {**run, "model_calls": calls_by_run.get(run_id, [])},
                trace_id=run.get("trace_id"),
            )
        )

    for plan in plans:
        plan_id = plan.get("plan_id")
        when = (
            plan.get("business_created_at")
            or plan.get("created_at")
            or plan.get("_updated_at")
        )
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
                action.get("business_started_at") or action.get("started_at"),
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
                verification.get("business_scheduled_for")
                or verification.get("scheduled_for")
                or verification.get("_updated_at"),
                "verification",
                ver_id,
                verification,
                trace_id=verification.get("trace_id"),
                span_id=verification.get("span_id"),
            )
        )
        if verification.get("kind") == POST_ROLLBACK_KIND:
            # The post-rollback read (PRD 9.5 natural experiment) has no
            # outcome and no next decision: it renders as a result entry that
            # carries its attribution, and never closes the timeline.
            if verification.get("evaluated_at"):
                entries.append(
                    _entry(
                        "verification_result",
                        verification.get("business_evaluated_at")
                        or verification.get("evaluated_at"),
                        "verification",
                        ver_id,
                        {
                            "kind": POST_ROLLBACK_KIND,
                            "source_verification_id": verification.get(
                                "source_verification_id"
                            ),
                            "primary_metric": verification.get("primary_metric"),
                            "attribution": verification.get("attribution"),
                            "observed_value": verification.get("observed_value"),
                            "baseline_value": verification.get("baseline_value"),
                        },
                        trace_id=verification.get("trace_id"),
                    )
                )
            continue
        if verification.get("outcome"):
            evaluated_display = verification.get("business_evaluated_at") or verification.get(
                "evaluated_at"
            )
            entries.append(
                _entry(
                    "verification_result",
                    evaluated_display,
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
            last_verification_at = evaluated_display
            next_decision = verification.get("next_decision") or next_decision

    # Outbound decision notices (design extension, Telegram channel): every
    # attempt the runtime persisted on the incident, sent or failed. Ranked
    # by what caused them (see ``_timeline_rank``): an ACTION_EXECUTED notice
    # after the verification was scheduled, a ROLLED_BACK notice after the
    # verification result that triggered the rollback.
    for notification in (incident or {}).get("notifications") or []:
        if not isinstance(notification, dict):
            continue
        entries.append(
            _entry(
                "notification_sent",
                notification.get("at"),
                "notification",
                notification.get("external_ref"),
                notification,
            )
        )

    # A strategic run has no incident, so it has no terminal incident decision:
    # its timeline closes on the verification result like any other read.
    if incident is None:
        entries.sort(key=lambda e: (_timeline_rank(e), e["occurred_at"]))
        return entries

    status = str(incident.get("status", ""))
    if status == "CLOSED_BY_MERCHANT":
        entries.append(
            _entry(
                "merchant_terminal_decision",
                incident.get("_updated_at"),
                "incident",
                incident.get("incident_id"),
                {
                    "status": status,
                    "merchant_disposition": incident.get("merchant_disposition"),
                },
            )
        )
    if status in TERMINAL_STATUSES or next_decision:
        entries.append(
            _entry(
                "terminal_decision",
                incident.get("business_resolved_at")
                or incident.get("resolved_at")
                or last_verification_at
                or incident.get("_updated_at"),
                "incident",
                incident.get("incident_id"),
                {"status": status, "next_decision": next_decision},
            )
        )

    entries.sort(key=lambda e: (_timeline_rank(e), e["occurred_at"]))
    return entries


def _timeline_rank(entry: dict[str, Any]) -> float:
    """Stage rank, with outbound notices placed after their cause.

    ``notification_sent`` sits after ``verification_scheduled`` in
    ``STAGE_ORDER`` — right for ``ACTION_EXECUTED`` (the merchant is told
    once the action is live and its check is booked). A ``ROLLED_BACK``
    notice is caused by a verification verdict, so it ranks just after
    ``verification_result`` (and before the terminal decision): the timeline
    must never say the merchant was told about a rollback before the verdict
    that triggered it existed (PRD 22.3).
    """
    rank = float(_STAGE_RANK[entry["stage"]])
    if entry["stage"] == "notification_sent":
        kind = (entry.get("data") or {}).get("kind")
        if kind != "ACTION_EXECUTED":
            rank = _STAGE_RANK["verification_result"] + 0.5
    return rank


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
