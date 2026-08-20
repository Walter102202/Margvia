"""PRD section 24/27 traceability — trace propagation, roll-ups, orphans, prompt policy.

Covers: HTTP / bus / task trace propagation asserted with the in-memory span
exporter; deferred verification as a NEW trace linked by ids; ModelCallSummary
-> AgentRunSummary roll-ups exact; cost roll-ups call -> run -> incident ->
goal with no double counting; the orphan check (every action / verification /
model call reachable from its goal via ids); and the PRD 24.8 scan asserting
no full prompt body in any persisted document or span attribute.
"""

from __future__ import annotations

from decimal import Decimal

from margvia_agents.agents import (
    action_planner,
    commerce_director,
    objective_compiler,
    risk_auditor,
    verifier_summary,
)
from margvia_agents.graph import CONTEXT_HEADER, REPAIR_HEADER, STAGE_MARKER_PREFIX

from .conftest import (
    Chain,
    decode_push_envelope,
    dump_all_documents,
    find_span,
    incident_verification,
    reactive_incident,
    requests_to,
    signal_run,
    span_attr,
    span_trace_id,
    traceparent_trace_id,
)

ALL_SPECS = (
    objective_compiler.spec(),
    commerce_director.spec(),
    action_planner.spec(),
    risk_auditor.spec(),
    verifier_summary.spec(),
)

USAGE_CATEGORIES = (
    "prompt_tokens",
    "candidate_tokens",
    "cached_content_tokens",
    "tool_use_prompt_tokens",
    "thought_tokens",
    "total_tokens",
)


def _dec(value: object) -> Decimal:
    return Decimal(str(value))


# --- trace propagation over HTTP, bus and tasks (PRD 19.6) -----------------------------------------


async def test_one_trace_spans_ingest_bus_agent_run_and_tool_execution(chain: Chain) -> None:
    """Same trace parentage: commerce ingest -> bus push -> agent run -> tool call."""
    run = await signal_run(chain)
    ingest = find_span(chain, "commerce.ingest_inventory_adjustment", sku="HAIR-OIL-100")
    worker = find_span(chain, "signal_worker.ingest", event_id=chain.adjustment_event_id)
    agent = find_span(chain, "agent_run", workflow_run_id=run["workflow_run_id"])
    tool = find_span(chain, "tool.execute", workflow_run_id=run["workflow_run_id"])

    trace_id = span_trace_id(ingest)
    assert span_trace_id(worker) == trace_id, "bus hop continued the ingest trace"
    assert agent.parent is not None, "the agent run is not a root span"
    assert span_trace_id(agent) == trace_id, "agent-run push continued the same trace"
    assert span_trace_id(tool) == trace_id, "tool execution HTTP hop continued the trace"
    # The persisted audit artifacts reference exactly this technical trace.
    assert run["trace_id"] == trace_id
    plan = await chain.store.get("plans", run["selected_plan_id"])
    assert plan is not None
    assert plan["trace_id"] == trace_id


async def test_wire_carriers_transport_w3c_trace_context(chain: Chain) -> None:
    """traceparent travels in bus message attributes, HTTP headers and task headers."""
    run = await signal_run(chain)
    trace_id = run["trace_id"]

    # Bus hop (Pub/Sub-push envelope): trace context in the message ATTRIBUTES.
    pushed = [
        decode_push_envelope(request)
        for request in requests_to(chain, "/internal/events/push")
    ]
    adjustment_pushes = [
        attributes
        for payload, attributes in pushed
        if payload.get("event_id") == chain.adjustment_event_id
    ]
    assert len(adjustment_pushes) == 1
    assert traceparent_trace_id(adjustment_pushes[0]) == trace_id
    assert adjustment_pushes[0]["root_trigger_id"] == chain.adjustment_event_id
    assert adjustment_pushes[0]["event_type"] == "inventory.adjusted"

    # business-signals hop: causal ids + trace context in the attributes.
    signal_pushes = [
        (payload, attributes)
        for payload, attributes in (
            decode_push_envelope(request)
            for request in requests_to(chain, "/internal/agent-runs/push")
        )
        if payload.get("trigger_type") == "signal"
    ]
    assert len(signal_pushes) == 1
    signal_payload, signal_attributes = signal_pushes[0]
    assert signal_payload["incident_id"] == run["incident_id"]
    assert traceparent_trace_id(signal_attributes) == trace_id

    # HTTP hop (plan execution): traceparent HEADER on the internal request.
    plan_requests = [
        request
        for request in requests_to(chain, "/internal/plans/execute")
        if request.json()["plan"]["plan_id"] == run["selected_plan_id"]
    ]
    assert len(plan_requests) == 1
    assert traceparent_trace_id(plan_requests[0].headers) == trace_id

    # Task hop (deferred verification): the enqueue-time context rides the task headers.
    verification = await incident_verification(chain)
    task_requests = requests_to(
        chain, f"/internal/verifications/{verification['verification_run_id']}/run"
    )
    assert len(task_requests) == 1
    assert traceparent_trace_id(task_requests[0].headers) == trace_id


async def test_deferred_verification_starts_a_new_trace_linked_by_ids(chain: Chain) -> None:
    """PRD 24.3: the verification is a NEW bounded trace, joined through ids only."""
    verification = await incident_verification(chain)
    planning_run = await signal_run(chain)
    verifier_runs = await chain.store.query(
        "agent_runs", [("trigger_ref", "==", verification["verification_run_id"])]
    )
    assert len(verifier_runs) == 1
    verifier_run = verifier_runs[0]
    assert verifier_run["trigger_type"] == "verification"

    # New technical trace: 32-hex ids that differ from the planning trace.
    assert verifier_run["trace_id"] is not None
    assert len(verifier_run["trace_id"]) == 32
    assert verifier_run["trace_id"] != planning_run["trace_id"]
    span = find_span(
        chain,
        "verification.run",
        verification_run_id=verification["verification_run_id"],
    )
    assert span.parent is None, "the verification span is the root of its own trace"
    assert span_trace_id(span) == verifier_run["trace_id"]
    assert span_attr(span, "workflow_run_id") == verifier_run["workflow_run_id"]

    # The link back is by stable ids (PRD 24.3): goal, incident, plan, action,
    # correlation and root trigger all join the two traces.
    assert verification["workflow_run_id"] == verifier_run["workflow_run_id"]
    assert verification["goal_id"] == chain.goal_id
    assert verification["incident_id"] == planning_run["incident_id"]
    assert verification["plan_id"] == planning_run["selected_plan_id"]
    assert verification["correlation_id"] == planning_run["correlation_id"]
    assert verification["root_trigger_id"] == chain.adjustment_event_id
    assert verification["trace_id"] == verifier_run["trace_id"]


# --- ModelCallSummary -> AgentRunSummary -> cost ledger (PRD 24.5-24.7) ----------------------------


async def test_model_calls_roll_up_exactly_into_run_summaries(chain: Chain) -> None:
    """Counts, token totals and cost on every AgentRunSummary equal its calls' sums."""
    runs = await chain.store.query("agent_runs")
    assert runs, "bounded runs were recorded"
    for run in runs:
        calls = await chain.store.query(
            "model_calls", [("workflow_run_id", "==", run["workflow_run_id"])]
        )
        assert run["model_call_count"] == len(calls), run["workflow_run_id"]
        for category in USAGE_CATEGORIES:
            assert run["token_totals"][category] == sum(
                call["usage"][category] for call in calls
            ), (run["workflow_run_id"], category)
        assert _dec(run["estimated_model_cost_usd"]) == sum(
            (_dec(call["estimated_cost_usd"]) for call in calls), Decimal(0)
        )
        stages = {call["agent_stage"] for call in calls}
        assert stages <= set(run["agents_visited"])
        # 100% of runs finalized with a summary and a technical trace reference.
        assert run["status"] != "RUNNING"
        assert run["completed_at"] is not None
        assert run["trace_id"], "every deterministic run has a trace reference"


async def test_every_model_call_has_usage_pricing_version_and_adk_ids(chain: Chain) -> None:
    """PRD 24.5: usage from usage_metadata, versioned deterministic cost, ADK ids."""
    calls = await chain.store.query("model_calls")
    assert calls
    for call in calls:
        assert call["status"] == "SUCCESS"
        assert call["usage"] is not None
        assert call["usage"]["total_tokens"] > 0
        assert call["pricing_catalog_version"], "cost is versioned (PRD 24.7)"
        assert call["estimated_cost_usd"] is not None
        assert _dec(call["estimated_cost_usd"]) > 0
        assert call["model"] == "fake-gemini"
        assert call["adk_session_id"]
        assert call["adk_invocation_id"]
        assert call["adk_event_id"]
        assert call["prompt_template_id"]
        assert call["prompt_template_hash"]
        assert call["trace_id"] and call["span_id"]


async def test_cost_rolls_up_without_double_counting(chain: Chain) -> None:
    """Cost ledger call -> run -> incident -> goal: partitions of one call set (PRD 24.7)."""
    goal_calls = await chain.store.query(
        "model_calls", [("goal_id", "==", chain.goal_id)]
    )
    assert goal_calls
    expected_total = sum(
        (_dec(call["estimated_cost_usd"]) for call in goal_calls), Decimal(0)
    )

    async with chain.commerce_client() as client:
        response = await client.get(f"/v1/goals/{chain.goal_id}/costs")
    assert response.status_code == 200
    costs = response.json()

    assert costs["total"]["model_call_count"] == len(goal_calls)
    assert _dec(costs["total"]["estimated_cost_usd"]) == expected_total
    # Per-run, per-incident and per-day groups are partitions: their sums equal
    # the total exactly — nothing is counted twice (PRD section 27).
    for level in ("by_run", "by_incident", "by_day"):
        rows = costs[level]
        assert sum((_dec(row["estimated_cost_usd"]) for row in rows), Decimal(0)) == (
            expected_total
        ), level
        assert sum(row["model_call_count"] for row in rows) == len(goal_calls), level

    # Incident cost equals the sum of that incident's workflow-run costs.
    incident = await reactive_incident(chain)
    incident_rows = [
        row for row in costs["by_incident"] if row["incident_id"] == incident["incident_id"]
    ]
    assert len(incident_rows) == 1
    incident_runs = await chain.store.query(
        "agent_runs", [("incident_id", "==", incident["incident_id"])]
    )
    assert _dec(incident_rows[0]["estimated_cost_usd"]) == sum(
        (_dec(run["estimated_model_cost_usd"]) for run in incident_runs), Decimal(0)
    )
    assert costs["total"]["agent_run_count"] == len(
        await chain.store.query("agent_runs", [("goal_id", "==", chain.goal_id)])
    )

    # The goal-creating compile run is deliberately outside the goal ledger:
    # it ran before the goal existed, so goal totals exclude exactly its calls.
    all_calls = await chain.store.query("model_calls")
    compile_calls = [call for call in all_calls if call["goal_id"] is None]
    assert len(all_calls) == len(goal_calls) + len(compile_calls)
    assert len(compile_calls) == 1


# --- orphan check (PRD 24.9) -----------------------------------------------------------------------


async def test_no_orphan_actions_verifications_or_model_calls(chain: Chain) -> None:
    """Every action, verification and model call is reachable from its goal via ids."""
    runs = {run["workflow_run_id"]: run for run in await chain.store.query("agent_runs")}
    plans = {plan["plan_id"]: plan for plan in await chain.store.query("plans")}
    incidents = {
        incident["incident_id"]: incident
        for incident in await chain.store.query("incidents")
    }

    for call in await chain.store.query("model_calls"):
        run = runs.get(call["workflow_run_id"])
        assert run is not None, f"model call {call['model_call_id']} has no run"
        assert call["goal_id"] == run["goal_id"]
        assert call["incident_id"] == run["incident_id"]
        if run["trigger_ref"].startswith("compile:"):
            # The Objective Compiler runs before its goal exists (it creates it).
            assert call["goal_id"] is None
        else:
            assert call["goal_id"] == chain.goal_id

    for action in await chain.store.query("actions"):
        assert action["goal_id"] == chain.goal_id, f"orphan action {action['action_id']}"
        plan = plans.get(action["plan_id"])
        assert plan is not None and plan["goal_id"] == chain.goal_id
        run = runs.get(action["workflow_run_id"])
        assert run is not None and run["goal_id"] == chain.goal_id
        if action["incident_id"]:
            assert action["incident_id"] in incidents
        for event_id in action["generated_event_ids"]:
            event = await chain.store.get("events", event_id)
            assert event is not None
            assert event["causation_ref"]["artifact_id"] == action["action_id"]

    for verification in await chain.store.query("verifications"):
        assert verification["goal_id"] == chain.goal_id
        assert verification["workflow_run_id"] in runs
        assert verification["plan_id"] in plans
        if verification["incident_id"]:
            assert verification["incident_id"] in incidents
        for action_id in verification.get("action_ids") or []:
            assert await chain.store.get("actions", action_id) is not None

    # Downward navigation from the goal (PRD 24.9 both directions).
    for incident in incidents.values():
        assert incident["goal_id"] == chain.goal_id
        assert set(incident["workflow_run_ids"]) <= set(runs)
    for run in runs.values():
        if not run["trigger_ref"].startswith("compile:"):
            assert run["goal_id"] == chain.goal_id


async def test_incident_business_trace_endpoint_is_complete(chain: Chain) -> None:
    """The section 22.3 timeline navigates root event -> ... -> verification."""
    incident = await reactive_incident(chain)
    async with chain.commerce_client() as client:
        response = await client.get(f"/v1/incidents/{incident['incident_id']}/trace")
    assert response.status_code == 200
    trace = response.json()

    assert trace["goal_id"] == chain.goal_id
    assert trace["root_trigger_id"] == chain.adjustment_event_id
    artifacts = trace["artifacts"]
    for key in (
        "events",
        "detector_runs",
        "signals",
        "agent_runs",
        "model_calls",
        "plans",
        "actions",
        "generated_events",
        "verifications",
    ):
        assert artifacts[key], f"trace artifacts missing {key}"

    stages = {entry["stage"] for entry in trace["timeline"]}
    assert {
        "raw_event",
        "detector_run",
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
    } <= stages, stages


# --- prompt and reasoning-content policy (PRD 24.8) -------------------------------------------------


async def test_no_prompt_bodies_in_any_persisted_document_or_span(chain: Chain) -> None:
    """Scan EVERY persisted document and span attribute for prompt-template bodies."""
    import json as jsonlib

    forbidden = {STAGE_MARKER_PREFIX.strip(), CONTEXT_HEADER, REPAIR_HEADER}
    for spec in ALL_SPECS:
        lines = [
            line.strip()
            for line in spec.instruction.splitlines()
            if len(line.strip()) >= 30 and not line.startswith(STAGE_MARKER_PREFIX)
        ]
        assert lines, f"no distinctive instruction line for {spec.name}"
        forbidden.add(max(lines, key=len))

    documents = await dump_all_documents(chain)
    assert {"events", "plans", "actions", "model_calls", "agent_runs"} <= set(documents)
    for collection, docs in documents.items():
        for doc in docs:
            blob = jsonlib.dumps(doc, default=str)
            for fragment in forbidden:
                assert fragment not in blob, (collection, fragment)

    for span in chain.spans:
        blob = jsonlib.dumps(dict(span.attributes or {}), default=str)
        for fragment in forbidden:
            assert fragment not in blob, (span.name, fragment)

    # Model-call records persist template identity, never the template body
    # (PRD 24.8): id + version + sha256 hash only.
    calls = await chain.store.query("model_calls")
    hashes = {call["prompt_template_hash"] for call in calls}
    assert all(len(item) == 64 for item in hashes)
    known_hashes = {spec.prompt_template_hash for spec in ALL_SPECS}
    assert hashes <= known_hashes
