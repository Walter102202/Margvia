"""Seed-store data: generator determinism, loader compatibility, config validity,
affinity math (build plan Task 4.1).

Windows are computed exactly as ``margvia_signals.state`` computes them, anchored at
the seed ``ANCHOR``: last-7-days recent velocity, 8-occurrence same-weekday baseline
over the previous 60 days, and the 60-day order-basket affinity window.
"""

from __future__ import annotations

import importlib.util
from collections import Counter
from datetime import datetime, timedelta
from itertools import combinations

from margvia_commerce.domain.scenario_engine import SeedLoader
from margvia_detectors import DetectorConfig
from margvia_domain.business_clock import utc_day_start
from margvia_domain.entities import (
    Campaign,
    Checkout,
    InventoryItem,
    Order,
    Product,
    WebSession,
)
from margvia_forecasting import confidence, forecast_daily_demand, lift, support
from margvia_sim import SimulationConfig

from .conftest import (
    ANCHOR,
    GENERATOR_PATH,
    SEED_DATA_DIR,
    SEED_FILE_NAMES,
    STORE_ID,
    load_seed_file,
)

#: The two documented affinity pairs (generator module docstring) as (A, B) directions.
DOCUMENTED_PAIRS = [
    ("HAIR-SHAMPOO-250", "HAIR-CONDITIONER-250"),
    ("SKIN-CLEANSER-150", "SKIN-TONER-200"),
]


def _load_generator():
    spec = importlib.util.spec_from_file_location("margvia_seed_generate", GENERATOR_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- generator determinism -------------------------------------------------------------------


def test_generator_reruns_are_byte_identical(tmp_path, capsys):
    generator = _load_generator()
    first = tmp_path / "run1"
    second = tmp_path / "run2"
    assert generator.main(["--out", str(first)]) == 0
    assert generator.main(["--out", str(second)]) == 0
    capsys.readouterr()

    names = sorted(path.name for path in first.iterdir())
    assert names == SEED_FILE_NAMES
    for name in names:
        assert (first / name).read_bytes() == (second / name).read_bytes(), name


def test_committed_seed_matches_generator_output(tmp_path, capsys):
    """The committed data/*.json files are exactly what the generator produces."""
    generator = _load_generator()
    out = tmp_path / "fresh"
    assert generator.main(["--out", str(out)]) == 0
    capsys.readouterr()

    committed = sorted(path.name for path in SEED_DATA_DIR.iterdir())
    assert committed == SEED_FILE_NAMES
    for name in SEED_FILE_NAMES:
        assert (SEED_DATA_DIR / name).read_bytes() == (out / name).read_bytes(), name


# --- SeedLoader compatibility ----------------------------------------------------------------


async def test_seed_loads_into_memory_platform(platform):
    counts = await SeedLoader(SEED_DATA_DIR).load(platform, "test")

    assert counts == {
        "products": len(load_seed_file("products.json")),
        "inventory": len(load_seed_file("inventory.json")),
        "campaigns": len(load_seed_file("campaigns_history.json")),
        "segments": len(load_seed_file("segments.json")),
        "orders": len(load_seed_file("orders_60d.json")),
        "sessions": len(load_seed_file("sessions_60d.json")),
        "checkouts": len(load_seed_file("checkouts_60d.json")),
    }
    assert counts["products"] == 12
    assert counts["segments"] == 3
    assert counts["campaigns"] == 3  # 2 ended historical + 1 healthy active

    # Seeding is a direct store write: nothing is published on the bus.
    assert platform.bus.published == []

    # History lands both as documents and as root events in the immutable log.
    seed_events = await platform.store.query("events", [("source", "==", "seed_store")])
    assert len(seed_events) == counts["orders"] + counts["sessions"] + counts["checkouts"]
    event_types = {event["event_type"] for event in seed_events}
    assert {"order.created", "session.completed", "checkout.completed", "checkout.abandoned"} == (
        event_types
    )
    for event in seed_events[:5]:
        assert event["root_trigger_id"] == event["event_id"]  # root events


async def test_seed_loader_reanchors_history_to_the_runtime_clock(platform):
    target = ANCHOR + timedelta(days=3, hours=14)

    class LaterClock:
        def now(self):
            return target

    platform.clock = LaterClock()
    source_order = load_seed_file("orders_60d.json")[0]
    source_time = datetime.fromisoformat(source_order["occurred_at"])

    await SeedLoader(SEED_DATA_DIR).load(platform, "test")

    loaded = await platform.store.get("orders", source_order["order_id"])
    assert loaded is not None
    shifted_time = datetime.fromisoformat(loaded["occurred_at"])
    # Scenario history is day-aligned so its original intraday hours are kept
    # and day 0 begins at midnight, regardless of the wall-clock reset hour.
    assert shifted_time - source_time == utc_day_start(target) - ANCHOR


async def test_store_doc_carries_valid_configs(platform):
    await SeedLoader(SEED_DATA_DIR).load(platform, "test")
    store_doc = await platform.store.get("stores", STORE_ID)
    assert store_doc is not None
    assert store_doc["store_id"] == STORE_ID

    # detector_config validates against the real pydantic model and keeps the
    # PRD section 14 trigger-table defaults.
    detector_config = DetectorConfig.model_validate(store_doc["detector_config"])
    assert detector_config.inventory_risk.activate_stockout_probability == 0.65
    assert detector_config.inventory_risk.resolve_stockout_probability == 0.40
    assert detector_config.inventory_risk.monte_carlo_seed == 20260819
    assert detector_config.conversion_drop.min_sessions == 100
    assert detector_config.conversion_drop.activate_relative_drop == 0.25
    assert detector_config.margin_floor.activation_buffer_pct == 0.01
    assert detector_config.campaign_underperforming.min_hours_active == 4.0
    assert detector_config.campaign_underperforming.min_recipients == 100
    assert detector_config.campaign_underperforming.min_spend_usd == 20.0
    assert detector_config.campaign_underperforming.activate_conversion_drop == 0.30
    assert detector_config.bundle_opportunity.min_support == 0.05
    assert detector_config.bundle_opportunity.min_confidence == 0.20
    assert detector_config.bundle_opportunity.min_lift == 1.5
    assert detector_config.overstock.activate_days_of_supply == 45.0
    assert detector_config.overstock.min_inventory_age_days == 30
    assert detector_config.checkout_friction.min_checkout_starts == 50
    assert detector_config.checkout_friction.activate_completion_drop_points == 0.15
    assert detector_config.checkout_friction.min_common_reason_share == 0.40
    assert detector_config.cooldown.reactive_hours == 6.0
    assert detector_config.cooldown.opportunity_hours == 24.0
    assert detector_config.materiality.min_impact_usd == 100.0
    assert detector_config.average_order_value > 0

    # simulation_config validates against the real model with per-SKU economics
    # matching the product catalog exactly.
    simulation_config = SimulationConfig.model_validate(store_doc["simulation_config"])
    products = load_seed_file("products.json")
    assert set(simulation_config.sku_economics) == {product["sku"] for product in products}
    for product in products:
        economics = simulation_config.sku_economics[product["sku"]]
        assert economics.unit_price == product["price"]
        assert economics.unit_cost == product["unit_cost"]
        assert economics.elasticity == product["elasticity"]
        assert simulation_config.product_id_to_sku[product["product_id"]] == product["sku"]
    assert simulation_config.current_free_shipping_threshold == (
        store_doc["storefront"]["free_shipping_threshold"]
    )

    # storefront section keeps the exact documented shape (margvia_tools common).
    assert set(store_doc["storefront"]) == {
        "featured_ids",
        "product_order",
        "featured_product_id",
        "free_shipping_threshold",
        "checkout_message",
        "checkout_message_template_id",
    }
    product_ids = {product["product_id"] for product in products}
    assert set(store_doc["storefront"]["product_order"]) == product_ids
    assert store_doc["storefront"]["featured_product_id"] in product_ids

    segments = store_doc["segments"]
    assert [segment["segment_id"] for segment in segments] == [
        "seg_newsletter",
        "seg_vip",
        "seg_prospects",
    ]
    assert [segment["allowlisted"] for segment in segments] == [True, True, False]


# --- catalog and history shape/economics ------------------------------------------------------


def test_products_meet_catalog_economics():
    products = [Product.model_validate(doc) for doc in load_seed_file("products.json")]
    assert len(products) == 12
    by_category = Counter(product.category for product in products)
    assert by_category == {"hair": 4, "skin": 4, "body": 4}
    for product in products:
        assert product.store_id == STORE_ID
        assert 8.0 <= product.price <= 60.0
        margin = 1.0 - product.unit_cost / product.price
        assert 0.45 <= margin <= 0.70, f"{product.sku} margin {margin:.3f}"
        assert -2.5 <= product.elasticity <= -1.2, product.sku
        assert product.active


def test_inventory_and_campaigns_validate_against_entities():
    products = {doc["sku"] for doc in load_seed_file("products.json")}
    inventory = [InventoryItem.model_validate(doc) for doc in load_seed_file("inventory.json")]
    assert {item.sku for item in inventory} == products
    for item in inventory:
        assert item.on_hand > 0
        assert 0 < item.safety_stock < item.on_hand
        assert item.stocked_at is not None

    campaigns = [
        Campaign.model_validate(doc) for doc in load_seed_file("campaigns_history.json")
    ]
    statuses = Counter(campaign.status for campaign in campaigns)
    assert statuses == {"ended": 2, "active": 1}
    segment_ids = {seg["segment_id"] for seg in load_seed_file("segments.json")}
    for campaign in campaigns:
        assert campaign.segment_id in segment_ids
    # Historical spend leaves headroom under the demo goal's $300 marketing budget.
    assert sum(campaign.spend for campaign in campaigns) < 150.0


def test_history_records_validate_and_span_60_days():
    orders = [Order.model_validate(doc) for doc in load_seed_file("orders_60d.json")]
    sessions = [WebSession.model_validate(doc) for doc in load_seed_file("sessions_60d.json")]
    checkouts = [Checkout.model_validate(doc) for doc in load_seed_file("checkouts_60d.json")]

    order_dates = {order.occurred_at.date() for order in orders}
    assert len(order_dates) == 60
    assert max(order.occurred_at for order in orders) < ANCHOR
    assert min(order.occurred_at for order in orders) >= ANCHOR - timedelta(days=60)

    # Weekday seasonality: weekends are engineered busier than midweek.
    per_weekday = Counter()
    days_per_weekday = Counter()
    for date in order_dates:
        days_per_weekday[date.weekday()] += 1
    for order in orders:
        per_weekday[order.occurred_at.weekday()] += 1
    saturday_mean = per_weekday[5] / days_per_weekday[5]
    tuesday_mean = per_weekday[1] / days_per_weekday[1]
    assert saturday_mean > tuesday_mean

    # Converted sessions link to their order (and vice versa).
    orders_by_id = {order.order_id: order for order in orders}
    converted = [session for session in sessions if session.converted]
    assert len(converted) == len(orders)
    for session in converted[:25]:
        assert session.order_id in orders_by_id
        assert orders_by_id[session.order_id].session_id == session.session_id

    # Checkout completion baseline sits in a healthy band (~70%).
    completed = sum(1 for checkout in checkouts if checkout.status == "completed")
    rate = completed / len(checkouts)
    assert 0.6 <= rate <= 0.8
    for checkout in checkouts:
        if checkout.status == "abandoned":
            assert checkout.abandon_reason


# --- affinity math (PRD 11 / 14.5) ------------------------------------------------------------


def _affinity_counts() -> tuple[Counter, Counter, int]:
    """Order-basket counts over the 60-day window ending at the anchor."""
    start = ANCHOR - timedelta(days=60)
    baskets = []
    for order in load_seed_file("orders_60d.json"):
        occurred = datetime.fromisoformat(order["occurred_at"])
        if not (start < occurred <= ANCHOR):
            continue
        skus = sorted({item["sku"] for item in order["items"]})
        if skus:
            baskets.append(skus)
    orders_with: Counter = Counter()
    orders_with_both: Counter = Counter()
    for skus in baskets:
        for sku in skus:
            orders_with[sku] += 1
        for pair in combinations(skus, 2):
            orders_with_both[pair] += 1
    return orders_with, orders_with_both, len(baskets)


def test_documented_affinity_pairs_cross_bundle_thresholds():
    orders_with, orders_with_both, total = _affinity_counts()
    assert total >= 400  # 60 days of history feeds a meaningful denominator

    for sku_a, sku_b in DOCUMENTED_PAIRS:
        both = orders_with_both[tuple(sorted((sku_a, sku_b)))]
        pair_support = support(both, total)
        pair_confidence = confidence(both, orders_with[sku_a])
        b_share = orders_with[sku_b] / total
        pair_lift = lift(pair_confidence, b_share)
        label = f"{sku_a}->{sku_b}"
        assert pair_support >= 0.05, f"{label} support {pair_support:.4f}"
        assert pair_confidence >= 0.20, f"{label} confidence {pair_confidence:.4f}"
        assert pair_lift >= 1.5, f"{label} lift {pair_lift:.4f}"


def test_seed_affinity_impact_stays_below_materiality():
    """The pairs qualify on thresholds but not on the $100 materiality gate, so the
    bundle signal only fires once the bundle_opportunity scenario adds its burst."""
    orders_with, orders_with_both, total = _affinity_counts()
    prices = {doc["sku"]: doc["price"] for doc in load_seed_file("products.json")}
    feasible_discount = DetectorConfig().bundle_opportunity.feasible_discount_pct

    start_recent = ANCHOR - timedelta(days=7)
    weekday_dates = {
        ANCHOR.date() - timedelta(days=offset)
        for offset in range(1, 61)
        if (ANCHOR.date() - timedelta(days=offset)).weekday() == ANCHOR.date().weekday()
    }
    recent_units: Counter = Counter()
    weekday_units: Counter = Counter()
    for order in load_seed_file("orders_60d.json"):
        occurred = datetime.fromisoformat(order["occurred_at"])
        for item in order["items"]:
            if start_recent < occurred <= ANCHOR:
                recent_units[item["sku"]] += item["quantity"]
            if occurred.date() in weekday_dates:
                weekday_units[item["sku"]] += item["quantity"]

    for sku_a, sku_b in DOCUMENTED_PAIRS:
        both = orders_with_both[tuple(sorted((sku_a, sku_b)))]
        pair_confidence = confidence(both, orders_with[sku_a])
        b_share = orders_with[sku_b] / total
        adjusted = forecast_daily_demand(recent_units[sku_a] / 7.0, weekday_units[sku_a] / 8.0)
        impact = (
            adjusted * 7.0
            * max(pair_confidence - b_share, 0.0)
            * prices[sku_b]
            * (1.0 - feasible_discount)
        )
        assert impact < 100.0, f"{sku_a}->{sku_b} seed impact {impact:.2f}"
