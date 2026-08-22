"""margin_floor_at_risk detector tests (PRD 14.3)."""

from datetime import timedelta

from margvia_detectors.detectors.margin_floor import MarginFloorDetector
from margvia_domain import CooldownStatus, DetectorDecision, GoalStatus, Severity

KEY = "margin_floor_at_risk:demo_store"


def test_triggering_signal(make_snapshot, make_ctx, now):
    # Goal minimum 0.30 + 0.01 buffer = 0.31 threshold; projected margin 0.24.
    snapshot = make_snapshot(rolling_7d_gross_margin_pct=0.24)
    outcome = MarginFloorDetector().evaluate(make_ctx(snapshot))
    run, signal = outcome.detector_run, outcome.signal

    assert run.decision is DetectorDecision.TRIGGERED
    assert run.reason_code == "THRESHOLD_EXCEEDED"
    assert run.observed_value == 0.24
    assert run.threshold_value == 0.31
    # Impact: (0.31 - 0.24) x $5,000 projected weekly revenue = $350.
    assert run.estimated_impact == 350.0
    assert run.eligible_actions_count == 4

    assert signal is not None
    assert signal.type == "margin_floor_at_risk"
    assert signal.deduplication_key == KEY
    assert signal.severity is Severity.CRITICAL  # already below the hard minimum itself
    assert signal.goal_impact["constraint_at_risk"] is True
    assert signal.goal_impact["estimated_revenue_at_risk"] == 350.0
    assert signal.goal_relevance.relationship == "direct"
    assert (
        signal.goal_relevance.objective_or_constraint
        == "hard_constraints.minimum_gross_margin_pct"
    )
    assert signal.goal_relevance.estimated_goal_impact == 350.0
    assert signal.goal_relevance.action_authorized is True
    assert signal.eligible_actions == [
        "update_product_price",
        "update_product_discount",
        "pause_bundle",
        "pause_campaign",
    ]
    assert signal.cooldown_until == now + timedelta(hours=6)
    assert signal.verification_policy.window_type == "hours"
    assert signal.verification_policy.window_value == 24
    assert signal.evidence["minimum_gross_margin_pct"] == 0.30


def test_below_threshold(make_snapshot, make_ctx):
    outcome = MarginFloorDetector().evaluate(
        make_ctx(make_snapshot(rolling_7d_gross_margin_pct=0.40))
    )
    run = outcome.detector_run
    assert run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert run.reason_code == "BELOW_THRESHOLD"
    assert run.observed_value == 0.40
    assert run.threshold_value == 0.31
    assert outcome.signal is None


def test_buffer_zone_below_materiality(make_snapshot, make_ctx):
    # Inside the one-point buffer: triggered (0.305 < 0.31) but only $25 at stake.
    outcome = MarginFloorDetector().evaluate(
        make_ctx(make_snapshot(rolling_7d_gross_margin_pct=0.305))
    )
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "BELOW_MATERIALITY"
    assert run.estimated_impact == 25.0
    assert outcome.signal is None


def test_no_goal_not_affected(make_snapshot, make_ctx):
    outcome = MarginFloorDetector().evaluate(
        make_ctx(make_snapshot(rolling_7d_gross_margin_pct=0.24), goal=None)
    )
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "GOAL_NOT_AFFECTED"
    assert run.observed_value == 0.24
    assert run.threshold_value is None  # no goal -> no floor to compare against
    assert outcome.signal is None


def test_paused_goal_not_affected(make_snapshot, make_ctx, make_goal):
    outcome = MarginFloorDetector().evaluate(
        make_ctx(
            make_snapshot(rolling_7d_gross_margin_pct=0.24),
            goal=make_goal(status=GoalStatus.PAUSED),
        )
    )
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "GOAL_NOT_AFFECTED"
    assert outcome.signal is None


def test_cooldown_suppressed(make_snapshot, make_ctx, now):
    ctx = make_ctx(
        make_snapshot(rolling_7d_gross_margin_pct=0.24),
        cooldowns={KEY: now + timedelta(hours=5)},
    )
    outcome = MarginFloorDetector().evaluate(ctx)
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "COOLDOWN_ACTIVE"
    assert outcome.detector_run.cooldown_status is CooldownStatus.ACTIVE


def test_duplicate_incident(make_snapshot, make_ctx, make_incident):
    incident = make_incident(
        signal_type="margin_floor_at_risk", deduplication_key=KEY, severity=Severity.CRITICAL
    )
    outcome = MarginFloorDetector().evaluate(
        make_ctx(make_snapshot(rolling_7d_gross_margin_pct=0.24), open_incidents=[incident])
    )
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "DUPLICATE_INCIDENT"
    assert outcome.signal is None


def test_severity_bypass(make_snapshot, make_ctx, make_incident, now):
    # Open HIGH incident (buffer zone); margin now below the hard minimum -> CRITICAL.
    incident = make_incident(
        signal_type="margin_floor_at_risk", deduplication_key=KEY, severity=Severity.HIGH
    )
    ctx = make_ctx(
        make_snapshot(rolling_7d_gross_margin_pct=0.24),
        open_incidents=[incident],
        cooldowns={KEY: now + timedelta(hours=5)},
    )
    outcome = MarginFloorDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.UPDATED_EXISTING_INCIDENT
    assert run.cooldown_status is CooldownStatus.BYPASSED
    assert outcome.signal is not None
    assert outcome.signal.incident_id == incident.incident_id
    assert outcome.signal.severity is Severity.CRITICAL
