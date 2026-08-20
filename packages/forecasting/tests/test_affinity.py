"""Hand-computed expectations for bundle affinity metrics (PRD section 11)."""

import pytest
from margvia_forecasting.affinity import confidence, lift, support


class TestSupport:
    def test_hand_computed(self):
        # 15 baskets with A and B out of 200 orders = 0.075
        assert support(15, 200) == pytest.approx(0.075)

    def test_zero_total_orders_is_zero(self):
        assert support(0, 0) == 0.0

    def test_full_cooccurrence(self):
        assert support(200, 200) == pytest.approx(1.0)


class TestConfidence:
    def test_hand_computed(self):
        # 15 baskets with A and B out of 50 baskets with A = 0.30
        assert confidence(15, 50) == pytest.approx(0.30)

    def test_zero_orders_with_a_is_zero(self):
        assert confidence(0, 0) == 0.0

    def test_b_always_bought_with_a(self):
        assert confidence(50, 50) == pytest.approx(1.0)


class TestLift:
    def test_hand_computed(self):
        # confidence 0.30, B appears in 12% of orders ⇒ lift 2.5
        assert lift(0.30, 0.12) == pytest.approx(2.5)

    def test_lift_of_one_means_independence(self):
        assert lift(0.20, 0.20) == pytest.approx(1.0)

    def test_zero_b_share_is_zero(self):
        assert lift(0.30, 0.0) == 0.0


class TestPipeline:
    def test_full_affinity_chain_hand_computed(self):
        """support/confidence/lift composed over one concrete basket census.

        200 total orders; 60 contain A; 24 contain B; 18 contain both.
        support   = 18/200 = 0.09
        confidence= 18/60  = 0.30
        b_share   = 24/200 = 0.12
        lift      = 0.30/0.12 = 2.5  (comfortably over the 1.5 detector bar)
        """
        total, with_a, with_b, both = 200, 60, 24, 18
        s = support(both, total)
        c = confidence(both, with_a)
        b_share = with_b / total
        assert s == pytest.approx(0.09)
        assert c == pytest.approx(0.30)
        assert lift(c, b_share) == pytest.approx(2.5)
