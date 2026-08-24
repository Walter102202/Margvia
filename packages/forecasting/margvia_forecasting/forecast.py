"""Deterministic demand forecast and projected stockout date (PRD section 11).

All functions are pure. Coefficients that vary per store (promotion factors,
elasticities, seasonality) arrive as arguments; the 0.70/0.30 blend of the
default daily forecast is fixed by the PRD.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

__all__ = [
    "adjusted_forecast",
    "forecast_daily_demand",
    "price_effect_factor",
    "projected_stockout_date",
]


def forecast_daily_demand(recent_velocity: float, same_weekday_baseline: float) -> float:
    """Default daily forecast per SKU (PRD §11)::

        forecast_daily_demand = 0.70 × recent_sales_velocity
                              + 0.30 × historical_same_weekday_baseline
    """
    return 0.70 * recent_velocity + 0.30 * same_weekday_baseline


def adjusted_forecast(
    base: float,
    *,
    promotion_factor: float = 1.0,
    price_effect_factor: float = 1.0,
    placement_factor: float = 1.0,
    seasonality_factor: float = 1.0,
) -> float:
    """Apply the known multiplicative factors to a base daily forecast (PRD §11)::

        adjusted_forecast = forecast_daily_demand
                            × active_promotion_factor
                            × price_effect_factor
                            × placement_factor
                            × seasonality_factor

    Every factor defaults to 1.0 (no effect); the coefficients themselves are
    configurable and live in the scenario seed.
    """
    return base * promotion_factor * price_effect_factor * placement_factor * seasonality_factor


def price_effect_factor(
    old_price: Decimal | float,
    new_price: Decimal | float,
    elasticity: float,
) -> float:
    """Demand multiplier for a price change: ``(new_price / old_price) ** elasticity``.

    ``elasticity`` is negative for normal goods, so a price increase yields a
    factor below 1.0 (demand falls) and a price cut yields a factor above 1.0.
    Equal prices always yield exactly 1.0.

    Raises ``ValueError`` if either price is not strictly positive — the ratio
    (and hence the factor) is undefined at or below zero.
    """
    old = float(old_price)
    new = float(new_price)
    if old <= 0 or new <= 0:
        raise ValueError("price_effect_factor requires strictly positive prices")
    return (new / old) ** elasticity


def projected_stockout_date(
    daily_forecasts: list[tuple[date, float]],
    available: int,
    inbound: list[tuple[date, int]],
    safety_stock: int,
) -> date | None:
    """First future date where cumulative forecast demand exceeds supply (PRD §11)::

        projected_stockout_date = first future date where
        cumulative_forecast_demand > available_inventory + confirmed_inbound − safety_stock

    Walks the forecast dates in ascending order. Confirmed inbound quantities
    are credited on their arrival date *before* that day's demand is consumed
    (stock arriving on a day is sellable that day); inbound dated before the
    first forecast day is credited immediately, and inbound arriving after the
    last forecast day never helps. Returns ``None`` when supply covers the
    whole forecast horizon.
    """
    remaining_inbound = sorted(inbound, key=lambda pair: pair[0])
    supply = float(available)
    cumulative_demand = 0.0
    inbound_index = 0

    for day, demand in sorted(daily_forecasts, key=lambda pair: pair[0]):
        while inbound_index < len(remaining_inbound) and remaining_inbound[inbound_index][0] <= day:
            supply += remaining_inbound[inbound_index][1]
            inbound_index += 1
        cumulative_demand += demand
        if cumulative_demand > supply - safety_stock:
            return day
    return None


def unmet_demand_units(
    daily_forecasts: list[tuple[date, float]],
    available: int,
    inbound: list[tuple[date, int]],
    safety_stock: int,
) -> float:
    """Forecast demand the supply cannot serve, over the same walk (PRD §11).

    The companion of :func:`projected_stockout_date`: identical crediting rules,
    but it answers HOW MUCH goes unserved rather than WHEN the shortfall starts.
    Measuring the gap against present stock alone — ignoring the confirmed
    inbound the stockout date already credits — overstates the impact of a risk
    that is already partly covered, and makes any follow-up replenishment order
    that sizes itself on that gap too large.
    """
    remaining_inbound = sorted(inbound, key=lambda pair: pair[0])
    supply = float(available) - safety_stock
    inbound_index = 0
    unmet = 0.0

    for day, demand in sorted(daily_forecasts, key=lambda pair: pair[0]):
        while inbound_index < len(remaining_inbound) and remaining_inbound[inbound_index][0] <= day:
            supply += remaining_inbound[inbound_index][1]
            inbound_index += 1
        served = min(demand, max(supply, 0.0))
        unmet += demand - served
        supply -= served
    return unmet
