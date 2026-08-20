"""campaign_underperforming detector tests (PRD 14.4)."""

from datetime import timedelta

from margvia_detectors.detectors.campaign_underperforming import CampaignUnderperformingDetector
from margvia_domain import CooldownStatus, DetectorDecision, Severity

KEY = "campaign_underperforming:cmp_a"


def _snapshot(
    make_snapshot,
    *,
    spend=60.0,
    revenue=50.0,
    recipients=150,
    hours=6.0,
    conversion_rate=None,
    baseline=None,
    **overrides,
):
    return make_snapshot(
        rolling_7d_gross_margin_pct=0.30,
        campaigns={
            "cmp_a": {
                "campaign_id": "cmp_a",
                "spend": spend,
                "attributable_revenue": revenue,
                "recipients": recipients,
                "conversions": 2,
                "conversion_rate": conversion_rate,
                "baseline_conversion_rate": baseline,
                "hours_active": hours,
            }
        },
        **overrides,
    )


def test_triggering_signal(make_snapshot, make_ctx, now):
    outcome = CampaignUnderperformingDetector().evaluate(make_ctx(_snapshot(make_snapshot)))
    run, signal = outcome.detector_run, outcome.signal

    # Incremental profit: $50 x 0.30 blended margin - $60 spend = -$45.
    assert run.decision is DetectorDecision.TRIGGERED
    assert run.reason_code == "THRESHOLD_EXCEEDED"
    assert run.observed_value == -45.0
    assert run.threshold_value == 0.0
    # Impact: $45 loss + ($60 / 6h) x 24h projected continued spend = $285.
    assert run.estimated_impact == 285.0
    assert run.eligible_actions_count == 3

    assert signal is not None
    assert signal.type == "campaign_underperforming"
    assert signal.deduplication_key == KEY
    assert signal.entity_ids == ["cmp_a"]
    assert signal.severity is Severity.HIGH  # loss below the $100 critical band
    assert signal.eligible_actions == [
        "pause_campaign",
        "create_campaign",
        "update_product_discount",
    ]
    assert signal.cooldown_until == now + timedelta(hours=6)
    assert signal.verification_policy.window_type == "hours"
    assert signal.verification_policy.window_value == 6
    assert signal.evidence["campaign_id"] == "cmp_a"
    assert signal.evidence["incremental_profit"] == -45.0
    assert signal.evidence["spend"] == 60.0


def test_conversion_only_path(make_snapshot, make_ctx):
    # Profitable ($400 x 0.3 - $60 = $60) but conversion 50% below baseline.
    snapshot = _snapshot(
        make_snapshot, revenue=400.0, conversion_rate=0.02, baseline=0.04
    )
    outcome = CampaignUnderperformingDetector().evaluate(make_ctx(snapshot))
    run = outcome.detector_run
    assert run.decision is DetectorDecision.TRIGGERED
    assert run.observed_value == 0.5
    assert run.threshold_value == 0.30
    assert run.estimated_impact == 240.0  # no loss, one day of continued spend
    assert outcome.signal is not None
    assert outcome.signal.severity is Severity.MEDIUM


def test_below_threshold_profitable(make_snapshot, make_ctx):
    outcome = CampaignUnderperformingDetector().evaluate(
        make_ctx(_snapshot(make_snapshot, revenue=400.0))
    )
    run = outcome.detector_run
    assert run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert run.reason_code == "BELOW_THRESHOLD"
    assert run.observed_value == 60.0  # persisted profit of the least-profitable campaign
    assert run.threshold_value == 0.0
    assert outcome.signal is None


def test_below_threshold_sample_not_reached(make_snapshot, make_ctx):
    # Losing money but only two simulated hours active (< 4h minimum sample).
    outcome = CampaignUnderperformingDetector().evaluate(
        make_ctx(_snapshot(make_snapshot, hours=2.0))
    )
    assert outcome.detector_run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert outcome.detector_run.reason_code == "BELOW_THRESHOLD"
    assert outcome.signal is None


def test_below_materiality(make_snapshot, make_ctx):
    # Loss $6 + (21/6)x24 = $84 projected -> $90 total, below the $100 floor.
    outcome = CampaignUnderperformingDetector().evaluate(
        make_ctx(_snapshot(make_snapshot, spend=21.0, revenue=50.0))
    )
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "BELOW_MATERIALITY"
    assert run.estimated_impact == 90.0
    assert outcome.signal is None


def test_cooldown_suppressed(make_snapshot, make_ctx, now):
    ctx = make_ctx(_snapshot(make_snapshot), cooldowns={KEY: now + timedelta(hours=2)})
    outcome = CampaignUnderperformingDetector().evaluate(ctx)
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "COOLDOWN_ACTIVE"
    assert outcome.detector_run.cooldown_status is CooldownStatus.ACTIVE


def test_duplicate_incident(make_snapshot, make_ctx, make_incident):
    incident = make_incident(
        signal_type="campaign_underperforming", deduplication_key=KEY, severity=Severity.HIGH
    )
    outcome = CampaignUnderperformingDetector().evaluate(
        make_ctx(_snapshot(make_snapshot), open_incidents=[incident])
    )
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "DUPLICATE_INCIDENT"
    assert outcome.signal is None


def test_severity_bypass(make_snapshot, make_ctx, make_incident, now):
    # Loss deepens to $170 (>= $100 critical band) while a HIGH incident is open.
    incident = make_incident(
        signal_type="campaign_underperforming", deduplication_key=KEY, severity=Severity.HIGH
    )
    ctx = make_ctx(
        _snapshot(make_snapshot, spend=200.0, revenue=100.0),
        open_incidents=[incident],
        cooldowns={KEY: now + timedelta(hours=2)},
    )
    outcome = CampaignUnderperformingDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.UPDATED_EXISTING_INCIDENT
    assert run.cooldown_status is CooldownStatus.BYPASSED
    assert run.observed_value == -170.0
    assert outcome.signal is not None
    assert outcome.signal.incident_id == incident.incident_id
    assert outcome.signal.severity is Severity.CRITICAL
