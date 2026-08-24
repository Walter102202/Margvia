"""request_restock effect model: supply-side only, arrival-day crediting."""

from datetime import timedelta

import pytest
from margvia_domain.entities import InboundLot
from margvia_domain.summaries import SkuStock

from .conftest import AS_OF


@pytest.fixture
def risky_snapshot(snapshot):
    """sku_a with only 40 available against 70 units of horizon demand."""
    stock = dict(snapshot.stock)
    stock["sku_a"] = SkuStock(on_hand=50, reserved=10, available=40, safety_stock=10)
    return snapshot.model_copy(update={"stock": stock})


def sku_a_stockout(result, which: str) -> float:
    key = "stockout_by_sku" if which == "post" else "baseline_stockout_by_sku"
    return result.constraint_results[key]["sku_a"]


def test_restock_lowers_stockout_probability(run_sim, risky_snapshot):
    result = run_sim(
        [("request_restock", {"sku": "sku_a", "units": 60, "lead_time_days": 2.0})],
        sim_snapshot=risky_snapshot,
    )
    baseline = sku_a_stockout(result, "baseline")
    post = sku_a_stockout(result, "post")
    assert baseline > 0.9  # 70 units of demand against 30 usable
    assert post < 0.2  # only the 2-day pre-arrival window remains at risk
    # Supply-side only: the offer is untouched, so revenue does not move.
    assert result.expected_incremental_revenue == pytest.approx(0.0)


def test_restock_keeps_pre_arrival_exposure(run_sim, risky_snapshot):
    late = run_sim(
        [("request_restock", {"sku": "sku_a", "units": 60, "lead_time_days": 5.0})],
        sim_snapshot=risky_snapshot,
    )
    early = run_sim(
        [("request_restock", {"sku": "sku_a", "units": 60, "lead_time_days": 1.0})],
        sim_snapshot=risky_snapshot,
    )
    # A later arrival leaves a longer exposure window, so it can only be riskier.
    assert sku_a_stockout(late, "post") > sku_a_stockout(early, "post")


def test_restock_arriving_after_the_horizon_is_a_noted_no_op(run_sim, risky_snapshot):
    result = run_sim(
        [("request_restock", {"sku": "sku_a", "units": 60, "lead_time_days": 7.0})],
        sim_snapshot=risky_snapshot,
    )
    assert sku_a_stockout(result, "post") == sku_a_stockout(result, "baseline")
    assert any("after the" in note for note in result.constraint_results["notes"])


def test_restock_unknown_sku_or_invalid_params_note_and_no_effect(run_sim, risky_snapshot):
    for params in (
        {"sku": "sku_zz", "units": 60, "lead_time_days": 2.0},
        {"sku": "sku_a", "units": 0, "lead_time_days": 2.0},
        {"sku": "sku_a", "units": 60.5, "lead_time_days": 2.0},
        {"sku": "sku_a", "units": 60, "lead_time_days": -1},
    ):
        result = run_sim([("request_restock", params)], sim_snapshot=risky_snapshot)
        assert sku_a_stockout(result, "post") == sku_a_stockout(result, "baseline"), params
        assert result.constraint_results["notes"], params


def test_restock_confidence_uses_the_inventory_family(run_sim, risky_snapshot):
    result = run_sim(
        [("request_restock", {"sku": "sku_a", "units": 60, "lead_time_days": 2.0})],
        sim_snapshot=risky_snapshot,
    )
    assert result.confidence == pytest.approx(0.80)


def test_snapshot_inbound_lots_credit_the_baseline(run_sim, risky_snapshot):
    without = run_sim([], sim_snapshot=risky_snapshot)
    stock = dict(risky_snapshot.stock)
    stock["sku_a"] = risky_snapshot.stock["sku_a"].model_copy(
        update={
            "inbound": [InboundLot(eta=(AS_OF + timedelta(days=2)).date(), quantity=60)]
        }
    )
    with_lot = run_sim(
        [], sim_snapshot=risky_snapshot.model_copy(update={"stock": stock})
    )
    assert sku_a_stockout(with_lot, "baseline") < sku_a_stockout(without, "baseline")


def test_revenue_credits_a_lot_only_from_its_arrival_day(run_sim, risky_snapshot, config):
    """A late delivery cannot serve the demand that already went unmet.

    The horizon-wide ceiling (available + everything arriving within the
    horizon) priced a lot landing on the last day exactly like one landing
    today, so the ranking both overstated a restock's revenue and saw no reason
    to prefer a short lead time over a long one.
    """
    capped = config.model_copy(update={"inventory_capped_revenue": True})

    def revenue(lead_time_days: int) -> float:
        result = run_sim(
            [("request_restock", {"sku": "sku_a", "units": 60, "lead_time_days": lead_time_days})],
            sim_snapshot=risky_snapshot,
            sim_config=capped,
        )
        return result.expected_incremental_revenue

    early, late = revenue(1), revenue(6)

    assert early > late > 0.0
