"""Monte Carlo stockout probability: determinism, documented anchor, edge cases."""

import pytest
from margvia_forecasting.montecarlo import stockout_probability

# The documented anchor fixture from the montecarlo module docstring:
# 7 days at lambda=5.0/day, available 40, safety stock 5 ⇒ usable 35,
# expected total demand 35 ⇒ probability near 0.5; seed 42 gives exactly 0.444.
ANCHOR_FORECASTS = [5.0] * 7
ANCHOR_AVAILABLE = 40
ANCHOR_SAFETY = 5


class TestDeterminism:
    def test_documented_value_for_seed_42(self):
        result = stockout_probability(ANCHOR_FORECASTS, ANCHOR_AVAILABLE, ANCHOR_SAFETY, seed=42)
        assert result == 0.444

    def test_same_seed_same_probability(self):
        first = stockout_probability(ANCHOR_FORECASTS, ANCHOR_AVAILABLE, ANCHOR_SAFETY, seed=42)
        second = stockout_probability(ANCHOR_FORECASTS, ANCHOR_AVAILABLE, ANCHOR_SAFETY, seed=42)
        assert first == second

    def test_different_seed_may_differ_but_stays_a_probability(self):
        other = stockout_probability(ANCHOR_FORECASTS, ANCHOR_AVAILABLE, ANCHOR_SAFETY, seed=7)
        assert 0.0 <= other <= 1.0
        # Not asserting inequality per-seed in general — but this pair is known to differ.
        assert other == 0.496

    def test_result_is_multiple_of_one_over_draws(self):
        result = stockout_probability(ANCHOR_FORECASTS, ANCHOR_AVAILABLE, ANCHOR_SAFETY, seed=42)
        assert (result * 500) == int(result * 500)


class TestBoundaryBehavior:
    def test_zero_demand_never_stocks_out(self):
        assert stockout_probability([0.0] * 7, 40, 5, seed=42) == 0.0

    def test_overwhelming_demand_always_stocks_out(self):
        assert stockout_probability([100.0], 10, 0, seed=42) == 1.0

    def test_empty_horizon_is_zero_probability(self):
        assert stockout_probability([], 40, 5, seed=42) == 0.0

    def test_safety_stock_equal_to_available_means_any_demand_stocks_out(self):
        # usable = 0 ⇒ the first demanded unit exceeds the threshold.
        assert stockout_probability([5.0] * 7, 5, 5, seed=42) == 1.0

    def test_huge_inventory_is_zero_probability(self):
        assert stockout_probability([5.0] * 7, 10_000, 5, seed=42) == 0.0

    def test_draws_parameter_changes_resolution(self):
        result = stockout_probability(
            ANCHOR_FORECASTS, ANCHOR_AVAILABLE, ANCHOR_SAFETY, seed=42, draws=10
        )
        assert (result * 10) == int(result * 10)
        assert 0.0 <= result <= 1.0


class TestValidation:
    def test_negative_forecast_raises(self):
        with pytest.raises(ValueError):
            stockout_probability([5.0, -1.0], 40, 5, seed=42)

    def test_non_positive_draws_raises(self):
        with pytest.raises(ValueError):
            stockout_probability(ANCHOR_FORECASTS, 40, 5, seed=42, draws=0)
