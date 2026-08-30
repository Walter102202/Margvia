"""Margvia deterministic forecasting formulas (PRD section 11).

Pure functions only — no I/O, no platform dependencies; numpy is the sole
third-party dependency (seeded Monte Carlo). Every public name is re-exported
here so consumers can import from ``margvia_forecasting`` directly.
"""

from margvia_forecasting.affinity import confidence, lift, support
from margvia_forecasting.arrivals import conditional_poisson_arrival_offsets
from margvia_forecasting.forecast import (
    adjusted_forecast,
    forecast_daily_demand,
    price_effect_factor,
    projected_stockout_date,
    unmet_demand_units,
)
from margvia_forecasting.formulas import (
    LineItem,
    available_inventory,
    campaign_incremental_profit,
    checkout_completion_rate,
    cogs,
    conversion_rate,
    days_of_supply,
    gross_margin_pct,
    net_revenue,
)
from margvia_forecasting.montecarlo import stockout_probability

__all__ = [
    "LineItem",
    "adjusted_forecast",
    "available_inventory",
    "campaign_incremental_profit",
    "checkout_completion_rate",
    "cogs",
    "confidence",
    "conditional_poisson_arrival_offsets",
    "conversion_rate",
    "days_of_supply",
    "forecast_daily_demand",
    "gross_margin_pct",
    "lift",
    "net_revenue",
    "price_effect_factor",
    "projected_stockout_date",
    "unmet_demand_units",
    "stockout_probability",
    "support",
]
