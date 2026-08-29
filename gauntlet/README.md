# The real-store gauntlet

Advanced certification suite that exercises Margvia against a **real Shopify
development store**: it builds a realistic world, throws critical business
situations at the store, and asserts that the full pipeline — webhooks →
detectors → incidents → agent decisions — produces the outcome a connecting
merchant should expect. The Scenario Lab proves the machinery on simulated
data; the gauntlet proves it on the real integration.

Judging alignment: "Innovation & Operational Utility (40%) — autonomous,
high-value action with little to no hand-holding", demonstrated against real
commerce infrastructure, plus "Demo & Production Readiness (30%)" via the
reproducible certification report.

## Prerequisites

- The stack running with real-store mode on (`docs/shopify-connection.md`):
  `MARGVIA_SHOPIFY_*` in `.env`, `scripts/dev_all.py`, a tunnel, and the
  webhook subscriptions pointed at it (skill: `shopify-real-store`).
- Custom-app scopes: `read_products, write_products, read_orders,
  read_inventory` are required; **`write_orders` and `write_inventory` unlock
  fully real stimuli** (API-created paid orders, real inventory moves →
  Shopify emits the webhooks itself). Missing write scopes degrade affected
  scenarios to signed-synthetic webhooks, and the report labels every
  stimulus `REAL` or `SYNTHETIC`.

## Phases

```bash
uv run python -m gauntlet.runner --prepare      # phase 0: build the world
uv run python -m gauntlet.runner                # run every scenario + report
uv run python -m gauntlet.runner --scenario flash_sale_rush
```

Phase 0 (`--prepare`) builds a coherent, realistic world:

1. Store configuration only (`POST /internal/history/bootstrap-configuration`):
   storefront layout, customer segments, detector thresholds and simulation
   constants — what Shopify does not hold. Products, inventory, the demo
   campaigns and commerce history are deliberately NOT loaded, so no demo SKU
   ever enters a real-store world — not even through a campaign offer that
   targets one; the catalog and the stock come from the dev store in the next
   steps.
2. Realistic catalog in the dev store via the Admin API (the snowboard test
   data is archived) — SKUs prefixed `RS-`.
3. Catalog sync into Margvia.
4. Deterministic 30-day history backfill for the real SKUs through the
   internal history import (`POST /internal/history/import`: written to the
   collections, never published on the bus; `occurred_at` in the past; seeded
   RNG) — detectors need velocity/conversion baselines to reason about the
   real catalog, and a backfill must not open incidents while it runs.
5. Re-sync so `on_hand` re-anchors to Shopify's truth after the backfill.
6. Goal compile → create → activate.

## Scenarios

| # | Scenario | Stimulus | Expects |
| --- | --- | --- | --- |
| 1 | `flash_sale_rush` | burst of paid orders on one SKU | inventory risk signal → incident → agent decision |
| 2 | `stockout_cliff` | inventory set near zero, then sales | imminent-stockout incident (priority 2) |
| 3 | `cancellation_storm` | create/cancel interleavings + redeliveries | convergent orders, zero inventory drift, no phantom incidents |
| 4 | `overstock_glut` | huge inventory on a slow mover | overstock signal |
| 5 | `checkout_abandonment_wave` | abandoned checkout wave (synthetic-signed: Shopify has no checkout API) | checkout-friction/conversion detector reaction |
| 6 | `restock_loop` | stockout pressure | agent proposes `request_restock`; inbound appears |
| 7 | `chaos_delivery` | duplicate + out-of-order webhook permutations | idempotency: every replay deduplicates, state converges |
| 8 | `decision_reaches_the_store` | one gateway tool call (`update_product_price`) driven through the internal route the agent runtime uses, then `rollback_action` | the price read back **from Shopify** is the decided price, and after the rollback the original one — the write path and its reversal, proven against the store rather than Margvia's own documents |
| 9 | `autonomous_change_lands_in_shopify` | a real, recoverable supply squeeze on one SKU — nothing else; nobody tells the agent what to do | the agent decides on its own and the action ledger's Shopify receipt, read out of the incident's causal trace, names the operations the Tool Gateway actually ran in the store |
| 10 | `supplier_cost_shock` | unit costs raised on the Shopify inventory items, then a catalog sync | Margvia's `unit_cost` follows the store (the one field only the sync carries, and the one every margin rule is computed from); deliberately does NOT assert the margin detector fires — it reads realized margin over orders already placed |

The `#` column is a label, not the run order: the runner executes the registry order in
`gauntlet/scenarios.py` (`SCENARIOS`), which starts with the two store-write scenarios.

Each scenario reports: stimulus mode (REAL/SYNTHETIC), observed detector
runs/signals/incidents/decisions inside its window, assertion verdicts, and
timing. The final artifact is `gauntlet/report/<timestamp>.json` plus a
console summary — the certification a connecting store gets. `--scenario`
accepts only registered names (a typo is a usage error before anything runs),
and a run in which no check executed is `NO_CHECKS`, never `CERTIFIED` —
`gauntlet.evidence` refuses to freeze a bundle from such a report.

## Honesty notes

- The gauntlet never talks to model backends directly; the agent path is
  whatever `MARGVIA_MODEL_BACKEND` selects (fake locally, Vertex on GCP).
- Backfilled history is synthetic by definition and enters through the internal
  history import (`POST /internal/history/import`, `X-Margvia-Internal` token),
  not the public commerce routes — those correctly refuse simulated writes while
  Shopify is authoritative, and the import writes the collections without
  publishing on the bus — labeled `source="gauntlet_backfill"`.
- Detector blind spots on real data (no Shopify session/view telemetry) are
  documented in `docs/shopify-connection.md`; scenario 5 exists precisely to
  exercise the parts that DO see real checkouts.
