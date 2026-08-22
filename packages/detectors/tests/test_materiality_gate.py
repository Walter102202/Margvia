"""Materiality gate and decision-matrix tests (PRD 13.2-13.4)."""

from datetime import timedelta

from margvia_detectors import (
    find_equivalent_open_incident,
    materiality_score,
    materiality_threshold,
)
from margvia_detectors.detectors.conversion_drop import ConversionDropDetector
from margvia_detectors.detectors.inventory_risk import InventoryRiskDetector
from margvia_domain import CooldownStatus, DetectorDecision, GoalStatus, IncidentStatus, Severity

SKU = "sku_shampoo_500"
INVENTORY_KEY = f"inventory_plan_at_risk:{SKU}"
CONVERSION_KEY = "conversion_drop_detected:demo_store"


def _inventory_snapshot(make_snapshot):
    return make_snapshot(
        sku_velocity={SKU: {"adjusted_daily_forecast": 10.0}},
        stock={SKU: {"on_hand": 22, "reserved": 2, "available": 20, "safety_stock": 5}},
    )


def _conversion_snapshot(make_snapshot):
    return make_snapshot(
        conversion={
            "sessions": 200,
            "orders": 6,
            "conversion_rate": 0.03,
            "baseline_conversion_rate": 0.06,
        }
    )


def test_materiality_threshold_formula(make_snapshot, make_ctx):
    # max($100, 2% of projected weekly revenue).
    assert materiality_threshold(make_ctx(make_snapshot(projected_weekly_revenue=5000.0))) == 100.0
    assert (
        materiality_threshold(make_ctx(make_snapshot(projected_weekly_revenue=50_000.0))) == 1000.0
    )


def test_materiality_score_bounds():
    assert materiality_score(None, 100.0) == 0.0
    assert materiality_score(0.0, 100.0) == 0.0
    assert materiality_score(100.0, 100.0) == 0.5  # impact equal to the gate threshold
    assert materiality_score(450.0, 100.0) == round(450 / 550, 4)
    assert 0.0 <= materiality_score(1_000_000.0, 100.0) < 1.0


def test_no_eligible_action(make_snapshot, make_ctx, make_goal):
    # Goal allows only campaign creation; no inventory action remains eligible.
    goal = make_goal(allowed_actions=["create_campaign"])
    ctx = make_ctx(_inventory_snapshot(make_snapshot), goal=goal, sku_prices={SKU: 18.0})
    outcome = InventoryRiskDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "NO_ELIGIBLE_ACTION"
    assert run.eligible_actions_count == 0
    assert outcome.signal is None


def test_goal_not_affected_without_goal(make_snapshot, make_ctx):
    outcome = ConversionDropDetector().evaluate(
        make_ctx(_conversion_snapshot(make_snapshot), goal=None)
    )
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "GOAL_NOT_AFFECTED"
    assert run.goal_id is None
    assert outcome.signal is None


def test_goal_not_affected_when_goal_paused(make_snapshot, make_ctx, make_goal):
    outcome = ConversionDropDetector().evaluate(
        make_ctx(_conversion_snapshot(make_snapshot), goal=make_goal(status=GoalStatus.PAUSED))
    )
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "GOAL_NOT_AFFECTED"
    assert run.goal_id == "goal_001"  # still linked to the paused goal for auditability
    assert outcome.signal is None


def test_severity_not_increased(make_snapshot, make_ctx, make_incident, now):
    # Equivalent open incident at the same severity while the cooldown is running:
    # the bypass was evaluated and rejected.
    incident = make_incident(
        signal_type="conversion_drop_detected",
        deduplication_key=CONVERSION_KEY,
        severity=Severity.HIGH,
    )
    ctx = make_ctx(
        _conversion_snapshot(make_snapshot),
        open_incidents=[incident],
        cooldowns={CONVERSION_KEY: now + timedelta(hours=2)},
    )
    outcome = ConversionDropDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "SEVERITY_NOT_INCREASED"
    assert run.cooldown_status is CooldownStatus.ACTIVE
    assert outcome.signal is None


def test_terminal_incident_is_not_equivalent(make_snapshot, make_ctx, make_incident):
    resolved = make_incident(
        signal_type="conversion_drop_detected",
        deduplication_key=CONVERSION_KEY,
        severity=Severity.HIGH,
        status=IncidentStatus.RESOLVED,
    )
    assert find_equivalent_open_incident([resolved], CONVERSION_KEY) is None
    outcome = ConversionDropDetector().evaluate(
        make_ctx(_conversion_snapshot(make_snapshot), open_incidents=[resolved])
    )
    # A resolved incident no longer blocks a fresh trigger.
    assert outcome.detector_run.decision is DetectorDecision.TRIGGERED
    assert outcome.signal is not None
    assert outcome.signal.incident_id is None


def test_eligible_actions_preserve_detector_order(make_snapshot, make_ctx, make_goal):
    # Allowlist ordering must not reorder the detector's canonical action list.
    goal = make_goal(allowed_actions=["reorder_storefront", "pause_bundle"])
    ctx = make_ctx(_inventory_snapshot(make_snapshot), goal=goal, sku_prices={SKU: 18.0})
    outcome = InventoryRiskDetector().evaluate(ctx)
    assert outcome.signal is not None
    assert outcome.signal.eligible_actions == ["pause_bundle", "reorder_storefront"]
    assert outcome.detector_run.eligible_actions_count == 2


def test_conversion_signal_persists_indirect_goal_relevance(make_snapshot, make_ctx):
    outcome = ConversionDropDetector().evaluate(make_ctx(_conversion_snapshot(make_snapshot)))

    assert outcome.signal is not None
    assert outcome.signal.goal_relevance.relationship == "indirect"
    assert outcome.signal.goal_relevance.objective_or_constraint == "objective.net_revenue"
    # (0.06 baseline - 0.03 observed) x 200 sessions x $40 AOV = $240.
    assert outcome.signal.goal_relevance.estimated_goal_impact == 240.0
    assert outcome.signal.goal_relevance.action_authorized is True
