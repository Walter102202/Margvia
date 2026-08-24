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
    assert {"rule", "limit", "observed"} <= set(entry)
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


def _price_plan(make_plan, **parameters):
    return make_plan(
        [{"step": 1, "tool": "update_product_price", "parameters": parameters}]
    )


class TestPriceChangeRule:
    """Rule 3a is measured against the STORE's price (``current_prices``).

    ``sku_A`` really costs $100.00 in every case below.
    """

    def test_change_at_limit_passes(self, run_gate, make_plan):
        plan = _price_plan(make_plan, sku="sku_A", new_price=108.0)
        assert run_gate(plan=plan).allowed is True

    def test_change_exactly_at_limit_with_float_noise_passes(self, run_gate, make_plan):
        """$32.00 -> $34.56 IS exactly 8% — the weekly_autopilot trace case.

        In binary floating point ``(34.56 - 32.0) / 32.0`` evaluates to
        0.08000000000000007, and a bare ``> limit`` comparison rejected the
        only in-limit mitigation plan. At-the-limit passes (PRD 16.3 boundary
        semantics), so the comparison must absorb arithmetic noise.
        """
        plan = _price_plan(make_plan, sku="sku_A", new_price=34.56)
        result = run_gate(plan=plan, current_prices={"sku_A": 32.0})
        assert result.allowed is True
        assert result.reason_codes == []

    def test_change_above_limit_fails(self, run_gate, make_plan):
        plan = _price_plan(make_plan, sku="sku_A", new_price=110.0)
        result = run_gate(plan=plan)
        assert result.reason_codes == [PRICE_CHANGE_LIMIT]
        entry = result.evaluated_values[PRICE_CHANGE_LIMIT]
        assert entry["limit"] == 0.08
        assert entry["observed"] == pytest.approx(0.10)

    def test_cut_below_limit_fails(self, run_gate, make_plan):
        plan = _price_plan(make_plan, sku="sku_A", new_price=91.99)
        result = run_gate(plan=plan)
        assert result.reason_codes == [PRICE_CHANGE_LIMIT]
        assert result.evaluated_values[PRICE_CHANGE_LIMIT]["observed"] == pytest.approx(0.0801)

    def test_planner_supplied_old_price_cannot_shrink_the_observed_change(
        self, run_gate, make_plan
    ):
        """A fabricated ``old_price`` must not defeat the limit (PRD 7.4).

        ``old_price`` is model-authored and stripped before execution, so the
        gate ignores it: the real move is $100 -> $12, an 88% cut.
        """
        plan = _price_plan(make_plan, sku="sku_A", old_price=13.0, new_price=12.0)
        result = run_gate(plan=plan)
        assert result.reason_codes == [PRICE_CHANGE_LIMIT]
        assert result.evaluated_values[PRICE_CHANGE_LIMIT]["observed"] == pytest.approx(0.88)

    def test_planner_supplied_pct_change_cannot_defeat_the_limit(self, run_gate, make_plan):
        """``price_pct_change`` is not a real tool parameter and is never trusted."""
        plan = _price_plan(make_plan, sku="sku_A", price_pct_change=0.01, new_price=12.0)
        result = run_gate(plan=plan)
        assert result.reason_codes == [PRICE_CHANGE_LIMIT]
        assert result.evaluated_values[PRICE_CHANGE_LIMIT]["observed"] == pytest.approx(0.88)

    def test_truthful_old_price_does_not_change_the_verdict(self, run_gate, make_plan):
        honest = _price_plan(make_plan, sku="sku_A", old_price=100.0, new_price=108.0)
        assert run_gate(plan=honest).allowed is True

    def test_sku_missing_from_the_catalog_fails_closed(self, run_gate, make_plan):
        plan = _price_plan(make_plan, sku="sku_UNKNOWN", old_price=100.0, new_price=101.0)
        result = run_gate(plan=plan)
        _assert_single_failure(result, PRICE_CHANGE_LIMIT, limit=0.08, observed=None)

    def test_missing_sku_fails_closed(self, run_gate, make_plan):
        plan = _price_plan(make_plan, new_price=101.0)
        result = run_gate(plan=plan)
        _assert_single_failure(result, PRICE_CHANGE_LIMIT, limit=0.08, observed=None)

    def test_unmeasurable_price_change_fails_closed(self, run_gate, make_plan):
        plan = _price_plan(make_plan, sku="sku_A")
        result = run_gate(plan=plan)
        _assert_single_failure(result, PRICE_CHANGE_LIMIT, limit=0.08, observed=None)

    def test_without_a_catalog_the_declared_old_price_is_the_reference(
        self, run_gate, make_plan
    ):
        """Offline fixtures (no store) fall back to the step's declared state."""
        plan = _price_plan(make_plan, sku="sku_A", old_price=50.0, new_price=55.0)
        result = run_gate(plan=plan, current_prices=None)
        assert result.reason_codes == [PRICE_CHANGE_LIMIT]
        assert result.evaluated_values[PRICE_CHANGE_LIMIT]["observed"] == pytest.approx(0.10)
        assert run_gate(plan=plan).reason_codes == [PRICE_CHANGE_LIMIT]  # catalog: 100 -> 55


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

    def test_new_breach_on_a_second_sku_fails_under_a_worse_pre_existing_max(
        self, run_gate, make_sim
    ):
        """The store-wide max hides a NEW breach the plan creates on another SKU.

        sku_A is already the worst SKU at 0.90 and the plan slightly improves it,
        so the store-wide max never rises; meanwhile the plan drives sku_B from
        0.02 to 0.85. The old store-wide comparison emitted no reason code.
        """
        sim = make_sim(
            stockout_probability=0.89,
            constraint_results={
                "baseline": {"stockout_probability": 0.90},
                "stockout_by_sku": {"sku_A": 0.89, "sku_B": 0.85},
                "baseline_stockout_by_sku": {"sku_A": 0.90, "sku_B": 0.02},
            },
        )
        _assert_single_failure(
            run_gate(sim=sim), STOCKOUT_RISK_LIMIT, limit=0.10, observed=0.85
        )

    def test_worsening_an_already_breaching_sku_fails(self, run_gate, make_sim):
        sim = make_sim(
            stockout_probability=0.82,
            constraint_results={
                "baseline": {"stockout_probability": 0.78},
                "stockout_by_sku": {"sku_A": 0.82, "sku_B": 0.02},
                "baseline_stockout_by_sku": {"sku_A": 0.78, "sku_B": 0.02},
            },
        )
        _assert_single_failure(
            run_gate(sim=sim), STOCKOUT_RISK_LIMIT, limit=0.10, observed=0.82
        )

    def test_incident_target_sku_left_unchanged_fails(self, run_gate, make_sim):
        """Equality is a breach FOR THE INCIDENT'S OWN SKU: a no-op "mitigation" is rejected.

        Before the simulator's reallocation model, placement plans left the
        at-risk SKU's stockout byte-identical (1.00 -> 1.00) and the old
        not-worse condition waved them through as mitigations.
        """
        sim = make_sim(
            stockout_probability=0.78,
            constraint_results={
                "baseline": {"stockout_probability": 0.78},
                "stockout_by_sku": {"sku_A": 0.78, "sku_B": 0.02},
                "baseline_stockout_by_sku": {"sku_A": 0.78, "sku_B": 0.02},
            },
        )
        _assert_single_failure(
            run_gate(sim=sim, strict_improvement_skus={"sku_A"}),
            STOCKOUT_RISK_LIMIT,
            limit=0.10,
            observed=0.78,
        )

    def test_worsening_within_mc_noise_tolerance_passes(self, run_gate, make_sim):
        """A +0.005 shift is within the 500-draw estimator's noise, not created risk."""
        sim = make_sim(
            stockout_probability=0.785,
            constraint_results={
                "baseline": {"stockout_probability": 0.78},
                "stockout_by_sku": {"sku_A": 0.785, "sku_B": 0.02},
                "baseline_stockout_by_sku": {"sku_A": 0.78, "sku_B": 0.02},
            },
        )
        assert run_gate(sim=sim).allowed is True

    def test_standing_breach_does_not_block_an_unrelated_incident(self, run_gate, make_sim):
        """A pre-existing over-limit SKU the plan leaves untouched is not this
        incident's problem: without strict_improvement_skus, not-worse passes."""
        sim = make_sim(
            stockout_probability=0.78,
            constraint_results={
                "baseline": {"stockout_probability": 0.78},
                "stockout_by_sku": {"sku_A": 0.78, "sku_B": 0.02},
                "baseline_stockout_by_sku": {"sku_A": 0.78, "sku_B": 0.02},
            },
        )
        assert run_gate(sim=sim).allowed is True

    def test_mitigating_an_already_breaching_sku_passes(self, run_gate, make_sim):
        """PRD 14.1 feasibility: a STRICT mitigation of an over-limit SKU stays selectable."""
        sim = make_sim(
            stockout_probability=0.61,
            constraint_results={
                "baseline": {"stockout_probability": 0.78},
                "stockout_by_sku": {"sku_A": 0.61, "sku_B": 0.02},
                "baseline_stockout_by_sku": {"sku_A": 0.78, "sku_B": 0.02},
            },
        )
        assert run_gate(sim=sim).allowed is True

    def test_per_sku_diagnostics_below_the_limit_pass(self, run_gate, make_sim):
        sim = make_sim(
            stockout_probability=0.09,
            constraint_results={
                "baseline": {"stockout_probability": 0.09},
                "stockout_by_sku": {"sku_A": 0.09, "sku_B": 0.01},
                "baseline_stockout_by_sku": {"sku_A": 0.09, "sku_B": 0.01},
            },
        )
        assert run_gate(sim=sim).allowed is True

    def test_missing_baseline_diagnostic_fails_closed(self, run_gate, make_sim):
        """No baseline for a SKU means baseline 0.0 — the plain PRD 16.3 rule."""
        sim = make_sim(
            stockout_probability=0.55,
            constraint_results={"stockout_by_sku": {"sku_A": 0.55}},
        )
        _assert_single_failure(
            run_gate(sim=sim), STOCKOUT_RISK_LIMIT, limit=0.10, observed=0.55
        )

    def test_improving_the_incident_sku_passes_even_far_above_the_ceiling(
        self, run_gate, make_sim
    ):
        """The weekly_autopilot trace case: baseline 0.998 is already far past the
        0.10 ceiling, so an absolute post-action ceiling is unsatisfiable — no
        demand-side plan can ever reach 0.10. A plan that strictly improves the
        incident's SKU (0.998 -> 0.986) must stay selectable (PRD 14.1 feasibility).
        """
        sim = make_sim(
            stockout_probability=0.986,
            constraint_results={
                "baseline": {"stockout_probability": 0.998},
                "stockout_by_sku": {"sku_A": 0.986},
                "baseline_stockout_by_sku": {"sku_A": 0.998},
            },
        )
        assert run_gate(sim=sim, strict_improvement_skus={"sku_A"}).allowed is True

    def test_incident_sku_not_improved_blocks_and_reports_baseline_and_post(
        self, run_gate, make_sim
    ):
        """0.998 -> 0.998 mitigates nothing; the failure entry must expose both
        the simulated baseline and the post value so a trace reader can see the
        verdict was relative, not the absolute ceiling."""
        sim = make_sim(
            stockout_probability=0.998,
            constraint_results={
                "baseline": {"stockout_probability": 0.998},
                "stockout_by_sku": {"sku_A": 0.998},
                "baseline_stockout_by_sku": {"sku_A": 0.998},
            },
        )
        result = run_gate(sim=sim, strict_improvement_skus={"sku_A"})
        _assert_single_failure(result, STOCKOUT_RISK_LIMIT, limit=0.10, observed=0.998)
        entry = result.evaluated_values[STOCKOUT_RISK_LIMIT]
        assert entry["baseline"] == 0.998
        assert entry["post"] == 0.998

    def test_within_ceiling_baseline_keeps_the_absolute_ceiling(self, run_gate, make_sim):
        """A healthy baseline (0.05) leaves no carve-out: driving the SKU to 0.20
        breaches the absolute 0.10 ceiling regardless of any noise tolerance."""
        sim = make_sim(
            stockout_probability=0.20,
            constraint_results={
                "baseline": {"stockout_probability": 0.05},
                "stockout_by_sku": {"sku_A": 0.20},
                "baseline_stockout_by_sku": {"sku_A": 0.05},
            },
        )
        result = run_gate(sim=sim)
        _assert_single_failure(result, STOCKOUT_RISK_LIMIT, limit=0.10, observed=0.20)
        entry = result.evaluated_values[STOCKOUT_RISK_LIMIT]
        assert entry["baseline"] == 0.05
        assert entry["post"] == 0.20

    def test_noise_tolerance_never_stretches_the_absolute_ceiling(self, run_gate, make_sim):
        """The Monte-Carlo noise tolerance belongs to the worsening comparison of an
        already-breaching SKU only; a within-ceiling baseline (0.095) never lets a
        post value clear the ceiling by hiding inside baseline + tolerance."""
        sim = make_sim(
            stockout_probability=0.104,
            constraint_results={
                "baseline": {"stockout_probability": 0.095},
                "stockout_by_sku": {"sku_A": 0.104},
                "baseline_stockout_by_sku": {"sku_A": 0.095},
            },
        )
        _assert_single_failure(
            run_gate(sim=sim), STOCKOUT_RISK_LIMIT, limit=0.10, observed=0.104
        )

    def test_scalar_fallback_reports_baseline_and_post(self, run_gate, make_sim):
        """Hand-built sims without per-SKU diagnostics still expose both values."""
        result = run_gate(sim=make_sim(stockout_probability=0.1001))
        entry = result.evaluated_values[STOCKOUT_RISK_LIMIT]
        assert entry["baseline"] == 0.0
        assert entry["post"] == 0.1001

    def test_no_action_plan_is_never_rejected_for_standing_risk(
        self, run_gate, make_sim, make_plan
    ):
        """A plan with no steps takes no action, so there is no post-action state."""
        sim = make_sim(
            stockout_probability=0.78,
            constraint_results={
                "baseline": {"stockout_probability": 0.78},
                "stockout_by_sku": {"sku_A": 0.78},
                "baseline_stockout_by_sku": {"sku_A": 0.78},
            },
        )
        assert run_gate(plan=make_plan([]), sim=sim).allowed is True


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
