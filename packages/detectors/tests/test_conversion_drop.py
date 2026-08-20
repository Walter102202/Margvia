"""conversion_drop_detected detector tests (PRD 14.2)."""

from datetime import timedelta

from margvia_detectors.detectors.conversion_drop import ConversionDropDetector
from margvia_domain import CooldownStatus, DetectorDecision, Severity

KEY = "conversion_drop_detected:demo_store"


def _snapshot(make_snapshot, *, sessions=200, rate=0.03, baseline=0.06, **overrides):
    return make_snapshot(
        conversion={
            "sessions": sessions,
            "orders": round(sessions * rate),
            "conversion_rate": rate,
            "baseline_conversion_rate": baseline,
        },
        **overrides,
    )


def test_triggering_signal(make_snapshot, make_ctx, now):
    outcome = ConversionDropDetector().evaluate(make_ctx(_snapshot(make_snapshot)))
    run, signal = outcome.detector_run, outcome.signal

    assert run.decision is DetectorDecision.TRIGGERED
    assert run.reason_code == "THRESHOLD_EXCEEDED"
    assert run.observed_value == 0.5  # 0.03 is 50% below the 0.06 baseline
    assert run.threshold_value == 0.25
    # Impact: (0.06 - 0.03) x 200 sessions x $40 AOV = $240.
    assert run.estimated_impact == 240.0
    assert run.eligible_actions_count == 2

    assert signal is not None
    assert signal.type == "conversion_drop_detected"
    assert signal.deduplication_key == KEY
    assert signal.entity_ids == ["demo_store"]
    assert signal.severity is Severity.HIGH  # 0.5 >= high band 0.40, < critical 0.60
    assert signal.eligible_actions == ["reorder_storefront", "set_featured_product"]
    assert signal.cooldown_until == now + timedelta(hours=6)
    assert signal.verification_policy.window_type == "sessions"
    assert signal.verification_policy.window_value == 100
    assert signal.evidence["relative_drop"] == 0.5
    assert signal.evidence["sessions"] == 200
    assert signal.evidence["estimated_lost_revenue"] == 240.0


def test_below_threshold_small_drop(make_snapshot, make_ctx):
    outcome = ConversionDropDetector().evaluate(
        make_ctx(_snapshot(make_snapshot, rate=0.055, baseline=0.06))
    )
    run = outcome.detector_run
    assert run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert run.reason_code == "BELOW_THRESHOLD"
    assert run.observed_value == round(1 - 0.055 / 0.06, 4)
    assert run.threshold_value == 0.25
    assert outcome.signal is None


def test_below_threshold_insufficient_sample(make_snapshot, make_ctx):
    # A 50% drop over only 60 sessions does not reach the 100-session minimum.
    outcome = ConversionDropDetector().evaluate(make_ctx(_snapshot(make_snapshot, sessions=60)))
    assert outcome.detector_run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert outcome.detector_run.reason_code == "BELOW_THRESHOLD"
    assert outcome.signal is None


def test_below_materiality(make_snapshot, make_ctx):
    # $240 impact < max(100, 2% x 50,000) = $1,000.
    snapshot = _snapshot(make_snapshot, projected_weekly_revenue=50_000.0)
    outcome = ConversionDropDetector().evaluate(make_ctx(snapshot))
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "BELOW_MATERIALITY"
    assert run.estimated_impact == 240.0
    assert outcome.signal is None


def test_cooldown_suppressed(make_snapshot, make_ctx, now):
    ctx = make_ctx(_snapshot(make_snapshot), cooldowns={KEY: now + timedelta(hours=1)})
    outcome = ConversionDropDetector().evaluate(ctx)
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "COOLDOWN_ACTIVE"
    assert outcome.detector_run.cooldown_status is CooldownStatus.ACTIVE
    assert outcome.signal is None


def test_duplicate_incident(make_snapshot, make_ctx, make_incident):
    incident = make_incident(
        signal_type="conversion_drop_detected", deduplication_key=KEY, severity=Severity.HIGH
    )
    outcome = ConversionDropDetector().evaluate(
        make_ctx(_snapshot(make_snapshot), open_incidents=[incident])
    )
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "DUPLICATE_INCIDENT"
    assert outcome.signal is None


def test_severity_bypass(make_snapshot, make_ctx, make_incident, now):
    incident = make_incident(
        signal_type="conversion_drop_detected", deduplication_key=KEY, severity=Severity.MEDIUM
    )
    ctx = make_ctx(
        _snapshot(make_snapshot),  # 50% drop -> HIGH > open MEDIUM incident
        open_incidents=[incident],
        cooldowns={KEY: now + timedelta(hours=1)},
    )
    outcome = ConversionDropDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.UPDATED_EXISTING_INCIDENT
    assert run.cooldown_status is CooldownStatus.BYPASSED
    assert outcome.signal is not None
    assert outcome.signal.incident_id == incident.incident_id
    assert outcome.signal.severity is Severity.HIGH
