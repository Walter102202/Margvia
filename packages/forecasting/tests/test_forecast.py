"""Hand-computed expectations for demand forecast and stockout date (PRD section 11)."""

from datetime import date
from decimal import Decimal

import pytest
from margvia_forecasting.forecast import (
    adjusted_forecast,
    forecast_daily_demand,
    price_effect_factor,
    projected_stockout_date,
)


class TestForecastDailyDemand:
    def test_seventy_thirty_blend(self):
        # 0.70 × 10 + 0.30 × 20 = 7 + 6 = 13
        assert forecast_daily_demand(10.0, 20.0) == pytest.approx(13.0)

    def test_equal_inputs_pass_through(self):
        assert forecast_daily_demand(8.0, 8.0) == pytest.approx(8.0)

    def test_zero_velocity_uses_baseline_only(self):
        assert forecast_daily_demand(0.0, 10.0) == pytest.approx(3.0)

    def test_zero_baseline_uses_velocity_only(self):
        assert forecast_daily_demand(10.0, 0.0) == pytest.approx(7.0)


class TestAdjustedForecast:
    def test_all_factors_default_to_one(self):
        assert adjusted_forecast(13.0) == pytest.approx(13.0)

    def test_all_factors_multiply(self):
        # 10 × 1.5 × 0.8 × 1.25 × 0.9 = 13.5
        result = adjusted_forecast(
            10.0,
            promotion_factor=1.5,
            price_effect_factor=0.8,
            placement_factor=1.25,
            seasonality_factor=0.9,
        )
        assert result == pytest.approx(13.5)

    def test_single_factor(self):
        assert adjusted_forecast(10.0, promotion_factor=1.2) == pytest.approx(12.0)

    def test_zero_base_stays_zero(self):
        assert adjusted_forecast(0.0, promotion_factor=2.0) == pytest.approx(0.0)


class TestPriceEffectFactor:
    def test_price_increase_reduces_demand(self):
        # (12/10) ** −1.5 = 1.2 ** −1.5
        expected = 1.2**-1.5
        assert price_effect_factor(Decimal("10"), Decimal("12"), -1.5) == pytest.approx(expected)
        assert price_effect_factor(Decimal("10"), Decimal("12"), -1.5) < 1.0

    def test_price_cut_increases_demand(self):
        # (8/10) ** −2.0 = 0.8 ** −2 = 1 / 0.64 = 1.5625
        assert price_effect_factor(10.0, 8.0, -2.0) == pytest.approx(1.5625)

    def test_unchanged_price_is_exactly_one(self):
        assert price_effect_factor(Decimal("9.99"), Decimal("9.99"), -1.2) == pytest.approx(1.0)

    def test_zero_old_price_raises(self):
        with pytest.raises(ValueError):
            price_effect_factor(0, 10, -1.5)

    def test_zero_new_price_raises(self):
        with pytest.raises(ValueError):
            price_effect_factor(10, 0, -1.5)

    def test_negative_price_raises(self):
        with pytest.raises(ValueError):
            price_effect_factor(-5, 10, -1.5)


class TestProjectedStockoutDate:
    D1 = date(2026, 8, 20)
    D2 = date(2026, 8, 21)
    D3 = date(2026, 8, 22)
    D4 = date(2026, 8, 23)

    def test_hand_computed_stockout_day(self):
        # available 20, safety 5 ⇒ usable 15. Demand 6/day: cum 6, 12, 18.
        # Day 3 is the first with cumulative (18) > 15.
        forecasts = [(self.D1, 6.0), (self.D2, 6.0), (self.D3, 6.0)]
        assert projected_stockout_date(forecasts, 20, [], 5) == self.D3

    def test_no_stockout_returns_none(self):
        forecasts = [(self.D1, 3.0), (self.D2, 3.0), (self.D3, 3.0)]
        assert projected_stockout_date(forecasts, 20, [], 5) is None

    def test_cumulative_equal_to_supply_is_not_stockout(self):
        # usable = 15, cum demand exactly 15 on the last day: strict > ⇒ no stockout.
        forecasts = [(self.D1, 5.0), (self.D2, 5.0), (self.D3, 5.0)]
        assert projected_stockout_date(forecasts, 20, [], 5) is None

    def test_inbound_arrival_defers_stockout(self):
        # usable 15, demand 6/day would stock out on D3 (cum 18).
        # +10 inbound on D3 (credited before D3 demand): usable 25 ⇒ D3 cum 18 ok,
        # horizon extends: D4 cum 24 ok too.
        forecasts = [(self.D1, 6.0), (self.D2, 6.0), (self.D3, 6.0), (self.D4, 6.0)]
        assert projected_stockout_date(forecasts, 20, [(self.D3, 10)], 5) is None

    def test_inbound_arriving_too_late_does_not_help(self):
        # Stockout on D2 (cum 12 > usable 10); inbound on D3 is irrelevant.
        forecasts = [(self.D1, 6.0), (self.D2, 6.0), (self.D3, 6.0)]
        assert projected_stockout_date(forecasts, 15, [(self.D3, 50)], 5) == self.D2

    def test_inbound_before_horizon_counts_immediately(self):
        # Inbound dated before the first forecast day is available from day one.
        forecasts = [(self.D2, 10.0), (self.D3, 10.0)]
        assert projected_stockout_date(forecasts, 10, [(self.D1, 15)], 0) is None
        # Without that early inbound, D2 cum 10 is NOT > 10 (strict >), D3 cum 20 is.
        assert projected_stockout_date(forecasts, 10, [], 0) == self.D3

    def test_unsorted_inputs_are_walked_in_date_order(self):
        forecasts = [(self.D3, 6.0), (self.D1, 6.0), (self.D2, 6.0)]
        inbound = [(self.D3, 10), (self.D2, 2)]
        # usable 15+2(D2)+10(D3)=27; cum 6, 12, 18 ⇒ never exceeds.
        assert projected_stockout_date(forecasts, 20, inbound, 5) is None

    def test_empty_forecasts_returns_none(self):
        assert projected_stockout_date([], 20, [], 5) is None

    def test_zero_available_stocks_out_on_first_demand_day(self):
        forecasts = [(self.D1, 1.0), (self.D2, 1.0)]
        assert projected_stockout_date(forecasts, 0, [], 0) == self.D1
