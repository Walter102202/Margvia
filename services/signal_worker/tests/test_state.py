"""Hand-computed aggregate tests for margvia_signals.state (pure computation)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from margvia_signals.state import (
    SourceDocs,
    build_affinity_pairs,
    build_off_sale_skus,
    build_sku_prices,
    build_sku_unit_costs,
    compute_snapshot,
    realized_net_revenue,
)

from .conftest import (
    NOW,
    STORE_ID,
    campaign_doc,
    checkout_doc,
    inventory_doc,
    line,
    order_doc,
    product_doc,
    session_doc,
)


def full_source() -> SourceDocs:
    """One deterministic fixture with every aggregate hand-computable.

    Orders (NOW is Tuesday 2026-08-25 12:00 UTC):
    - ord_in_1  at NOW-1d : 2 x sku_a @ $50 (cost $30), $5 line discount  -> net 95, cogs 60
    - ord_in_2  at NOW-6d : 1 x sku_b @ $20 (cost $8)                     -> net 20, cogs  8
    - ord_old   at NOW-8d : 1 x sku_a + 1 x sku_b (outside 7d window)
    - ord_wkday at Tue Aug 18 09:00 (same weekday, before the velocity
      window start at Aug 18 12:00): 8 x sku_a
    - ord_cancel at NOW-2d: cancelled, must never count
    """
    return SourceDocs(
        products=[
            product_doc("sku_a", price=50.0, unit_cost=30.0),
            product_doc("sku_b", price=20.0, unit_cost=8.0, discount_pct=0.10),
        ],
        inventory=[
            inventory_doc(
                "sku_a",
                on_hand=30,
                reserved=5,
                safety_stock=4,
                stocked_at=NOW - timedelta(days=40),
                inbound=[{"eta": (NOW + timedelta(days=3)).date(), "quantity": 10}],
            ),
        ],
        orders=[
            order_doc(
                [line("sku_a", 2, 50.0, 30.0, item_discount=5.0)],
                occurred_at=NOW - timedelta(days=1),
                order_id="ord_in_1",
            ),
            order_doc(
                [line("sku_b", 1, 20.0, 8.0)],
                occurred_at=NOW - timedelta(days=6),
                order_id="ord_in_2",
            ),
            order_doc(
                [line("sku_a", 1, 50.0, 30.0), line("sku_b", 1, 20.0, 8.0)],
                occurred_at=NOW - timedelta(days=8),
                order_id="ord_old",
            ),
            order_doc(
                [line("sku_a", 8, 50.0, 30.0)],
                occurred_at=NOW - timedelta(days=7, hours=3),
                order_id="ord_wkday",
            ),
            order_doc(
                [line("sku_a", 100, 50.0, 30.0)],
                occurred_at=NOW - timedelta(days=2),
                status="cancelled",
                order_id="ord_cancel",
            ),
        ],
        sessions=(
            [session_doc(started_at=NOW - timedelta(hours=2), converted=i < 2) for i in range(5)]
            + [session_doc(started_at=NOW - timedelta(days=3), converted=i < 4) for i in range(20)]
        ),
        checkouts=(
            [checkout_doc(started_at=NOW - timedelta(hours=3), status="completed") for _ in range(2)]
            + [
                checkout_doc(
                    started_at=NOW - timedelta(hours=3),
                    status="abandoned",
                    abandon_reason="shipping_cost",
                ),
                checkout_doc(
                    started_at=NOW - timedelta(hours=3),
                    status="abandoned",
                    abandon_reason="payment_failed",
                ),
            ]
            + [
                checkout_doc(
                    started_at=NOW - timedelta(days=3),
                    status="completed" if i < 8 else "abandoned",
                    abandon_reason=None if i < 8 else "price_concern",
                )
                for i in range(10)
            ]
        ),
        campaigns=[
            campaign_doc(
                "cmp_active",
                status="active",
                spend=40.0,
                attributable_revenue=200.0,
                recipients=100,
                conversions=5,
                started_at=NOW - timedelta(hours=10),
            ),
            campaign_doc("cmp_paused", status="paused", spend=25.0),
        ],
    )


def snap(source: SourceDocs, state_version: int = 1, *, inventory_authority="simulated"):
    return compute_snapshot(
        source,
        store_id=STORE_ID,
        state_version=state_version,
        now=NOW,
        inventory_authority=inventory_authority,
    )


def test_rolling_revenue_cogs_margin_hand_computed():
    snapshot = snap(full_source())
    # net = (2*50 - 5) + (1*20) = 115 ; cogs = 2*30 + 8 = 68 ; margin = 47/115
    assert snapshot.rolling_7d_net_revenue == pytest.approx(115.0)
    assert snapshot.rolling_7d_cogs == pytest.approx(68.0)
    assert snapshot.rolling_7d_gross_margin_pct == pytest.approx(47 / 115)
    assert snapshot.extras["orders_in_revenue_window"] == 2


def test_cancelled_and_out_of_window_orders_excluded():
    source = full_source()
    snapshot = snap(source)
    # ord_cancel (100 units, in window) and ord_old (outside window) never count.
    assert snapshot.rolling_7d_net_revenue == pytest.approx(115.0)


def test_margin_is_none_without_revenue():
    snapshot = snap(SourceDocs())
    assert snapshot.rolling_7d_net_revenue == 0.0
    assert snapshot.rolling_7d_gross_margin_pct is None
    assert snapshot.projected_weekly_revenue == 0.0


def test_recent_velocity_hand_computed():
    snapshot = snap(full_source())
    # 7-day units: sku_a = 2 (ord_in_1 only; weekday order sits before the window start).
    assert snapshot.sku_velocity["sku_a"].recent_daily_velocity == pytest.approx(2 / 7)
    assert snapshot.sku_velocity["sku_b"].recent_daily_velocity == pytest.approx(1 / 7)


def test_same_weekday_baseline_and_blend():
    snapshot = snap(full_source())
    velocity = snapshot.sku_velocity["sku_a"]
    # 8 same-weekday dates in the previous 60 days; only Tue Aug 18 sold 8 units.
    assert velocity.same_weekday_baseline == pytest.approx(8 / 8)
    # PRD section 11 blend: 0.70 x recent + 0.30 x baseline.
    assert velocity.adjusted_daily_forecast == pytest.approx(0.7 * (2 / 7) + 0.3 * 1.0)
    assert snapshot.sku_velocity["sku_b"].same_weekday_baseline == 0.0


def test_conversion_window_vs_baseline():
    snapshot = snap(full_source())
    conversion = snapshot.conversion
    assert conversion.sessions == 5
    assert conversion.orders == 2
    assert conversion.conversion_rate == pytest.approx(0.4)
    assert conversion.baseline_conversion_rate == pytest.approx(4 / 20)


def test_conversion_rates_none_when_no_sessions():
    snapshot = snap(SourceDocs())
    assert snapshot.conversion.sessions == 0
    assert snapshot.conversion.conversion_rate is None
    assert snapshot.conversion.baseline_conversion_rate is None


def test_checkout_window_and_abandon_reason_shares():
    snapshot = snap(full_source())
    checkout = snapshot.checkout
    assert checkout.started == 4
    assert checkout.completed == 2
    assert checkout.completion_rate == pytest.approx(0.5)
    assert checkout.baseline_completion_rate == pytest.approx(0.8)
    # Abandon reasons only from the current window (price_concern is baseline-window).
    assert checkout.abandon_reasons == {"payment_failed": 1, "shipping_cost": 1}


def test_campaign_metrics_hand_computed():
    snapshot = snap(full_source())
    assert set(snapshot.campaigns) == {"cmp_active"}  # paused campaigns excluded
    campaign = snapshot.campaigns["cmp_active"]
    assert campaign.hours_active == pytest.approx(10.0)
    assert campaign.conversion_rate == pytest.approx(0.05)
    assert campaign.baseline_conversion_rate == pytest.approx(0.2)
    # incremental profit = 200 x (47/115) - 40 (PRD section 11 formula).
    assert campaign.incremental_profit == pytest.approx(200 * (47 / 115) - 40)
    # Marketing spend counts every campaign, active or paused.
    assert snapshot.marketing_spend_total == pytest.approx(65.0)


def test_inventory_positions_and_age():
    snapshot = snap(full_source())
    stock = snapshot.stock["sku_a"]
    assert stock.on_hand == 30
    assert stock.reserved == 5
    assert stock.available == 25
    assert stock.safety_stock == 4
    assert stock.age_days == 40
    assert len(stock.inbound) == 1
    assert stock.inbound[0].quantity == 10


def test_matured_inbound_folds_into_available_and_leaves_the_view():
    # Two lots: one arrived yesterday (matured), one lands in 3 days (future).
    source = SourceDocs(
        inventory=[
            inventory_doc(
                "sku_a",
                on_hand=30,
                reserved=5,
                safety_stock=4,
                inbound=[
                    {"eta": (NOW - timedelta(days=1)).date(), "quantity": 60},
                    {"eta": (NOW + timedelta(days=3)).date(), "quantity": 10},
                ],
            ),
        ],
    )
    stock = snap(source).stock["sku_a"]
    assert stock.on_hand == 90  # 30 physical + 60 matured
    assert stock.available == 85
    assert [lot.quantity for lot in stock.inbound] == [10]  # only the future lot


def test_inbound_maturing_exactly_now_counts_as_arrived():
    source = SourceDocs(
        inventory=[
            inventory_doc(
                "sku_a",
                on_hand=10,
                inbound=[{"eta": NOW.date(), "quantity": 5}],
            ),
        ],
    )
    stock = snap(source).stock["sku_a"]
    assert stock.on_hand == 15
    assert stock.inbound == []


def test_shopify_inventory_authority_does_not_credit_local_inbound():
    source = SourceDocs(
        inventory=[
            inventory_doc(
                "sku_a",
                on_hand=10,
                reserved=2,
                inbound=[{"eta": NOW.date(), "quantity": 50}],
            ),
        ],
    )

    stock = snap(source, inventory_authority="shopify").stock["sku_a"]

    assert stock.on_hand == 10
    assert stock.available == 8
    assert stock.inbound == []


def test_projected_weekly_revenue_hand_computed():
    snapshot = snap(full_source())
    # PWR = adjusted_a x 7 x 50 + adjusted_b x 7 x (20 x 0.9)
    adjusted_a = 0.7 * (2 / 7) + 0.3
    adjusted_b = 0.7 * (1 / 7)
    expected = adjusted_a * 7 * 50.0 + adjusted_b * 7 * 18.0
    assert snapshot.projected_weekly_revenue == pytest.approx(expected, abs=0.01)


def test_affinity_pairs_hand_computed():
    pairs = build_affinity_pairs(full_source(), NOW)
    # Baskets in the 60d window: {a}, {b}, {a,b}, {a} (cancelled order excluded) -> total 4.
    by_key = {(pair.sku_a, pair.sku_b): pair for pair in pairs}
    assert set(by_key) == {("sku_a", "sku_b"), ("sku_b", "sku_a")}
    forward = by_key[("sku_a", "sku_b")]
    assert forward.orders_with_a == 3
    assert forward.orders_with_b == 2
    assert forward.orders_with_both == 1
    assert forward.total_orders == 4
    backward = by_key[("sku_b", "sku_a")]
    assert (backward.orders_with_a, backward.orders_with_b) == (2, 3)


def test_sku_prices_and_costs_from_products():
    source = full_source()
    assert build_sku_prices(source) == {"sku_a": 50.0, "sku_b": pytest.approx(18.0)}
    assert build_sku_unit_costs(source) == {"sku_a": 30.0, "sku_b": 8.0}


def test_snapshot_identity_fields():
    snapshot = snap(full_source(), state_version=42)
    assert snapshot.snapshot_id.startswith("snap_")
    assert snapshot.state_version == 42
    assert snapshot.store_id == STORE_ID
    assert snapshot.as_of == NOW
    assert snapshot.extras["windows"]["weekday_occurrences"] == 8


def test_realized_net_revenue_window():
    source = full_source()
    # Since NOW-2d only ord_in_1 (net 95) falls in the window.
    assert realized_net_revenue(source, NOW - timedelta(days=2), NOW) == pytest.approx(95.0)
    # Full 10 days: 95 + 20 + (50 + 20 - 0) + 8*50 = 585.
    assert realized_net_revenue(source, NOW - timedelta(days=10), NOW) == pytest.approx(585.0)


def test_off_sale_skus_from_products():
    """The detectors are told which products are off sale, so a paused product
    is never read as a stockout or an overstock candidate; a product without
    the flag counts as on sale."""
    source = SourceDocs(
        products=[
            product_doc("sku_a", price=50.0, unit_cost=30.0),
            {**product_doc("sku_b", price=20.0, unit_cost=8.0), "active": False},
            {"product_id": "p_no_sku", "price": 1.0, "active": False},
        ]
    )
    assert build_off_sale_skus(source) == frozenset({"sku_b"})
