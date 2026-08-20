"""DetectorConfig default tests: PRD section 14 trigger tables + 13.2/13.4 defaults."""

import pytest
from margvia_detectors import DetectorConfig
from pydantic import ValidationError


def test_defaults_match_prd_trigger_tables():
    config = DetectorConfig()

    # Materiality gate (PRD 13.2).
    assert config.materiality.min_impact_usd == 100.0
    assert config.materiality.projected_weekly_revenue_fraction == 0.02

    # Cooldowns (PRD 13.4): 6h reactive / 24h opportunity.
    assert config.cooldown.reactive_hours == 6.0
    assert config.cooldown.opportunity_hours == 24.0

    # Inventory (PRD 14.1 + 13.4 hysteresis example: activate > 0.65, resolve < 0.40).
    assert config.inventory_risk.activate_stockout_probability == 0.65
    assert config.inventory_risk.resolve_stockout_probability == 0.40
    assert config.inventory_risk.monte_carlo_draws == 500

    # Conversion (PRD 14.2): >= 100 sessions and >= 25% below baseline.
    assert config.conversion_drop.min_sessions == 100
    assert config.conversion_drop.activate_relative_drop == 0.25
    assert config.conversion_drop.resolve_relative_drop == 0.10

    # Margin (PRD 14.3): below minimum plus one-point buffer.
    assert config.margin_floor.activation_buffer_pct == 0.01

    # Campaign (PRD 14.4): >= 4 sim-hours and (>= 100 recipients or >= $20 spend),
    # profit < 0 or conversion >= 30% below baseline.
    assert config.campaign_underperforming.min_hours_active == 4.0
    assert config.campaign_underperforming.min_recipients == 100
    assert config.campaign_underperforming.min_spend_usd == 20.0
    assert config.campaign_underperforming.activate_conversion_drop == 0.30

    # Bundle (PRD 14.5): support >= 0.05, confidence >= 0.20, lift >= 1.5.
    assert config.bundle_opportunity.min_support == 0.05
    assert config.bundle_opportunity.min_confidence == 0.20
    assert config.bundle_opportunity.min_lift == 1.5

    # Overstock (PRD 14.6): > 45 days of supply and >= 30 days of age.
    assert config.overstock.activate_days_of_supply == 45.0
    assert config.overstock.min_inventory_age_days == 30

    # Checkout (PRD 14.7): >= 50 starts, >= 15 points below, >= 40% common reason.
    assert config.checkout_friction.min_checkout_starts == 50
    assert config.checkout_friction.activate_completion_drop_points == 0.15
    assert config.checkout_friction.min_common_reason_share == 0.40
    assert "shipping_cost" in config.checkout_friction.supported_reasons

    # Verification windows per PRD 14 verification column.
    assert config.inventory_risk.verification_window.window_type == "hours"
    assert config.inventory_risk.verification_window.window_value == 6
    assert config.conversion_drop.verification_window.window_type == "sessions"
    assert config.conversion_drop.verification_window.window_value == 100
    assert config.checkout_friction.verification_window.window_value == 50


def test_config_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        DetectorConfig(unknown_threshold=1.0)
    with pytest.raises(ValidationError):
        DetectorConfig(inventory_risk={"activate_stockout_probability": 0.7, "bogus": 1})


def test_config_round_trips_through_json():
    config = DetectorConfig()
    assert DetectorConfig.model_validate(config.model_dump(mode="json")) == config
