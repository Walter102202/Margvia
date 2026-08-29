"""update_product_status effect model: demand goes to zero, and comes back."""

import pytest
from margvia_domain.summaries import SkuStock


@pytest.fixture
def risky_snapshot(snapshot):
    """sku_a with only 40 available against 70 units of horizon demand."""
    stock = dict(snapshot.stock)
    stock["sku_a"] = SkuStock(on_hand=50, reserved=10, available=40, safety_stock=10)
    return snapshot.model_copy(update={"stock": stock})


def sku_a_stockout(result, which: str) -> float:
    key = "stockout_by_sku" if which == "post" else "baseline_stockout_by_sku"
    return result.constraint_results[key]["sku_a"]


def test_off_sale_removes_the_stockout_risk_and_the_revenue_with_it(run_sim, risky_snapshot):
    result = run_sim(
        [("update_product_status", {"sku": "sku_a", "active": False})],
        sim_snapshot=risky_snapshot,
    )
    assert sku_a_stockout(result, "baseline") > 0.9
    assert sku_a_stockout(result, "post") == 0.0
    # The honest cost of the concession: sku_a's whole horizon revenue
    # (10/day x $20 x 7 days) is forfeited, not redirected to a substitute.
    assert result.expected_incremental_revenue == pytest.approx(-1400.0)


def test_off_sale_leaves_the_other_skus_alone(run_sim, risky_snapshot):
    result = run_sim(
        [("update_product_status", {"sku": "sku_a", "active": False})],
        sim_snapshot=risky_snapshot,
    )
    for sku in ("sku_b", "sku_c"):
        assert result.constraint_results["stockout_by_sku"][sku] == pytest.approx(
            result.constraint_results["baseline_stockout_by_sku"][sku]
        )


def test_putting_it_back_on_sale_restores_what_the_same_plan_removed(run_sim, risky_snapshot):
    result = run_sim(
        [
            ("update_product_status", {"sku": "sku_a", "active": False}),
            ("update_product_status", {"sku": "sku_a", "active": True}),
        ],
        sim_snapshot=risky_snapshot,
    )
    assert result.expected_incremental_revenue == pytest.approx(0.0)
    assert sku_a_stockout(result, "post") == pytest.approx(sku_a_stockout(result, "baseline"))


def test_a_sku_nobody_paused_has_no_demand_to_release(run_sim, risky_snapshot):
    """The baseline velocity of a listed SKU already prices it as on sale."""
    result = run_sim(
        [("update_product_status", {"sku": "sku_a", "active": True})],
        sim_snapshot=risky_snapshot,
    )
    assert result.expected_incremental_revenue == pytest.approx(0.0)
    assert any("was not taken off sale" in note for note in result.constraint_results["notes"])


def test_unknown_sku_or_invalid_flag_notes_and_has_no_effect(run_sim, risky_snapshot):
    for params in (
        {"sku": "sku_zz", "active": False},
        {"sku": "sku_a", "active": "false"},
        {"sku": "sku_a"},
    ):
        result = run_sim([("update_product_status", params)], sim_snapshot=risky_snapshot)
        assert sku_a_stockout(result, "post") == sku_a_stockout(result, "baseline"), params
        assert result.constraint_results["notes"], params


def test_confidence_uses_the_merchandising_family(run_sim, risky_snapshot):
    result = run_sim(
        [("update_product_status", {"sku": "sku_a", "active": False})],
        sim_snapshot=risky_snapshot,
    )
    assert result.confidence == pytest.approx(0.65)


def test_a_product_nobody_buys_cannot_pin_the_store_wide_risk(run_sim, snapshot):
    """An archived SKU at zero stock must not block every plan the agent proposes.

    The store-wide figure policy rule STOCKOUT_RISK_LIMIT reads is a MAX over
    SKUs. A product with no forecast demand sitting at zero stock is below its
    safety buffer on day zero, which the Monte Carlo reports as certainty — so
    without this it alone pins the store-wide probability at 1.0 and no plan
    can ever pass the gate. Found against a connected Shopify store whose
    archived demo products left the agent permanently unable to act.
    """
    stock = dict(snapshot.stock)
    stock["sku_archived"] = SkuStock(on_hand=0, reserved=0, available=0, safety_stock=5)
    without_demand = snapshot.model_copy(update={"stock": stock})

    result = run_sim([], sim_snapshot=without_demand)

    assert result.constraint_results["stockout_by_sku"]["sku_archived"] == 0.0
    assert result.stockout_probability < 1.0
