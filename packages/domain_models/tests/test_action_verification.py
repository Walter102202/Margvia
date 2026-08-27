"""ActionRecord ledger and VerificationRun tests (PRD sections 18, 9.5, 24.4)."""

from datetime import UTC, datetime

import pytest
from margvia_domain.action import ActionRecord
from margvia_domain.enums import VerificationOutcome
from margvia_domain.verification import (
    OUTCOME_NEXT_DECISION,
    VerificationRun,
    default_next_decision,
)
from pydantic import ValidationError


def make_action() -> ActionRecord:
    return ActionRecord(
        action_id="act_018",
        plan_id="plan_001",
        goal_id="goal_001",
        goal_version=3,
        incident_id="inc_001",
        workflow_run_id="run_007",
        signal_id="sig_123",
        correlation_id="corr_003",
        root_trigger_id="evt_180",
        causation_ref={"artifact_type": "plan", "artifact_id": "plan_001"},
        actor="agent",
        model_version="gemini-3.7-flash-001",
        tool="pause_bundle",
        parameters={"bundle_id": "bundle_7"},
        before_state={"status": "active"},
        after_state={"status": "paused"},
        expected_effect={"stockout_probability_delta": -0.35},
        constraint_evaluation={"minimum_gross_margin_pct": {"limit": 0.30, "observed": 0.334}},
        idempotency_key="plan_001:1:pause_bundle",
        status="SUCCESS",
        resource_version=6,
        latency_ms=41,
        started_at=datetime(2026, 8, 25, 14, 34, 0, tzinfo=UTC),
        completed_at=datetime(2026, 8, 25, 14, 34, 1, tzinfo=UTC),
        rollback_payload={"tool": "create_bundle", "restore": {"status": "active"}},
        generated_event_ids=["evt_201"],
        tool_call_id="tc_9",
        trace_id="0af7651916cd43dd8448eb211c80319c",
        span_id="b7ad6b7169203331",
    )


def test_action_record_json_round_trip_is_stable():
    action = make_action()
    dumped = action.model_dump(mode="json")
    assert ActionRecord.model_validate(dumped) == action
    # PRD section 18 ledger bullet list coverage.
    for field in (
        "action_id",
        "plan_id",
        "goal_id",
        "goal_version",
        "incident_id",
        "workflow_run_id",
        "correlation_id",
        "root_trigger_id",
        "actor",
        "model_version",
        "tool",
        "parameters",
        "before_state",
        "after_state",
        "expected_effect",
        "constraint_evaluation",
        "idempotency_key",
        "started_at",
        "completed_at",
        "rollback_payload",
        "generated_event_ids",
        "verification_status",
        "observed_result",
        "trace_id",
    ):
        assert field in dumped, f"ledger field {field!r} missing"


def test_action_record_verification_status_updates():
    action = make_action()
    verified = action.model_copy(
        update={
            "verification_status": VerificationOutcome.SUCCESS,
            "observed_result": {"stockout_probability": 0.31},
        }
    )
    dumped = verified.model_dump(mode="json")
    assert dumped["verification_status"] == "SUCCESS"
    assert dumped["observed_result"] == {"stockout_probability": 0.31}


def test_action_record_rejects_unknown_tool_and_extra_field():
    base = make_action().model_dump()
    base["tool"] = "wire_money"
    with pytest.raises(ValidationError):
        ActionRecord.model_validate(base)
    base = make_action().model_dump()
    base["surprise"] = 1
    with pytest.raises(ValidationError):
        ActionRecord.model_validate(base)


def make_verification(**overrides) -> VerificationRun:
    data = dict(
        verification_run_id="ver_001",
        goal_id="goal_001",
        planned_goal_version=3,
        evaluated_goal_version=3,
        incident_id="inc_001",
        plan_id="plan_001",
        action_id="act_018",
        workflow_run_id="run_007",
        correlation_id="corr_003",
        root_trigger_id="evt_180",
        causation_ref={"artifact_type": "action", "artifact_id": "act_018"},
        primary_metric="stockout_probability",
        expected_direction="decrease",
        success_threshold=0.40,
        baseline_value=0.78,
        window_type="hours",
        window_value=6.0,
        scheduled_for=datetime(2026, 8, 25, 20, 34, tzinfo=UTC),
    )
    data.update(overrides)
    return VerificationRun(**data)


def test_verification_run_round_trip_and_linkage():
    run = make_verification(
        observed_value=0.31,
        evaluated_at=datetime(2026, 8, 25, 20, 34, 5, tzinfo=UTC),
        outcome=VerificationOutcome.SUCCESS,
        next_decision="RESOLVE",
        trace_id="1bf7651916cd43dd8448eb211c80319d",
        span_id="c8ad6b7169203332",
    )
    dumped = run.model_dump(mode="json")
    assert dumped["outcome"] == "SUCCESS"
    assert dumped["next_decision"] == "RESOLVE"
    assert dumped["action_id"] == "act_018"
    assert dumped["planned_goal_version"] == 3
    assert dumped["evaluated_goal_version"] == 3
    assert VerificationRun.model_validate(dumped) == run


def test_pending_verification_has_no_outcome():
    run = make_verification()
    assert run.outcome is None
    assert run.next_decision is None
    assert run.observed_value is None
    assert run.extension_count == 0


@pytest.mark.parametrize(
    ("outcome", "decision"),
    [
        (VerificationOutcome.SUCCESS, "RESOLVE"),
        (VerificationOutcome.UNDERPERFORMING, "REPLAN"),
        (VerificationOutcome.HARMFUL, "ROLLBACK_AND_REPLAN"),
        (VerificationOutcome.INCONCLUSIVE, "EXTEND_WINDOW"),
        (VerificationOutcome.POLICY_BREACH, "ROLLBACK_AND_MARK_CRITICAL"),
    ],
)
def test_default_next_decision_mapping(outcome: VerificationOutcome, decision: str):
    assert default_next_decision(outcome) == decision


def test_outcome_mapping_covers_all_outcomes():
    assert set(OUTCOME_NEXT_DECISION) == set(VerificationOutcome)


def test_extension_capped_at_one():
    with pytest.raises(ValidationError):
        make_verification(extension_count=2)
    assert make_verification(extension_count=1).extension_count == 1
