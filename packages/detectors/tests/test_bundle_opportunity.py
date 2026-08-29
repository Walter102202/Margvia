"""bundle_opportunity_detected detector tests (PRD 14.5, opportunity signal)."""

from datetime import timedelta

from margvia_detectors import AffinityPair
from margvia_detectors.detectors.bundle_opportunity import BundleOpportunityDetector
from margvia_domain import CooldownStatus, DetectorDecision, Severity

SKU_A = "sku_conditioner"
SKU_B = "sku_hair_oil"
KEY = f"bundle_opportunity_detected:{SKU_A}+{SKU_B}"

PRICES = {SKU_A: 20.0, SKU_B: 15.0}
COSTS = {SKU_A: 8.0, SKU_B: 6.0}


def _pair(*, with_a=40, with_b=15, both=12, total=100):
    return AffinityPair(
        sku_a=SKU_A,
        sku_b=SKU_B,
        orders_with_a=with_a,
        orders_with_b=with_b,
        orders_with_both=both,
        total_orders=total,
    )


def _snapshot(make_snapshot, *, velocity_a=10.0, velocity_b=2.0, **overrides):
    return make_snapshot(
        sku_velocity={
            SKU_A: {"adjusted_daily_forecast": velocity_a},
            SKU_B: {"adjusted_daily_forecast": velocity_b},
        },
        stock={
            SKU_A: {"on_hand": 100, "available": 100},
            SKU_B: {"on_hand": 100, "available": 100},
        },
        **overrides,
    )


def _ctx(make_ctx, snapshot, pair, **kwargs):
    return make_ctx(
        snapshot,
        affinity_pairs=[pair],
        sku_prices=dict(PRICES),
        sku_unit_costs=dict(COSTS),
        **kwargs,
    )


def test_triggering_signal(make_snapshot, make_ctx, now):
    # support 0.12, confidence 0.30, B share 0.15 -> lift 2.0.
    ctx = _ctx(make_ctx, _snapshot(make_snapshot), _pair())
    outcome = BundleOpportunityDetector().evaluate(ctx)
    run, signal = outcome.detector_run, outcome.signal

    assert run.decision is DetectorDecision.TRIGGERED
    assert run.reason_code == "THRESHOLD_EXCEEDED"
    assert run.observed_value == 2.0
    assert run.threshold_value == 1.5
    # Impact: 10x7 weekly A-orders x (0.30 - 0.15) attach x $15 x 0.9 = $141.75.
    assert run.estimated_impact == round(70.0 * (12 / 40 - 15 / 100) * (15.0 * (1 - 0.1)), 2)
    assert run.estimated_impact == 141.75
    assert run.eligible_actions_count == 2

    assert signal is not None
    assert signal.type == "bundle_opportunity_detected"
    assert signal.deduplication_key == KEY
    assert signal.entity_ids == [SKU_A, SKU_B]
    assert signal.severity is Severity.LOW
    assert signal.eligible_actions == ["create_bundle", "set_featured_product"]
    # Opportunity signals get the 24-hour cooldown default (PRD 13.4).
    assert signal.cooldown_until == now + timedelta(hours=24)
    assert signal.verification_policy.window_type == "orders"
    assert signal.verification_policy.window_value == 50
    assert signal.evidence["support"] == 0.12
    assert signal.evidence["confidence"] == 0.3
    assert signal.evidence["lift"] == 2.0
    assert signal.evidence["days_of_supply_a"] == 10.0
    assert signal.evidence["days_of_supply_b"] == 50.0
    # Bundle margin at the 10% feasibility discount: 1 - 14 / 31.5.
    assert signal.evidence["margin_after_discount"] == round(1 - 14 / 31.5, 4)


def test_below_threshold_low_lift(make_snapshot, make_ctx):
    # B share 0.40 -> lift 0.75 < 1.5.
    ctx = _ctx(make_ctx, _snapshot(make_snapshot), _pair(with_b=40))
    outcome = BundleOpportunityDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert run.reason_code == "BELOW_THRESHOLD"
    assert run.observed_value == 0.75
    assert run.threshold_value == 1.5
    assert outcome.signal is None


def test_below_threshold_insufficient_stock(make_snapshot, make_ctx):
    # B sells 20/day against 100 units -> 5 days of supply < 7-day coverage floor.
    ctx = _ctx(make_ctx, _snapshot(make_snapshot, velocity_b=20.0), _pair())
    outcome = BundleOpportunityDetector().evaluate(ctx)
    assert outcome.detector_run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert outcome.detector_run.reason_code == "BELOW_THRESHOLD"
    assert outcome.signal is None


def test_no_affinity_data(make_snapshot, make_ctx):
    outcome = BundleOpportunityDetector().evaluate(make_ctx(_snapshot(make_snapshot)))
    run = outcome.detector_run
    assert run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert run.reason_code == "BELOW_THRESHOLD"
    assert run.observed_value == 0.0
    assert outcome.signal is None


def test_below_materiality(make_snapshot, make_ctx):
    # Only 1 A-order/day: ~7 x 0.15 x $13.50 = ~$14 attach revenue < $100.
    ctx = _ctx(make_ctx, _snapshot(make_snapshot, velocity_a=1.0), _pair())
    outcome = BundleOpportunityDetector().evaluate(ctx)
    run = outcome.detector_run
    expected_impact = round(7.0 * (12 / 40 - 15 / 100) * (15.0 * (1 - 0.1)), 2)
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "BELOW_MATERIALITY"
    assert run.estimated_impact == expected_impact
    assert expected_impact < 100.0
    assert outcome.signal is None


def test_cooldown_suppressed(make_snapshot, make_ctx, now):
    ctx = _ctx(
        make_ctx,
        _snapshot(make_snapshot),
        _pair(),
        cooldowns={KEY: now + timedelta(hours=20)},
    )
    outcome = BundleOpportunityDetector().evaluate(ctx)
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "COOLDOWN_ACTIVE"
    assert outcome.detector_run.cooldown_status is CooldownStatus.ACTIVE


def test_duplicate_incident(make_snapshot, make_ctx, make_incident):
    incident = make_incident(
        signal_type="bundle_opportunity_detected", deduplication_key=KEY, severity=Severity.LOW
    )
    ctx = _ctx(make_ctx, _snapshot(make_snapshot), _pair(), open_incidents=[incident])
    outcome = BundleOpportunityDetector().evaluate(ctx)
    assert outcome.detector_run.decision is DetectorDecision.SUPPRESSED
    assert outcome.detector_run.reason_code == "DUPLICATE_INCIDENT"
    assert outcome.signal is None


def test_severity_bypass(make_snapshot, make_ctx, make_incident, now):
    # Rare B (share 0.08) with confidence 0.32 -> lift ~4.0 >= medium band -> MEDIUM.
    incident = make_incident(
        signal_type="bundle_opportunity_detected", deduplication_key=KEY, severity=Severity.LOW
    )
    ctx = _ctx(
        make_ctx,
        _snapshot(make_snapshot),
        _pair(with_a=25, with_b=8, both=8),
        open_incidents=[incident],
        cooldowns={KEY: now + timedelta(hours=20)},
    )
    outcome = BundleOpportunityDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.UPDATED_EXISTING_INCIDENT
    assert run.cooldown_status is CooldownStatus.BYPASSED
    assert run.observed_value == 4.0
    assert outcome.signal is not None
    assert outcome.signal.incident_id == incident.incident_id
    assert outcome.signal.severity is Severity.MEDIUM


def test_a_pair_with_a_product_off_sale_is_not_a_bundle_opportunity(make_snapshot, make_ctx):
    """A bundle cannot offer a product nobody can buy: a pair naming a SKU
    Margvia took off sale is skipped, however strong its affinity."""
    ctx = _ctx(make_ctx, _snapshot(make_snapshot), _pair(), off_sale_skus=frozenset({SKU_B}))
    outcome = BundleOpportunityDetector().evaluate(ctx)

    assert outcome.signal is None
    assert outcome.detector_run.decision is not DetectorDecision.TRIGGERED
