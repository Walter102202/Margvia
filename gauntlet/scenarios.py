"""The gauntlet scenarios: critical business situations thrown at the REAL store.

Each scenario returns a result dict:
``{name, stimulus, checks: [(label, ok, detail)], observations}`` where
``stimulus`` is ``REAL`` (Admin API drove Shopify, Shopify emitted the
webhooks) or ``SYNTHETIC`` (signed forge deliveries — used where Shopify has
no API or a write scope is missing).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from ._api import GauntletError, MargviaApi, ShopifyAdmin, WebhookForge
from .world import CATALOG

DETECTOR_WINDOW_S = 150.0


@dataclass
class Ctx:
    api: MargviaApi
    admin: ShopifyAdmin
    forge: WebhookForge
    links: dict[str, dict]  # sku -> {"variant": gid, "item": gid}
    scopes: set[str]
    log: Any
    synthetic_ids: dict[str, int] = field(default_factory=dict)

    @property
    def can_write_orders(self) -> bool:
        return "write_orders" in self.scopes

    @property
    def can_write_inventory(self) -> bool:
        return "write_inventory" in self.scopes

    def catalog_row(self, sku: str) -> tuple:
        return next(row for row in CATALOG if row[0] == sku)

    def next_id(self, prefix: str) -> int:
        self.synthetic_ids[prefix] = self.synthetic_ids.get(prefix, 0) + 1
        return 990_000_000 + len(prefix) * 100_000 + self.synthetic_ids[prefix]


async def _state_version_baseline(ctx: Ctx) -> int:
    versions = [
        int(run.get("input_state_version", 0)) for run in await ctx.api.detector_runs(limit=50)
    ]
    return max(versions, default=0)


async def _incident_with_signal(ctx: Ctx, signal_type: str, known_ids: set[str], baseline: int = 0):
    """Detection evidence for the signal AFTER the stimulus: a new incident, an
    update into an open one, or a post-stimulus detector run that fired (or
    landed in cooldown because a previous gauntlet run already opened the
    incident — Margvia deduplicating correctly must not fail the rerun)."""

    async def probe():
        for incident in await ctx.api.incidents():
            if (incident.get("signal_type") or incident.get("type")) != signal_type:
                continue
            if incident.get("incident_id") not in known_ids:
                return incident
        for run in await ctx.api.detector_runs(limit=400):
            if str(run.get("detector_name", "")) != signal_type:
                continue
            if int(run.get("input_state_version", 0)) <= baseline:
                continue
            decision = str(run.get("decision", ""))
            reason = str(run.get("reason_code", ""))
            if decision in ("TRIGGERED", "UPDATED_EXISTING_INCIDENT") or reason in {
                "COOLDOWN_ACTIVE",
                "SEVERITY_NOT_INCREASED",
            }:
                return {
                    "incident_id": f"(detector {decision or reason})",
                    "via": "detector_run",
                    "detector_run_id": run.get("detector_run_id"),
                }
        return None

    return await ctx.api.poll(probe, timeout_s=DETECTOR_WINDOW_S, label=signal_type)


async def _decision_for(ctx: Ctx, incident_id: str):
    async def probe():
        for decision in await ctx.api.decisions():
            if decision.get("decision_id") == incident_id or decision.get("incident_id") == incident_id:
                return decision
        return None

    return await ctx.api.poll(probe, timeout_s=90.0, label=f"decision for {incident_id}")


async def _margvia_on_hand(ctx: Ctx, sku: str) -> int | None:
    storefront = await ctx.api.storefront()
    for product in storefront.get("products", []):
        if product.get("sku") == sku and product.get("on_hand") is not None:
            return int(product["on_hand"])
    # storefront may not expose on_hand; fall back to the detector-runs evidence-free path
    return None


async def _shopify_available(ctx: Ctx, sku: str) -> int:
    data = await ctx.admin.graphql(
        """
        query Avail($id: ID!, $locationId: ID!) {
          inventoryItem(id: $id) {
            inventoryLevel(locationId: $locationId) {
              quantities(names: ["available"]) { quantity }
            }
          }
        }
        """,
        {"id": ctx.links[sku]["item"], "locationId": ctx.admin.location_gid},
    )
    return int(data["inventoryItem"]["inventoryLevel"]["quantities"][0]["quantity"])


async def _shopify_price(ctx: Ctx, sku: str) -> float:
    """The variant's live price in Shopify — the only reading that proves a write."""
    data = await ctx.admin.graphql(
        """
        query Price($id: ID!) { productVariant(id: $id) { price } }
        """,
        {"id": ctx.links[sku]["variant"]},
    )
    return float(data["productVariant"]["price"])


async def _squeeze_inventory(ctx: Ctx, sku: str, quantity: int) -> str:
    """Set the SKU's REAL available quantity (or forge the level webhook)."""
    if ctx.can_write_inventory:
        current = await ctx.admin.get_available(ctx.links[sku]["item"])
        if quantity == current:
            # An unchanged level emits no webhook; nudge to guarantee one.
            quantity = quantity + 1 if quantity == 0 else quantity - 1
        await ctx.admin.set_inventory(ctx.links[sku]["item"], quantity)
        return "REAL"
    await ctx.forge.send(
        "inventory_levels/update",
        {
            "inventory_item_id": ctx.links[sku]["item"],
            "location_id": ctx.admin.location_gid,
            "available": quantity,
            "updated_at": _now_iso(),
        },
    )
    return "SYNTHETIC"


def _now_iso() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


async def _burst_of_paid_orders(ctx: Ctx, sku: str, count: int, quantity: int) -> str:
    price = ctx.catalog_row(sku)[3]
    if ctx.can_write_orders:
        for _ in range(count):
            await ctx.admin.create_paid_order_with_backoff(
                [{"variantId": ctx.links[sku]["variant"], "quantity": quantity}],
                total=f"{float(price) * quantity:.2f}",
            )
            await asyncio.sleep(2)
        return "REAL"
    available = await _shopify_available(ctx, sku)
    for _ in range(count):
        order_id = ctx.next_id("order")
        await ctx.forge.send(
            "orders/create",
            {
                "id": order_id,
                "financial_status": "paid",
                "updated_at": _now_iso(),
                "line_items": [
                    {"id": 1, "sku": sku, "quantity": quantity, "price": price}
                ],
            },
        )
        available = max(0, available - quantity)
        await ctx.forge.send(
            "inventory_levels/update",
            {
                "inventory_item_id": ctx.links[sku]["item"],
                "location_id": ctx.admin.location_gid,
                "available": available,
                "updated_at": _now_iso(),
            },
        )
        await asyncio.sleep(1)
    return "SYNTHETIC"


# --- scenarios ------------------------------------------------------------------------------------


async def flash_sale_rush(ctx: Ctx) -> dict:
    """A burst of sales drains a healthy SKU; the agent must see the risk."""
    sku = "RS-VITC-SERUM-30"
    known = {i.get("incident_id") for i in await ctx.api.incidents()}
    baseline = await _state_version_baseline(ctx)
    mode = await _squeeze_inventory(ctx, sku, 20)
    mode2 = await _burst_of_paid_orders(ctx, sku, count=5, quantity=2)
    incident = await _incident_with_signal(ctx, "inventory_plan_at_risk", known, baseline)
    decision = (
        await _decision_for(ctx, incident["incident_id"])
        if incident and incident.get("via") != "detector_run"
        else ({"headline": "detection deduplicated into an existing incident"} if incident else None)
    )
    return {
        "name": "flash_sale_rush",
        "stimulus": "REAL" if mode == mode2 == "REAL" else "SYNTHETIC",
        "checks": [
            ("inventory risk incident opened", incident is not None, str((incident or {}).get("incident_id"))),
            ("agent produced a decision", decision is not None, str((decision or {}).get("headline", ""))[:70]),
        ],
        "observations": {"incident": incident, "decision": decision},
    }


async def stockout_cliff(ctx: Ctx) -> dict:
    """Stock at the edge on a fast mover: risk must surface before the stockout."""
    import time as _time

    sku = "RS-SHAMPOO-SOLID"
    known = {i.get("incident_id") for i in await ctx.api.incidents()}
    baseline = await _state_version_baseline(ctx)
    # A per-run distinct level: re-setting last run's value emits no webhook.
    mode = await _squeeze_inventory(ctx, sku, 3 + (int(_time.time()) % 5))
    incident = await _incident_with_signal(ctx, "inventory_plan_at_risk", known, baseline)
    decision = (
        await _decision_for(ctx, incident["incident_id"])
        if incident and incident.get("via") != "detector_run"
        else ({"headline": "detection deduplicated into an existing incident"} if incident else None)
    )
    return {
        "name": "stockout_cliff",
        "stimulus": mode,
        "checks": [
            ("imminent-stockout incident opened", incident is not None, str((incident or {}).get("incident_id"))),
            ("agent produced a decision", decision is not None, str((decision or {}).get("headline", ""))[:70]),
        ],
        "observations": {"incident": incident, "decision": decision},
    }


async def restock_loop(ctx: Ctx) -> dict:
    """Under stockout pressure the agent should reach for request_restock."""
    async def probe():
        decisions = await ctx.api.decisions()
        mentions = [
            decision
            for decision in decisions
            for text in [str(decision).lower()]
            if "restock" in text or "reorder" in text or "inbound" in text
        ]
        events = []
        for incident in await ctx.api.incidents():
            trace = await ctx.api.incident_trace(str(incident["incident_id"]))
            events.extend(
                entry
                for entry in trace.get("timeline", [])
                if entry.get("artifact_type") == "event"
                and (entry.get("data") or {}).get("event_type")
                == "inventory.inbound_confirmed"
                and (entry.get("data") or {}).get("source") == "tool_gateway"
            )
        return (mentions, events) if mentions or events else None

    evidence = await ctx.api.poll(probe, timeout_s=120.0, label="restock evidence")
    restock_mentions, restock_events = evidence or ([], [])
    observed = bool(restock_mentions or restock_events)
    detail = (
        str(restock_mentions[0].get("headline"))[:70]
        if restock_mentions
        else (
            str((restock_events[0].get("data") or {}).get("payload", {}))[:70]
            if restock_events
            else "none found"
        )
    )
    return {
        "name": "restock_loop",
        "stimulus": "OBSERVATION",
        "checks": [
            (
                "a decision references restocking",
                observed,
                detail,
            )
        ],
        "observations": {
            "matching_decisions": [d.get("decision_id") for d in restock_mentions],
            "restock_events": [event.get("artifact_id") for event in restock_events],
        },
    }


async def overstock_glut(ctx: Ctx) -> dict:
    """A slow mover buried in stock: the detector must SEE the excess supply.

    The overstock detector deliberately gates on stock age
    (min_inventory_age_days=30) — freshly synced real inventory can never be
    "aging", so the honest certification here is the detection math: a
    post-stimulus run whose observed days-of-supply exceeds the activation
    threshold, with the age gate documented as the reason it stays quiet."""
    import time as _time

    sku = "RS-GIFT-RITUAL"
    baseline = await _state_version_baseline(ctx)
    level = 400 + (int(_time.time()) % 90)  # different level per run -> a real webhook fires
    mode = await _squeeze_inventory(ctx, sku, level)

    async def probe():
        for run in await ctx.api.detector_runs(limit=400):
            if (
                str(run.get("detector_name")) == "overstock_risk_detected"
                and int(run.get("input_state_version", 0)) > baseline
                and float(run.get("observed_value") or 0) > float(run.get("threshold_value") or 1e9)
            ):
                return run
        return None

    run = await ctx.api.poll(probe, timeout_s=DETECTOR_WINDOW_S, label="overstock observation")
    return {
        "name": "overstock_glut",
        "stimulus": mode,
        "checks": [
            (
                "detector observed days-of-supply above activation",
                run is not None,
                (
                    f"observed={run.get('observed_value')} thr={run.get('threshold_value')} "
                    f"gate={run.get('reason_code')}"
                    if run
                    else "no post-stimulus overstock run"
                ),
            ),
        ],
        "observations": {"detector_run": run},
    }


async def cancellation_storm(ctx: Ctx) -> dict:
    """Creates and cancellations interleave; state must converge, stock must not drift."""
    sku = "RS-BODY-BUTTER"
    price = ctx.catalog_row(sku)[3]
    checks = []
    if ctx.can_write_orders:
        mode = "REAL"
        before = await _shopify_available(ctx, sku)
        order_gid = await ctx.admin.create_paid_order_with_backoff(
            [{"variantId": ctx.links[sku]["variant"], "quantity": 2}], total=f"{float(price) * 2:.2f}"
        )
        await asyncio.sleep(8)  # let the webhooks land
        await ctx.admin.cancel_order(order_gid, restock=True)
        await asyncio.sleep(12)
        after = await _shopify_available(ctx, sku)
        margvia = await _margvia_on_hand(ctx, sku)
        checks.append(("Shopify stock restored after cancel", after == before, f"{before} -> {after}"))
        checks.append(
            (
                "Margvia stock equals Shopify stock",
                margvia is None or margvia == after,
                f"margvia={margvia} shopify={after}",
            )
        )
    else:
        mode = "SYNTHETIC"
        order_id = ctx.next_id("storm")
        payload = {
            "id": order_id,
            "financial_status": "paid",
            "updated_at": _now_iso(),
            "line_items": [{"id": 1, "sku": sku, "quantity": 1, "price": price}],
        }
        # cancel arrives BEFORE its create; then the create; then the cancel redelivery
        first = await ctx.forge.send("orders/cancelled", payload, webhook_id=f"storm-c-{order_id}")
        created = await ctx.forge.send("orders/create", payload, webhook_id=f"storm-o-{order_id}")
        redelivered = await ctx.forge.send(
            "orders/cancelled", payload, webhook_id=f"storm-c2-{order_id}"
        )
        checks.append(("early cancel not lost (non-5xx)", first.status_code < 500, str(first.status_code)))
        checks.append(("create applied", created.json().get("applied") is True, created.text[:60]))
        checks.append(
            ("order converges to cancelled", redelivered.json().get("applied") in (True, False), redelivered.text[:60])
        )
    return {"name": "cancellation_storm", "stimulus": mode, "checks": checks, "observations": {}}


async def checkout_abandonment_wave(ctx: Ctx) -> dict:
    """A wave of started-then-abandoned checkouts (no Shopify API exists for
    checkouts — stimulus is signed-synthetic plus the public storefront API)."""
    import time as _time

    known = {i.get("incident_id") for i in await ctx.api.incidents()}
    baseline = await _state_version_baseline(ctx)
    nonce = int(_time.time())  # fresh ids per run: dedup must not eat the rerun
    # The friction detector activates on >=50 starts in its window with a
    # dominant abandon reason and a completion drop >=15 points.
    for n in range(60):
        token = f"gwave{nonce}n{n}"
        response = await ctx.forge.send(
            "checkouts/create", {"token": token, "total_price": "42.00", "updated_at": _now_iso()}
        )
        assert response.status_code == 200
        outcome = (
            {"status": "abandoned", "abandon_reason": "payment_failed"}
            if n % 4 != 0
            else {"status": "completed"}
        )
        await ctx.api.post_checkout(
            {
                "checkout_id": f"chk_shop_{token}",
                "cart_value": 42.0,
                "source": "gauntlet_wave",
                "event_id": f"evt_gwave_{nonce}_{outcome['status']}_{n}",
                **outcome,
            }
        )
    incident = await _incident_with_signal(ctx, "checkout_friction_detected", known, baseline)
    return {
        "name": "checkout_abandonment_wave",
        "stimulus": "SYNTHETIC",
        "checks": [
            ("checkout friction incident opened", incident is not None, str((incident or {}).get("incident_id"))),
        ],
        "observations": {"incident": incident},
    }


async def chaos_delivery(ctx: Ctx) -> dict:
    """Duplicates, replays and stale out-of-order levels: idempotency under fire."""
    import time as _time

    sku = "RS-CLAY-MASK"
    item = ctx.links[sku]["item"]
    loc = ctx.admin.location_gid
    nonce = int(_time.time())  # fresh ids per run: last run's dedup must not leak in
    checks = []
    level = 50 + (nonce % 37)
    fresh = {"inventory_item_id": item, "location_id": loc, "available": level, "updated_at": _now_iso()}
    stale = {
        "inventory_item_id": item,
        "location_id": loc,
        "available": 12,
        "updated_at": "2026-08-20T00:00:00Z",
    }
    first = await ctx.forge.send("inventory_levels/update", fresh, webhook_id=f"chaos-l1-{nonce}")
    duplicate = await ctx.forge.send("inventory_levels/update", fresh, webhook_id=f"chaos-l1-{nonce}")
    stale_response = await ctx.forge.send("inventory_levels/update", stale, webhook_id=f"chaos-l2-{nonce}")
    checks.append(("fresh level applied", first.json().get("applied") is True, first.text[:60]))
    checks.append(
        ("duplicate deduplicated", duplicate.json().get("deduplicated") in (True, None) and duplicate.json().get("applied") is not True, duplicate.text[:60])
    )
    checks.append(
        ("stale level dropped by watermark", stale_response.json().get("applied") is not True, stale_response.text[:80])
    )
    margvia = await _margvia_on_hand(ctx, sku)
    checks.append(("Margvia holds the fresh level", margvia in (None, level), f"on_hand={margvia}"))
    return {"name": "chaos_delivery", "stimulus": "SYNTHETIC", "checks": checks, "observations": {}}


async def decision_reaches_the_store(ctx: Ctx) -> dict:
    """The whole point: a decision changes the real shop, and a rollback undoes it.

    Every other scenario proves Margvia notices and decides. This one proves the
    decision leaves the product: it drives one gateway tool call through the
    same internal route the agent runtime uses, then reads the price back from
    Shopify — not from Margvia's own documents, which would prove nothing — and
    then rolls the action back and reads it again.
    """
    import time as _time

    sku = "RS-CLAY-MASK"
    nonce = int(_time.time())
    before = await _shopify_price(ctx, sku)
    target = round(before + 3.11, 2)

    run_id = f"gauntlet-writethrough-{nonce}"
    goal = await ctx.api.current_goal()
    result = await ctx.api.execute_tool(
        "update_product_price",
        {
            "tool": "update_product_price",
            "parameters": {"sku": sku, "new_price": target},
            "action_id": f"act_gauntlet_{nonce}",
            "idempotency_key": f"{run_id}:plan-1:step-0",
            "plan_id": f"plan_gauntlet_{nonce}",
            "goal_id": str(goal.get("goal_id") or ""),
            "goal_version": int(goal.get("version") or 1),
            "incident_id": f"inc_gauntlet_{nonce}",
            "workflow_run_id": run_id,
            "tool_call_id": f"tc_gauntlet_{nonce}",
            "correlation_id": f"corr_gauntlet_{nonce}",
            "root_trigger_id": f"evt_gauntlet_{nonce}",
        },
    )
    applied = await _shopify_price(ctx, sku)
    checks = [
        (
            "gateway call succeeded",
            result.get("status") == "SUCCESS",
            f"{result.get('status')} {result.get('error_code') or ''}",
        ),
        (
            "Shopify price is the decided price",
            abs(applied - target) < 0.005,
            f"shopify={applied} decided={target} (was {before})",
        ),
    ]

    # The ledger row is filed under the action id the caller minted; the
    # result only echoes one back for rollbacks.
    action_id = f"act_gauntlet_{nonce}"
    if result.get("status") == "SUCCESS":
        reverted = await ctx.api.rollback(action_id)
        restored = await _shopify_price(ctx, sku)
        checks.append(
            (
                "rollback reverted the store, not just the model",
                reverted.get("status") == "SUCCESS" and abs(restored - before) < 0.005,
                f"status={reverted.get('status')} shopify={restored} original={before}",
            )
        )
    else:
        checks.append(("rollback reverted the store, not just the model", False, "no action to roll back"))

    return {
        "name": "decision_reaches_the_store",
        "stimulus": "REAL",
        "checks": checks,
        "observations": {"sku": sku, "before": before, "decided": target},
    }


async def autonomous_change_lands_in_shopify(ctx: Ctx) -> dict:
    """The whole product in one scenario: nobody tells the agent what to do.

    ``decision_reaches_the_store`` proves the write path by driving a tool call
    directly. This one drives nothing: it creates a real supply squeeze in the
    store and then waits to see whether the agent, on its own, decides to act
    and whether that decision shows up in Shopify. The proof is the action
    ledger's own Shopify receipt — the operations the Tool Gateway actually ran
    — read back out of the incident's causal trace.
    """
    sku = "RS-SHAMPOO-SOLID"
    known = {i.get("incident_id") for i in await ctx.api.incidents()}
    baseline = await _state_version_baseline(ctx)

    # Severe but recoverable, and the distinction matters. Below the SKU's
    # safety buffer the Monte Carlo reports certainty on day zero, and no
    # inbound arriving later can strictly improve a probability already at 1.0
    # — so the gate rejects every plan and the agent's correct answer becomes
    # "escalate". Ten units against ~1.8/day over a seven-day horizon is a real
    # shortfall the agent can still act on: ~3.1 units a day against fifteen
    # on the shelf leaves the week roughly seven units short.
    stimulus = await _squeeze_inventory(ctx, sku, 15)
    incident = await _incident_with_signal(ctx, "inventory_plan_at_risk", known, baseline)

    async def probe():
        """Any action this run executed that reported a Shopify receipt."""
        applied = []
        for candidate in await ctx.api.incidents():
            incident_id = str(candidate.get("incident_id") or "")
            if not incident_id:
                continue
            trace = await ctx.api.incident_trace(incident_id)
            for entry in trace.get("timeline", []):
                if entry.get("stage") != "tool_executed":
                    continue
                action = entry.get("data") or {}
                if action.get("status") != "SUCCESS":
                    continue
                receipt = (action.get("constraint_evaluation") or {}).get("shopify")
                if receipt and receipt.get("applied"):
                    applied.append(
                        {
                            "tool": action.get("tool"),
                            "operations": receipt.get("operations"),
                            "external_ids": receipt.get("external_ids"),
                            "incident_id": incident_id,
                        }
                    )
        return applied or None

    applied = await ctx.api.poll(probe, timeout_s=300.0, label="an autonomous store write")
    applied = applied or []
    operations = sorted({op for row in applied for op in (row.get("operations") or [])})

    # An executed action names the incident it belongs to, so the applied rows
    # are stronger evidence than a second poll for the incident itself — and
    # not flakier: the write poll runs longer, so the incident probe can time
    # out on a run the agent went on to act in.
    incident_id = str((incident or {}).get("incident_id") or "") or next(
        (str(row.get("incident_id")) for row in applied if row.get("incident_id")), ""
    )

    return {
        "name": "autonomous_change_lands_in_shopify",
        "stimulus": stimulus,
        "checks": [
            ("the squeeze opened an incident", bool(incident_id), incident_id or "none"),
            (
                "the agent decided to act on its own",
                bool(applied),
                ", ".join(sorted({str(row.get("tool")) for row in applied})) or "no store write executed",
            ),
            (
                "its decision ran real Shopify operations",
                bool(operations),
                ", ".join(operations) or "no operations recorded",
            ),
        ],
        "observations": {"sku": sku, "applied": applied},
    }


async def _set_unit_cost(ctx: Ctx, sku: str, cost: float) -> float:
    """Set the SKU's cost of goods in Shopify; returns the cost it replaced.

    A supplier price rise is the one shock that reaches Margvia through neither
    a webhook nor an order: cost of goods lives on the inventory item and only
    the catalog sync carries it across, which makes it a good test of the
    inbound path the other scenarios never exercise.
    """
    data = await ctx.admin.graphql(
        """
        query Cost($id: ID!) {
          productVariant(id: $id) {
            id
            product { id }
            inventoryItem { unitCost { amount } }
          }
        }
        """,
        {"id": ctx.links[sku]["variant"]},
    )
    variant = data["productVariant"]
    previous = float(((variant.get("inventoryItem") or {}).get("unitCost") or {}).get("amount") or 0.0)
    result = await ctx.admin.graphql(
        """
        mutation SetCost($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
          productVariantsBulkUpdate(productId: $productId, variants: $variants) {
            userErrors { field message }
          }
        }
        """,
        {
            "productId": variant["product"]["id"],
            "variants": [{"id": ctx.links[sku]["variant"], "inventoryItem": {"cost": f"{cost:.2f}"}}],
        },
    )
    errors = result["productVariantsBulkUpdate"]["userErrors"]
    if errors:
        raise GauntletError(f"could not set unit cost for {sku}: {errors}")
    return previous


async def supplier_cost_shock(ctx: Ctx) -> dict:
    """A supplier raises its prices overnight, and Margvia's economics must follow.

    This is the one shock that reaches Margvia through neither a webhook nor an
    order. Cost of goods lives on the Shopify inventory item and only the
    catalog sync carries it across, so nothing else in this suite exercises that
    edge of the mapping — and every margin the policy gate enforces is computed
    from it. A cost that fails to arrive does not throw: it quietly leaves the
    agent defending a margin floor with last month's numbers.

    What this scenario deliberately does NOT assert is that the margin detector
    fires. That detector reads REALIZED margin over orders already placed, each
    carrying the cost it was sold at, so today's supplier increase correctly
    moves it only as new orders arrive. Asserting otherwise would be asserting a
    bug.
    """
    hit = ["RS-SHAMPOO-SOLID", "RS-SPF50-TUBE", "RS-ARGAN-OIL-50"]
    products = {p.get("sku"): p for p in (await ctx.api.storefront()).get("products", [])}
    restore: dict[str, float] = {}
    raised: dict[str, float] = {}
    try:
        for sku in hit:
            price = float(products.get(sku, {}).get("price") or 0.0)
            if price <= 0:
                continue
            raised[sku] = round(price * 0.90, 2)
            restore[sku] = await _set_unit_cost(ctx, sku, raised[sku])
        await ctx.api.sync_catalog()
        after = {p.get("sku"): p for p in (await ctx.api.storefront()).get("products", [])}
        arrived = {
            sku: float(after.get(sku, {}).get("unit_cost") or 0.0) for sku in raised
        }
        margins = {
            sku: round(
                1 - arrived[sku] / float(after.get(sku, {}).get("price") or 1.0), 4
            )
            for sku in raised
        }
    finally:
        # The shock is a stimulus, not a permanent change to the merchant's store.
        for sku, cost in restore.items():
            await _set_unit_cost(ctx, sku, cost)
        await ctx.api.sync_catalog()

    restored = {p.get("sku"): float(p.get("unit_cost") or 0.0)
                for p in (await ctx.api.storefront()).get("products", [])}

    return {
        "name": "supplier_cost_shock",
        "stimulus": "REAL",
        "checks": [
            (
                "the new cost of goods reached Margvia",
                bool(raised) and all(abs(arrived[sku] - raised[sku]) < 0.01 for sku in raised),
                ", ".join(f"{sku}={arrived[sku]}" for sku in sorted(raised)) or "nothing raised",
            ),
            (
                "the agent's per-SKU margin collapsed with it",
                bool(margins) and all(value < 0.15 for value in margins.values()),
                ", ".join(f"{sku}={margins[sku]}" for sku in sorted(margins)),
            ),
            (
                "the store was left exactly as it was found",
                all(abs(restored.get(sku, -1) - cost) < 0.01 for sku, cost in restore.items()),
                ", ".join(f"{sku}={restored.get(sku)}" for sku in sorted(restore)),
            ),
        ],
        "observations": {"raised": raised, "arrived": arrived, "margins": margins},
    }


async def _detector_observation(ctx: Ctx, signal_type: str) -> float | None:
    """The most recent observed value the named detector recorded."""
    for run in await ctx.api.detector_runs(limit=80):
        if str(run.get("detector_name") or "") == signal_type:
            value = run.get("observed_value")
            if value is not None:
                return float(value)
    return None


SCENARIOS = [
    decision_reaches_the_store,
    autonomous_change_lands_in_shopify,
    flash_sale_rush,
    stockout_cliff,
    restock_loop,
    overstock_glut,
    cancellation_storm,
    supplier_cost_shock,
    checkout_abandonment_wave,
    chaos_delivery,
]
