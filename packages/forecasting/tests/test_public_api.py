"""The package root re-exports every frozen-interface name (inter-agent contract)."""

import margvia_forecasting as mf

FROZEN_NAMES = [
    "LineItem",
    "net_revenue",
    "cogs",
    "gross_margin_pct",
    "available_inventory",
    "forecast_daily_demand",
    "adjusted_forecast",
    "price_effect_factor",
    "projected_stockout_date",
    "unmet_demand_units",
    "stockout_probability",
    "conversion_rate",
    "checkout_completion_rate",
    "days_of_supply",
    "campaign_incremental_profit",
    "conditional_poisson_arrival_offsets",
    "support",
    "confidence",
    "lift",
]


def test_every_frozen_name_is_importable_from_package_root():
    for name in FROZEN_NAMES:
        assert hasattr(mf, name), f"missing frozen export: {name}"
        assert name in mf.__all__


def test_all_matches_frozen_interface_exactly():
    assert sorted(mf.__all__) == sorted(FROZEN_NAMES)
