"""Phase 0 — build the realistic world the gauntlet runs in.

Creates a coherent brand catalog in the REAL dev store (archiving Shopify's
snowboard test data), syncs it into Margvia, and backfills a deterministic
30-day history for the real SKUs through the internal history import
(``POST /internal/history/import``: recorded in the collections, never
published on the bus) so detectors have velocity/conversion baselines. Demo-seed SKUs and real SKUs never
collide (`RS-` prefix).
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

from ._api import GauntletError, MargviaApi, ShopifyAdmin

BACKFILL_SEED = 20260824  # deterministic history, same philosophy as the seed store
BACKFILL_DAYS = 30
BACKFILL_SOURCE = "gauntlet_backfill"

# A believable personal-care brand. (sku, title, type, price, cost, stock,
# daily_velocity, conversion) — velocity/conversion drive the backfill.
CATALOG = [
    ("RS-ARGAN-OIL-50", "Argan Glow Hair Oil 50ml", "Hair", "34.00", "11.20", 120, 2.2, 0.34),
    ("RS-SHAMPOO-SOLID", "Solid Shampoo Bar Cedar", "Hair", "16.50", "4.90", 200, 3.1, 0.38),
    ("RS-VITC-SERUM-30", "Vitamin C Serum 30ml", "Skin", "42.00", "13.50", 90, 1.8, 0.30),
    ("RS-NIGHT-CREAM-50", "Peptide Night Cream 50ml", "Skin", "54.00", "19.00", 70, 1.2, 0.26),
    ("RS-SPF50-TUBE", "Mineral Sunscreen SPF50", "Skin", "28.00", "9.10", 150, 2.6, 0.36),
    ("RS-BODY-BUTTER", "Shea Body Butter 200ml", "Body", "24.00", "7.60", 110, 1.6, 0.31),
    ("RS-HAND-DUO", "Hand Repair Duo", "Body", "19.00", "6.00", 130, 1.4, 0.33),
    ("RS-SCALP-TONIC", "Scalp Renewal Tonic", "Hair", "31.00", "10.40", 60, 0.9, 0.24),
    ("RS-CLAY-MASK", "Green Clay Mask 100ml", "Skin", "22.00", "6.80", 85, 1.1, 0.28),
    ("RS-GIFT-RITUAL", "The Evening Ritual Set", "Sets", "78.00", "27.00", 40, 0.5, 0.22),
]

GOAL_TEXT = (
    "Maximize revenue this week while maintaining gross margin above 30%, "
    "spending no more than $300 on marketing, and avoiding stockouts."
)


async def build_catalog(admin: ShopifyAdmin, log) -> dict[str, dict]:
    """Create the brand catalog in the dev store; returns sku -> {variant, item} GIDs."""
    existing = await admin.list_products(first=60)
    by_sku: dict[str, dict] = {}
    already = {
        variant["sku"]: {"variant": variant["id"], "item": variant["inventoryItem"]["id"]}
        for product in existing
        for variant in product["variants"]["nodes"]
        if variant["sku"] and variant["sku"].startswith("RS-")
    }
    for sku, title, ptype, price, cost, stock, _velocity, _conv in CATALOG:
        if sku in already:
            by_sku[sku] = already[sku]
            current = await admin.get_available(already[sku]["item"])
            if current != stock:
                await admin.set_inventory(already[sku]["item"], stock)
                log(f"  restored {sku} inventory ({current} -> {stock})")
            moved = await admin.restore_variant(sku, price=price, cost=cost)
            if moved:
                log(f"  restored {sku} {moved}")
            continue
        product = await admin.product_set(
            {
                "title": title,
                "status": "ACTIVE",
                "productType": ptype,
                "productOptions": [{"name": "Title", "values": [{"name": "Default Title"}]}],
                "variants": [
                    {
                        "sku": sku,
                        "price": price,
                        "optionValues": [{"optionName": "Title", "name": "Default Title"}],
                        "inventoryItem": {"cost": cost, "tracked": True},
                        "inventoryQuantities": [
                            {
                                "locationId": admin.location_gid,
                                "name": "available",
                                "quantity": stock,
                            }
                        ],
                    }
                ],
            }
        )
        variant = product["variants"]["nodes"][0]
        by_sku[sku] = {"variant": variant["id"], "item": variant["inventoryItem"]["id"]}
        log(f"  created {sku} ({title})")
    return by_sku


async def archive_test_data(admin: ShopifyAdmin, log) -> int:
    """Archive the snowboard/gift-card test products so the store looks real."""
    archived = 0
    for product in await admin.list_products(first=60):
        skus = [v["sku"] or "" for v in product["variants"]["nodes"]]
        if product["status"] == "ACTIVE" and not any(sku.startswith("RS-") for sku in skus):
            await admin.archive_product(product["id"])
            archived += 1
    if archived:
        log(f"  archived {archived} test products")
    return archived


async def backfill_history(api: MargviaApi, log) -> dict[str, int]:
    """Deterministic 30-day history for the RS- SKUs.

    Sent through the internal history import rather than the public commerce
    routes: with Shopify authoritative those routes correctly refuse simulated
    writes, and this is not a simulated write — it is a statement about days
    that have already passed, which is exactly what every detector's baseline
    is made of. Batched by day so thirty days cost thirty calls, not two
    thousand.
    """
    rng = random.Random(BACKFILL_SEED)
    now = datetime.now(UTC)
    counts = {"orders": 0, "sessions": 0, "checkouts": 0}
    storefront = await api.storefront()
    product_id_by_sku = {
        p.get("sku"): p.get("product_id") for p in storefront.get("products", [])
    }
    for day in range(BACKFILL_DAYS, 0, -1):
        day_start = now - timedelta(days=day)
        batch: dict[str, list] = {"orders": [], "sessions": [], "checkouts": []}
        for sku, _t, _pt, price, cost, _stock, velocity, conversion in CATALOG:
            product_id = product_id_by_sku.get(sku)
            if product_id is None:
                raise GauntletError(f"backfill: {sku} not synced into Margvia yet")
            sessions = max(1, round(rng.gauss(velocity / max(conversion, 0.05), 1.0)))
            orders = min(sessions, max(0, round(rng.gauss(velocity, 0.7))))
            for n in range(sessions):
                at = day_start + timedelta(minutes=rng.randint(0, 1380))
                session_id = f"gbf_s_{sku}_{day}_{n}"
                converted = n < orders
                batch["sessions"].append(
                    {
                        "session_id": session_id,
                        "started_at": at.isoformat(),
                        "completed_at": (at + timedelta(minutes=rng.randint(2, 25))).isoformat(),
                        "viewed_product_ids": [product_id],
                        "cart_updates": 1 if converted or rng.random() < 0.4 else 0,
                        "converted": False,  # the order marks it converted
                        "occurred_at": at.isoformat(),
                        "event_id": f"evt_{session_id}",
                        "source": BACKFILL_SOURCE,
                    }
                )
                counts["sessions"] += 1
                if converted:
                    order_id = f"gbf_o_{sku}_{day}_{n}"
                    batch["orders"].append(
                        {
                            "order_id": order_id,
                            "session_id": session_id,
                            "items": [
                                {
                                    "sku": sku,
                                    "quantity": 1 if rng.random() < 0.8 else 2,
                                    "unit_price": float(price),
                                    "unit_cost": float(cost),
                                }
                            ],
                            "occurred_at": (at + timedelta(minutes=3)).isoformat(),
                            "event_id": f"evt_{order_id}",
                            "source": BACKFILL_SOURCE,
                        }
                    )
                    counts["orders"] += 1
                    batch["checkouts"].append(
                        {
                            "checkout_id": f"gbf_c_{sku}_{day}_{n}",
                            "session_id": session_id,
                            "status": "completed",
                            "cart_value": float(price),
                            "order_id": order_id,
                            "occurred_at": (at + timedelta(minutes=2)).isoformat(),
                            "event_id": f"evt_gbf_c_{sku}_{day}_{n}",
                            "source": BACKFILL_SOURCE,
                        }
                    )
                    counts["checkouts"] += 1
        await api.import_history(batch)
        if day % 10 == 0:
            log(f"  backfill: day -{day} done ({counts['orders']} orders so far)")
    return counts


async def wait_for_goal_ready(api: MargviaApi, goal_id: str) -> dict | None:
    """Wait until activation's asynchronous agent run reaches a terminal state."""

    async def probe():
        costs = await api.goal_costs(goal_id)
        runs = costs.get("by_run", [])
        activation = [run for run in runs if run.get("trigger_type") == "goal_activated"]
        if activation and all(run.get("status") != "RUNNING" for run in runs):
            return costs
        return None

    return await api.poll(probe, timeout_s=300.0, label="initial goal plan")


async def prepare_world(api: MargviaApi, admin: ShopifyAdmin, log) -> dict:
    log("phase 0.1 — store configuration (what Shopify does not hold)")
    await api.bootstrap_configuration()
    log("phase 0.2 — realistic catalog in the dev store")
    links = await build_catalog(admin, log)
    await archive_test_data(admin, log)
    log("phase 0.3 — catalog sync into Margvia")
    sync1 = await api.sync_catalog()
    log(f"  {sync1['counts']}")
    log("phase 0.4 — 30-day deterministic history backfill (internal history import)")
    backfill = await backfill_history(api, log)
    log(f"  {backfill}")
    log("phase 0.5 — re-sync (re-anchor on_hand to Shopify truth)")
    await api.sync_catalog()
    log("phase 0.6 — goal activate")
    goal_id = await api.activate_goal(GOAL_TEXT)
    ready = await wait_for_goal_ready(api, goal_id)
    if ready is None:
        raise GauntletError(f"goal {goal_id} activation plan did not finish within 300s")
    statuses = ", ".join(str(run.get("status")) for run in ready.get("by_run", []))
    log(f"  goal {goal_id} active; initial runs: {statuses}")
    return {"links": links, "backfill": backfill, "goal_id": goal_id}
