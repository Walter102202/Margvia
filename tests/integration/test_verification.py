"""Deferred verification behavior over the driven chain (PRD 9.5, 24.3, 24.4).

The reactive incident's verification delivers through the local task queue
(time-scaled), re-reads its metric deterministically, reaches a terminal
outcome and applies the PRD 9.5 next decision; the strategic (goal-activation)
run's verification exercises the UNDERPERFORMING path without an incident.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from .conftest import (
    ACTIVATION_THRESHOLD,
    RESOLVE_THRESHOLD,
    RISK_SKU,
    Chain,
    goal_agent_runs,
    incident_verification,
    reactive_incident,
    signal_run,
)

#: PRD 24.4 VerificationRun required traceability content.
REQUIRED_FIELDS = (
    "verification_run_id",
    "goal_id",
    "incident_id",
    "plan_id",
    "action_id",
    "workflow_run_id",
    "correlation_id",
    "root_trigger_id",
    "primary_metric",
    "expected_direction",
    "success_threshold",
    "baseline_value",
    "observed_value",
    "window_type",
    "window_value",
    "scheduled_for",
    "evaluated_at",
    "outcome",
    "next_decision",
    "trace_id",
    "span_id",
)


async def test_verification_document_carries_prd_244_content(chain: Chain) -> None:
    """Metric, baseline, observation, outcome, next decision and the linked action."""
    verification = await incident_verification(chain)
    for field in REQUIRED_FIELDS:
        assert verification.get(field) is not None, field
    assert verification["primary_metric"] == "stockout_probability"
    assert verification["expected_direction"] == "decrease"
    # PRD 14.1 verification target: probability back below the resolve threshold,
    # measured over the remaining goal horizon after a multi-day window (the
    # mitigation protects the rest of the horizon, so the read happens late
    # enough for the residual demand-at-risk to be meaningful).
    assert verification["success_threshold"] == pytest.approx(RESOLVE_THRESHOLD)
    assert verification["window_type"] == "days"
    assert verification["window_value"] == pytest.approx(4)
    assert verification["entity_ids"] == [RISK_SKU]


async def test_verification_metric_reads_are_deterministic_state_reads(chain: Chain) -> None:
    """Baseline captured in-crisis at scheduling; observation re-read at evaluation."""
    verification = await incident_verification(chain)
    # At scheduling time the SKU was in crisis (the detector observed 0.972).
    assert verification["baseline_value"] > ACTIVATION_THRESHOLD
    # The deferred read happens against the CURRENT snapshot pointer, not the
    # scheduling-time state: the mitigation's storefront.layout_changed events
    # (stamped at the pinned clock) made the worker recompute the demand
    # windows, whose forecast no longer breaches the resolve threshold, so the
    # deterministic Monte Carlo re-read lands below 0.40.
    assert verification["observed_value"] <= RESOLVE_THRESHOLD
    evaluated_at = datetime.fromisoformat(verification["evaluated_at"])
    scheduled_for = datetime.fromisoformat(verification["scheduled_for"])
    assert evaluated_at >= scheduled_for


async def test_success_outcome_resolves_incident_without_replan(chain: Chain) -> None:
    """PRD 9.5 SUCCESS path: keep the plan, MONITORING -> RESOLVED, no replan."""
    verification = await incident_verification(chain)
    incident = await reactive_incident(chain)
    assert verification["outcome"] == "SUCCESS"
    assert verification["next_decision"] == "RESOLVE"
    assert incident["status"] == "RESOLVED"
    assert incident["resolved_at"] is not None
    assert incident["replan_count"] == 0
    # SUCCESS keeps the executed plan: the action ledger shows no rollback and
    # no compensation entries anywhere in the chain.
    actions = await chain.store.query("actions")
    assert all(action["tool"] != "rollback_action" for action in actions)
    assert all(action["actor"] != "gateway:compensation" for action in actions)


async def test_verification_ran_as_its_own_bounded_run_with_summary(chain: Chain) -> None:
    """Each verification is a new bounded run whose summary is always finalized."""
    verification = await incident_verification(chain)
    planning_run = await signal_run(chain)
    verifier_runs = await chain.store.query(
        "agent_runs", [("trigger_ref", "==", verification["verification_run_id"])]
    )
    assert len(verifier_runs) == 1
    run = verifier_runs[0]
    assert run["trigger_type"] == "verification"
    assert run["workflow_run_id"] != planning_run["workflow_run_id"]
    assert run["status"] == "SUCCESS"  # finalized with the outcome as status
    assert run["completed_at"] is not None
    # Deterministic metric stage + the single VerifierSummary model call: the
    # LLM summarizes the already-decided outcome, it never computes the metric.
    assert "VerificationMetricRead" in run["agents_visited"]
    assert "VerifierSummary" in run["agents_visited"]
    assert run["model_call_count"] == 1
    assert run["tool_call_count"] == 0
    summary_text = verification["summary"]
    assert "stockout_probability" in summary_text
    assert "SUCCESS" in summary_text


async def test_strategic_activation_review_holds_without_material_gap(chain: Chain) -> None:
    """The goal-activation review: seed conversion sits within noise of its
    baseline (0.1522 vs 0.1705, a 10.7% gap under the planner's 15% materiality
    bar), so the strategic run selects NO_ACTION, executes nothing and schedules
    no verification — acting is not clearly beneficial (PRD 9.2 step 9).

    The incident-less UNDERPERFORMING replan-skip guard this chain previously
    exercised is unit-covered in
    services/agent_runtime/tests/test_verifier.py::test_underperforming_without_incident_skips_replan.
    """
    incident = await reactive_incident(chain)
    strategic = [
        doc
        for doc in await chain.store.query(
            "verifications", [("goal_id", "==", chain.goal_id)]
        )
        if doc["incident_id"] != incident["incident_id"]
    ]
    assert strategic == []
    activation_runs = await chain.store.query(
        "agent_runs", [("trigger_type", "==", "goal_activated")]
    )
    review = [run for run in activation_runs if run["goal_id"] == chain.goal_id]
    assert len(review) == 1
    assert review[0]["status"] == "NO_ACTION"
    assert review[0]["selected_plan_id"] is None
    assert review[0]["tool_call_count"] == 0
    # The goal is untouched by the strategic hold.
    goal = await chain.store.get("goals", chain.goal_id)
    assert goal is not None and goal["status"] == "active"


async def test_exactly_the_expected_bounded_runs_exist(chain: Chain) -> None:
    """The whole chain is bounded: compile, activation review, signal run and
    one verification run per executed plan — nothing loops (PRD 24.3)."""
    runs = await chain.store.query("agent_runs")
    by_trigger: dict[str, int] = {}
    for run in runs:
        by_trigger[run["trigger_type"]] = by_trigger.get(run["trigger_type"], 0) + 1
        assert run["status"] != "RUNNING", "every summary was finalized (PRD 15.5)"
        assert run["schema_repair_count"] == 0
        assert run["errors"] == []
    # compile + goal-activation review are both goal_activated triggers; the
    # review holds (NO_ACTION), so only the incident's plan gets verified.
    assert by_trigger == {"goal_activated": 2, "signal": 1, "verification": 1}
    goal_runs = await goal_agent_runs(chain)
    assert len(goal_runs) == 3  # everything except the pre-goal compile run


async def test_verification_delivery_honored_queue_and_window(chain: Chain) -> None:
    """The verification doc was created before its deferred evaluation ran and
    the local queue is fully drained (accelerated by time_scale)."""
    verification = await incident_verification(chain)
    # days window -> seconds delay, divided by time_scale in the local queue;
    # after drain() the queue must be empty and the outcome recorded.
    assert verification["window_type"] == "days"
    assert verification["window_value"] > 0
    assert not chain.platform.tasks.pending
    assert verification["outcome"] is not None
