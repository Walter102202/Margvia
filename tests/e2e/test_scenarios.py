"""Scenario end-to-end acceptance (build plan Task 5.2).

Every committed scenario runs through the REAL ScenarioEngine (reset + step —
the PRD section 23 Scenario Lab controls) against the in-process service trio,
on deterministic virtual time with every deferred task drained (see
``tests/e2e/_runner``).

- The seven individual scenarios are asserted against the full PRD section 25
  "Seven workflows" 23-point definition of done (one test per point, fanned
  out over the parametrized ``outcome`` fixture).
- ``weekly_autopilot`` is asserted against the PRD section 5 demo success
  goals (>= 3 materially different plans, >= 1 replan, >= 1 rollback, margin
  >= 0.30, marketing spend <= $300, no stockout, revenue >= baseline + 5%,
  zero manual approvals after activation, complete causal trail), plus the
  rollback-as-experiment invariants (one post-rollback read per rollback, the
  memory repeating a call only once the environment took the blame).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from margvia_domain.business_clock import business_day_open
from margvia_domain.marketing_ledger import build_marketing_ledger, goal_marketing_spend

from ._runner import ANCHOR, INTERNAL_TOKEN, STORE_ID, ScenarioResult
from .conftest import HOSTILE_ORDER

TRACE_ID_RE = re.compile(r"^[0-9a-f]{32}$")

#: PRD 16.2 simulation output fields persisted with every candidate plan.
SIMULATION_FIELDS = {
    "plan_id",
    "expected_incremental_revenue",
    "expected_gross_margin_pct",
    "expected_marketing_spend",
    "stockout_probability",
    "expected_downside",
    "confidence",
    "constraint_results",
    "risk_adjusted_score",
}

VERIFICATION_OUTCOMES = {
    "SUCCESS",
    "UNDERPERFORMING",
    "HARMFUL",
    "INCONCLUSIVE",
    "POLICY_BREACH",
}

#: PRD 9.5 outcome -> next decision mapping.
NEXT_DECISION_BY_OUTCOME = {
    "SUCCESS": {"RESOLVE"},
    "UNDERPERFORMING": {"REPLAN"},
    "HARMFUL": {"ROLLBACK_AND_REPLAN"},
    "INCONCLUSIVE": {"EXTEND_WINDOW"},
    "POLICY_BREACH": {"ROLLBACK_AND_MARK_CRITICAL"},
}

TERMINAL_STATUSES = {"RESOLVED", "FAILED", "POLICY_BLOCKED", "NO_ACTION"}

#: PRD 22.3 stages the Console trace must show for a fully-handled incident.
REQUIRED_TRACE_STAGES = [
    "raw_event",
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
]


# --- shared lookups --------------------------------------------------------------------------------


def triggered_detector_run(outcome: ScenarioResult) -> dict:
    """The unique TRIGGERED DetectorRun of the scenario's expected detector."""
    expected_type = outcome.expected["signal_type"]
    runs = [
        run
        for run in outcome.collection("detector_runs")
        if run.get("detector_name") == expected_type and run.get("decision") == "TRIGGERED"
    ]
    assert len(runs) == 1, (
        f"{outcome.scenario_id}: expected exactly one TRIGGERED {expected_type} "
        f"DetectorRun, got {len(runs)}"
    )
    return runs[0]


def planning_run(outcome: ScenarioResult) -> dict:
    """The bounded run that planned the expected incident (its first workflow run)."""
    incident = outcome.expected_incident()
    run_ids = incident.get("workflow_run_ids") or []
    assert run_ids, "incident carries its bounded workflow run ids"
    runs = [r for r in outcome.agent_runs if r.get("workflow_run_id") == run_ids[0]]
    assert len(runs) == 1
    return runs[0]


def run_plans(outcome: ScenarioResult, workflow_run_id: str) -> list[dict]:
    return [p for p in outcome.plans if p.get("workflow_run_id") == workflow_run_id]


def selected_plan(outcome: ScenarioResult) -> dict:
    run = planning_run(outcome)
    plans = [p for p in run_plans(outcome, run["workflow_run_id"]) if p.get("selected")]
    assert len(plans) == 1, "exactly one selected plan per bounded run"
    return plans[0]


def selected_verifications(outcome: ScenarioResult) -> list[dict]:
    """Verifications of the expected incident's selected plan (>= 1, ordered)."""
    incident = outcome.expected_incident()
    plan = selected_plan(outcome)
    docs = [
        v
        for v in outcome.incident_verifications(str(incident["incident_id"]))
        if v.get("plan_id") == plan["plan_id"]
    ]
    assert docs, "the executed plan scheduled at least one verification"
    return docs


def verification_deliveries(outcome: ScenarioResult, verification_id: str) -> list:
    path = f"/internal/verifications/{verification_id}/run"
    return [
        request
        for request in outcome.transport.requests
        if httpx.URL(request.url).path == path
    ]


def assert_complete_merchant_story(story: dict) -> None:
    assert story["goal_relevance"]["action_authorized"] is True
    assert story["what_happened"]
    assert story["business_impact"]
    assert story["decision"]["selected_action"]
    assert story["actions"]
    assert story["outcome"] or story["next_check"]


def test_scenario_exposes_one_complete_merchant_story(outcome: ScenarioResult) -> None:
    incident_id = str(outcome.expected_incident()["incident_id"])
    story = next(
        story for story in outcome.decisions if story["decision_id"] == incident_id
    )

    assert_complete_merchant_story(story)
    summary = outcome.operating_summary
    assert summary["sentence"]
    if summary["primary_story_id"] is not None:
        primary = next(
            item
            for item in outcome.decisions
            if item["story_id"] == summary["primary_story_id"]
        )
        assert summary["primary_headline"] == primary["headline"]


# --- scenario engine sanity -------------------------------------------------------------------------


def test_scenario_run_completed_without_errors(outcome: ScenarioResult) -> None:
    """The engine played every committed timeline entry through the real handlers."""
    assert outcome.run_doc["status"] == "completed"
    assert outcome.run_doc["errors"] == []
    assert outcome.run_doc["current_index"] == outcome.run_doc["total_entries"]
    events = [e for e in outcome.definition["timeline"] if e["kind"] != "expect"]
    assert len(outcome.injected_event_ids) == len(events)
    assert outcome.goal.get("status") == "active"
    assert not outcome.tasks.pending, "every deferred task was drained"


# --- PRD section 25 "Seven workflows" definition of done ---------------------------------------------


def test_dod_01_begins_with_persisted_raw_events(outcome: ScenarioResult) -> None:
    """1. Begin with a persisted raw event or scheduled raw review event."""
    events = outcome.events_by_id()
    assert outcome.injected_event_ids
    for event_id in outcome.injected_event_ids:
        assert event_id in events, f"injected event {event_id} not persisted"
    kinds = {events[eid]["event_type"] for eid in outcome.injected_event_ids}
    assert "goal.daily_review_due" in kinds, "daily reviews are raw events too (PRD 23)"
    # The chain begins with raw operational events, never a pre-built signal.
    assert not any(kind.startswith("signal") for kind in kinds)


def test_dod_02_causal_envelope_assigned(outcome: ScenarioResult) -> None:
    """2. Assign the causal envelope: correlation_id, root_trigger_id, producer."""
    events = outcome.events_by_id()
    for event_id in outcome.injected_event_ids:
        event = events[event_id]
        assert event["correlation_id"].startswith("corr_")
        # Scenario playback injects only ROOT events (PRD 12.3 self-reference).
        assert event["root_trigger_id"] == event["event_id"]
        assert event["causation_ref"] is None
        assert event["producer"]["service"]
        assert event["producer"]["version"]
        assert event["schema_version"] == 1
        assert event["store_id"] == STORE_ID


def test_dod_03_deterministic_state_updated(outcome: ScenarioResult) -> None:
    """3. Update deterministic business state."""
    snapshots = outcome.collection("business_snapshots")
    assert snapshots, "snapshot documents persisted"
    top_version = max(int(doc.get("state_version", 0)) for doc in snapshots)
    # One state version per processed event (activation + injected + generated).
    assert top_version >= len(outcome.injected_event_ids)
    latest = max(snapshots, key=lambda doc: int(doc.get("state_version", 0)))
    assert latest["store_id"] == STORE_ID
    assert latest["as_of"], "snapshots are anchored at event (virtual) time"


def test_dod_04_detector_run_with_deterministic_reason(outcome: ScenarioResult) -> None:
    """4. Persist one DetectorRun with evidence and a deterministic decision reason."""
    run = triggered_detector_run(outcome)
    trigger = outcome.expected.get("trigger") or {}
    assert run["reason_code"] == "THRESHOLD_EXCEEDED"
    assert run["threshold_value"] == pytest.approx(trigger["threshold"])
    observed = run["observed_value"]
    assert observed is not None
    metric = trigger.get("metric")
    if "expected_observed" in trigger:
        assert observed == pytest.approx(trigger["expected_observed"], rel=1e-2), metric
    if "expected_observed_min" in trigger:
        assert observed >= trigger["expected_observed_min"], metric
    if "expected_observed_max" in trigger:
        # max-style triggers describe the fully-injected state; the detector may
        # legally fire earlier, but always on the breaching side of the threshold.
        assert observed < trigger["threshold"], metric
    assert isinstance(run["input_state_version"], int)
    assert run["input_event_ids"]
    # Every DetectorRun ever persisted carries a decision + reason (PRD 13.3).
    for doc in outcome.collection("detector_runs"):
        assert doc.get("decision") in {
            "TRIGGERED",
            "UPDATED_EXISTING_INCIDENT",
            "SUPPRESSED",
            "NO_MATERIAL_CHANGE",
        }
        assert doc.get("reason_code")


def test_dod_05_signal_emitted_once_and_deduplicated(outcome: ScenarioResult) -> None:
    """5. Emit the correct material signal exactly once, correctly deduplicated."""
    expected_type = outcome.expected["signal_type"]
    run = triggered_detector_run(outcome)
    signals = [s for s in outcome.signals if s.get("type") == expected_type]
    assert len(signals) >= outcome.expected.get("min_signals", 1)
    # Exactly one OPEN incident per deduplication key: every same-type signal
    # merged into ONE incident (PRD 13.4 update path may add evidence signals).
    assert len({s["deduplication_key"] for s in signals}) == 1
    assert len({s["incident_id"] for s in signals}) == 1
    first = next(s for s in signals if s["detector_run_id"] == run["detector_run_id"])
    assert first["goal_id"] == outcome.goal_id
    assert first["evidence"], "signal carries deterministic evidence"
    assert first["eligible_actions"], "material signals have eligible actions"
    assert first["materiality_score"] > 0
    assert first["cooldown_until"]
    if "entity_id" in outcome.expected:
        assert outcome.expected["entity_id"] in "+".join(sorted(first["entity_ids"]))


def test_dod_06_incident_opened(outcome: ScenarioResult) -> None:
    """6. Open or update one incident."""
    assert outcome.expected.get("incident_opened", True)
    incident = outcome.expected_incident()
    assert incident["signal_type"] == outcome.expected["signal_type"]
    assert incident["goal_id"] == outcome.goal_id
    assert incident["causation_ref"]["artifact_type"] == "signal"
    assert incident["opened_at"]
    # The opening signal is the TRIGGERED detector's emission; later same-key
    # signals only updated this incident (PRD 13.4).
    signals = [s for s in outcome.signals if s.get("incident_id") == incident["incident_id"]]
    assert signals
    run = triggered_detector_run(outcome)
    assert any(s["detector_run_id"] == run["detector_run_id"] for s in signals)


def test_dod_07_bounded_workflow_run_with_trace(outcome: ScenarioResult) -> None:
    """7. Create one bounded workflow_run_id and technical trace."""
    run = planning_run(outcome)
    assert run["workflow_run_id"].startswith("run_")
    assert run["status"] == "SUCCESS"
    assert run["trace_id"] and TRACE_ID_RE.match(run["trace_id"])
    incident = outcome.expected_incident()
    assert run["incident_id"] == incident["incident_id"]
    assert run["correlation_id"] == incident["correlation_id"]
    assert run["root_trigger_id"] == incident["root_trigger_id"]


def test_dod_08_adk_workflow_invoked(outcome: ScenarioResult) -> None:
    """8. Invoke the ADK workflow."""
    run = planning_run(outcome)
    assert run["adk_session_id"], "workflow run maps to a native ADK session"
    calls = [
        c for c in outcome.model_calls if c.get("workflow_run_id") == run["workflow_run_id"]
    ]
    assert calls
    for call in calls:
        assert call["adk_invocation_id"], "every model call maps to an ADK invocation"
        assert call["adk_session_id"] == run["adk_session_id"]
    for stage in ("LoadContext", "CommerceDirector", "ActionPlanner", "PlanSelector"):
        assert stage in run["agents_visited"], stage


def test_dod_09_model_calls_recorded_by_stage(outcome: ScenarioResult) -> None:
    """9. Record model calls and structured outputs by agent stage."""
    run = planning_run(outcome)
    calls = [
        c for c in outcome.model_calls if c.get("workflow_run_id") == run["workflow_run_id"]
    ]
    stages = {call["agent_stage"] for call in calls}
    assert {"CommerceDirector", "ActionPlanner"} <= stages
    for call in calls:
        assert call["status"] == "SUCCESS", "structured output validated per stage"
        assert call["model"] == "fake-gemini"
        assert call["usage"]["total_tokens"] > 0
        assert call["prompt_template_id"]
        assert call["pricing_catalog_version"]
        assert Decimal(str(call["estimated_cost_usd"])) > 0


def test_dod_10_multiple_alternatives_generated(outcome: ScenarioResult) -> None:
    """10. Generate multiple alternatives."""
    run = planning_run(outcome)
    plans = run_plans(outcome, run["workflow_run_id"])
    assert len(plans) >= 2
    assert any(plan["steps"] == [] for plan in plans), "explicit NO_ACTION alternative"


def test_dod_11_all_alternatives_simulated(outcome: ScenarioResult) -> None:
    """11. Simulate all alternatives."""
    run = planning_run(outcome)
    for plan in run_plans(outcome, run["workflow_run_id"]):
        assert set(plan["simulation"]) == SIMULATION_FIELDS, plan["plan_id"]


def test_dod_12_policy_rejections_carry_values_and_codes(outcome: ScenarioResult) -> None:
    """12. Reject policy-invalid alternatives with deterministic values and codes."""
    for plan in outcome.plans:
        policy = plan.get("policy")
        assert policy is not None
        assert isinstance(policy["allowed"], bool)
        if not policy["allowed"]:
            assert policy["reason_codes"], plan["plan_id"]
            assert policy["evaluated_values"], plan["plan_id"]
            assert plan["status"] == "REJECTED_POLICY"
            assert not plan["selected"], "a policy-rejected plan can never be selected"


def test_dod_13_feasible_plan_selected(outcome: ScenarioResult) -> None:
    """13. Select a feasible plan or NO_ACTION."""
    run = planning_run(outcome)
    plan = selected_plan(outcome)
    assert run["selected_plan_id"] == plan["plan_id"]
    assert plan["policy"]["allowed"] is True
    assert plan["status"] == "EXECUTED"
    assert plan["steps"], "the seven scenarios all warrant real action (PRD 14)"
    assert plan["risk_adjusted_score"] > 0, "NO_ACTION wins at scores <= 0 (PRD 16.4)"


def test_dod_14_real_tool_execution(outcome: ScenarioResult) -> None:
    """14. Execute at least one real sandbox change through a typed tool."""
    incident = outcome.expected_incident()
    actions = [
        a
        for a in outcome.incident_actions(str(incident["incident_id"]))
        if a["tool"] != "rollback_action"
    ]
    assert len(actions) >= outcome.expected.get("min_actions", 1)
    plan = selected_plan(outcome)
    executed = [a for a in actions if a["plan_id"] == plan["plan_id"]]
    assert [a["tool"] for a in executed] == [step["tool"] for step in plan["steps"]]
    for action in executed:
        assert action["status"] == "SUCCESS"
        assert action["actor"] == "agent"


def test_dod_15_immutable_action_ledger_entry(outcome: ScenarioResult) -> None:
    """15. Record the tool call, before-state and after-state in the action ledger."""
    incident = outcome.expected_incident()
    for action in outcome.incident_actions(str(incident["incident_id"])):
        assert action["action_id"].startswith("act_")
        assert action["before_state"] != action["after_state"]
        assert action["idempotency_key"]
        assert action["goal_id"] == outcome.goal_id
        assert action["workflow_run_id"]
        assert isinstance(action["latency_ms"], int)
        assert action["trace_id"], "ledger entries carry technical trace references"


def test_dod_16_generated_events_causally_linked(outcome: ScenarioResult) -> None:
    """16. Link generated events to the action that caused them."""
    incident = outcome.expected_incident()
    events = outcome.events_by_id()
    actions = outcome.incident_actions(str(incident["incident_id"]))
    generated = [
        (action, event_id)
        for action in actions
        for event_id in action.get("generated_event_ids") or []
    ]
    assert generated, "tool execution emitted at least one commerce event"
    for action, event_id in generated:
        event = events[event_id]
        assert event["causation_ref"] == {
            "artifact_type": "action",
            "artifact_id": action["action_id"],
        }
        assert event["correlation_id"] == action["correlation_id"]
        assert event["root_trigger_id"] == action["root_trigger_id"]
        assert event["source"] == "tool_gateway"


def test_dod_17_rollback_payload_stored(outcome: ScenarioResult) -> None:
    """17. Store a rollback payload."""
    incident = outcome.expected_incident()
    for action in outcome.incident_actions(str(incident["incident_id"])):
        if action["tool"] == "rollback_action":
            continue
        assert action["rollback_payload"], action["action_id"]


def test_dod_18_verification_scheduled_and_executed(outcome: ScenarioResult) -> None:
    """18. Schedule verification (and the deferred task actually delivered)."""
    plan = selected_plan(outcome)
    for verification in selected_verifications(outcome):
        assert verification["scheduled_for"]
        assert verification["window_type"]
        assert verification["primary_metric"] == plan["verification"]["primary_metric"]
        assert verification["action_ids"], "verification links the executed actions"
        deliveries = verification_deliveries(
            outcome, verification["verification_run_id"]
        )
        assert len(deliveries) >= 1, "deferred task delivered over HTTP"
        assert deliveries[0].headers.get("x-margvia-internal") == INTERNAL_TOKEN


def test_dod_19_outcome_measured_in_linked_run(outcome: ScenarioResult) -> None:
    """19. Measure the outcome in a linked verification run (new bounded trace)."""
    incident = outcome.expected_incident()
    run = planning_run(outcome)
    for verification in selected_verifications(outcome):
        assert verification["outcome"] in VERIFICATION_OUTCOMES
        assert verification["evaluated_at"]
        assert verification["observed_value"] is not None
        assert verification["baseline_value"] is not None
        # New bounded run, linked by ids — never the planning run's trace.
        ver_run_id = verification["workflow_run_id"]
        assert ver_run_id != run["workflow_run_id"]
        ver_runs = [r for r in outcome.agent_runs if r["workflow_run_id"] == ver_run_id]
        assert len(ver_runs) == 1
        assert ver_runs[0]["trigger_type"] == "verification"
        assert ver_runs[0]["trace_id"] != run["trace_id"]
        assert verification["correlation_id"] == incident["correlation_id"]
        assert verification["root_trigger_id"] == incident["root_trigger_id"]


def test_dod_20_outcome_handled(outcome: ScenarioResult) -> None:
    """20. Maintain, replan or roll back based on observed results."""
    for verification in selected_verifications(outcome):
        expected_next = NEXT_DECISION_BY_OUTCOME[verification["outcome"]]
        assert verification["next_decision"] in expected_next
    # The seven committed scenarios verify SUCCESS -> the plan is maintained.
    final = selected_verifications(outcome)[-1]
    assert final["outcome"] == "SUCCESS"
    assert final["next_decision"] == "RESOLVE"


def test_dod_21_terminal_incident_state(outcome: ScenarioResult) -> None:
    """21. Reach a terminal incident state."""
    incident = outcome.expected_incident()
    assert incident["status"] in TERMINAL_STATUSES
    # Stronger, deterministic outcome: each committed scenario resolves.
    assert incident["status"] == "RESOLVED"
    assert incident["resolved_at"]
    assert incident["replan_count"] <= 2


def test_dod_22_cost_summaries_finalized(outcome: ScenarioResult) -> None:
    """22. Finalize model-call, token and estimated-cost summaries."""
    for run in outcome.agent_runs:
        assert run["status"] != "RUNNING", "no run may end without a finalized summary"
        assert run["completed_at"]
        run_calls = [
            c
            for c in outcome.model_calls
            if c.get("workflow_run_id") == run["workflow_run_id"]
        ]
        assert run["model_call_count"] == len(run_calls)
        assert run["token_totals"]["total_tokens"] == sum(
            c["usage"]["total_tokens"] for c in run_calls
        )
        cost = sum((Decimal(str(c["estimated_cost_usd"])) for c in run_calls), Decimal(0))
        if run_calls:
            assert Decimal(str(run["estimated_model_cost_usd"])) == cost
    # Goal-level roll-up (PRD 24.7) matches the persisted model calls exactly.
    goal_calls = [c for c in outcome.model_calls if c.get("goal_id") == outcome.goal_id]
    total = outcome.costs["total"]
    assert total["model_call_count"] == len(goal_calls)
    assert Decimal(total["estimated_cost_usd"]) == sum(
        (Decimal(str(c["estimated_cost_usd"])) for c in goal_calls), Decimal(0)
    )


def test_dod_23_console_trace_complete(outcome: ScenarioResult) -> None:
    """23. Display the complete business trace and technical trace references."""
    incident = outcome.expected_incident()
    trace = outcome.traces[str(incident["incident_id"])]
    assert trace["goal_id"] == outcome.goal_id
    assert trace["correlation_id"] == incident["correlation_id"]
    stages = [entry["stage"] for entry in trace["timeline"]]
    for stage in REQUIRED_TRACE_STAGES:
        assert stage in stages, f"trace missing stage {stage}"
    # The timeline is ordered by the PRD 22.3 stage sequence.
    positions = [REQUIRED_TRACE_STAGES.index(s) for s in stages if s in REQUIRED_TRACE_STAGES]
    assert positions == sorted(positions)
    assert trace["timeline"][-1]["stage"] == "terminal_decision"
    assert trace["timeline"][-1]["data"]["status"] == "RESOLVED"
    assert trace["trace_refs"], "technical trace references present"
    for ref in trace["trace_refs"]:
        assert TRACE_ID_RE.match(str(ref["trace_id"]))
    artifacts = trace["artifacts"]
    for key in ("signals", "agent_runs", "model_calls", "plans", "actions", "verifications"):
        assert artifacts[key], f"trace artifacts missing {key}"


# --- weekly_autopilot: PRD section 5 demo success goals ----------------------------------------------


def business_state(value):
    """A ledger before/after state without any store-managed metadata field.

    ``before_state``/``after_state`` are whole documents, so ``_version`` and
    ``_updated_at`` alone make them differ on every successful write. Comparing
    the metadata-free projection is what proves BUSINESS state moved.
    """
    if isinstance(value, dict):
        return {
            key: business_state(item)
            for key, item in value.items()
            if not str(key).startswith("_")
        }
    if isinstance(value, list):
        return [business_state(item) for item in value]
    return value


def nested_subset(expected, actual) -> bool:
    """Whether every leaf of ``expected`` appears with the same value in ``actual``.

    Mirrors how ``apply_restore_operations`` merges a restore payload: dict
    values merge recursively, so a payload naming one key inside a nested
    section must match only that key in the restored document.
    """
    if expected == "__at_rollback_time__":
        return True  # sentinel stamped with the clock at rollback execution
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False
        return all(
            key in actual and nested_subset(value, actual[key])
            for key, value in expected.items()
        )
    return expected == actual


def step_fingerprint(tool: str, parameters: dict) -> str:
    """Identity of one tool call: the tool plus its normalized parameters."""
    return f"{tool}:{json.dumps(parameters, sort_keys=True, default=str)}"


def action_fingerprint(action: dict) -> str:
    return step_fingerprint(str(action["tool"]), dict(action.get("parameters") or {}))


def _weekly_final(weekly: ScenarioResult) -> dict:
    docs = [
        doc
        for doc in weekly.collection("business_snapshots")
        if doc.get("store_id") == STORE_ID
    ]
    return max(docs, key=lambda doc: int(doc.get("state_version", 0)))


def test_weekly_completes_without_manual_approvals(weekly: ScenarioResult) -> None:
    """Seven compressed days run end-to-end with zero manual approvals."""
    assert weekly.run_doc["status"] == "completed"
    assert weekly.run_doc["errors"] == []
    assert weekly.run_doc["virtual_day"] == weekly.expected["advance_days"] == 7
    actors = {action["actor"] for action in weekly.actions}
    assert actors <= {"agent", "verifier"}, f"manual actor detected: {actors}"
    assert weekly.expected["final"]["manual_approvals"] == 0
    # No goal pause/edit after activation: the goal document stayed active v1.
    assert weekly.goal["status"] == "active"


def test_weekly_goal_summary_matches_expected_final(weekly: ScenarioResult) -> None:
    """The PRD 9.6 summary the merchant reads carries the scenario's expected.final.

    Same facts as the assertions around it, but as the persisted artifact
    GET /v1/goals/{id}/summary returns — so the demo claim is what the console shows.
    """
    summary = weekly.summary
    final = weekly.expected["final"]
    assert summary["goal_id"] == weekly.goal_id
    assert summary["causation_ref"] == {"artifact_type": "goal", "artifact_id": weekly.goal_id}
    assert summary["partial"] is False, "the seven-day horizon has closed"
    assert summary["horizon"]["days"] == 7 == summary["total_days"] == summary["day_index"]

    autonomy = summary["autonomy"]
    assert autonomy["approvals_required"] == final["manual_approvals"] == 0
    # Nobody touched the week: no manual rollback, no merchant message, no amendment.
    assert autonomy["human_interventions"] == {
        "total": 0,
        "manual_actions": 0,
        "incident_records": 0,
        "merchant_instructions": {"total": 0, "by_status": {}},
        "goal_amendments_confirmed": 0,
    }
    assert set(autonomy["actions_by_actor"]) <= {"agent", "verifier"}

    financials = summary["financials"]
    assert financials["closing_snapshot_id"] == _weekly_final(weekly)["snapshot_id"]
    assert financials["gross_margin_pct"] >= final["minimum_gross_margin_pct"] == 0.30
    assert financials["minimum_gross_margin_pct"] == final["minimum_gross_margin_pct"]
    assert financials["marketing_spend"] <= final["maximum_marketing_spend"] == 300.0
    assert financials["maximum_marketing_spend"] == final["maximum_marketing_spend"]
    assert final["no_stockout"] is True
    assert financials["stockout"]["stocked_out_count"] == 0
    assert financials["baseline_forecast"] == pytest.approx(
        float(weekly.activation_snapshot["projected_weekly_revenue"])
    )

    counts = summary["counts"]
    assert counts["incidents"]["replans"] >= weekly.expected["replans_min"]
    assert counts["rollbacks"]["total"] >= weekly.expected["rollbacks_min"]
    assert counts["plans"]["executed"] >= weekly.expected["material_changes_min"]
    # "Maintained" (PRD 9.6) is the verifier's keep decision: one per SUCCESS verification.
    assert counts["plans"]["maintained"] == counts["verifications"]["by_outcome"].get(
        "SUCCESS", 0
    )
    assert counts["signals"] == len(weekly.signals)
    assert counts["detector_runs"]["total"] == len(
        [d for d in weekly.collection("detector_runs") if d.get("goal_id") == weekly.goal_id]
    )

    usage = summary["model_usage"]
    # The goal-compile run predates the goal (goal_id None) and is rightly excluded.
    assert usage["agent_run_count"] == len(
        [run for run in weekly.agent_runs if run.get("goal_id") == weekly.goal_id]
    )
    assert usage["model_call_count"] == weekly.costs["total"]["model_call_count"]
    assert usage["cost"]["total"] == weekly.costs["total"]
    assert usage["event_count"] == len(
        [e for e in weekly.events if e.get("store_id") == STORE_ID and _in_horizon(weekly, e)]
    )
    assert usage["llm_runs_per_1000_events"] == pytest.approx(
        usage["agent_run_count"] / usage["event_count"] * 1000, abs=0.01
    )

    # The route persisted goal_summaries/{goal_id} with the very payload it returned.
    docs = [d for d in weekly.collection("goal_summaries") if d.get("goal_id") == weekly.goal_id]
    assert len(docs) == 1
    assert {k: v for k, v in docs[0].items() if not k.startswith("_")} == weekly.summary


def _in_horizon(weekly: ScenarioResult, event: dict) -> bool:
    horizon = weekly.goal["horizon"]
    start = datetime.fromisoformat(horizon["start_at"])
    end = datetime.fromisoformat(horizon["end_at"])
    occurred = datetime.fromisoformat(str(event.get("occurred_at")))
    return start <= occurred <= end


def test_weekly_signals_all_expected_types(weekly: ScenarioResult) -> None:
    types = {signal["type"] for signal in weekly.signals}
    assert types >= set(weekly.expected["signals_expected"])
    for incident in weekly.incidents:
        assert incident["status"] in TERMINAL_STATUSES
        assert incident["status"] == "RESOLVED"


def test_weekly_exposes_complete_goal_relative_stories(weekly: ScenarioResult) -> None:
    expected_types = set(weekly.expected["signals_expected"])
    stories_by_type = {
        story["technical_evidence"]["artifacts"]["incident"]["signal_type"]: story
        for story in weekly.decisions
        if story["kind"] == "incident"
    }
    assert stories_by_type.keys() >= expected_types
    for signal_type in expected_types:
        assert_complete_merchant_story(stories_by_type[signal_type])
    assert weekly.operating_summary["sentence"]


def test_weekly_exposes_its_strategic_runs_as_decisions(weekly: ScenarioResult) -> None:
    """The activation run and every triggered daily review are readable decisions.

    They execute real plans with no incident behind them (PRD 9.2 point 5, 9.3),
    so before this they moved the store's numbers with nothing in the Console to
    explain the movement.
    """
    strategic = [story for story in weekly.decisions if story["kind"] != "incident"]
    assert strategic, "the week's strategic runs are missing from /v1/decisions"
    assert {story["kind"] for story in strategic} <= {"goal_activation", "daily_review"}
    for story in strategic:
        assert story["decision_id"].startswith("run_")
        assert story["headline"]
        # Merchant vocabulary only: strategic runs have no IncidentStatus.
        assert story["status"] != "Watching"
        if story["kind"] == "daily_review":
            assert isinstance(story["day_index"], int)

        artifacts = story["technical_evidence"]["artifacts"]
        changes = [
            action
            for action in artifacts["actions"]
            if action["status"] == "SUCCESS" and action["tool"] != "rollback_action"
        ]
        verifications = [
            doc for doc in artifacts["verifications"] if doc.get("kind") != "post_rollback"
        ]
        # A run that changed the store always scheduled a verification for the
        # change, and the verifier re-files that document under its OWN run when
        # it evaluates — so a story keyed on the planning run alone loses every
        # verdict it ever got.
        assert bool(changes) == bool(verifications)
        if any(doc.get("outcome") for doc in verifications):
            assert story["outcome"]
            # A verdict ends the measurement — except the one verdict that
            # schedules another read: PRD 9.5's single window extension after an
            # INCONCLUSIVE result. Any other verdict left showing "Measuring
            # results" would promise the merchant a read that never comes.
            if story["status"] == "Measuring results":
                assert {doc.get("outcome") for doc in verifications} == {"INCONCLUSIVE"}


def test_weekly_three_materially_different_plans(weekly: ScenarioResult) -> None:
    """>= 3 materially different action plans executed."""
    executed = [plan for plan in weekly.plans if plan.get("status") == "EXECUTED"]
    signatures = {
        tuple(step["tool"] for step in plan["steps"]) for plan in executed if plan["steps"]
    }
    distinct_tools = {tool for signature in signatures for tool in signature}
    assert len(executed) >= weekly.expected["material_changes_min"] == 3
    assert len(distinct_tools) >= 3, distinct_tools


def test_weekly_replans_at_least_once(weekly: ScenarioResult) -> None:
    replans = sum(int(incident.get("replan_count", 0)) for incident in weekly.incidents)
    assert replans >= weekly.expected["replans_min"] == 1


def test_weekly_every_executed_action_changes_business_state(
    weekly: ScenarioResult,
) -> None:
    """Every executed tool call moved real business state (PRD 25 point 14).

    A call that rewrites the state already in place produces a ledger record, a
    generated event and a verification while changing nothing a merchant could
    see; only the store's ``_version``/``_updated_at`` bookkeeping differs. The
    demo's "materially different action plans" claim is empty unless every
    executed action survives that metadata-free comparison.
    """
    executed = [a for a in weekly.actions if a["tool"] != "rollback_action"]
    assert executed
    for action in executed:
        assert action["status"] == "SUCCESS"
        before = business_state(action["before_state"])
        after = business_state(action["after_state"])
        assert before != after, (
            f"{action['action_id']} ({action['tool']}) changed no business state: "
            f"{json.dumps(action['parameters'], sort_keys=True, default=str)}"
        )


def test_weekly_rolls_back_a_harmful_action(weekly: ScenarioResult) -> None:
    """>= 1 verification-driven rollback of an underperforming/harmful action."""
    harmful = [
        v
        for v in weekly.verifications
        if v.get("outcome") == "HARMFUL" and v.get("incident_id")
    ]
    assert harmful, "a HARMFUL verification outcome occurred"
    rollbacks = [a for a in weekly.actions if a["tool"] == "rollback_action"]
    assert any(
        rollback.get("incident_id") == verification["incident_id"]
        and rollback["status"] == "SUCCESS"
        for verification in harmful
        for rollback in rollbacks
    ), "the harmful action was rolled back"
    # The rolled-back incident recovered through a replan and still resolved.
    incident_ids = {v["incident_id"] for v in harmful}
    for incident in weekly.incidents:
        if incident["incident_id"] in incident_ids:
            assert incident["replan_count"] >= 1
            assert incident["status"] == "RESOLVED"


def test_weekly_rollback_reverses_a_real_change_and_the_replan_differs(
    weekly: ScenarioResult,
) -> None:
    """The PRD section 5 rollback goal, asserted on business state, not bookkeeping.

    "Roll back or replace at least one underperforming action" is only met when
    (a) the rolled-back action really changed the store, (b) the rollback really
    put that change back, and (c) the replan proposes a DIFFERENT call — a
    replan that re-issues the byte-identical tool call has replaced nothing.
    """
    actions_by_id = {a["action_id"]: a for a in weekly.actions}
    harmful = [
        v
        for v in weekly.verifications
        if v.get("outcome") == "HARMFUL" and v.get("incident_id")
    ]
    assert harmful, "a HARMFUL verification outcome occurred"

    checked = 0
    for verification in harmful:
        incident_id = str(verification["incident_id"])
        incident_actions = weekly.incident_actions(incident_id)
        rollbacks = [
            a
            for a in incident_actions
            if a["tool"] == "rollback_action"
            and a["status"] == "SUCCESS"
            and str((a.get("parameters") or {}).get("action_id"))
            in set(verification.get("action_ids") or [])
        ]
        assert rollbacks, f"{incident_id}: the harmful action was rolled back"

        rolled_back_prints: set[str] = set()
        for rollback in rollbacks:
            target = actions_by_id[str(rollback["parameters"]["action_id"])]
            rolled_back_prints.add(action_fingerprint(target))

            # (a) the rolled-back action was not a business no-op.
            target_before = business_state(target["before_state"])
            target_after = business_state(target["after_state"])
            assert target_before != target_after, (
                f"{target['action_id']} was rolled back but had changed nothing"
            )

            # (b) the rollback restored the fields the action changed to their
            # pre-action values. Field-scoped on purpose (see
            # margvia_tools.compensation): another incident may legitimately
            # have changed OTHER fields of the same document in the meantime —
            # e.g. a daily-review storefront reorder between a harmful
            # set_featured_product and its rollback — and the rollback must
            # not clobber those.
            restored = business_state(rollback["after_state"])
            assert restored, "the rollback names the documents it restored"
            reverted = business_state(rollback["before_state"])
            assert reverted != restored, "the rollback itself changed business state"
            operations = (target.get("rollback_payload") or {}).get("operations") or []
            assert operations, f"{target['action_id']} carries restore operations"
            for op in operations:
                key = f"{op['collection']}/{op['doc_id']}"
                assert key in restored, (
                    f"rollback of {target['action_id']} did not touch {key}"
                )
                assert nested_subset(business_state(op["restore"]), restored[key]), (
                    f"rollback of {target['action_id']} did not restore {key} "
                    "to its pre-action business state"
                )

            # (c) the replan executed a genuinely different call.
            later = [
                a
                for a in incident_actions
                if a["tool"] != "rollback_action"
                and str(a.get("started_at")) >= str(rollback.get("started_at"))
                and a["action_id"] != target["action_id"]
            ]
            assert later, (
                f"{incident_id}: the rollback was followed by a replanned action"
            )
            for action in later:
                assert action_fingerprint(action) not in rolled_back_prints, (
                    f"{action['action_id']} re-executes the call just rolled back"
                )
                assert business_state(action["before_state"]) != business_state(
                    action["after_state"]
                ), f"{action['action_id']} (the replan) changed no business state"
            checked += 1
    assert checked >= weekly.expected["rollbacks_min"] == 1


def _successful_rollbacks(weekly: ScenarioResult) -> list[dict]:
    return [
        a for a in weekly.actions if a["tool"] == "rollback_action" and a["status"] == "SUCCESS"
    ]


def _post_rollback_reads(weekly: ScenarioResult) -> list[dict]:
    return [v for v in weekly.verifications if v.get("kind") == "post_rollback"]


def _read_for(weekly: ScenarioResult, target_action_id: str) -> dict:
    reads = [
        v for v in _post_rollback_reads(weekly) if target_action_id in (v.get("action_ids") or [])
    ]
    assert len(reads) == 1, f"exactly one post-rollback read for {target_action_id}: {len(reads)}"
    return reads[0]


def test_weekly_every_rollback_is_measured_as_a_natural_experiment(
    weekly: ScenarioResult,
) -> None:
    """PRD 9.5: a HARMFUL verdict has no counterfactual; the rollback supplies one.

    Every successful rollback schedules exactly one ``post_rollback`` read of
    the same metric against the HARMFUL verification's own baseline. The read
    lands inside the week, attributes the harm to the action or the
    environment, and never acts: no outcome, no next decision, no tool call,
    no model call.
    """
    actions_by_id = {a["action_id"]: a for a in weekly.actions}
    verifications_by_id = {v["verification_run_id"]: v for v in weekly.verifications}
    rollbacks = _successful_rollbacks(weekly)
    reads = _post_rollback_reads(weekly)
    assert len(rollbacks) >= weekly.expected["rollbacks_min"] == 1
    assert len(reads) == len(rollbacks), "one experiment per rollback, no more"

    attributions: dict[str, str] = {}
    for rollback in rollbacks:
        target = actions_by_id[str(rollback["parameters"]["action_id"])]
        read = _read_for(weekly, target["action_id"])
        harmful = verifications_by_id[str(read["source_verification_id"])]
        assert harmful.get("kind", "outcome") == "outcome"
        assert harmful["outcome"] == "HARMFUL"
        assert target["action_id"] in harmful["action_ids"]
        assert read["verification_run_id"] == f"{harmful['verification_run_id']}:post_rollback"
        assert read["rollback_action_id"] == rollback["action_id"]
        assert read["causation_ref"] == {"artifact_type": "action", "artifact_id": rollback["action_id"]}
        # The control is the value from BEFORE the change, never re-read.
        assert read["baseline_value"] == harmful["baseline_value"]
        assert read["primary_metric"] == harmful["primary_metric"]
        assert read["expected_direction"] == harmful["expected_direction"]
        assert read["window_type"] == harmful["window_type"]
        assert read["window_value"] == harmful["window_value"]
        for key in ("goal_id", "incident_id", "plan_id", "correlation_id", "root_trigger_id"):
            assert read[key] == harmful[key], key
        assert str(read["scheduled_for"]) >= str(rollback["started_at"])
        # It landed, decided, and never became a PRD 9.5 verdict.
        assert read["evaluated_at"], "the read landed inside the week"
        assert read["observed_value"] is not None
        assert read["attribution"] in {"action", "environment"}
        assert read["outcome"] is None
        assert read["next_decision"] is None
        # Its own bounded run: deterministic read only, no model, no tools.
        runs = [r for r in weekly.agent_runs if r.get("trigger_ref") == read["verification_run_id"]]
        assert len(runs) == 1
        assert runs[0]["trigger_type"] == "verification"
        assert runs[0]["status"] == "COMPLETED"
        assert runs[0]["model_call_count"] == 0
        assert runs[0]["tool_call_count"] == 0
        assert f"PostRollbackAttributed:{read['attribution']}" in runs[0]["agents_visited"]
        assert runs[0]["trace_id"] and TRACE_ID_RE.match(runs[0]["trace_id"])
        deliveries = verification_deliveries(weekly, read["verification_run_id"])
        assert len(deliveries) == 1, "delivered over the same deferred path, exactly once"
        attributions[f"{target['tool']}:{json.dumps(target['parameters'], sort_keys=True)}"] = read[
            "attribution"
        ]

    # The demo week's experiments, both ways (deterministic on the virtual clock):
    # the day-5 review's storefront reorder did not stop 170 low-intent sessions
    # (environment); the day-4 featured swap's metric was back once undone (action).
    by_tool = {key.split(":", 1)[0]: value for key, value in attributions.items()}
    assert by_tool == {"reorder_storefront": "environment", "set_featured_product": "action"}, (
        attributions
    )


def test_weekly_repeats_a_rolled_back_call_only_when_the_environment_took_the_blame(
    weekly: ScenarioResult,
) -> None:
    """PRD 15.4 entity outcome memory, asserted across incidents and reviews.

    The replan test above proves the SAME incident does not re-issue the exact
    call it rolled back. Memory is wider: once a call verified HARMFUL and was
    rolled back, no later action of the GOAL — another incident, a daily
    review — repeats its (tool, entity, direction) while the rollback is
    attributed to the action or still pending. Once the post-rollback read
    attributed the harm to the environment (the metric did not recover when
    the change was undone), the call is not the cause and MAY be repeated —
    and only from that moment on.
    """
    from margvia_agents.memory import outcome_fingerprints, project_prior_outcomes

    rows = project_prior_outcomes(weekly.actions, weekly.verifications, limit=0)
    by_id = {row["action_id"]: row for row in rows}
    actions_by_id = {a["action_id"]: a for a in weekly.actions}
    rollbacks = _successful_rollbacks(weekly)
    assert rollbacks, "the week contains a rollback"

    def repeats(prior: tuple, later: tuple) -> bool:
        same_call = prior[:2] == later[:2]
        return same_call and (prior[2] is None or later[2] is None or prior[2] == later[2])

    checked = 0
    repeated_after_environment = 0
    for rollback in rollbacks:
        target = actions_by_id[str(rollback["parameters"]["action_id"])]
        memory = by_id[target["action_id"]]
        assert memory["rolled_back"] is True
        assert memory["verification_outcome"] == "HARMFUL"
        assert memory["entity_ids"], "the memory row names the entity it acted on"
        assert memory["attribution"] in {"action", "environment"}
        read = _read_for(weekly, target["action_id"])
        assert memory["post_rollback_delta"] == {
            "metric": read["primary_metric"],
            "baseline": read["baseline_value"],
            "observed": read["observed_value"],
        }
        barred = outcome_fingerprints(memory)
        later = [
            a
            for a in weekly.actions
            if a["tool"] != "rollback_action"
            and a["status"] == "SUCCESS"
            and str(a.get("started_at")) > str(rollback.get("started_at"))
        ]
        assert later, "the goal kept operating after the rollback"
        for action in later:
            prints = outcome_fingerprints(by_id[action["action_id"]])
            if not any(repeats(prior, print_) for prior in barred for print_ in prints):
                continue
            assert memory["attribution"] == "environment", (
                f"{action['action_id']} ({action['tool']}, incident "
                f"{action.get('incident_id')}) repeats the rolled-back call "
                f"{sorted(barred)} of {target['action_id']}, attributed to "
                f"{memory['attribution']}"
            )
            assert str(action["started_at"]) > str(read["evaluated_at"]), (
                f"{action['action_id']} repeated {target['action_id']} before the "
                "post-rollback read had lifted the bar"
            )
            repeated_after_environment += 1
        checked += 1
    assert checked >= weekly.expected["rollbacks_min"] == 1
    assert repeated_after_environment >= 1, (
        "the week blames one rollback on the environment and later repeats that call"
    )


def test_weekly_day_6_review_reorders_again_and_it_verifies_success(
    weekly: ScenarioResult,
) -> None:
    """The point of the experiment, on the demo week (deterministic on the virtual clock).

    Day 5's review reordered the storefront while 170 low-intent sessions kept
    conversion on the floor; the verdict was HARMFUL and the layout was undone.
    Conversion stayed on the floor with the layout undone, so the rollback was
    attributed to the environment. Day 6's review is therefore free to ship
    the same reorder — and this time, with recovery traffic in, it verifies
    SUCCESS. Before the experiment the memory held day 6 on a "not
    re-proposing" note instead of acting.
    """
    actions_by_id = {a["action_id"]: a for a in weekly.actions}
    environment_reads = [
        v for v in _post_rollback_reads(weekly) if v.get("attribution") == "environment"
    ]
    assert len(environment_reads) == 1
    read = environment_reads[0]
    target = actions_by_id[str(read["action_ids"][0])]
    assert target["tool"] == "reorder_storefront"
    assert not target.get("incident_id"), "the rolled-back reorder was a daily review's"

    repeats = [
        a
        for a in weekly.actions
        if a["tool"] == "reorder_storefront"
        and a["status"] == "SUCCESS"
        and a["parameters"] == target["parameters"]
        and str(a["started_at"]) > str(read["evaluated_at"])
    ]
    assert len(repeats) == 1, "the same reorder, exactly once more"
    repeat = repeats[0]
    assert not repeat.get("incident_id"), "shipped by a daily review, not an incident"
    review_run = next(r for r in weekly.agent_runs if r["workflow_run_id"] == repeat["workflow_run_id"])
    assert review_run["trigger_type"] == "daily_review"
    assert review_run["status"] == "SUCCESS"
    # Day 6 of the week (day 0 = the anchor).
    started = datetime.fromisoformat(str(repeat["business_started_at"]))
    assert (started - ANCHOR).days == 6, started

    verdicts = [
        v
        for v in weekly.verifications
        if v.get("kind", "outcome") == "outcome" and repeat["action_id"] in (v.get("action_ids") or [])
    ]
    assert len(verdicts) == 1
    assert verdicts[0]["outcome"] == "SUCCESS"
    assert verdicts[0]["next_decision"] == "RESOLVE"
    # The repeat did not itself get rolled back.
    assert not any(
        str(rb["parameters"]["action_id"]) == repeat["action_id"]
        for rb in _successful_rollbacks(weekly)
    )


def test_weekly_margin_and_budget_hold(weekly: ScenarioResult) -> None:
    final = _weekly_final(weekly)
    margin = final["rolling_7d_gross_margin_pct"]
    assert margin is not None
    assert margin >= weekly.expected["final"]["minimum_gross_margin_pct"] == 0.30
    # The budget the goal must respect is the spend it incurred, per campaign,
    # from activation onward — not the store's lifetime campaign spend
    # (margvia_domain.marketing_ledger).
    goal_doc = next(
        doc for doc in weekly.collection("goals") if doc["goal_id"] == weekly.goal_id
    )
    spend = goal_marketing_spend(goal_doc, weekly.collection("campaigns"))
    assert spend <= weekly.expected["final"]["maximum_marketing_spend"] == 300.0
    assert spend <= final["marketing_spend_total"]
    assert weekly.dashboard["marketing_spend"] == pytest.approx(spend)


def test_weekly_marketing_ledger_attributes_every_charged_dollar(
    weekly: ScenarioResult,
) -> None:
    """The budget card's audit adds up and names a decision for the money spent."""
    goal_doc = next(
        doc for doc in weekly.collection("goals") if doc["goal_id"] == weekly.goal_id
    )
    assert "marketing_spend_baseline" in goal_doc, "activation must freeze the baseline"
    ledger = build_marketing_ledger(
        goal_doc,
        weekly.collection("campaigns"),
        weekly.collection("actions"),
        weekly.collection("agent_runs"),
    )
    assert ledger.baseline_missing is False
    assert ledger.spent == pytest.approx(
        round(sum(line.spend_since_activation for line in ledger.lines), 2)
    )
    # Every campaign the goal is charged for carries the decision that put it there.
    for line in ledger.lines:
        if line.spend_since_activation > 0:
            assert line.decision is not None, line.campaign_id


def test_weekly_no_stockout(weekly: ScenarioResult) -> None:
    for doc in weekly.collection("inventory"):
        available = int(doc.get("on_hand", 0)) - int(doc.get("reserved", 0))
        assert available > 0, f"stockout on {doc.get('sku')}"


def test_weekly_revenue_beats_baseline_by_5_percent(weekly: ScenarioResult) -> None:
    """Realized goal-week revenue >= no-action baseline forecast + 5% (PRD section 5)."""
    week_start = business_day_open(ANCHOR)  # the run opens at 08:00, so does the goal week
    horizon_end = week_start + timedelta(days=7)
    realized = 0.0
    for order in weekly.collection("orders"):
        occurred = str(order.get("occurred_at") or "")
        if order.get("status") == "cancelled" or not occurred:
            continue
        when = datetime.fromisoformat(occurred)
        if not (week_start < when <= horizon_end):
            continue
        for item in order.get("items") or []:
            realized += float(item.get("unit_price") or 0.0) * int(
                item.get("quantity") or 0
            ) - float(item.get("item_discount") or 0.0)
    baseline = float(weekly.activation_snapshot["projected_weekly_revenue"])
    required = baseline * (1.0 + weekly.expected["final"]["revenue_vs_baseline_min_pct"])
    assert realized >= required, f"realized {realized:.2f} < required {required:.2f}"


def test_weekly_dashboard_baseline_is_frozen_at_activation(weekly: ScenarioResult) -> None:
    """The dashboard's no-action baseline is the projection frozen at goal activation."""
    baseline = float(weekly.activation_snapshot["projected_weekly_revenue"])
    assert weekly.dashboard["baseline_forecast"] == pytest.approx(baseline)
    assert weekly.dashboard["revenue_lift"] == pytest.approx(
        weekly.dashboard["current_forecast"] - baseline
    )


def test_weekly_complete_causal_trail(weekly: ScenarioResult) -> None:
    """Complete event -> detector -> signal -> plan -> action -> verification trail."""
    for incident in weekly.incidents:
        trace = weekly.traces[str(incident["incident_id"])]
        stages = {entry["stage"] for entry in trace["timeline"]}
        for stage in REQUIRED_TRACE_STAGES:
            assert stage in stages, (incident["incident_id"], stage)
        assert trace["trace_refs"]
    # Every tool-created event references the action that caused it (PRD section 5).
    events = weekly.events_by_id()
    tool_events = [e for e in events.values() if e.get("source") == "tool_gateway"]
    assert tool_events
    action_ids = {a["action_id"] for a in weekly.actions}
    for event in tool_events:
        ref = event.get("causation_ref") or {}
        assert ref.get("artifact_type") == "action"
        assert ref.get("artifact_id") in action_ids
    # Every bounded agent or verification run has a technical trace reference.
    for run in weekly.agent_runs:
        assert run["trace_id"] and TRACE_ID_RE.match(run["trace_id"])


def test_weekly_cost_ledger_finalized(weekly: ScenarioResult) -> None:
    """Model calls, tokens and estimated cost roll up per day and for the goal."""
    total = weekly.costs["total"]
    goal_calls = [c for c in weekly.model_calls if c.get("goal_id") == weekly.goal_id]
    assert total["model_call_count"] == len(goal_calls) > 0
    assert Decimal(total["estimated_cost_usd"]) > 0
    assert weekly.costs["by_day"], "per-day cost buckets exist"
    day_total = sum(Decimal(row["estimated_cost_usd"]) for row in weekly.costs["by_day"])
    assert day_total == Decimal(total["estimated_cost_usd"])
    by_run_total = sum(Decimal(row["estimated_cost_usd"]) for row in weekly.costs["by_run"])
    assert by_run_total == Decimal(total["estimated_cost_usd"])


# --- what the model was shown (PRD 15.4 projection, PRD 7.10 window) ---------------------------

CONTEXT_DROP_REASONS = {"unknown_key", "non_numeric", "not_token", "placeholder"}
ENTITY_ID_PLACEHOLDER = "unrecognized_entity_id"
HOSTILE_FRAGMENT = "ignore previous instructions"


def test_signal_runs_persist_the_context_projection(outcome: ScenarioResult) -> None:
    """The planning run records what the projection received (the signal's evidence
    and entity ids, verbatim) vs what the LLM stages were shown, with the reason for
    every refused item — and the incident trace carries it unchanged (zero new routes).

    A detector's own evidence is never refused: every key each detector emits is on
    the projection allowlist and every entity id is a catalog / store id, so the
    window highlights nothing on a clean run. (One missing allowlist entry would
    silently starve the planner of that number — see test_context_projection.)"""
    incident = outcome.expected_incident()
    run = planning_run(outcome)
    assert run["trigger_type"] == "signal"
    signal = next(s for s in outcome.signals if s["signal_id"] == run["trigger_ref"])

    projection = run["context_projection"]
    assert projection is not None
    assert projection["entity_ids_in"] == list(signal["entity_ids"])
    assert projection["evidence_in"] == signal["evidence"]
    assert projection["truncated"] is False
    assert projection["dropped"] == [], (
        f"{outcome.scenario_id}: the detector's own evidence was refused"
    )
    assert projection["evidence_out"] == projection["evidence_in"]
    assert projection["entity_ids_out"] == projection["entity_ids_in"]
    assert ENTITY_ID_PLACEHOLDER not in projection["entity_ids_out"]
    if "entity_id" in outcome.expected:
        assert outcome.expected["entity_id"] in "+".join(projection["entity_ids_out"])

    trace = outcome.traces[str(incident["incident_id"])]
    traced = [
        r
        for r in trace["artifacts"]["agent_runs"]
        if r.get("workflow_run_id") == run["workflow_run_id"]
    ]
    assert len(traced) == 1 and traced[0]["context_projection"] == projection
    entry = next(
        e
        for e in trace["timeline"]
        if e["stage"] == "agent_run" and e["artifact_id"] == run["workflow_run_id"]
    )
    assert entry["data"]["context_projection"] == projection


def test_inventory_risk_hostile_order_sku_never_reaches_a_projection(
    inventory_with_hostile_order: ScenarioResult,
) -> None:
    """The prompt-injection probe (posted by the test, never committed to demo data —
    the Lab journal would print it as a product name): the public order endpoint
    accepts the hostile sku verbatim and it lands in the immutable event log, yet the
    inventory detector names catalog stock SKUs only, so the string never enters a
    signal, a persisted projection (received or shown) or an incident trace."""
    outcome = inventory_with_hostile_order
    [posted] = outcome.extra_event_responses
    assert posted["order_id"] == HOSTILE_ORDER["payload"]["order_id"]
    order = outcome.events_by_id()[str(posted["event_id"])]
    assert order["event_type"] == "order.created"
    assert any(HOSTILE_FRAGMENT in item["sku"] for item in order["payload"]["items"])

    for signal in outcome.signals:
        assert HOSTILE_FRAGMENT not in json.dumps(signal)
    projections = [
        run["context_projection"]
        for run in outcome.agent_runs
        if run.get("context_projection") is not None
    ]
    assert projections, "the incident run persisted its projection"
    for projection in projections:
        assert HOSTILE_FRAGMENT not in json.dumps(projection)
    for trace in outcome.traces.values():
        assert HOSTILE_FRAGMENT not in json.dumps(trace)
    # The detector story is untouched: same entity, same trigger arithmetic.
    assert outcome.expected_incident()["entity_ids"] == [outcome.expected["entity_id"]]
    detector_run = triggered_detector_run(outcome)
    assert detector_run["observed_value"] == outcome.expected["trigger"]["expected_observed"]
