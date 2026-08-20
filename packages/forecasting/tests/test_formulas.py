"""Hand-computed expectations for every revenue/margin/rate formula (PRD section 11)."""

from dataclasses import dataclass
from decimal import Decimal

import pytest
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


@dataclass(frozen=True)
class Item:
    """Minimal concrete LineItem for tests (structurally satisfies the protocol)."""

    unit_price: Decimal
    quantity: int
    item_discount: Decimal
    unit_cost: Decimal


ITEMS = [
    # 2 × $19.99 with a $5.00 line discount → 39.98 − 5.00 = 34.98 revenue; COGS 2 × 7.50 = 15.00
    Item(Decimal("19.99"), 2, Decimal("5.00"), Decimal("7.50")),
    # 1 × $12.00, no discount → 12.00 revenue; COGS 4.00
    Item(Decimal("12.00"), 1, Decimal("0.00"), Decimal("4.00")),
    # 3 × $8.50 with $1.50 discount → 25.50 − 1.50 = 24.00 revenue; COGS 3 × 3.00 = 9.00
    Item(Decimal("8.50"), 3, Decimal("1.50"), Decimal("3.00")),
]


class TestLineItemProtocol:
    def test_concrete_dataclass_satisfies_protocol(self):
        assert isinstance(ITEMS[0], LineItem)

    def test_float_attributes_are_normalized_exactly(self):
        """Duck-typed items with float fields (e.g. margvia_domain OrderItem) work."""

        @dataclass(frozen=True)
        class FloatItem:
            unit_price: float
            quantity: int
            item_discount: float
            unit_cost: float

        items = [FloatItem(19.99, 2, 5.00, 7.50)]
        assert net_revenue(items) == Decimal("34.98")
        assert cogs(items) == Decimal("15.00")


class TestNetRevenue:
    def test_hand_computed_sum(self):
        # 34.98 + 12.00 + 24.00 = 70.98
        assert net_revenue(ITEMS) == Decimal("70.98")

    def test_empty_iterable_is_zero(self):
        assert net_revenue([]) == Decimal("0")

    def test_discount_is_per_line_not_per_unit(self):
        item = Item(Decimal("10.00"), 4, Decimal("3.00"), Decimal("1.00"))
        # 40.00 − 3.00, NOT 40.00 − 12.00
        assert net_revenue([item]) == Decimal("37.00")


class TestCogs:
    def test_hand_computed_sum(self):
        # 15.00 + 4.00 + 9.00 = 28.00
        assert cogs(ITEMS) == Decimal("28.00")

    def test_empty_iterable_is_zero(self):
        assert cogs([]) == Decimal("0")

    def test_discount_does_not_affect_cogs(self):
        discounted = Item(Decimal("10.00"), 2, Decimal("9.99"), Decimal("4.00"))
        assert cogs([discounted]) == Decimal("8.00")


class TestGrossMarginPct:
    def test_hand_computed(self):
        # (70.98 − 28.00) / 70.98 = 42.98 / 70.98
        expected = float(Decimal("42.98") / Decimal("70.98"))
        assert gross_margin_pct(Decimal("70.98"), Decimal("28.00")) == pytest.approx(expected)

    def test_fifty_percent_margin(self):
        assert gross_margin_pct(Decimal("200"), Decimal("100")) == pytest.approx(0.5)

    def test_negative_margin_when_cogs_exceed_revenue(self):
        assert gross_margin_pct(Decimal("100"), Decimal("150")) == pytest.approx(-0.5)

    def test_zero_net_revenue_returns_zero(self):
        assert gross_margin_pct(Decimal("0"), Decimal("50")) == 0.0

    def test_accepts_floats(self):
        assert gross_margin_pct(200.0, 100.0) == pytest.approx(0.5)


class TestAvailableInventory:
    def test_on_hand_minus_reserved(self):
        assert available_inventory(120, 35) == 85

    def test_can_go_negative_when_oversold(self):
        assert available_inventory(3, 5) == -2

    def test_zero(self):
        assert available_inventory(0, 0) == 0


class TestConversionRate:
    def test_hand_computed(self):
        assert conversion_rate(12, 400) == pytest.approx(0.03)

    def test_zero_sessions_is_none_not_zero(self):
        assert conversion_rate(0, 0) is None

    def test_zero_orders_with_sessions_is_zero(self):
        assert conversion_rate(0, 250) == 0.0


class TestCheckoutCompletionRate:
    def test_hand_computed(self):
        assert checkout_completion_rate(45, 60) == pytest.approx(0.75)

    def test_zero_started_is_none(self):
        assert checkout_completion_rate(0, 0) is None

    def test_zero_completed_is_zero(self):
        assert checkout_completion_rate(0, 80) == 0.0


class TestDaysOfSupply:
    def test_hand_computed(self):
        assert days_of_supply(90, 6.0) == pytest.approx(15.0)

    def test_zero_demand_floors_denominator_at_point_one(self):
        # 50 / max(0.0, 0.1) = 50 / 0.1 = 500 days
        assert days_of_supply(50, 0.0) == pytest.approx(500.0)

    def test_tiny_demand_also_floored(self):
        assert days_of_supply(50, 0.05) == pytest.approx(500.0)

    def test_demand_above_floor_used_as_is(self):
        assert days_of_supply(50, 0.5) == pytest.approx(100.0)


class TestCampaignIncrementalProfit:
    def test_hand_computed_positive(self):
        # 1000.00 × 0.40 − 150.00 = 250.00
        result = campaign_incremental_profit(Decimal("1000.00"), 0.40, Decimal("150.00"))
        assert result == Decimal("250.00")

    def test_hand_computed_negative(self):
        # 200.00 × 0.30 − 120.00 = −60.00
        result = campaign_incremental_profit(Decimal("200.00"), 0.30, Decimal("120.00"))
        assert result == Decimal("-60.00")

    def test_zero_revenue_means_pure_loss_of_spend(self):
        assert campaign_incremental_profit(Decimal("0"), 0.35, Decimal("75.50")) == Decimal("-75.50")

    def test_float_inputs_stay_exact(self):
        # 0.1 + 0.2 style traps must not appear: 100.10 × 0.3 − 10.00 = 20.03
        result = campaign_incremental_profit(100.10, 0.3, 10.00)
        assert result == Decimal("20.030")
