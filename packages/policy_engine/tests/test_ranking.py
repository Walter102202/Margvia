"""Plan-ranking tests: PRD 16.4 arithmetic (hand-computed), ordering and NO_ACTION."""

import pytest
from margvia_domain import PolicyResult
from margvia_policy import Ranking, rank_plans


def _allowed(plan_id: str) -> PolicyResult:
    return PolicyResult(plan_id=plan_id, allowed=True)


def _blocked(plan_id: str) -> PolicyResult:
    return PolicyResult(
        plan_id=plan_id,
        allowed=False,
        reason_codes=["DOWNSIDE_LIMIT"],
        evaluated_values={
            "DOWNSIDE_LIMIT": {
                "rule": "Expected downside exceeds the merchant's limit.",
                "limit": 200.0,
                "observed": 500.0,
            }
        },
    )


class TestScoreArithmetic:
    def test_hand_computed_score_three_steps(self, make_plan, make_sim):
        # 310 x 0.82 - 0.5 x 70 - 5 x 3 = 254.2 - 35 - 15 = 204.2
        plan = make_plan()  # 3 steps
        sim = make_sim(
            expected_incremental_revenue=310.0, confidence=0.82, expected_downside=70.0
        )
        ranking = rank_plans([(plan, sim, _allowed(plan.plan_id))])

        entry = ranking.ordered[0]
        assert entry.risk_adjusted_score == pytest.approx(204.2)
        assert entry.operational_action_cost == pytest.approx(15.0)
        assert entry.simulation.risk_adjusted_score == pytest.approx(204.2)
        assert entry.feasible is True
        assert ranking.selected is plan

    def test_zero_step_plan_has_zero_action_cost(self, make_plan, make_sim):
        # NO_ACTION-style candidate: 100 x 0.9 - 0.5 x 10 - 0 = 85.0
        plan = make_plan([])
        sim = make_sim(
            expected_incremental_revenue=100.0, confidence=0.9, expected_downside=10.0
        )
        ranking = rank_plans([(plan, sim, _allowed(plan.plan_id))])
        assert ranking.ordered[0].operational_action_cost == 0.0
        assert ranking.ordered[0].risk_adjusted_score == pytest.approx(85.0)

    def test_positive_marketing_spend_is_not_charged_twice(self, make_plan, make_sim):
        """Committed spend reaches the score only through ``expected_downside``.

        The simulator folds positive spend into ``fixed_costs`` and hence into
        ``expected_downside``, so the spend term must ignore it (``min(0, ...)``)
        or the same dollars are billed twice: the score with 200 of committed
        spend equals the score without it.
        """
        # 310 x 0.82 - 0.5 x 70 - 1.0 x min(0, 200) - 5 x 3 = 254.2 - 35 - 0 - 15 = 204.2
        plan = make_plan()  # 3 steps
        sim = make_sim(
            expected_incremental_revenue=310.0,
            confidence=0.82,
            expected_downside=70.0,
            expected_marketing_spend=200.0,
        )
        ranking = rank_plans([(plan, sim, _allowed(plan.plan_id))])
        assert ranking.ordered[0].risk_adjusted_score == pytest.approx(204.2)

    def test_saved_marketing_spend_can_carry_a_pure_cost_saving_plan(self, make_plan, make_sim):
        """Pausing a non-incremental campaign: no revenue, only freed budget.

        ``expected_marketing_spend`` is negative when a plan frees budget, so
        subtracting it credits the saving. Without that term the score is
        ``0 x 0.60 - 0 - 5 = -5`` and the plan can never be selected.
        """
        plan = make_plan(
            [{"step": 1, "tool": "pause_campaign", "parameters": {"campaign_id": "cmp_1"}}]
        )
        sim = make_sim(
            expected_incremental_revenue=0.0,
            confidence=0.60,
            expected_downside=0.0,
            expected_marketing_spend=-767.34,
        )
        ranking = rank_plans([(plan, sim, _allowed(plan.plan_id))])
        assert ranking.ordered[0].risk_adjusted_score == pytest.approx(762.34)
        assert ranking.selected is plan

    def test_spend_saving_weight_is_configurable(self, make_plan, make_sim):
        # 0 x 0.60 - 0 - 0.0 x -767.34 - 5 x 1 = -5.0 -> NO_ACTION
        plan = make_plan(
            [{"step": 1, "tool": "pause_campaign", "parameters": {"campaign_id": "cmp_1"}}]
        )
        sim = make_sim(
            expected_incremental_revenue=0.0,
            confidence=0.60,
            expected_downside=0.0,
            expected_marketing_spend=-767.34,
        )
        ranking = rank_plans(
            [(plan, sim, _allowed(plan.plan_id))], spend_saving_weight=0.0
        )
        assert ranking.ordered[0].risk_adjusted_score == pytest.approx(-5.0)
        assert ranking.selected is None

    def test_custom_coefficients(self, make_plan, make_sim):
        # 100 x 0.5 - 1.0 x 30 - 0 x 3 = 20.0
        plan = make_plan()
        sim = make_sim(
            expected_incremental_revenue=100.0, confidence=0.5, expected_downside=30.0
        )
        ranking = rank_plans(
            [(plan, sim, _allowed(plan.plan_id))],
            downside_weight=1.0,
            action_cost_per_step=0.0,
        )
        assert ranking.ordered[0].risk_adjusted_score == pytest.approx(20.0)


class TestOrderingAndSelection:
    def test_orders_by_score_descending_and_selects_best(self, make_plan, make_sim):
        plan_a = make_plan(plan_id="plan_a")  # 310 x 0.82 - 35 - 15 = 204.2
        sim_a = make_sim(plan_id="plan_a")
        plan_b = make_plan(
            [{"step": 1, "tool": "set_featured_product", "parameters": {"sku": "sku_C"}}],
            plan_id="plan_b",
        )  # 100 x 0.9 - 0.5 x 40 - 5 = 65.0
        sim_b = make_sim(
            plan_id="plan_b",
            expected_incremental_revenue=100.0,
            confidence=0.9,
            expected_downside=40.0,
        )
        ranking = rank_plans(
            [
                (plan_b, sim_b, _allowed("plan_b")),
                (plan_a, sim_a, _allowed("plan_a")),
            ]
        )
        assert [entry.plan.plan_id for entry in ranking.ordered] == ["plan_a", "plan_b"]
        assert [entry.risk_adjusted_score for entry in ranking.ordered] == [
            pytest.approx(204.2),
            pytest.approx(65.0),
        ]
        assert ranking.selected is plan_a

    def test_infeasible_plan_is_never_selected_even_with_top_score(self, make_plan, make_sim):
        plan_a = make_plan(plan_id="plan_a")
        sim_a = make_sim(plan_id="plan_a")  # 204.2 but blocked
        plan_b = make_plan(plan_id="plan_b")
        sim_b = make_sim(
            plan_id="plan_b",
            expected_incremental_revenue=100.0,
            confidence=0.9,
            expected_downside=40.0,
        )  # 100 x 0.9 - 20 - 15 = 55.0, feasible
        ranking = rank_plans(
            [
                (plan_a, sim_a, _blocked("plan_a")),
                (plan_b, sim_b, _allowed("plan_b")),
            ]
        )
        # Feasible plans order before infeasible ones regardless of score.
        assert [entry.plan.plan_id for entry in ranking.ordered] == ["plan_b", "plan_a"]
        assert ranking.ordered[1].feasible is False
        assert ranking.selected is plan_b

    def test_ties_break_on_the_planner_order_never_on_plan_id(self, make_plan, make_sim):
        """plan_id derives from the run id (a uuid): ordering ties on it would be random."""
        plan_x = make_plan(plan_id="plan_x")
        plan_y = make_plan(plan_id="plan_y")
        sim = {"expected_incremental_revenue": 100.0, "confidence": 0.9, "expected_downside": 0.0}
        ranking = rank_plans(
            [
                (plan_y, make_sim(plan_id="plan_y", **sim), _allowed("plan_y")),
                (plan_x, make_sim(plan_id="plan_x", **sim), _allowed("plan_x")),
            ]
        )
        assert [entry.plan.plan_id for entry in ranking.ordered] == ["plan_y", "plan_x"]
        assert ranking.selected is plan_y
        reversed_ranking = rank_plans(
            [
                (plan_x, make_sim(plan_id="plan_x", **sim), _allowed("plan_x")),
                (plan_y, make_sim(plan_id="plan_y", **sim), _allowed("plan_y")),
            ]
        )
        assert [entry.plan.plan_id for entry in reversed_ranking.ordered] == ["plan_x", "plan_y"]


class TestNoAction:
    def test_no_action_when_no_plan_is_feasible(self, make_plan, make_sim):
        plan = make_plan()
        ranking = rank_plans([(plan, make_sim(), _blocked(plan.plan_id))])
        assert ranking.selected is None
        assert len(ranking.ordered) == 1  # full ordering still reported

    def test_no_action_when_best_score_is_exactly_zero(self, make_plan, make_sim):
        # 20 x 0.5 - 0.5 x 0 - 5 x 2 = 0.0 -> NO_ACTION (score <= 0)
        plan = make_plan(
            [
                {"step": 1, "tool": "pause_bundle", "parameters": {"bundle_id": "bundle_1"}},
                {"step": 2, "tool": "set_featured_product", "parameters": {"sku": "sku_C"}},
            ]
        )
        sim = make_sim(
            expected_incremental_revenue=20.0, confidence=0.5, expected_downside=0.0
        )
        ranking = rank_plans([(plan, sim, _allowed(plan.plan_id))])
        assert ranking.ordered[0].risk_adjusted_score == 0.0
        assert ranking.selected is None

    def test_no_action_when_best_score_is_negative(self, make_plan, make_sim):
        # 10 x 0.5 - 0.5 x 20 - 5 = -10.0
        plan = make_plan(
            [{"step": 1, "tool": "set_featured_product", "parameters": {"sku": "sku_C"}}]
        )
        sim = make_sim(
            expected_incremental_revenue=10.0, confidence=0.5, expected_downside=20.0
        )
        ranking = rank_plans([(plan, sim, _allowed(plan.plan_id))])
        assert ranking.ordered[0].risk_adjusted_score == pytest.approx(-10.0)
        assert ranking.selected is None

    def test_empty_input_yields_empty_no_action_ranking(self):
        ranking = rank_plans([])
        assert ranking == Ranking(ordered=[], selected=None)
