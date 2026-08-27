"""Round-trips for signal-engine and observability artifacts (PRD 13.1, 13.3, 24.5, 24.6)."""

from datetime import UTC, datetime
from decimal import Decimal

import margvia_domain.summaries as summary_models
import pytest
from margvia_domain.summaries import (
    AgentRunSummary,
    BusinessSignal,
    BusinessSnapshot,
    DetectorRun,
    ModelCallSummary,
    ModelUsage,
)
from pydantic import ValidationError

# PRD section 13.1 BusinessSignal schema example, verbatim.
PRD_13_1_BUSINESS_SIGNAL = """
{
  "signal_id": "sig_123",
  "store_id": "demo_store",
  "goal_id": "goal_001",
  "goal_version": 1,
  "type": "inventory_plan_at_risk",
  "severity": "high",
  "entity_ids": ["sku_shampoo_500"],
  "detected_at": "2026-08-25T14:33:00Z",
  "detector_run_id": "detector_044",
  "correlation_id": "corr_003",
  "root_trigger_id": "evt_180",
  "causation_ref": {
    "artifact_type": "detector_run",
    "artifact_id": "detector_044"
  },
  "input_state_version": 827,
  "evidence": {
    "available_inventory": 42,
    "forecast_demand_until_goal_end": 61,
    "projected_stockout_date": "2026-08-28",
    "stockout_probability": 0.78
  },
  "goal_impact": {
    "estimated_revenue_at_risk": 1240,
    "constraint_at_risk": false
  },
  "goal_relevance": {
    "relationship": "direct",
    "objective_or_constraint": "risk_constraints.maximum_stockout_probability_after_action",
    "explanation": "Projected availability exceeds the goal's accepted stockout-risk limit.",
    "estimated_goal_impact": 1240,
    "impact_calculation": {
      "estimated_revenue_at_risk": 1240,
      "constraint_at_risk": false
    },
    "action_authorized": true
  },
  "eligible_actions": [
    "pause_bundle",
    "replace_bundle_product",
    "update_product_price",
    "reorder_storefront"
  ],
  "materiality_score": 0.86,
  "deduplication_key": "inventory_plan_at_risk:sku_shampoo_500",
  "cooldown_until": "2026-08-25T20:33:00Z",
  "verification_policy": {
    "window_type": "hours",
    "window_value": 6
  },
  "schema_version": 2
}
"""

# PRD section 13.3 DetectorRun example, verbatim.
PRD_13_3_DETECTOR_RUN = """
{
  "detector_run_id": "detector_044",
  "detector_name": "inventory_plan_at_risk",
  "store_id": "demo_store",
  "goal_id": "goal_001",
  "goal_version": 1,
  "correlation_id": "corr_003",
  "root_trigger_id": "evt_180",
  "causation_ref": {
    "artifact_type": "event",
    "artifact_id": "evt_180"
  },
  "input_event_ids": ["evt_180"],
  "input_state_version": 827,
  "observed_value": 0.71,
  "threshold_value": 0.65,
  "estimated_impact": 158.40,
  "eligible_actions_count": 4,
  "cooldown_status": "CLEAR",
  "decision": "TRIGGERED",
  "reason_code": "THRESHOLD_EXCEEDED",
  "evaluated_at": "2026-08-25T14:32:02Z"
}
"""

# Concrete instantiation of the PRD section 24.5 ModelCallSummary block
# (the PRD block uses placeholder values, so realistic values fill them here).
MODEL_CALL_SUMMARY_EXAMPLE = """
{
  "model_call_id": "llm_002",
  "workflow_run_id": "run_007",
  "goal_id": "goal_001",
  "incident_id": "inc_003",
  "agent_stage": "ActionPlanner",
  "adk_session_id": "adk_session_31",
  "adk_invocation_id": "adk_invocation_88",
  "adk_event_id": "adk_event_412",
  "model": "gemini-3.7-flash",
  "model_version": "gemini-3.7-flash-001",
  "prompt_template_id": "action_planner",
  "prompt_template_version": "v3",
  "prompt_template_hash": "0c4f2f0a4f9e2b6f3d1a9c8e7b5d4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e9d8c7b",
  "started_at": "2026-08-25T14:33:05Z",
  "latency_ms": 1840,
  "status": "SUCCESS",
  "usage": {
    "prompt_tokens": 2210,
    "candidate_tokens": 312,
    "cached_content_tokens": 0,
    "tool_use_prompt_tokens": 0,
    "thought_tokens": 128,
    "total_tokens": 2650
  },
  "pricing_catalog_version": "pricing_v1",
  "estimated_cost_usd": "0.001763",
  "trace_id": "0af7651916cd43dd8448eb211c80319c",
  "span_id": "b7ad6b7169203331",
  "store_id": "demo_store",
  "schema_version": 1
}
"""


def test_prd_13_1_signal_round_trips_preserving_every_field(preserving_round_trip):
    signal = preserving_round_trip(
        BusinessSignal, PRD_13_1_BUSINESS_SIGNAL, allowed_extra={"incident_id"}
    )
    assert signal.type == "inventory_plan_at_risk"
    assert signal.severity == "high"
    assert signal.causation_ref.artifact_type == "detector_run"
    assert signal.evidence["stockout_probability"] == 0.78
    assert signal.goal_impact == {"estimated_revenue_at_risk": 1240, "constraint_at_risk": False}
    assert signal.goal_relevance.relationship == "direct"
    assert (
        signal.goal_relevance.objective_or_constraint
        == "risk_constraints.maximum_stockout_probability_after_action"
    )
    assert signal.goal_relevance.action_authorized is True
    assert signal.incident_id is None  # additive field, filled after incident open/update


def test_goal_relevance_round_trips_with_persisted_evidence():
    assert hasattr(summary_models, "GoalRelevance")
    relevance = summary_models.GoalRelevance(
        relationship="indirect",
        objective_or_constraint="objective.net_revenue",
        explanation="Lower conversion puts projected revenue at risk.",
        estimated_goal_impact=320.0,
        impact_calculation={"estimated_revenue_at_risk": 320.0},
        action_authorized=True,
    )

    dumped = relevance.model_dump(mode="json")

    assert dumped == {
        "relationship": "indirect",
        "objective_or_constraint": "objective.net_revenue",
        "explanation": "Lower conversion puts projected revenue at risk.",
        "estimated_goal_impact": 320.0,
        "impact_calculation": {"estimated_revenue_at_risk": 320.0},
        "action_authorized": True,
    }
    assert summary_models.GoalRelevance.model_validate(dumped) == relevance


def test_legacy_v1_signal_without_goal_relevance_is_backfilled():
    import json

    raw = json.loads(PRD_13_1_BUSINESS_SIGNAL)
    raw["schema_version"] = 1
    raw.pop("goal_relevance")

    signal = BusinessSignal.model_validate(raw)

    assert signal.schema_version == 1
    assert signal.goal_relevance.relationship == "direct"
    assert (
        signal.goal_relevance.objective_or_constraint
        == "risk_constraints.maximum_stockout_probability_after_action"
    )
    assert signal.goal_relevance.estimated_goal_impact == 1240
    assert signal.goal_relevance.impact_calculation == raw["goal_impact"]
    assert signal.goal_relevance.action_authorized is True


def test_v2_signal_missing_goal_relevance_is_rejected():
    import json

    raw = json.loads(PRD_13_1_BUSINESS_SIGNAL)
    raw["schema_version"] = 2
    raw.pop("goal_relevance")

    with pytest.raises(ValidationError):
        BusinessSignal.model_validate(raw)


def test_prd_13_3_detector_run_round_trips_exactly(exact_round_trip):
    run = exact_round_trip(DetectorRun, PRD_13_3_DETECTOR_RUN)
    assert run.decision == "TRIGGERED"
    assert run.reason_code == "THRESHOLD_EXCEEDED"
    assert run.cooldown_status == "CLEAR"
    assert run.estimated_impact == 158.40


def test_model_call_summary_round_trips_exactly(exact_round_trip):
    call = exact_round_trip(ModelCallSummary, MODEL_CALL_SUMMARY_EXAMPLE)
    assert call.estimated_cost_usd == Decimal("0.001763")
    assert call.usage.total_tokens == 2650
    assert call.pricing_catalog_version == "pricing_v1"


def test_model_call_summary_without_usage():
    call = ModelCallSummary(
        model_call_id="llm_009",
        workflow_run_id="run_007",
        agent_stage="RiskAuditor",
        model="fake-gemini",
        prompt_template_id="risk_auditor",
        prompt_template_version="v1",
        prompt_template_hash="deadbeef",
        started_at=datetime(2026, 8, 25, 15, 0, tzinfo=UTC),
        latency_ms=12,
    )
    assert call.usage is None
    assert call.estimated_cost_usd is None
    assert call.pricing_catalog_version is None


def test_detector_run_rejects_unknown_reason_code():
    raw = {
        "detector_run_id": "detector_001",
        "detector_name": "inventory_plan_at_risk",
        "store_id": "demo_store",
        "correlation_id": "corr_1",
        "root_trigger_id": "evt_1",
        "input_state_version": 1,
        "decision": "SUPPRESSED",
        "reason_code": "BECAUSE_I_SAID_SO",
        "evaluated_at": "2026-08-25T14:32:02Z",
    }
    with pytest.raises(ValidationError):
        DetectorRun.model_validate(raw)


def test_signal_rejects_unknown_type_and_action():
    import json

    raw = json.loads(PRD_13_1_BUSINESS_SIGNAL)
    raw["type"] = "weather_bad"
    with pytest.raises(ValidationError):
        BusinessSignal.model_validate(raw)
    raw = json.loads(PRD_13_1_BUSINESS_SIGNAL)
    raw["eligible_actions"] = ["delete_store"]
    with pytest.raises(ValidationError):
        BusinessSignal.model_validate(raw)


def test_agent_run_summary_lifecycle_fields():
    summary = AgentRunSummary(
        workflow_run_id="run_007",
        goal_id="goal_001",
        goal_version=3,
        incident_id="inc_003",
        trigger_type="signal",
        trigger_ref="sig_123",
        correlation_id="corr_003",
        root_trigger_id="evt_180",
        causation_ref={"artifact_type": "merchant_instruction", "artifact_id": "minst_001"},
        adk_session_id="adk_session_31",
        adk_invocation_id="adk_invocation_88",
        started_at=datetime(2026, 8, 25, 14, 33, 2, tzinfo=UTC),
        completed_at=datetime(2026, 8, 25, 14, 33, 20, tzinfo=UTC),
        status="COMPLETED",
        agents_visited=["CommerceDirector", "ActionPlanner", "RiskAuditor"],
        model_call_count=3,
        schema_repair_count=0,
        tool_call_count=2,
        token_totals=ModelUsage(
            prompt_tokens=5000,
            candidate_tokens=900,
            thought_tokens=300,
            total_tokens=6200,
        ),
        estimated_model_cost_usd=Decimal("0.004500"),
        selected_plan_id="plan_001",
        trace_id="0af7651916cd43dd8448eb211c80319c",
    )
    dumped = summary.model_dump(mode="json")
    assert dumped["model_call_count"] == 3
    assert dumped["token_totals"]["total_tokens"] == 6200
    assert dumped["estimated_model_cost_usd"] == "0.004500"
    assert dumped["trigger_type"] == "signal"
    assert dumped["goal_version"] == 3
    assert dumped["causation_ref"]["artifact_id"] == "minst_001"
    assert AgentRunSummary.model_validate(dumped) == summary


def test_agent_run_summary_no_action_defaults():
    summary = AgentRunSummary(
        workflow_run_id="run_010",
        trigger_type="daily_review",
        trigger_ref="evt_500",
        started_at=datetime(2026, 8, 26, 9, 0, tzinfo=UTC),
    )
    assert summary.selected_plan_id is None  # NO_ACTION
    assert summary.token_totals == ModelUsage()
    assert summary.status == "RUNNING"
    assert summary.errors == []


def test_business_snapshot_defaults_and_round_trip():
    snapshot = BusinessSnapshot(
        snapshot_id="snap_abcdef123456",
        store_id="demo_store",
        state_version=827,
        as_of=datetime(2026, 8, 25, 14, 32, tzinfo=UTC),
        rolling_7d_net_revenue=8400.0,
        rolling_7d_cogs=5544.0,
        rolling_7d_gross_margin_pct=0.34,
        projected_weekly_revenue=8600.0,
        sku_velocity={
            "sku_shampoo_500": {"recent_daily_velocity": 8.2, "same_weekday_baseline": 6.5}
        },
        stock={"sku_shampoo_500": {"on_hand": 50, "reserved": 8, "available": 42}},
    )
    dumped = snapshot.model_dump(mode="json")
    assert dumped["sku_velocity"]["sku_shampoo_500"]["recent_daily_velocity"] == 8.2
    assert dumped["stock"]["sku_shampoo_500"]["available"] == 42
    assert BusinessSnapshot.model_validate(dumped) == snapshot
    assert snapshot.conversion.sessions == 0
    assert snapshot.extras == {}


def test_severity_rank_ordering():
    from margvia_domain.enums import Severity

    assert Severity.LOW.rank < Severity.MEDIUM.rank < Severity.HIGH.rank < Severity.CRITICAL.rank


def test_agent_run_summary_carries_the_context_projection():
    """What the projection received vs what the LLM stages were shown (PRD 15.4 /
    24.8): the run summary persists both sides plus the reason for every drop."""
    summary = AgentRunSummary(
        workflow_run_id="run_011",
        trigger_type="signal",
        trigger_ref="sig_123",
        started_at=datetime(2026, 8, 26, 9, 0, tzinfo=UTC),
        context_projection={
            "evidence_in": {"sessions": 400, "operator_note": "free text"},
            "evidence_out": {"sessions": 400},
            "entity_ids_in": ["SKU-A", "not an id"],
            "entity_ids_out": ["SKU-A", "unrecognized_entity_id"],
            "dropped": [
                {"key": "operator_note", "reason": "unknown_key"},
                {"key": "not an id", "reason": "placeholder"},
            ],
            "truncated": False,
        },
    )
    dumped = summary.model_dump(mode="json")
    assert dumped["context_projection"]["dropped"][1]["reason"] == "placeholder"
    assert AgentRunSummary.model_validate(dumped) == summary
    # Older documents predate the field: absent means "not recorded", not invalid.
    without = {key: value for key, value in dumped.items() if key != "context_projection"}
    assert AgentRunSummary.model_validate(without).context_projection is None


def test_context_projection_rejects_an_unknown_drop_reason():
    with pytest.raises(ValidationError):
        AgentRunSummary(
            workflow_run_id="run_012",
            trigger_type="signal",
            trigger_ref="sig_123",
            started_at=datetime(2026, 8, 26, 9, 0, tzinfo=UTC),
            context_projection={
                "evidence_in": {},
                "evidence_out": {},
                "entity_ids_in": [],
                "entity_ids_out": [],
                "dropped": [{"key": "x", "reason": "because"}],
            },
        )
