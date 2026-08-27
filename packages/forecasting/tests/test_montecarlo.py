"""Monte Carlo stockout probability: determinism, documented anchor, edge cases."""

import pytest
from margvia_forecasting.montecarlo import stockout_probability

# The documented anchor fixture from the montecarlo module docstring:
# 7 days at lambda=5.0/day, available 40, safety stock 5 ⇒ usable 35,
# expected total demand 35 ⇒ probability near 0.5; seed 42 gives exactly 0.452.
ANCHOR_FORECASTS = [5.0] * 7
ANCHOR_AVAILABLE = 40
ANCHOR_SAFETY = 5


class TestDeterminism:
    def test_documented_value_for_seed_42(self):
        result = stockout_probability(ANCHOR_FORECASTS, ANCHOR_AVAILABLE, ANCHOR_SAFETY, seed=42)
        assert result == 0.452

    def test_same_seed_same_probability(self):
        first = stockout_probability(ANCHOR_FORECASTS, ANCHOR_AVAILABLE, ANCHOR_SAFETY, seed=42)
        second = stockout_probability(ANCHOR_FORECASTS, ANCHOR_AVAILABLE, ANCHOR_SAFETY, seed=42)
        assert first == second

    def test_different_seed_may_differ_but_stays_a_probability(self):
        other = stockout_probability(ANCHOR_FORECASTS, ANCHOR_AVAILABLE, ANCHOR_SAFETY, seed=7)
        assert 0.0 <= other <= 1.0
        # Not asserting inequality per-seed in general — but this pair is known to differ.
        assert other == 0.478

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


class TestInboundCrediting:
    def anchor(self, **kwargs):
        return stockout_probability(
            ANCHOR_FORECASTS, ANCHOR_AVAILABLE, ANCHOR_SAFETY, seed=42, **kwargs
        )

    def test_no_inbound_reproduces_the_documented_anchor_bit_for_bit(self):
        assert self.anchor(inbound=None) == 0.452
        assert self.anchor(inbound=[]) == 0.452

    def test_day_zero_lot_equals_the_same_units_already_available(self):
        # Same seed, same demand paths: only the threshold differs, so a lot
        # arriving on day 0 is exactly extra available stock.
        with_lot = self.anchor(inbound=[(0, 20)])
        as_stock = stockout_probability(ANCHOR_FORECASTS, 60, ANCHOR_SAFETY, seed=42)
        assert with_lot == as_stock

    def test_past_dated_lot_is_credited_immediately(self):
        assert self.anchor(inbound=[(-3, 20)]) == self.anchor(inbound=[(0, 20)])

    def test_mid_horizon_lot_lowers_but_keeps_pre_arrival_exposure(self):
        # Tight stock: usable 15 against 5/day. Without inbound the 7-day
        # stockout is near-certain; a huge lot on day 3 removes the late risk
        # but the days-0-2 window (expected demand 15 vs usable 15) keeps a
        # substantial probability — crediting the lot as instant stock would
        # hide exactly that window.
        base = stockout_probability([5.0] * 7, 20, 5, seed=42)
        mid = stockout_probability([5.0] * 7, 20, 5, seed=42, inbound=[(3, 1_000)])
        assert base > 0.9
        assert 0.1 < mid < base

    def test_lot_past_the_horizon_never_helps(self):
        assert self.anchor(inbound=[(7, 1_000)]) == 0.452
        assert self.anchor(inbound=[(50, 1_000)]) == 0.452

    def test_non_positive_quantities_are_ignored(self):
        assert self.anchor(inbound=[(0, 0), (2, -5)]) == 0.452


class TestValidation:
    def test_negative_forecast_raises(self):
        with pytest.raises(ValueError):
            stockout_probability([5.0, -1.0], 40, 5, seed=42)

    def test_non_positive_draws_raises(self):
        with pytest.raises(ValueError):
            stockout_probability(ANCHOR_FORECASTS, 40, 5, seed=42, draws=0)


class TestCommonRandomNumbers:
    """Before/after comparisons must be exact, never sampling noise (policy rule 4)."""

    def test_same_forecast_reproduces_the_identical_estimate(self):
        a = stockout_probability([4.0, 6.0, 5.0, 5.0, 7.0, 3.0, 5.0], 38, 4, seed=11)
        b = stockout_probability([4.0, 6.0, 5.0, 5.0, 7.0, 3.0, 5.0], 38, 4, seed=11)
        assert a == b

    @pytest.mark.parametrize("delta", [0.05, 0.1, 0.3, 1.0])
    def test_a_lower_forecast_never_raises_the_estimate(self, delta):
        base = [5.0] * 7
        lower = [5.0 - delta] * 7
        higher = [5.0 + delta] * 7
        for seed in (1, 2, 3, 42, 1234):
            mid = stockout_probability(base, 40, 5, seed=seed)
            assert stockout_probability(lower, 40, 5, seed=seed) <= mid
            assert stockout_probability(higher, 40, 5, seed=seed) >= mid

    def test_a_single_untouched_day_cancels_bit_for_bit(self):
        # Changing one day's forecast leaves every other day's sample untouched:
        # the estimate moves by the one day, monotonically.
        base = [5.0] * 7
        bumped = [5.0] * 3 + [9.0] + [5.0] * 3
        assert stockout_probability(bumped, 40, 5, seed=42) >= stockout_probability(base, 40, 5, seed=42)

    def test_large_forecasts_are_exact_not_an_underflow(self):
        # 900/day for 3 days ~ N(2700, 52): 3000 on hand is ~5.8 sigma of cover,
        # 2600 is ~1.9 sigma short. An underflowing CDF would report 1.0 for both.
        assert stockout_probability([900.0] * 3, 3000, 0, seed=5) < 0.01
        assert stockout_probability([900.0] * 3, 2600, 0, seed=5) > 0.9
        # and still monotone with the same seed
        assert stockout_probability([880.0] * 3, 2600, 0, seed=5) <= stockout_probability(
            [900.0] * 3, 2600, 0, seed=5
        )
