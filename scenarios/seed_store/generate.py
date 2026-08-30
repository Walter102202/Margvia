"""Deterministic seed-store generator for the Margvia demo store (build plan Task 4.1).

Writes ``scenarios/seed_store/data/*.json`` — the files
:class:`margvia_commerce.domain.scenario_engine.SeedLoader` consumes verbatim:

- ``products.json`` / ``inventory.json`` / ``segments.json`` / ``campaigns_history.json``
- ``orders_60d.json`` / ``sessions_60d.json`` / ``checkouts_60d.json``
- ``storefront.json`` (the ``stores/{id}.storefront`` section, see margvia_tools common)
- ``detector_config.json`` (a full :class:`margvia_detectors.DetectorConfig` dump)
- ``simulation_config.json`` (a full :class:`margvia_sim.SimulationConfig` dump with
  per-SKU economics matching ``products.json``)

Determinism
-----------
Everything derives from ``numpy.random.default_rng(20260819)`` plus fixed constants,
so re-running the generator is byte-identical (asserted by ``tests/test_seed_data.py``).

Time anchoring
--------------
History covers the 60 days ending the day before ``ANCHOR``
(``2026-08-19T00:00:00Z``, a Wednesday). Aggregate windows in the signal worker are
anchored at each ingested event's ``occurred_at``, so scenario playback and tests
must evaluate with a clock at (or shortly after) the anchor for the seeded
baselines — same-weekday velocity, conversion baseline, checkout baseline — to be
populated. For a live demo at a later date, regenerate with ``--anchor <ISO-8601>``
(files are then intentionally different from the committed ones).

Documented affinity pairs (asserted over PRD section 14.5 thresholds by tests)
------------------------------------------------------------------------------
1. ``HAIR-SHAMPOO-250 -> HAIR-CONDITIONER-250``: a shampoo+conditioner basket is
   seeded on two of every three days, while shampoo also sells alone.
2. ``SKIN-CLEANSER-150 -> SKIN-TONER-200``: a cleanser+toner basket is seeded on
   even day-offsets and Saturdays.

Both pairs pass support >= 0.05, confidence >= 0.20 and lift >= 1.5 at the anchor
but stay *below* the $100 materiality gate (PRD 13.2), so the bundle-opportunity
detector only emits a signal once the ``bundle_opportunity`` scenario strengthens
a pair with a co-purchase burst.

Usage::

    uv run python scenarios/seed_store/generate.py [--anchor 2026-08-19T00:00:00+00:00]
                                                   [--out scenarios/seed_store/data]
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from margvia_detectors import DetectorConfig
from margvia_domain.entities import (
    Campaign,
    Checkout,
    InventoryItem,
    Order,
    OrderItem,
    Product,
    WebSession,
)
from margvia_sim import SimulationConfig, SkuEconomics

RNG_SEED = 20260819
STORE_ID = "demo_store"
HISTORY_DAYS = 60
DEFAULT_ANCHOR = "2026-08-19T00:00:00+00:00"
DEFAULT_OUT = Path(__file__).resolve().parent / "data"

# --- Catalog: 12 personal-care products, 3 categories, 45-70% gross margins -----------------------

#: (product_id, sku, name, category, unit_cost, price, elasticity)
PRODUCTS: list[tuple[str, str, str, str, float, float, float]] = [
    ("prod_hair_shampoo", "HAIR-SHAMPOO-250", "Argan Repair Shampoo", "hair", 6.50, 18.00, -1.6),
    (
        "prod_hair_conditioner",
        "HAIR-CONDITIONER-250",
        "Argan Repair Conditioner",
        "hair",
        6.80,
        19.00,
        -1.7,
    ),
    ("prod_hair_mask", "HAIR-MASK-200", "Deep Repair Hair Mask", "hair", 9.00, 26.00, -1.9),
    ("prod_hair_oil", "HAIR-OIL-100", "Silk Finish Hair Oil", "hair", 10.50, 32.00, -2.1),
    ("prod_skin_cleanser", "SKIN-CLEANSER-150", "Gentle Foam Cleanser", "skin", 7.00, 14.00, -1.4),
    ("prod_skin_toner", "SKIN-TONER-200", "Rose Balancing Toner", "skin", 6.00, 16.00, -1.5),
    ("prod_skin_serum", "SKIN-SERUM-30", "Vitamin C Serum", "skin", 16.00, 42.00, -2.3),
    ("prod_skin_cream", "SKIN-CREAM-50", "Hydra Day Cream", "skin", 12.50, 34.00, -2.0),
    ("prod_body_wash", "BODY-WASH-400", "Citrus Body Wash", "body", 5.50, 11.00, -1.2),
    ("prod_body_lotion", "BODY-LOTION-300", "Shea Body Lotion", "body", 7.00, 21.00, -1.5),
    ("prod_body_scrub", "BODY-SCRUB-250", "Coffee Body Scrub", "body", 8.50, 24.00, -1.8),
    ("prod_body_butter", "BODY-BUTTER-200", "Cocoa Body Butter", "body", 21.00, 58.00, -2.5),
]

PRICE_BY_SKU = {sku: price for _, sku, _, _, _, price, _ in PRODUCTS}
COST_BY_SKU = {sku: cost for _, sku, _, _, cost, _, _ in PRODUCTS}

#: sku -> (on_hand, safety_stock). Positions are "as of the anchor"; sized so the
#: seeded baseline is quiet: no stockout risk, and days-of-supply below the
#: overstock gate for the only aged SKU (BODY-BUTTER-200, stocked 45 days ago).
INVENTORY_LEVELS: dict[str, tuple[int, int]] = {
    "HAIR-SHAMPOO-250": (160, 16),
    "HAIR-CONDITIONER-250": (140, 14),
    "HAIR-MASK-200": (70, 8),
    "HAIR-OIL-100": (58, 6),
    "SKIN-CLEANSER-150": (120, 12),
    "SKIN-TONER-200": (90, 10),
    "SKIN-SERUM-30": (110, 10),
    "SKIN-CREAM-50": (120, 12),
    "BODY-WASH-400": (180, 18),
    "BODY-LOTION-300": (130, 12),
    "BODY-SCRUB-250": (140, 10),
    "BODY-BUTTER-200": (48, 6),
}

#: Random-basket pick weights (butter sells only through its fixed daily slot so its
#: velocity stays steady and its days-of-supply stays under the overstock gate).
BASKET_WEIGHTS: list[tuple[str, float]] = [
    ("HAIR-SHAMPOO-250", 10.0),
    ("HAIR-CONDITIONER-250", 8.0),
    ("HAIR-MASK-200", 7.0),
    ("HAIR-OIL-100", 12.0),
    ("SKIN-CLEANSER-150", 13.0),
    # Toner sells alone often: keeps the cleanser->toner lift clearly below the
    # shampoo->conditioner lift, so the bundle_opportunity scenario's shampoo burst
    # deterministically owns the highest-lift qualifying pair (see detector tie rules).
    ("SKIN-TONER-200", 14.0),
    ("SKIN-SERUM-30", 9.0),
    ("SKIN-CREAM-50", 8.0),
    ("BODY-WASH-400", 18.0),
    ("BODY-LOTION-300", 13.0),
    ("BODY-SCRUB-250", 8.0),
]

WEEKDAY_ORDER_EXTRA = {4: 1, 5: 3, 6: 2}  # Fri, Sat, Sun
WEEKDAY_SESSION_EXTRA = {4: 6, 5: 14, 6: 9}
WEEKDAY_ABANDON_EXTRA = {4: 1, 5: 2, 6: 1}

ABANDON_REASONS: list[tuple[str, float]] = [
    ("shipping_cost", 0.30),
    ("payment_failed", 0.20),
    ("changed_mind", 0.20),
    ("price_concern", 0.15),
    ("delivery_time", 0.15),
]

SEGMENTS: list[dict[str, Any]] = [
    {
        "segment_id": "seg_newsletter",
        "name": "Newsletter subscribers",
        "description": "Opted-in email subscribers with at least one open in 90 days.",
        "allowlisted": True,
        "size": 1800,
    },
    {
        "segment_id": "seg_vip",
        "name": "VIP repeat buyers",
        "description": "Customers with three or more orders in the last year.",
        "allowlisted": True,
        "size": 240,
    },
    {
        "segment_id": "seg_prospects",
        "name": "Cold prospects",
        "description": "Imported leads that never consented to marketing.",
        "allowlisted": False,
        "size": 3100,
    },
]

SESSION_SEGMENT_POOL = [None, None, None, "seg_newsletter", "seg_vip"]


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def _day_time(rng: np.random.Generator, day: datetime, start_hour: int = 9) -> datetime:
    hour = int(rng.integers(start_hour, 22))
    minute = int(rng.integers(0, 60))
    second = int(rng.integers(0, 60))
    return day.replace(hour=hour, minute=minute, second=second)


def _order_items(skus_and_qty: list[tuple[str, int]]) -> list[OrderItem]:
    return [
        OrderItem(
            sku=sku,
            quantity=qty,
            unit_price=PRICE_BY_SKU[sku],
            unit_cost=COST_BY_SKU[sku],
            item_discount=0.0,
        )
        for sku, qty in skus_and_qty
    ]


def _random_basket(rng: np.random.Generator) -> list[tuple[str, int]]:
    skus = [sku for sku, _ in BASKET_WEIGHTS]
    weights = np.array([weight for _, weight in BASKET_WEIGHTS])
    probabilities = weights / weights.sum()
    size = 1 if rng.random() < 0.65 else 2
    picks = rng.choice(len(skus), size=size, replace=False, p=probabilities)
    return [(skus[int(i)], 1 if rng.random() < 0.7 else 2) for i in picks]


def generate(anchor: datetime) -> dict[str, Any]:
    """Build every seed file's content, keyed by file name (pure, deterministic)."""
    rng = np.random.default_rng(RNG_SEED)
    anchor = anchor.astimezone(UTC)

    products = [
        Product(
            product_id=product_id,
            store_id=STORE_ID,
            sku=sku,
            name=name,
            category=category,
            unit_cost=cost,
            price=price,
            discount_pct=0.0,
            elasticity=elasticity,
            active=True,
        ).model_dump(mode="json")
        for product_id, sku, name, category, cost, price, elasticity in PRODUCTS
    ]

    inventory = []
    for _, sku, _, _, _, _, _ in PRODUCTS:
        on_hand, safety = INVENTORY_LEVELS[sku]
        stocked_days_ago = 45 if sku == "BODY-BUTTER-200" else 12
        inbound = (
            [{"eta": (anchor + timedelta(days=10)).date(), "quantity": 120}]
            if sku == "BODY-WASH-400"
            else []
        )
        inventory.append(
            InventoryItem(
                sku=sku,
                store_id=STORE_ID,
                on_hand=on_hand,
                reserved=0,
                safety_stock=safety,
                inbound=inbound,  # type: ignore[arg-type]
                stocked_at=anchor - timedelta(days=stocked_days_ago),
            ).model_dump(mode="json")
        )

    orders: list[dict[str, Any]] = []
    sessions: list[dict[str, Any]] = []
    checkouts: list[dict[str, Any]] = []
    order_seq = session_seq = checkout_seq = 0

    for offset in range(HISTORY_DAYS, 0, -1):
        day = anchor - timedelta(days=offset)
        weekday = day.weekday()

        # -- daily order baskets -----------------------------------------------------------------
        day_baskets: list[list[tuple[str, int]]] = []
        if offset % 3 != 0:
            # Documented pair 1: shampoo + conditioner co-purchase (2 of every 3 days).
            shampoo_qty = 1 if rng.random() < 0.5 else 2
            day_baskets.append([("HAIR-SHAMPOO-250", shampoo_qty), ("HAIR-CONDITIONER-250", 1)])
        else:
            # Shampoo also sells alone, keeping confidence honest (< 0.5).
            day_baskets.append([("HAIR-SHAMPOO-250", 1 if rng.random() < 0.5 else 2)])
        if offset % 2 == 0 or weekday == 5:
            # Documented pair 2: cleanser + toner co-purchase.
            day_baskets.append([("SKIN-CLEANSER-150", 1), ("SKIN-TONER-200", 1)])
        # Steady body-butter demand (2 units/day) keeps its days-of-supply stable.
        day_baskets.append([("BODY-BUTTER-200", 2)])
        n_random = 5 + WEEKDAY_ORDER_EXTRA.get(weekday, 0) + int(rng.integers(0, 2))
        day_baskets.extend(_random_basket(rng) for _ in range(n_random))

        day_orders: list[dict[str, Any]] = []
        for basket in day_baskets:
            order_seq += 1
            session_seq += 1
            occurred = _day_time(rng, day)
            order_id = f"ord_hist_{order_seq:04d}"
            session_id = f"ses_hist_{session_seq:04d}"
            items = _order_items(basket)
            order = Order(
                order_id=order_id,
                store_id=STORE_ID,
                session_id=session_id,
                campaign_id=None,
                items=items,
                occurred_at=occurred,
                status="created",
            ).model_dump(mode="json")
            day_orders.append(order)
            orders.append(order)

            viewed = sorted({_product_id_for(sku) for sku, _ in basket})
            sessions.append(
                WebSession(
                    session_id=session_id,
                    store_id=STORE_ID,
                    started_at=occurred - timedelta(minutes=int(rng.integers(4, 25))),
                    completed_at=occurred,
                    viewed_product_ids=viewed,
                    cart_updates=int(rng.integers(1, 4)),
                    converted=True,
                    order_id=order_id,
                    segment_id=SESSION_SEGMENT_POOL[int(rng.integers(0, 5))],
                ).model_dump(mode="json")
            )

            checkout_seq += 1
            cart_value = round(
                sum(item.unit_price * item.quantity - item.item_discount for item in items), 2
            )
            checkouts.append(
                Checkout(
                    checkout_id=f"chk_hist_{checkout_seq:04d}",
                    store_id=STORE_ID,
                    session_id=session_id,
                    started_at=occurred - timedelta(minutes=int(rng.integers(1, 4))),
                    status="completed",
                    completed_at=occurred,
                    abandon_reason=None,
                    order_id=order_id,
                    cart_value=cart_value,
                ).model_dump(mode="json")
            )

        # -- non-converting sessions -------------------------------------------------------------
        n_sessions = 44 + WEEKDAY_SESSION_EXTRA.get(weekday, 0) + int(rng.integers(0, 5))
        product_ids = [product_id for product_id, *_ in PRODUCTS]
        for _ in range(max(0, n_sessions - len(day_orders))):
            session_seq += 1
            started = _day_time(rng, day, start_hour=8)
            n_viewed = int(rng.integers(1, 5))
            picks = rng.choice(len(product_ids), size=n_viewed, replace=False)
            sessions.append(
                WebSession(
                    session_id=f"ses_hist_{session_seq:04d}",
                    store_id=STORE_ID,
                    started_at=started,
                    completed_at=started + timedelta(minutes=int(rng.integers(1, 18))),
                    viewed_product_ids=sorted(product_ids[int(i)] for i in picks),
                    cart_updates=int(rng.integers(0, 3)),
                    converted=False,
                    order_id=None,
                    segment_id=SESSION_SEGMENT_POOL[int(rng.integers(0, 5))],
                ).model_dump(mode="json")
            )

        # -- abandoned checkouts (baseline completion ~70%) --------------------------------------
        reasons = [reason for reason, _ in ABANDON_REASONS]
        reason_p = np.array([weight for _, weight in ABANDON_REASONS])
        n_abandoned = 3 + WEEKDAY_ABANDON_EXTRA.get(weekday, 0) + int(rng.integers(0, 2))
        for _ in range(n_abandoned):
            checkout_seq += 1
            started = _day_time(rng, day, start_hour=8)
            checkouts.append(
                Checkout(
                    checkout_id=f"chk_hist_{checkout_seq:04d}",
                    store_id=STORE_ID,
                    session_id=None,
                    started_at=started,
                    status="abandoned",
                    completed_at=None,
                    abandon_reason=reasons[int(rng.choice(len(reasons), p=reason_p))],
                    order_id=None,
                    cart_value=round(float(rng.uniform(15.0, 90.0)), 2),
                ).model_dump(mode="json")
            )

    # -- campaigns: 2 ended historical + 1 healthy active (raw-event scenarios can only ---------
    # -- update metrics of an existing campaign, PRD section 23 core rule) ----------------------
    baseline_conversion = round(len(orders) / len(sessions), 4)
    campaigns = [
        Campaign(
            campaign_id="cmp_hist_spring_glow",
            store_id=STORE_ID,
            name="Spring Glow Skincare Push",
            segment_id="seg_newsletter",
            status="ended",
            budget=60.0,
            spend=45.0,
            attributable_revenue=480.0,
            recipients=900,
            conversions=41,
            started_at=anchor - timedelta(days=40),
            paused_at=anchor - timedelta(days=33),
            offer={"product_or_bundle_id": "prod_skin_cream", "offer_pct": 0.10,
                   "daily_budget": 10.0},
        ).model_dump(mode="json"),
        Campaign(
            campaign_id="cmp_hist_summer_hair",
            store_id=STORE_ID,
            name="Summer Hair Repair Week",
            segment_id="seg_newsletter",
            status="ended",
            budget=40.0,
            spend=30.0,
            attributable_revenue=260.0,
            recipients=620,
            conversions=28,
            started_at=anchor - timedelta(days=21),
            paused_at=anchor - timedelta(days=17),
            offer={"product_or_bundle_id": "prod_hair_mask", "offer_pct": 0.10,
                   "daily_budget": 10.0},
        ).model_dump(mode="json"),
        Campaign(
            campaign_id="cmp_active_skin_ritual",
            store_id=STORE_ID,
            name="Skin Ritual VIP Preview",
            segment_id="seg_vip",
            status="active",
            budget=150.0,
            spend=18.0,
            attributable_revenue=240.0,
            recipients=220,
            # Conversion tracks the sitewide baseline so the healthy seed never trips
            # the campaign_underperforming conversion branch (PRD 14.4).
            conversions=max(1, round(220 * baseline_conversion)),
            started_at=anchor - timedelta(days=2),
            paused_at=None,
            offer={
                "product_or_bundle_id": "prod_skin_serum",
                "offer_pct": 0.10,
                "daily_budget": 25.0,
                "channel": "meta_ads",
                "simulated": True,
            },
        ).model_dump(mode="json"),
    ]

    storefront = {
        "featured_ids": ["prod_hair_oil", "prod_skin_serum"],
        "product_order": [product_id for product_id, *_ in PRODUCTS],
        "featured_product_id": "prod_skin_serum",
        "free_shipping_threshold": 60.0,
        "checkout_message": "Free shipping on orders over $60.",
        "checkout_message_template_id": "free_shipping_nudge",
    }

    total_revenue = sum(
        item["unit_price"] * item["quantity"] - item["item_discount"]
        for order in orders
        for item in order["items"]
    )
    average_order_value = round(total_revenue / len(orders), 2)

    detector_config = DetectorConfig(average_order_value=average_order_value).model_dump(
        mode="json"
    )
    simulation_config = SimulationConfig(
        sku_economics={
            sku: SkuEconomics(
                unit_price=price, unit_cost=cost, discount_pct=0.0, elasticity=elasticity
            )
            for _, sku, _, _, cost, price, elasticity in PRODUCTS
        },
        product_id_to_sku={product_id: sku for product_id, sku, *_ in PRODUCTS},
        current_free_shipping_threshold=60.0,
        # Demo attribution stance: recipients of a campaign converting below the
        # store baseline revert to organic behavior when it pauses, so pausing a
        # bleeding campaign is revenue-positive (PRD 14.4 principal action).
        campaign_pause_incremental_attribution=True,
        # Placement shifts attention instead of minting demand, so a PRD 14.1
        # exposure-reduction plan really lowers the at-risk SKU's stockout.
        # current_featured_* stay unset here: load_run_context reads them from
        # the live storefront doc on every run.
        placement_demand_reallocation=True,
        # 70% of a placement uplift is attention shifted between SKUs; 30% is
        # net-new visibility demand that appears with the placement and
        # evaporates with it.
        placement_reallocation_share=0.7,
        # One real rotation of a stale featured block recovers 35% of a
        # depressed conversion's shortfall (in baseline orders/day).
        placement_conversion_recovery_share=0.35,
        # Demand beyond available inventory earns nothing: this prices lost
        # sales into the score, so an exposure-reduction mitigation that
        # diverts unservable demand stops looking like pure revenue loss.
        inventory_capped_revenue=True,
    ).model_dump(mode="json")

    return {
        "seed_meta.json": {"anchor": anchor.isoformat()},
        "products.json": products,
        "inventory.json": inventory,
        "segments.json": SEGMENTS,
        "campaigns_history.json": campaigns,
        "orders_60d.json": orders,
        "sessions_60d.json": sessions,
        "checkouts_60d.json": checkouts,
        "storefront.json": storefront,
        "detector_config.json": detector_config,
        "simulation_config.json": simulation_config,
    }


def _product_id_for(sku: str) -> str:
    for product_id, product_sku, *_ in PRODUCTS:
        if product_sku == sku:
            return product_id
    raise KeyError(sku)


#: History files are written one record per line (compact, diff-friendly at scale).
_RECORD_PER_LINE = {"orders_60d.json", "sessions_60d.json", "checkouts_60d.json"}


def render(name: str, data: Any) -> str:
    """Deterministic JSON serialization for one seed file."""
    if name in _RECORD_PER_LINE:
        lines = ",\n".join(
            json.dumps(record, sort_keys=True, separators=(",", ":")) for record in data
        )
        return f"[\n{lines}\n]\n"
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def write(files: dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (out_dir / name).write_text(render(name, data), encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--anchor",
        default=DEFAULT_ANCHOR,
        help="ISO-8601 instant history ends at (exclusive); default keeps committed output.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help="Output directory (default: scenarios/seed_store/data).",
    )
    args = parser.parse_args(argv)
    anchor = datetime.fromisoformat(args.anchor)
    if anchor.tzinfo is None:
        anchor = anchor.replace(tzinfo=UTC)
    files = generate(anchor)
    write(files, args.out)
    for name in sorted(files):
        data = files[name]
        count = len(data) if isinstance(data, list) else 1
        print(f"{name}: {count} record(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
