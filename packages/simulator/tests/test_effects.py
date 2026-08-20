"""Per-tool effect direction and magnitude, hand-computed against the fixture economy.

Baseline (see ``conftest``): horizon 7 days, revenue 2002, COGS 805, margin 1197/2002.
All elasticities are -2.0 so demand factors are exact powers of the price ratio.
"""

from margvia_domain.plan import PlanStep
from margvia_sim import SimulationConfig, apply_step, build_state
from pytest import approx

BASE_REVENUE = 2002.0
BASE_COGS = 805.0

# --- pricing --------------------------------------------------------------------------------------


def test_price_increase_cuts_demand_but_lifts_margin(run_sim):
    # factor = (25/20)^-2 = 0.64 -> demand 6.4/day; revenue delta = (6.4x25 - 200) x 7 = -280.
    result = run_sim([("update_product_price", {"sku": "sku_a", "new_price": 25.0})])
    assert result.expected_incremental_revenue == approx(-280.0)
    # post margin: rev 1722, cogs 805 - 3.6x8x7 = 603.4 -> (1722-603.4)/1722.
    assert result.expected_gross_margin_pct == approx((1722.0 - 603.4) / 1722.0)
    assert result.expected_gross_margin_pct > (BASE_REVENUE - BASE_COGS) / BASE_REVENUE
    # downside: gross profit effect = -280 - (-201.6) = -78.4 (loss taken in full).
    assert result.expected_downside == approx(78.4)
    assert result.expected_marketing_spend == 0.0
    assert result.confidence == approx(0.75)
    # less demand -> lower stockout risk.
    diag = result.constraint_results
    assert diag["post"]["stockout_probability"] <= diag["baseline"]["stockout_probability"]


def test_price_cut_raises_demand_and_revenue_but_dents_margin(run_sim):
    # factor = (16/20)^-2 = 1.5625 -> demand 15.625/day; delta = (15.625x16 - 200) x 7 = +350.
    result = run_sim([("update_product_price", {"sku": "sku_a", "new_price": 16.0})])
    assert result.expected_incremental_revenue == approx(350.0)
    # post: rev 2352, cogs 805 + 5.625x8x7 = 1120.
    assert result.expected_gross_margin_pct == approx((2352.0 - 1120.0) / 2352.0)
    assert result.expected_gross_margin_pct < (BASE_REVENUE - BASE_COGS) / BASE_REVENUE
    # positive profit effect (350 - 315 = 35), no fixed costs -> no downside.
    assert result.expected_downside == 0.0
    # more demand -> higher stockout risk.
    diag = result.constraint_results
    assert diag["post"]["stockout_probability"] > diag["baseline"]["stockout_probability"]


def test_price_change_on_unknown_sku_is_a_noted_noop(run_sim):
    result = run_sim([("update_product_price", {"sku": "sku_zzz", "new_price": 25.0})])
    assert result.expected_incremental_revenue == approx(0.0)
    assert any("unknown sku" in note for note in result.constraint_results["notes"])


def test_price_change_with_invalid_price_is_a_noted_noop(run_sim):
    result = run_sim([("update_product_price", {"sku": "sku_a", "new_price": -5.0})])
    assert result.expected_incremental_revenue == approx(0.0)
    assert any("invalid new_price" in note for note in result.constraint_results["notes"])


def test_discount_deepening_lifts_demand_and_dents_margin(run_sim):
    # effective 20 -> 18; factor = (0.9)^-2 x 1.10 visibility = 1.358024...;
    # demand 13.580246...; revenue delta = (13.580246 x 18 - 200) x 7.
    result = run_sim([("update_product_discount", {"sku": "sku_a", "discount_pct": 0.10})])
    demand = 10.0 * (0.9**-2) * 1.10
    assert result.expected_incremental_revenue == approx((demand * 18.0 - 200.0) * 7.0)
    post_revenue = BASE_REVENUE + (demand * 18.0 - 200.0) * 7.0
    post_cogs = BASE_COGS + (demand - 10.0) * 8.0 * 7.0
    assert result.expected_gross_margin_pct == approx((post_revenue - post_cogs) / post_revenue)
    assert result.expected_gross_margin_pct < (BASE_REVENUE - BASE_COGS) / BASE_REVENUE
    assert result.confidence == approx(0.75)


def test_discount_removal_raises_effective_price_and_cuts_demand(run_sim, config):
    # sku_a starts at 10% discount (effective 18); removing it -> factor (20/18)^-2 = 0.81,
    # no visibility uplift -> demand 8.1/day; delta = (8.1x20 - 10x18) x 7 = -126.
    discounted = config.model_copy(deep=True)
    discounted.sku_economics["sku_a"].discount_pct = 0.10
    result = run_sim(
        [("update_product_discount", {"sku": "sku_a", "discount_pct": 0.0})],
        sim_config=discounted,
    )
    assert result.expected_incremental_revenue == approx(-126.0)


# --- bundling -------------------------------------------------------------------------------------


def test_create_bundle_attach_rate_effect(run_sim):
    # 1.5 units/day @ 27 -> +283.5; cannibalization 0.45/day off each component:
    # -0.45x20x7 = -63 and -0.45x10x7 = -31.5 -> net +189.
    result = run_sim(
        [
            (
                "create_bundle",
                {"product_skus": ["sku_a", "sku_b"], "bundle_price": 27.0, "title": "Duo"},
            )
        ]
    )
    assert result.expected_incremental_revenue == approx(189.0)
    # component inventory draw rises: 9.55 standalone + 1.5 bundle = 11.05 > 10 baseline.
    diag = result.constraint_results
    assert diag["post"]["stockout_probability"] > diag["baseline"]["stockout_probability"]
    assert result.confidence == approx(0.70)


def test_pause_bundle_stops_revenue_and_recaptures_standalone(run_sim, config_with_bundle):
    # bnd_1 sells 2/day @ 27 (-378); components recapture 0.6/day each
    # (+0.6x20x7 +0.6x10x7 = +126) -> net -252.
    result = run_sim(
        [("pause_bundle", {"bundle_id": "bnd_1"})], sim_config=config_with_bundle
    )
    assert result.expected_incremental_revenue == approx(-252.0)
    # sku_a inventory draw falls from 12/day to 10.6/day.
    diag = result.constraint_results
    assert diag["post"]["stockout_probability"] < diag["baseline"]["stockout_probability"]


def test_replace_bundle_product_shifts_component_load(run_sim, config_with_bundle):
    # swap sku_a -> sku_c in an active bundle: +0.6x20x7 (sku_a recaptured)
    # -0.6x12x7 (sku_c cannibalized) = +33.6.
    result = run_sim(
        [
            (
                "replace_bundle_product",
                {"bundle_id": "bnd_1", "old_sku": "sku_a", "new_sku": "sku_c"},
            )
        ],
        sim_config=config_with_bundle,
    )
    assert result.expected_incremental_revenue == approx(33.6)
    stockout = result.constraint_results["stockout_by_sku"]
    baseline = result.constraint_results["baseline_stockout_by_sku"]
    assert stockout["sku_a"] <= baseline["sku_a"]


def test_replace_reactivates_a_paused_bundle(snapshot, config_with_bundle):
    state = build_state(snapshot.model_copy(deep=True), 7, config_with_bundle)
    apply_step(
        state,
        PlanStep(step=1, tool="pause_bundle", parameters={"bundle_id": "bnd_1"}),
        config_with_bundle,
    )
    apply_step(
        state,
        PlanStep(
            step=2,
            tool="replace_bundle_product",
            parameters={"bundle_id": "bnd_1", "old_sku": "sku_a", "new_sku": "sku_c"},
        ),
        config_with_bundle,
    )
    bundle = state.bundles["bnd_1"]
    assert bundle.active is True
    assert bundle.product_skus == ["sku_c", "sku_b"]
    # pause recaptured 0.6 on a and b; reactivation cannibalizes c and b again.
    assert state.skus["sku_a"].demand_per_day == approx(10.6)
    assert state.skus["sku_b"].demand_per_day == approx(5.0)
    assert state.skus["sku_c"].demand_per_day == approx(2.4)


# --- merchandising --------------------------------------------------------------------------------


def test_reorder_storefront_placement_factor_on_sku(run_sim):
    # placement 1.15 -> demand 11.5/day -> +1.5x20x7 = +210.
    result = run_sim([("reorder_storefront", {"featured_ids": ["sku_a"]})])
    assert result.expected_incremental_revenue == approx(210.0)
    assert result.confidence == approx(0.65)


def test_reorder_storefront_placement_factor_on_bundle(run_sim, config_with_bundle):
    # bundle units 2 -> 2.3/day -> +0.3x27x7 = +56.7.
    result = run_sim(
        [("reorder_storefront", {"featured_ids": ["bnd_1"]})], sim_config=config_with_bundle
    )
    assert result.expected_incremental_revenue == approx(56.7)


def test_reorder_storefront_unknown_id_is_noted(run_sim):
    result = run_sim([("reorder_storefront", {"featured_ids": ["nope"]})])
    assert result.expected_incremental_revenue == approx(0.0)
    assert any("unknown" in note for note in result.constraint_results["notes"])


def test_set_featured_product_hero_factor_via_product_id_map(run_sim):
    # prod_a maps to sku_a; hero 1.25 -> demand 12.5/day -> +2.5x20x7 = +350.
    result = run_sim([("set_featured_product", {"product_id": "prod_a"})])
    assert result.expected_incremental_revenue == approx(350.0)
    assert result.confidence == approx(0.65)


# --- merchandising: placement_demand_reallocation -------------------------------------------------


def test_reallocated_hero_promotion_conserves_total_demand(run_sim, config):
    """Flag on, nothing currently featured: the hero uplift is drawn pro-rata.

    sku_a gains 10 x 0.25 = 2.5/day; donors lose it pro-rata by demand:
    sku_b 2.5x5/8 = 1.5625 -> 3.4375, sku_c 2.5x3/8 = 0.9375 -> 2.0625.
    Revenue delta = (2.5x20 - 1.5625x10 - 0.9375x12) x 7 = 161.875.
    """
    realloc = config.model_copy(update={"placement_demand_reallocation": True})
    result = run_sim([("set_featured_product", {"product_id": "prod_a"})], sim_config=realloc)
    assert result.expected_incremental_revenue == approx(161.875)


def test_reallocated_reorder_releases_the_defeatured_skus_uplift(run_sim, config_reallocation):
    """Removing sku_a from the featured list gives its placement uplift back.

    Demote sku_a: releases 10 x (1 - 1/1.15) = 1.304348/day pro-rata to b and c;
    then promoting sku_b draws its own uplift pro-rata from a and c. Final
    demand: sku_a 8.073149, sku_b 6.6875, sku_c 3.239351 — total still 18/day.
    """
    result = run_sim(
        [("reorder_storefront", {"featured_ids": ["sku_b"]})], sim_config=config_reallocation
    )
    assert result.expected_incremental_revenue == approx(-131.528657, abs=1e-4)
    post = result.constraint_results["post"]
    baseline = result.constraint_results["baseline"]
    assert post["revenue"] < baseline["revenue"]  # attention moved to cheaper SKUs


def test_reallocated_hero_swap_moves_the_uplift(run_sim, config):
    """The hero slot MOVES: the outgoing hero releases, the incoming one draws.

    Demote hero sku_a: releases 10 x (1 - 1/1.25) = 2.0/day; promote sku_b.
    Final demand: sku_a 6.936170, sku_b 7.8125, sku_c 3.251330 — total 18/day.
    """
    realloc = config.model_copy(
        update={"placement_demand_reallocation": True, "current_featured_product_id": "prod_a"}
    )
    result = run_sim([("set_featured_product", {"product_id": "sku_b"})], sim_config=realloc)
    assert result.expected_incremental_revenue == approx(-210.949468, abs=1e-4)


def test_reallocated_exposure_reduction_lowers_the_at_risk_skus_stockout(
    run_sim, snapshot, config_reallocation
):
    """PRD 14.1 acceptance: de-featuring the constrained SKU must reduce ITS risk.

    With 75 units (65 after safety stock) against Poisson demand of 10/day x
    7 days, sku_a's baseline stockout is high; featuring the well-stocked
    substitutes instead drains its demand to ~8.07/day (mean 56.5 < 65), so the
    post stockout is strictly below baseline (the pre-reallocation model left
    it exactly equal, which rule 4 of the gate now rejects).
    """
    tight = snapshot.model_copy(deep=True)
    tight.stock["sku_a"].available = 75
    result = run_sim(
        [("reorder_storefront", {"featured_ids": ["sku_b", "sku_c"]})],
        sim_config=config_reallocation,
        sim_snapshot=tight,
    )
    post = result.constraint_results["stockout_by_sku"]["sku_a"]
    baseline = result.constraint_results["baseline_stockout_by_sku"]["sku_a"]
    assert baseline > 0.5
    assert post < baseline


def test_reallocated_reorder_keeping_the_same_list_changes_nothing(run_sim, config_reallocation):
    result = run_sim(
        [("reorder_storefront", {"featured_ids": ["sku_a"]})], sim_config=config_reallocation
    )
    assert result.expected_incremental_revenue == approx(0.0)


def test_reallocated_same_hero_is_a_noop(run_sim, config):
    realloc = config.model_copy(
        update={"placement_demand_reallocation": True, "current_featured_product_id": "prod_a"}
    )
    result = run_sim([("set_featured_product", {"product_id": "prod_a"})], sim_config=realloc)
    assert result.expected_incremental_revenue == approx(0.0)
    assert any("already holds the hero slot" in note for note in result.constraint_results["notes"])


# --- marketing ------------------------------------------------------------------------------------


def test_create_campaign_targeting_sku(run_sim):
    # orders/day = 200 x 0.02 = 4; sku_a channel +4x20x7 = 560; offer 15% -> -4x20x0.15x7 = -84.
    result = run_sim(
        [
            (
                "create_campaign",
                {
                    "segment_id": "seg_1",
                    "product_or_bundle_id": "sku_a",
                    "offer_pct": 0.15,
                    "daily_budget": 20.0,
                },
            )
        ]
    )
    assert result.expected_incremental_revenue == approx(476.0)
    assert result.expected_marketing_spend == approx(140.0)
    # gross profit effect = 476 - 224 = 252; pessimistic = 63; downside = 140 - 63 = 77.
    assert result.expected_downside == approx(77.0)
    assert result.confidence == approx(0.60)
    diag = result.constraint_results
    assert diag["post"]["stockout_probability"] > diag["baseline"]["stockout_probability"]


def test_create_campaign_unresolved_target_uses_fallback_aov(run_sim):
    # 4 orders/day x 45 AOV x 0.85 x 7 = 1071; blended-margin COGS; spend committed.
    result = run_sim(
        [
            (
                "create_campaign",
                {
                    "segment_id": "seg_1",
                    "product_or_bundle_id": "mystery",
                    "offer_pct": 0.15,
                    "daily_budget": 20.0,
                },
            )
        ]
    )
    assert result.expected_incremental_revenue == approx(4.0 * 45.0 * 0.85 * 7.0)
    assert result.expected_marketing_spend == approx(140.0)
    assert any("unresolved" in note for note in result.constraint_results["notes"])


def test_pause_campaign_saves_spend_and_loses_attributed_revenue(run_sim):
    # cmp_1: 70 rev/day and 42 spend/day over 7 days -> -490 revenue, -294 spend.
    result = run_sim([("pause_campaign", {"campaign_id": "cmp_1"})])
    assert result.expected_incremental_revenue == approx(-490.0)
    assert result.expected_marketing_spend == approx(-294.0)
    # savings fully offset the pessimistic revenue loss: downside 0.
    assert result.expected_downside == approx(0.0)


def test_pause_underperforming_campaign_is_never_revenue_positive(
    run_sim, config_incremental_attribution, snapshot_underperforming_campaign
):
    """A campaign converting below the organic baseline forgoes nothing on pause.

    The raw share here is ``1 - 0.03/0.01 = -2.0``; unclamped that fabricated
    ``+2 x 490 = +980`` of horizon revenue out of a pure cost saving.
    """
    result = run_sim(
        [("pause_campaign", {"campaign_id": "cmp_1"})],
        sim_config=config_incremental_attribution,
        sim_snapshot=snapshot_underperforming_campaign,
    )
    assert result.expected_incremental_revenue <= 0.0
    assert result.expected_incremental_revenue == approx(0.0)
    # The pause is still worth doing — through the spend it frees, not invented revenue.
    assert result.expected_marketing_spend == approx(-294.0)


def test_pause_incremental_campaign_forgoes_only_its_incremental_share(
    run_sim, config_incremental_attribution, snapshot_incremental_campaign
):
    # share = 1 - 0.03/0.04 = 0.25 -> 0.25 x 70/day x 7 days = 122.5 forgone.
    result = run_sim(
        [("pause_campaign", {"campaign_id": "cmp_1"})],
        sim_config=config_incremental_attribution,
        sim_snapshot=snapshot_incremental_campaign,
    )
    assert result.expected_incremental_revenue == approx(-122.5)
    assert result.expected_marketing_spend == approx(-294.0)


def test_pause_campaign_twice_is_idempotent(run_sim):
    result = run_sim(
        [
            ("pause_campaign", {"campaign_id": "cmp_1"}),
            ("pause_campaign", {"campaign_id": "cmp_1"}),
        ]
    )
    assert result.expected_incremental_revenue == approx(-490.0)
    assert result.expected_marketing_spend == approx(-294.0)
    assert any("already paused" in note for note in result.constraint_results["notes"])


# --- checkout -------------------------------------------------------------------------------------


def test_lower_free_shipping_threshold_lifts_completion_with_subsidy_cost(run_sim):
    # 75 -> 50: uplift 0.02 x 2.5 = 0.05 -> completion 0.65;
    # extra orders = 10 x (0.65/0.60 - 1) = 0.8333/day -> +262.5 revenue;
    # subsidy = 6 x 0.25 x 10.8333 x 7 = 113.75 (COGS side).
    result = run_sim([("update_free_shipping_threshold", {"threshold": 50.0})])
    assert result.expected_incremental_revenue == approx(262.5)
    assert result.expected_marketing_spend == 0.0
    # margin includes the subsidy: post rev 2264.5, post cogs 805 + 105 + 113.75.
    assert result.expected_gross_margin_pct == approx((2264.5 - 1023.75) / 2264.5)
    # downside = fixed 113.75 - pessimistic 0.25 x (262.5 - 105) = 74.375.
    assert result.expected_downside == approx(74.375)
    assert result.confidence == approx(0.70)


def test_raise_free_shipping_threshold_hurts_completion_without_subsidy(run_sim):
    # 75 -> 100: uplift -0.05 -> completion 0.55; -262.5 revenue; loss taken in full.
    result = run_sim([("update_free_shipping_threshold", {"threshold": 100.0})])
    assert result.expected_incremental_revenue == approx(-262.5)
    assert result.expected_downside == approx(157.5)
    assert result.constraint_results["fixed_costs"] == approx(0.0)


def test_checkout_message_small_completion_uplift(run_sim):
    # +0.01 -> completion 0.61; extra orders = 10 x (0.61/0.60 - 1) -> +52.5 revenue.
    result = run_sim(
        [("update_checkout_message", {"template_id": "tpl_1", "message": "Free returns!"})]
    )
    assert result.expected_incremental_revenue == approx(10.0 * (0.61 / 0.60 - 1.0) * 45.0 * 7.0)
    assert result.expected_downside == approx(0.0)
    assert result.confidence == approx(0.70)


# --- rollback / defaults --------------------------------------------------------------------------


def test_rollback_action_step_has_no_forward_effect(run_sim):
    result = run_sim([("rollback_action", {"action_id": "act_1"})])
    assert result.expected_incremental_revenue == approx(0.0)
    assert any("no forward effect" in note for note in result.constraint_results["notes"])


def test_default_config_is_valid_and_self_contained():
    config = SimulationConfig()
    assert config.pessimism_factor == 0.25
    assert config.confidence_by_family["no_action"] == approx(0.95)
    assert set(config.confidence_by_family) >= {
        "pricing",
        "bundling",
        "merchandising",
        "marketing",
        "checkout",
    }
