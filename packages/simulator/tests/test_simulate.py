"""simulate_plan contract tests: composition, determinism, margin/stockout recomputation."""

from margvia_domain.summaries import SkuStock
from margvia_forecasting import gross_margin_pct, stockout_probability
from margvia_sim import simulate_plan
from pytest import approx

BASE_REVENUE = 2002.0
BASE_COGS = 805.0

THREE_STEPS = [
    ("update_product_price", {"sku": "sku_a", "new_price": 16.0}),
    ("update_product_discount", {"sku": "sku_b", "discount_pct": 0.10}),
    ("set_featured_product", {"product_id": "prod_a"}),
]

# Hand-computed sequential composition of THREE_STEPS over the fixture economy:
# step 1: sku_a demand 10 x (16/20)^-2 = 15.625/day at price 16.
# step 2: sku_b effective 10 -> 9; demand 5 x (0.9)^-2 x 1.10 = 6.7901234.../day.
# step 3: sku_a demand 15.625 x 1.25 hero = 19.53125/day (applies AFTER the price cut).
SKU_A_DEMAND = 10.0 * (16.0 / 20.0) ** -2 * 1.25
SKU_B_DEMAND = 5.0 * (0.9**-2) * 1.10
POST_REVENUE = (SKU_A_DEMAND * 16.0 + SKU_B_DEMAND * 9.0 + 3.0 * 12.0) * 7.0
POST_COGS = (SKU_A_DEMAND * 8.0 + SKU_B_DEMAND * 4.0 + 3.0 * 5.0) * 7.0


def test_three_step_composition_is_sequential(run_sim):
    result = run_sim(THREE_STEPS)
    assert result.expected_incremental_revenue == approx(POST_REVENUE - BASE_REVENUE)
    assert result.expected_gross_margin_pct == approx((POST_REVENUE - POST_COGS) / POST_REVENUE)
    # weakest link: min(pricing 0.75, pricing 0.75, merchandising 0.65).
    assert result.confidence == approx(0.65)
    assert result.expected_marketing_spend == 0.0
    assert result.constraint_results["horizon_days"] == 7


def test_margin_recomputed_with_forecasting_formula(run_sim):
    result = run_sim(THREE_STEPS)
    assert result.expected_gross_margin_pct == approx(gross_margin_pct(POST_REVENUE, POST_COGS))


def test_stockout_recomputed_with_monte_carlo_when_inventory_relevant(run_sim):
    # Campaign on sku_a lifts its demand from 10 to 14/day; sorted SKU index of sku_a is 0,
    # so its Monte Carlo sub-seed is exactly the plan seed.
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
        ],
        seed=42,
    )
    post_demand = 10.0 + 200.0 * 0.02
    expected = stockout_probability([post_demand] * 7, 100, 10, seed=42, draws=500)
    assert result.stockout_probability == approx(expected)
    baseline = stockout_probability([10.0] * 7, 100, 10, seed=42, draws=500)
    assert result.constraint_results["baseline"]["stockout_probability"] == approx(baseline)
    assert result.stockout_probability > baseline


def test_no_action_plan_is_pure_baseline(run_sim):
    result = run_sim([])
    assert result.expected_incremental_revenue == approx(0.0)
    assert result.expected_marketing_spend == 0.0
    assert result.expected_downside == 0.0
    assert result.confidence == approx(0.95)
    assert result.risk_adjusted_score == 0.0
    diag = result.constraint_results
    assert result.stockout_probability == approx(diag["baseline"]["stockout_probability"])
    assert result.expected_gross_margin_pct == approx((BASE_REVENUE - BASE_COGS) / BASE_REVENUE)


def test_risk_adjusted_score_left_to_ranking(run_sim):
    assert run_sim(THREE_STEPS).risk_adjusted_score == 0.0


def test_determinism_under_same_seed(run_sim):
    first = run_sim(THREE_STEPS, seed=7)
    second = run_sim(THREE_STEPS, seed=7)
    assert first.model_dump(mode="json") == second.model_dump(mode="json")


def test_seed_only_affects_monte_carlo_outputs(run_sim):
    first = run_sim(THREE_STEPS, seed=1)
    second = run_sim(THREE_STEPS, seed=99)
    assert first.expected_incremental_revenue == second.expected_incremental_revenue
    assert first.expected_gross_margin_pct == second.expected_gross_margin_pct
    assert first.expected_marketing_spend == second.expected_marketing_spend
    assert first.expected_downside == second.expected_downside
    assert first.confidence == second.confidence


def test_snapshot_is_never_mutated(snapshot, goal, config, make_plan):
    before = snapshot.model_dump(mode="json")
    simulate_plan(make_plan(THREE_STEPS), snapshot, goal, config, seed=42)
    assert snapshot.model_dump(mode="json") == before


def test_constraint_results_carry_explainability_diagnostics(run_sim):
    result = run_sim(THREE_STEPS)
    diag = result.constraint_results
    assert set(diag["stockout_by_sku"]) == {"sku_a", "sku_b", "sku_c"}
    assert diag["baseline"]["revenue"] == approx(BASE_REVENUE)
    assert diag["post"]["revenue"] == approx(POST_REVENUE)
    assert diag["pessimism_factor"] == 0.25
    assert isinstance(diag["notes"], list)


def test_a_product_nobody_buys_cannot_pin_the_store_wide_stockout_risk(run_sim, snapshot):
    """An archived SKU at zero stock must not block every plan the agent proposes.

    The store-wide figure policy rule STOCKOUT_RISK_LIMIT reads is a MAX over
    SKUs. A product with no forecast demand sitting at zero stock is below its
    safety buffer on day zero, which the Monte Carlo reports as certainty —
    correctly, since that function answers "is this below the buffer". As a
    stockout probability it is wrong: there is no demand to fail to serve. And
    because the aggregate is a MAX, one such product pins the store-wide figure
    at 1.0 permanently and no plan can ever pass the gate.

    Found against a connected Shopify store, which is the only place it could
    be: the seeded catalog has velocity on every SKU, while a real catalog
    carries archived products and discontinued lines.
    """
    stock = dict(snapshot.stock)
    stock["sku_archived"] = SkuStock(on_hand=0, reserved=0, available=0, safety_stock=5)
    with_an_archived_product = snapshot.model_copy(update={"stock": stock})

    result = run_sim([], sim_snapshot=with_an_archived_product)

    assert result.constraint_results["stockout_by_sku"]["sku_archived"] == 0.0
    assert result.stockout_probability < 1.0
