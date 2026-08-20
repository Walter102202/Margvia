"""Cooldown rules tests (PRD 13.4)."""

from datetime import UTC, datetime, timedelta

from margvia_detectors import (
    OPPORTUNITY_SIGNAL_TYPES,
    CooldownConfig,
    cooldown_hours_for,
    cooldown_until,
    is_cooldown_active,
)

NOW = datetime(2026, 8, 25, 14, 0, tzinfo=UTC)


def test_default_durations():
    config = CooldownConfig()
    assert config.reactive_hours == 6.0
    assert config.opportunity_hours == 24.0
    # Opportunity signals: bundle + overstock (PRD 13.4).
    assert OPPORTUNITY_SIGNAL_TYPES == {
        "bundle_opportunity_detected",
        "overstock_risk_detected",
    }
    for signal_type in (
        "inventory_plan_at_risk",
        "conversion_drop_detected",
        "margin_floor_at_risk",
        "campaign_underperforming",
        "checkout_friction_detected",
    ):
        assert cooldown_hours_for(signal_type, config) == 6.0
    for signal_type in OPPORTUNITY_SIGNAL_TYPES:
        assert cooldown_hours_for(signal_type, config) == 24.0


def test_is_cooldown_active_boundaries():
    key = "inventory_plan_at_risk:sku_x"
    assert is_cooldown_active({}, key, NOW) is False
    assert is_cooldown_active({key: NOW + timedelta(seconds=1)}, key, NOW) is True
    # Expiry instant itself is no longer active (strict comparison).
    assert is_cooldown_active({key: NOW}, key, NOW) is False
    assert is_cooldown_active({key: NOW - timedelta(hours=1)}, key, NOW) is False
    # Other keys never interfere.
    assert is_cooldown_active({"other:key": NOW + timedelta(hours=1)}, key, NOW) is False


def test_naive_datetimes_are_coerced_to_utc():
    key = "margin_floor_at_risk:demo_store"
    naive_until = datetime(2026, 8, 25, 15, 0)  # one hour after NOW, naive
    assert is_cooldown_active({key: naive_until}, key, NOW) is True
    assert is_cooldown_active({key: naive_until}, key, datetime(2026, 8, 25, 16, 0)) is False


def test_cooldown_until_adds_configured_duration():
    config = CooldownConfig()
    assert cooldown_until(NOW, "conversion_drop_detected", config) == NOW + timedelta(hours=6)
    assert cooldown_until(NOW, "overstock_risk_detected", config) == NOW + timedelta(hours=24)
    custom = CooldownConfig(reactive_hours=1.5, opportunity_hours=48.0)
    assert cooldown_until(NOW, "margin_floor_at_risk", custom) == NOW + timedelta(hours=1.5)
    assert cooldown_until(NOW, "bundle_opportunity_detected", custom) == NOW + timedelta(hours=48)
