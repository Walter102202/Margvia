"""Unit tests for the pipeline helpers: priority mapping and message shape."""

from __future__ import annotations

from datetime import UTC, datetime

from margvia_domain import (
    BusinessSignal,
    IncidentPriority,
    Severity,
    VerificationWindow,
)
from margvia_signals.pipeline import business_signal_message, priority_for

from .conftest import NOW, STORE_ID


def make_signal(
    signal_type: str, *, severity: Severity = Severity.HIGH, constraint_at_risk: bool = False
) -> BusinessSignal:
    return BusinessSignal(
        signal_id="sig_000000000001",
        store_id=STORE_ID,
        goal_id="goal_001",
        type=signal_type,  # type: ignore[arg-type]
        severity=severity,
        detected_at=datetime(2026, 8, 25, 12, 0, tzinfo=UTC),
        detector_run_id="detector_000000000001",
        correlation_id="corr_000000000001",
        root_trigger_id="evt_000000000001",
        input_state_version=1,
        goal_impact={"estimated_revenue_at_risk": 100.0, "constraint_at_risk": constraint_at_risk},
        goal_relevance={
            "relationship": "direct" if constraint_at_risk else "indirect",
            "objective_or_constraint": (
                "hard_constraints.minimum_gross_margin_pct"
                if constraint_at_risk
                else "objective.net_revenue"
            ),
            "explanation": (
                "Projected gross margin is below the goal's minimum."
                if constraint_at_risk
                else "The signal has a material effect on projected net revenue."
            ),
            "estimated_goal_impact": 100.0,
            "impact_calculation": {
                "estimated_revenue_at_risk": 100.0,
                "constraint_at_risk": constraint_at_risk,
            },
            "action_authorized": True,
        },
        materiality_score=0.8,
        deduplication_key=f"{signal_type}:{STORE_ID}",
        verification_policy=VerificationWindow(window_type="hours", window_value=6),
    )


def test_priority_mapping_by_signal_type():
    """PRD section 18 priority ladder, keyed by signal type."""
    expected = {
        "inventory_plan_at_risk": IncidentPriority.IMMINENT_STOCKOUT_OR_HARMFUL_ACTION,
        "margin_floor_at_risk": IncidentPriority.MARGIN_RISK,
        "conversion_drop_detected": IncidentPriority.CHECKOUT_OR_CONVERSION_DEGRADATION,
        "checkout_friction_detected": IncidentPriority.CHECKOUT_OR_CONVERSION_DEGRADATION,
        "campaign_underperforming": IncidentPriority.CAMPAIGN_UNDERPERFORMANCE,
        "bundle_opportunity_detected": IncidentPriority.PROACTIVE_OPPORTUNITY,
        "overstock_risk_detected": IncidentPriority.PROACTIVE_OPPORTUNITY,
    }
    for signal_type, priority in expected.items():
        assert priority_for(make_signal(signal_type)) is priority


def test_active_hard_constraint_breach_ranks_first():
    critical_breach = make_signal(
        "margin_floor_at_risk", severity=Severity.CRITICAL, constraint_at_risk=True
    )
    assert priority_for(critical_breach) is IncidentPriority.HARD_CONSTRAINT_BREACH
    # A constraint merely at risk (not critical) keeps its type priority.
    at_risk = make_signal("margin_floor_at_risk", severity=Severity.HIGH, constraint_at_risk=True)
    assert priority_for(at_risk) is IncidentPriority.MARGIN_RISK


def test_business_signal_message_shape():
    payload, attributes = business_signal_message(
        trigger_type="signal",
        store_id=STORE_ID,
        goal_id="goal_001",
        signal_id="sig_1",
        incident_id="inc_1",
        correlation_id="corr_1",
        root_trigger_id="evt_1",
        occurred_at=NOW,
        event_type="margin_floor_at_risk",
    )
    assert set(payload) == {
        "trigger_type",
        "store_id",
        "goal_id",
        "signal_id",
        "incident_id",
        "correlation_id",
        "root_trigger_id",
        "occurred_at",
    }
    assert payload["occurred_at"] == NOW.isoformat()
    assert attributes["event_type"] == "margin_floor_at_risk"
    assert attributes["signal_id"] == "sig_1"


def test_message_omits_null_ids_from_attributes():
    _, attributes = business_signal_message(
        trigger_type="daily_review",
        store_id=STORE_ID,
        goal_id="goal_001",
        signal_id=None,
        incident_id=None,
        correlation_id="corr_1",
        root_trigger_id="evt_1",
        occurred_at=NOW,
        event_type="goal.daily_review_due",
    )
    assert "signal_id" not in attributes
    assert "incident_id" not in attributes
    assert attributes["goal_id"] == "goal_001"
