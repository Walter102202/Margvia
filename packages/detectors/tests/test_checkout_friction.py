"""checkout_friction_detected detector tests (PRD 14.7)."""

from datetime import timedelta

from margvia_detectors.detectors.checkout_friction import CheckoutFrictionDetector
from margvia_domain import CooldownStatus, DetectorDecision, Severity

KEY = "checkout_friction_detected:demo_store"


def _snapshot(make_snapshot, *, started=80, completed=40, baseline=0.72, reasons=None, **over):
    return make_snapshot(
        checkout={
            "started": started,
            "completed": completed,
            "completion_rate": completed / started if started else None,
            "baseline_completion_rate": baseline,
            "abandon_reasons": (
                reasons
                if reasons is not None
                else {"shipping_cost": 25, "changed_mind": 10, "payment_failed": 5}
            ),
        },
        **over,
    )


def test_triggering_signal(make_snapshot, make_ctx, now):
    outcome = CheckoutFrictionDetector().evaluate(make_ctx(_snapshot(make_snapshot)))
    run, signal = outcome.detector_run, outcome.signal

    # Completion 0.50 vs baseline 0.72 -> 22-point drop >= 15-point activation.
    assert run.decision is DetectorDecision.TRIGGERED
    assert run.reason_code == "THRESHOLD_EXCEEDED"
    assert run.observed_value == 0.22
    assert run.threshold_value == 0.15
    # Impact: 0.22 x 80 starts x $40 AOV = $704.
    assert run.estimated_impact == 704.0
    assert run.eligible_actions_count == 2

    assert signal is not None
    assert signal.type == "checkout_friction_detected"
    assert signal.deduplication_key == KEY
    assert signal.entity_ids == ["demo_store"]
    assert signal.severity is Severity.MEDIUM
    assert signal.eligible_actions == [
        "update_free_shipping_threshold",
        "update_checkout_message",
    ]
    assert signal.cooldown_until == now + timedelta(hours=6)
    assert signal.verification_policy.window_type == "sessions"
    assert signal.verification_policy.window_value == 50
    assert signal.evidence["top_abandon_reason"] == "shipping_cost"
    assert signal.evidence["top_abandon_reason_share"] == 0.625  # 25 of 40 abandonments
    assert signal.evidence["completion_drop_points"] == 0.22


def test_below_threshold_small_drop(make_snapshot, make_ctx):
    outcome = CheckoutFrictionDetector().evaluate(
        make_ctx(_snapshot(make_snapshot, baseline=0.55))
    )
    run = outcome.detector_run
    assert run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert run.reason_code == "BELOW_THRESHOLD"
    assert run.observed_value == 0.05
    assert run.threshold_value == 0.15
    assert outcome.signal is None


def test_below_threshold_unsupported_reason(make_snapshot, make_ctx):
    # 75% share, but "changed_mind" is not an actionable supported reason.
    reasons = {"changed_mind": 30, "shipping_cost": 5, "payment_failed": 5}
    outcome = CheckoutFrictionDetector().evaluate(
        make_ctx(_snapshot(make_snapshot, reasons=reasons))
    )
    assert outcome.detector_run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert outcome.detector_run.reason_code == "BELOW_THRESHOLD"
    assert outcome.signal is None


def test_below_threshold_insufficient_starts(make_snapshot, make_ctx):
    outcome = CheckoutFrictionDetector().evaluate(
        make_ctx(_snapshot(make_snapshot, started=30, completed=15))
    )
    assert outcome.detector_run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert outcome.detector_run.reason_code == "BELOW_THRESHOLD"
    assert outcome.signal is None


def test_below_materiality(make_snapshot, make_ctx):
    # $704 impact < max(100, 2% x 100,000) = $2,000.
    outcome = CheckoutFrictionDetector().evaluate(
        make_ctx(_snapshot(make_snapshot, projected_weekly_revenue=100_000.0))
    )
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "BELOW_MATERIALITY"
    assert run.estimated_impact == 704.0
    assert outcome.signal is None


def test_cooldown_suppressed(make_snapshot, make_ctx, now):
    ctx = make_ctx(_snapshot(make_snapshot), cooldowns={KEY: now + timedelta(hours=4)})
    outcome = CheckoutFrictionDetector().evaluate(ctx)
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "COOLDOWN_ACTIVE"
    assert outcome.detector_run.cooldown_status is CooldownStatus.ACTIVE


def test_duplicate_incident(make_snapshot, make_ctx, make_incident):
    incident = make_incident(
        signal_type="checkout_friction_detected", deduplication_key=KEY, severity=Severity.MEDIUM
    )
    outcome = CheckoutFrictionDetector().evaluate(
        make_ctx(_snapshot(make_snapshot), open_incidents=[incident])
    )
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "DUPLICATE_INCIDENT"
    assert outcome.signal is None


def test_severity_bypass(make_snapshot, make_ctx, make_incident, now):
    # Baseline 0.85 -> 35-point drop >= 30-point HIGH band, above the MEDIUM incident.
    incident = make_incident(
        signal_type="checkout_friction_detected", deduplication_key=KEY, severity=Severity.MEDIUM
    )
    ctx = make_ctx(
        _snapshot(make_snapshot, baseline=0.85),
        open_incidents=[incident],
        cooldowns={KEY: now + timedelta(hours=4)},
    )
    outcome = CheckoutFrictionDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.UPDATED_EXISTING_INCIDENT
    assert run.cooldown_status is CooldownStatus.BYPASSED
    assert run.observed_value == 0.35
    assert outcome.signal is not None
    assert outcome.signal.incident_id == incident.incident_id
    assert outcome.signal.severity is Severity.HIGH
