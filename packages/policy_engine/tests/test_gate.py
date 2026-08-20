"""Policy gate tests: one pass + one boundary-fail test per PRD 16.3 rule."""

from decimal import Decimal

import pytest
from margvia_domain import POLICY_REASON_CODES
from margvia_policy import (
    BUDGET_EXCEEDED,
    CONFIDENCE_BELOW_MINIMUM,
    DISCOUNT_LIMIT,
    DOWNSIDE_LIMIT,
    MARGIN_BELOW_MINIMUM,
    NO_ROLLBACK_STRATEGY,
    PRICE_CHANGE_LIMIT,
    RESOURCE_LOCKED,
    STOCKOUT_RISK_LIMIT,
    TOOL_NOT_ALLOWED,
)


def _assert_single_failure(result, code, *, limit, observed):
    assert result.allowed is False
    assert result.reason_codes == [code]
    entry = result.evaluated_values[code]
    assert set(entry) == {"rule", "limit", "observed"}
    assert entry["limit"] == limit
    assert entry["observed"] == observed
    assert isinstance(entry["rule"], str) and entry["rule"]


class TestFullyCompliantPlan:
    def test_prd_example_plan_passes(self, run_gate, make_plan):
        result = run_gate()
        assert result.allowed is True
        assert result.reason_codes == []
        assert result.evaluated_values == {}
        assert result.plan_id == make_plan().plan_id


class TestMarginRule:
    def test_margin_exactly_at_minimum_passes(self, run_gate, make_sim):
        assert run_gate(sim=make_sim(expected_gross_margin_pct=0.30)).allowed is True

    def test_margin_below_minimum_fails(self, run_gate, make_sim):
        result = run_gate(sim=make_sim(expected_gross_margin_pct=0.2999))
        _assert_single_failure(result, MARGIN_BELOW_MINIMUM, limit=0.30, observed=0.2999)


class TestBudgetRule:
    def test_spend_equal_to_remaining_budget_passes(self, run_gate, make_sim):
        result = run_gate(
            sim=make_sim(expected_marketing_spend=120.0),
            remaining_budget=Decimal("120.00"),
        )
        assert result.allowed is True

    def test_spend_above_remaining_budget_fails(self, run_gate, make_sim):
        result = run_gate(
            sim=make_sim(expected_marketing_spend=120.01),
            remaining_budget=Decimal("120.00"),
        )
        _assert_single_failure(result, BUDGET_EXCEEDED, limit=120.0, observed=120.01)


class TestPriceChangeRule:
    def test_pct_change_at_limit_passes(self, run_gate, make_plan):
        plan = make_plan(
            [
                {
                    "step": 1,
                    "tool": "update_product_price",
                    "parameters": {"sku": "sku_A", "price_pct_change": -0.08},
                }
            ]
        )
        assert run_gate(plan=plan).allowed is True

    def test_pct_change_above_limit_fails(self, run_gate, make_plan):
        plan = make_plan(
            [
                {
                    "step": 1,
                    "tool": "update_product_price",
                    "parameters": {"sku": "sku_A", "price_pct_change": -0.0801},
                }
            ]
        )
        result = run_gate(plan=plan)
        assert result.reason_codes == [PRICE_CHANGE_LIMIT]
        entry = result.evaluated_values[PRICE_CHANGE_LIMIT]
        assert entry["limit"] == 0.08
        assert entry["observed"] == pytest.approx(0.0801)

    def test_change_derived_from_old_and_new_price_passes_at_limit(self, run_gate, make_plan):
        plan = make_plan(
            [
                {
                    "step": 1,
                    "tool": "update_product_price",
                    "parameters": {"sku": "sku_A", "old_price": 100.0, "new_price": 108.0},
                }
            ]
        )
        assert run_gate(plan=plan).allowed is True

    def test_change_derived_from_old_and_new_price_fails_above_limit(self, run_gate, make_plan):
        plan = make_plan(
            [
                {
                    "step": 1,
                    "tool": "update_product_price",
                    "parameters": {"sku": "sku_A", "old_price": 100.0, "new_price": 110.0},
                }
            ]
        )
        result = run_gate(plan=plan)
        assert result.reason_codes == [PRICE_CHANGE_LIMIT]
        assert result.evaluated_values[PRICE_CHANGE_LIMIT]["observed"] == pytest.approx(0.10)

    def test_unmeasurable_price_change_fails_closed(self, run_gate, make_plan):
        plan = make_plan(
            [{"step": 1, "tool": "update_product_price", "parameters": {"sku": "sku_A"}}]
        )
        result = run_gate(plan=plan)
        _assert_single_failure(result, PRICE_CHANGE_LIMIT, limit=0.08, observed=None)


class TestDiscountRule:
    def test_discount_at_limit_passes(self, run_gate, make_plan):
        plan = make_plan(
            [
                {
                    "step": 1,
                    "tool": "update_product_discount",
                    "parameters": {"sku": "sku_B", "discount_pct": 0.15},
                }
            ]
        )
        assert run_gate(plan=plan).allowed is True

    def test_discount_above_limit_fails(self, run_gate, make_plan):
        plan = make_plan(
            [
                {
                    "step": 1,
                    "tool": "update_product_discount",
                    "parameters": {"sku": "sku_B", "discount_pct": 0.1501},
                }
            ]
        )
        result = run_gate(plan=plan)
        _assert_single_failure(result, DISCOUNT_LIMIT, limit=0.15, observed=0.1501)

    def test_unmeasurable_discount_fails_closed(self, run_gate, make_plan):
        plan = make_plan(
            [{"step": 1, "tool": "update_product_discount", "parameters": {"sku": "sku_B"}}]
        )
        result = run_gate(plan=plan)
        _assert_single_failure(result, DISCOUNT_LIMIT, limit=0.15, observed=None)


class TestStockoutRule:
    def test_probability_at_maximum_passes(self, run_gate, make_sim):
        assert run_gate(sim=make_sim(stockout_probability=0.10)).allowed is True

    def test_probability_above_maximum_fails(self, run_gate, make_sim):
        result = run_gate(sim=make_sim(stockout_probability=0.1001))
        _assert_single_failure(result, STOCKOUT_RISK_LIMIT, limit=0.10, observed=0.1001)


class TestDownsideRule:
    def test_downside_at_limit_passes(self, run_gate, make_sim):
        assert run_gate(sim=make_sim(expected_downside=200.0)).allowed is True

    def test_downside_above_limit_fails(self, run_gate, make_sim):
        result = run_gate(sim=make_sim(expected_downside=200.01))
        _assert_single_failure(result, DOWNSIDE_LIMIT, limit=200.0, observed=200.01)


class TestConfidenceRule:
    def test_confidence_at_minimum_passes(self, run_gate, make_sim):
        assert run_gate(sim=make_sim(confidence=0.70)).allowed is True

    def test_confidence_below_minimum_fails(self, run_gate, make_sim):
        result = run_gate(sim=make_sim(confidence=0.6999))
        _assert_single_failure(result, CONFIDENCE_BELOW_MINIMUM, limit=0.70, observed=0.6999)


class TestToolAllowlistRule:
    def test_tool_outside_goal_allowlist_fails(self, run_gate, make_goal):
        goal = make_goal(
            allowed_actions=("replace_bundle_product", "reorder_storefront"),
        )
        result = run_gate(goal=goal)  # default plan starts with pause_bundle
        assert result.reason_codes == [TOOL_NOT_ALLOWED]
        assert result.evaluated_values[TOOL_NOT_ALLOWED]["observed"] == ["pause_bundle"]

    def test_tool_missing_from_registry_fails(self, run_gate):
        registered = {"pause_bundle", "replace_bundle_product"}  # no reorder_storefront
        result = run_gate(registered_tools=registered)
        assert result.reason_codes == [TOOL_NOT_ALLOWED]
        assert result.evaluated_values[TOOL_NOT_ALLOWED]["observed"] == ["reorder_storefront"]

    def test_all_tools_allowed_passes(self, run_gate):
        assert run_gate().allowed is True


class TestResourceLockRule:
    def test_untouched_lock_passes(self, run_gate):
        assert run_gate(locked_entity_ids={"bundle_9", "sku_Z"}).allowed is True

    def test_locked_entity_in_parameters_fails(self, run_gate):
        result = run_gate(locked_entity_ids={"bundle_7"})
        _assert_single_failure(
            result, RESOURCE_LOCKED, limit=["bundle_7"], observed=["bundle_7"]
        )

    def test_locked_entity_inside_nested_list_fails(self, run_gate, make_plan):
        plan = make_plan(
            [
                {
                    "step": 1,
                    "tool": "reorder_storefront",
                    "parameters": {"featured_ids": ["sku_C", "sku_D"]},
                }
            ]
        )
        result = run_gate(plan=plan, locked_entity_ids={"sku_D"})
        assert result.reason_codes == [RESOURCE_LOCKED]
        assert result.evaluated_values[RESOURCE_LOCKED]["observed"] == ["sku_D"]


class TestRollbackRule:
    def test_rollback_available_passes(self, run_gate):
        assert run_gate(rollback_available=True).allowed is True

    def test_rollback_unavailable_with_steps_fails(self, run_gate):
        result = run_gate(rollback_available=False)
        _assert_single_failure(result, NO_ROLLBACK_STRATEGY, limit=True, observed=False)

    def test_rollback_unavailable_without_steps_passes(self, run_gate, make_plan):
        no_action_plan = make_plan([])
        assert run_gate(plan=no_action_plan, rollback_available=False).allowed is True


class TestAggregation:
    def test_multiple_failures_accumulate_in_prd_order(self, run_gate, make_sim):
        result = run_gate(
            sim=make_sim(
                expected_gross_margin_pct=0.10,
                expected_downside=500.0,
                confidence=0.20,
            )
        )
        assert result.reason_codes == [
            MARGIN_BELOW_MINIMUM,
            DOWNSIDE_LIMIT,
            CONFIDENCE_BELOW_MINIMUM,
        ]
        assert set(result.evaluated_values) == set(result.reason_codes)

    def test_every_emitted_code_is_in_the_domain_catalog(self, run_gate, make_sim, make_plan):
        result = run_gate(
            plan=make_plan(
                [
                    {
                        "step": 1,
                        "tool": "update_product_price",
                        "parameters": {"sku": "sku_A", "price_pct_change": 0.5},
                    },
                    {
                        "step": 2,
                        "tool": "update_product_discount",
                        "parameters": {"sku": "sku_A", "discount_pct": 0.9},
                    },
                    {"step": 3, "tool": "rollback_action", "parameters": {"ref": "sku_locked"}},
                ]
            ),
            sim=make_sim(
                expected_gross_margin_pct=0.0,
                expected_marketing_spend=1_000.0,
                stockout_probability=1.0,
                expected_downside=10_000.0,
                confidence=0.0,
            ),
            remaining_budget=Decimal("0"),
            locked_entity_ids={"sku_locked"},
            rollback_available=False,
        )
        assert result.allowed is False
        assert len(result.reason_codes) == 10
        assert set(result.reason_codes) <= POLICY_REASON_CODES
