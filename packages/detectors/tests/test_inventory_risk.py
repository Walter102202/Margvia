"""inventory_plan_at_risk detector tests (PRD 14.1, 13.1-13.4)."""

from datetime import timedelta

from margvia_detectors.detectors.inventory_risk import InventoryRiskDetector
from margvia_domain import CooldownStatus, DetectorDecision, Severity
from margvia_forecasting import stockout_probability

SKU = "sku_shampoo_500"
KEY = f"inventory_plan_at_risk:{SKU}"
# NOW is 2026-08-25T14:00Z and the goal ends 2026-08-29T00:00Z -> 4 remaining days.
HORIZON_DAYS = 4


def _snapshot(make_snapshot, *, available=20, safety=5, daily=10.0, **overrides):
    return make_snapshot(
        sku_velocity={
            SKU: {
                "recent_daily_velocity": daily,
                "same_weekday_baseline": daily,
                "adjusted_daily_forecast": daily,
            }
        },
        stock={
            SKU: {
                "on_hand": available + 2,
                "reserved": 2,
                "available": available,
                "safety_stock": safety,
            }
        },
        **overrides,
    )


def _expected_probability(available=20, safety=5, daily=10.0):
    return stockout_probability(
        [daily] * HORIZON_DAYS, available, safety, seed=20260819, draws=500
    )


def test_triggering_signal(make_snapshot, make_ctx, now):
    ctx = make_ctx(_snapshot(make_snapshot), sku_prices={SKU: 18.0})
    outcome = InventoryRiskDetector().evaluate(ctx)
    run, signal = outcome.detector_run, outcome.signal

    expected = _expected_probability()
    assert expected > 0.65  # fixture sanity: demand 40 vs 15 sellable units
    assert run.decision is DetectorDecision.TRIGGERED
    assert run.reason_code == "THRESHOLD_EXCEEDED"
    assert run.observed_value == round(expected, 4)
    assert run.threshold_value == 0.65
    assert run.cooldown_status is CooldownStatus.CLEAR
    assert run.detector_name == "inventory_plan_at_risk"
    # Impact: (40 forecast - 15 sellable) x $18 = $450.
    assert run.estimated_impact == 450.0
    assert run.eligible_actions_count == 4
    # Causal envelope (PRD 13.3 example shape).
    assert run.correlation_id == "corr_000000000001"
    assert run.root_trigger_id == "evt_000000000001"
    assert run.input_event_ids == ["evt_000000000001"]
    assert run.input_state_version == 827
    assert run.causation_ref is not None
    assert run.causation_ref.artifact_type == "event"
    assert run.causation_ref.artifact_id == "evt_000000000001"
    assert run.evaluated_at == now

    assert signal is not None
    assert signal.type == "inventory_plan_at_risk"
    assert signal.deduplication_key == KEY
    assert signal.entity_ids == [SKU]
    assert signal.detector_run_id == run.detector_run_id
    assert signal.causation_ref.artifact_type == "detector_run"
    assert signal.causation_ref.artifact_id == run.detector_run_id
    assert signal.incident_id is None
    # Evidence mirrors the PRD 13.1 example keys exactly.
    assert set(signal.evidence) == {
        "available_inventory",
        "forecast_demand_until_goal_end",
        "projected_stockout_date",
        "stockout_probability",
    }
    assert signal.evidence["available_inventory"] == 20
    assert signal.evidence["forecast_demand_until_goal_end"] == 40.0
    assert signal.evidence["projected_stockout_date"] == "2026-08-26"
    assert signal.evidence["stockout_probability"] == round(expected, 4)
    assert signal.eligible_actions == [
        "pause_bundle",
        "replace_bundle_product",
        "update_product_price",
        "reorder_storefront",
    ]
    # Reactive cooldown default: six hours (PRD 13.4).
    assert signal.cooldown_until == now + timedelta(hours=6)
    assert signal.verification_policy.window_type == "hours"
    assert signal.verification_policy.window_value == 6
    # Gate threshold = max(100, 0.02 x 5000) = 100 -> score = 450 / 550.
    assert signal.materiality_score == round(450.0 / 550.0, 4)
    expected_severity = Severity.CRITICAL if expected >= 0.90 else Severity.HIGH
    assert signal.severity is expected_severity
    assert signal.goal_impact == {"estimated_revenue_at_risk": 450.0, "constraint_at_risk": False}
    assert signal.goal_relevance.relationship == "direct"
    assert (
        signal.goal_relevance.objective_or_constraint
        == "risk_constraints.maximum_stockout_probability_after_action"
    )
    assert signal.goal_relevance.estimated_goal_impact == 450.0
    assert signal.goal_relevance.action_authorized is True


def test_below_threshold(make_snapshot, make_ctx):
    ctx = make_ctx(_snapshot(make_snapshot, available=100, safety=5, daily=1.0))
    outcome = InventoryRiskDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.NO_MATERIAL_CHANGE
    assert run.reason_code == "BELOW_THRESHOLD"
    assert run.observed_value == 0.0  # 4 forecast units vs 95 sellable units
    assert run.threshold_value == 0.65
    assert outcome.signal is None


def test_below_materiality(make_snapshot, make_ctx):
    # Same trigger, but a $0.50 unit price makes the impact $12.50 < $100.
    ctx = make_ctx(_snapshot(make_snapshot), sku_prices={SKU: 0.5})
    outcome = InventoryRiskDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "BELOW_MATERIALITY"
    assert run.estimated_impact == 12.5
    assert run.observed_value == round(_expected_probability(), 4)
    assert outcome.signal is None


def test_cooldown_suppressed(make_snapshot, make_ctx, now):
    ctx = make_ctx(
        _snapshot(make_snapshot),
        sku_prices={SKU: 18.0},
        cooldowns={KEY: now + timedelta(hours=3)},
    )
    outcome = InventoryRiskDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "COOLDOWN_ACTIVE"
    assert run.cooldown_status is CooldownStatus.ACTIVE
    assert outcome.signal is None


def test_duplicate_incident(make_snapshot, make_ctx, make_incident):
    expected = _expected_probability()
    same_severity = Severity.CRITICAL if expected >= 0.90 else Severity.HIGH
    incident = make_incident(
        signal_type="inventory_plan_at_risk", deduplication_key=KEY, severity=same_severity
    )
    ctx = make_ctx(_snapshot(make_snapshot), sku_prices={SKU: 18.0}, open_incidents=[incident])
    outcome = InventoryRiskDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.SUPPRESSED
    assert run.reason_code == "DUPLICATE_INCIDENT"
    assert run.cooldown_status is CooldownStatus.CLEAR
    assert outcome.signal is None


def test_severity_bypass(make_snapshot, make_ctx, make_incident, now):
    # available 8 / safety 5 vs Poisson(10)x4 days: stockout probability ~1.0 -> critical.
    assert _expected_probability(available=8) >= 0.90
    incident = make_incident(
        signal_type="inventory_plan_at_risk", deduplication_key=KEY, severity=Severity.HIGH
    )
    ctx = make_ctx(
        _snapshot(make_snapshot, available=8),
        sku_prices={SKU: 18.0},
        open_incidents=[incident],
        cooldowns={KEY: now + timedelta(hours=3)},
    )
    outcome = InventoryRiskDetector().evaluate(ctx)
    run = outcome.detector_run
    assert run.decision is DetectorDecision.UPDATED_EXISTING_INCIDENT
    assert run.reason_code == "THRESHOLD_EXCEEDED"
    assert run.cooldown_status is CooldownStatus.BYPASSED
    assert outcome.signal is not None
    assert outcome.signal.incident_id == incident.incident_id
    assert outcome.signal.severity is Severity.CRITICAL
