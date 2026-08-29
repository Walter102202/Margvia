"""overstock_risk_detected detector tests (PRD 14.6, opportunity signal)."""

from datetime import timedelta

from margvia_detectors.detectors.overstock import OverstockDetector
from margvia_domain import CooldownStatus, DetectorDecision, Severity

SKU = "sku_clay_mask"
KEY = f"overstock_risk_detected:{SKU}"


def _snapshot(make_snapshot, *, available=300, daily=5.0, age_days=40, **overrides):
    return make_snapshot(
        sku_velocity={SKU: {"adjusted_daily_forecast": daily}},
        stock={
            SKU: {
                "on_hand": available,
                "available": available,
                "age_days": age_days,
            }
        },
        **overrides,
    )


def test_triggering_signal(make_snapshot, make_ctx, now):
    # 300 units at 5/day -> 60 days of supply > 45; 40 days of age >= 30.
    ctx = make_ctx(_snapshot(make_snapshot), sku_unit_costs={SKU: 4.0})
    outcome = OverstockDetector().evaluate(ctx)
    run, signal = outcome.detector_run, outcome.signal

    assert run.decision is DetectorDecision.TRIGGERED
    assert run.reason_code == "THRESHOLD_EXCEEDED"
    assert run.observed_value == 60.0
    assert run.threshold_value == 45.0
    # Impact: (300 - ceil(45 x 5)) = 75 excess units x $4 cost = $300 capital.
    assert run.estimated_impact == 300.0
    assert run.eligible_actions_count == 4

    assert signal is not None
    assert signal.type == "overstock_risk_detected"
    assert signal.deduplication_key == KEY
    assert signal.entity_ids == [SKU]
    assert signal.severity is Severity.LOW
    assert signal.eligible_actions == [
        "set_featured_product",
        "create_bundle",
        "update_product_discount",
        "create_campaign",
    ]
    # Opportunity cooldown default: 24 hours (PRD 13.4).
    assert signal.cooldown_until == now + timedelta(hours=24)
    assert signal.verification_policy.window_type == "days"
    assert signal.verification_policy.window_value == 7
    assert signal.evidence["days_of_supply"] == 60.0
    assert signal.evidence["inventory_age_days"] == 40
    assert signal.evidence["excess_units"] == 75
    assert signal.evidence["capital_at_risk"] == 300.0


def test_below_threshold_supply(make_snapshot, make_ctx):
    # 300 units at 10/day -> 30 days of supply, under the 45-day activation.
    outcome = OverstockDetector().evaluate(make_ctx(_snapshot(make_snapshot, daily=10.0)))
    run = outcome.detector_run
    assert run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert run.reason_code == "BELOW_THRESHOLD"
    assert run.observed_value == 30.0
    assert run.threshold_value == 45.0
    assert outcome.signal is None


def test_below_threshold_young_inventory(make_snapshot, make_ctx):
    outcome = OverstockDetector().evaluate(make_ctx(_snapshot(make_snapshot, age_days=10)))
    assert outcome.detector_run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert outcome.detector_run.reason_code == "BELOW_THRESHOLD"
    assert outcome.signal is None


def test_already_mitigated_by_other_incident(make_snapshot, make_ctx, make_incident):
    # The SKU is locked by an open incident of another type -> active mitigation.
    incident = make_incident(
        signal_type="inventory_plan_at_risk",
        deduplication_key=f"inventory_plan_at_risk:{SKU}",
        severity=Severity.HIGH,
        entity_ids=[SKU],
    )
    ctx = make_ctx(
        _snapshot(make_snapshot), sku_unit_costs={SKU: 4.0}, open_incidents=[incident]
    )
    outcome = OverstockDetector().evaluate(ctx)
    assert outcome.detector_run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert outcome.detector_run.reason_code == "BELOW_THRESHOLD"
    assert outcome.signal is None


def test_below_materiality(make_snapshot, make_ctx):
    # 75 excess units x $0.50 = $37.50 < $100 floor.
    ctx = make_ctx(_snapshot(make_snapshot), sku_unit_costs={SKU: 0.5})
    outcome = OverstockDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "BELOW_MATERIALITY"
    assert run.estimated_impact == 37.5
    assert outcome.signal is None


def test_cooldown_suppressed(make_snapshot, make_ctx, now):
    ctx = make_ctx(
        _snapshot(make_snapshot),
        sku_unit_costs={SKU: 4.0},
        cooldowns={KEY: now + timedelta(hours=23)},
    )
    outcome = OverstockDetector().evaluate(ctx)
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "COOLDOWN_ACTIVE"
    assert outcome.detector_run.cooldown_status is CooldownStatus.ACTIVE


def test_duplicate_incident(make_snapshot, make_ctx, make_incident):
    incident = make_incident(
        signal_type="overstock_risk_detected", deduplication_key=KEY, severity=Severity.LOW
    )
    ctx = make_ctx(
        _snapshot(make_snapshot), sku_unit_costs={SKU: 4.0}, open_incidents=[incident]
    )
    outcome = OverstockDetector().evaluate(ctx)
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "DUPLICATE_INCIDENT"
    assert outcome.signal is None


def test_severity_bypass(make_snapshot, make_ctx, make_incident, now):
    # Demand slows to 3/day -> 100 days of supply >= 90-day medium band.
    incident = make_incident(
        signal_type="overstock_risk_detected", deduplication_key=KEY, severity=Severity.LOW
    )
    ctx = make_ctx(
        _snapshot(make_snapshot, daily=3.0),
        sku_unit_costs={SKU: 4.0},
        open_incidents=[incident],
        cooldowns={KEY: now + timedelta(hours=23)},
    )
    outcome = OverstockDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.UPDATED_EXISTING_INCIDENT
    assert run.cooldown_status is CooldownStatus.BYPASSED
    assert run.observed_value == 100.0
    assert run.estimated_impact == 660.0  # (300 - 135) x $4
    assert outcome.signal is not None
    assert outcome.signal.incident_id == incident.incident_id
    assert outcome.signal.severity is Severity.MEDIUM


def test_a_product_off_sale_is_not_overstock(make_snapshot, make_ctx):
    """Zero demand on a product Margvia took off sale is Margvia's own doing,
    not evidence of a slow mover: the SKU is not an overstock candidate."""
    ctx = make_ctx(
        _snapshot(make_snapshot), sku_unit_costs={SKU: 4.0}, off_sale_skus=frozenset({SKU})
    )
    outcome = OverstockDetector().evaluate(ctx)

    assert outcome.signal is None
    assert outcome.detector_run.decision is not DetectorDecision.TRIGGERED
