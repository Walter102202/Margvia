# Shopify-native weekly autopilot — design

**Date:** 2026-08-30
**Status:** Approved design
**Scope:** One Margvia deployment connected to the existing Shopify development store

## Context

Margvia is an autonomous commerce operator for real businesses. The Scenario Lab is a demo and
diagnostic surface, not the product's source of commerce truth. When Shopify is connected, a
purchase, cancellation or inventory change made in Shopify must update Margvia continuously,
whether or not the Scenario Lab is open. Margvia must always show that it considered the event,
even when deterministic materiality or policy rules correctly decide that no action is needed.

The repository already has the core Shopify loop:

- catalog and single-location inventory reconciliation;
- HMAC-verified order, checkout and inventory webhooks;
- paid-order and cancellation projection with redelivery idempotency;
- thirteen grantable tools that write Shopify before committing locally;
- store-first rollback; and
- a real-store gauntlet that can create paid orders and change inventory in Shopify.

What does not exist is a Shopify-aware `weekly_autopilot`. The current Scenario Engine injects
fixed seed SKUs through public simulated-commerce endpoints, and those endpoints correctly reject
with `SHOPIFY_AUTHORITATIVE_MODE` when Shopify is enabled. The connected demo therefore needs a
separate stimulus adapter and observer while preserving the current flag-off demo unchanged.

## Product decision

`MARGVIA_SHOPIFY_ENABLED` remains the top-level mode switch for the pilot:

- `false`: the existing seeded storefront, simulated purchases and Scenario Lab behave exactly as
  they do today;
- `true`: Shopify owns current catalog, orders and inventory, and Margvia continuously operates the
  connected store.

An additional `MARGVIA_SHOPIFY_DEMO_HARNESS_ENABLED` flag, default `false`, enables only the
development-store aids required to compress and explain the demo. It never changes which system
owns orders or inventory. Setting it is the operator's explicit assertion that the configured shop
is the disposable demo store; the pilot does not claim to detect a shop's development status.

The pilot is deliberately single-store and uses the existing custom-app connection. OAuth,
multi-merchant tenancy, App Store distribution and multiple Shopify locations remain future work.

## Goals

1. Automatically project the connected Shopify catalog into Margvia's storefront.
2. Import available real Shopify order history during bootstrap.
3. When the demo store has insufficient history, generate deterministic history for the same
   synchronized products without mutating Shopify or current inventory.
4. Incorporate every paid Shopify purchase, cancellation and inventory change into Margvia's
   normal event, snapshot, detector and agent pipeline.
5. Run an accelerated `weekly_autopilot` over dynamically selected Shopify products.
6. Use real Shopify operations for new orders, current inventory changes, agent actions and
   rollbacks.
7. Use clearly labelled simulated data only for historical backfill, session/checkout telemetry
   and accelerated business time.
8. Let the harness observe and explain events; it must not intercept or re-emit Shopify facts.
9. Preserve the existing flag-off demo without behavioral or fixture changes.

## Non-goals

- OAuth or a merchant-facing Shopify installation flow.
- Multiple stores or locations.
- Production use of accelerated time or synthetic telemetry.
- Rebuilding the Shopify storefront or checkout inside Margvia.
- Web Pixel, ShopifyQL or advertising-platform integrations in this slice.
- Claiming that demo backfill or session telemetry came from Shopify.
- Guaranteeing that every Shopify event causes an agent run or action.

## Authority and provenance

| Fact | Authority in connected mode | Provenance |
| --- | --- | --- |
| Product, variant, SKU, price, cost, status | Shopify Admin API | `SHOPIFY_REAL` |
| Current available inventory | Shopify location snapshot/webhook | `SHOPIFY_REAL` |
| New paid order or cancellation | Shopify webhook | `SHOPIFY_REAL` |
| Agent price, discount, status, bundle, storefront, campaign or restock action | Shopify write receipt | `SHOPIFY_REAL` |
| Historical orders when the store has them | Shopify Admin API import | `SHOPIFY_REAL_HISTORY` |
| Missing historical orders, sessions and checkouts for the empty demo store | Internal deterministic import | `DEMO_BACKFILL` |
| Accelerated session and checkout activity during the week | Internal demo telemetry route | `DEMO_TELEMETRY` |
| Business-day advancement | Demo-only clock | `DEMO_TIME` |

All persisted and rendered evidence must retain one of these typed origins. `SHOPIFY_REAL` is
reserved for data delivered by Shopify or read back from Shopify; the harness cannot assign it.

## Connection bootstrap

The first connected startup creates or updates a `shopify_connection` status record with these
states: `VALIDATING`, `SYNCING`, `BACKFILLING`, `READY` and `DEGRADED`. The commerce API remains
healthy while a recoverable upstream failure leaves the connection degraded.

The bootstrap performs these steps in order:

1. Validate the configured shop domain, location, token and required scopes.
2. Verify the required webhook subscriptions point to the deployed commerce API.
3. Fetch and validate the complete catalog snapshot before committing any catalog changes.
4. Reconcile products, variants, links and authoritative inventory.
5. Build a default storefront configuration from active synchronized product IDs. Existing valid
   merchant-owned ordering and featured choices survive later reconciliation.
6. Import up to sixty days of paid Shopify orders without changing inventory or publishing them
   as new commerce activity.
7. When the demo harness is enabled and the imported history is insufficient for the scenario,
   generate deterministic backfill using the synchronized SKUs, current prices and costs.
8. Re-sync inventory so Shopify truth wins after all historical work.
9. Mark the connection `READY` and expose counts, omissions and timestamps in the Console.

Catalog synchronization is automatic at bootstrap and recoverable through the existing internal
sync route. Product create/update/delete webhooks trigger reconciliation for freshness, and one
scheduled full reconciliation repairs missed deliveries and drift.

## Connected storefront

`GET /v1/storefront` continues to read the normalized `products`, `inventory` and `stores`
documents. Because catalog reconciliation already writes those collections, synchronized Shopify
products appear without a separate seed catalog.

The Margvia storefront is a read projection in connected mode. It shows product name, SKU, current
price, discount, availability and active state, but it does not create local purchases. A shopper
buys in Shopify. The existing simulated purchase controls remain available only in flag-off mode.

## Continuous Shopify event flow

The permanent path is independent of the harness:

```text
Shopify webhook
  -> HMAC/domain validation
  -> canonical order or inventory event
  -> business snapshot recomputation
  -> every deterministic detector records an evaluation
  -> material and goal-relevant signal, when warranted
  -> bounded ADK run
  -> deterministic simulation and policy gate
  -> Tool Gateway writes Shopify first
  -> action receipt and generated events
  -> deferred verification
  -> maintain, replan or store-first rollback
```

Only a fully paid order becomes realized revenue. Shopify inventory snapshots, not order deltas,
own `on_hand`, preventing double subtraction when order and inventory webhooks arrive in either
order. Webhook IDs and natural resource keys keep redelivery idempotent.

"Margvia considered the event" means the canonical event, resulting business snapshot and detector
evaluations are persisted. A suppressed detector result is a successful terminal outcome, not a
missing reaction. The model is invoked only after materiality and goal-relevance checks pass.

## Harness as observer

The harness stores a start timestamp, store ID, product-role bindings and the Shopify resource IDs
of any operations it requested. Its live feed projects every canonical event and detector result
for the connected store during the run window, including events initiated manually in Shopify.

It does not add a scenario ID to an upstream Shopify webhook, rewrite the event's causal envelope
or republish the event. Requested operations are associated observationally by Shopify resource ID,
SKU and time window. Unrelated Shopify activity still affects the real business snapshot and is
shown in the feed.

The UI distinguishes:

- **Live from Shopify** — webhook or Admin API/read-back evidence;
- **Demo history** — deterministic pre-run baseline import; and
- **Demo telemetry** — accelerated session/checkout facts.

For every live Shopify event the story shows its type, product/SKU, quantity or value change,
snapshot impact, detector evaluations and final outcome. A no-action result remains visible with
its deterministic suppression reason.

## Shopify-native weekly autopilot

### Dynamic product roles

The connected scenario cannot contain seed-specific product IDs. Preparation deterministically
binds active synchronized products to roles:

- `inventory_risk_product`: unique active SKU, tracked inventory, reliable cost and sufficient
  stock to create a recoverable shortfall;
- `overstock_pricing_product`: distinct active SKU, reliable cost, slow historical velocity and
  enough headroom for an inventory increase;
- `bundle_product_a` and `bundle_product_b`: two distinct active SKUs with compatible costs and
  enough stock for test co-purchases; and
- `conversion_surface_product`: an active product eligible for storefront placement changes.

Bindings are sorted and deterministic. Preparation fails before mutating Shopify when it cannot
fill every role, and the error names the missing eligibility condition.

### Historical preparation

Real Shopify paid-order history is imported first. The empty demo store is then supplemented with
deterministic orders, sessions and checkouts for the bound products. The generated history:

- is labelled `DEMO_BACKFILL`;
- is written through the existing internal history-import path;
- is never published on the event bus;
- opens no incidents;
- never adjusts inventory; and
- calibrates the bundle pair just below its materiality threshold so one later real Shopify
  co-purchase can cross it.

### Revised weekly story

The campaign-underperformance chapter is removed; no marketing connection is required.

1. **Connect and activate.** Bootstrap the Shopify catalog/history, display the products and
   activate the merchant's seven-day objective.
2. **Steady activity.** New paid orders created or completed in Shopify arrive automatically and
   Margvia records both material and suppressed evaluations.
3. **Inventory pressure.** The harness makes a concurrency-safe inventory adjustment in Shopify,
   then waits for the real `inventory_levels/update` webhook. Margvia detects the shortfall and
   chooses an autonomous mitigation.
4. **Overstock and pricing.** The harness increases inventory for the overstock product in Shopify.
   Margvia may choose a bounded price reduction or discount; the selected action writes Shopify
   and is independently readable there.
5. **Underperformance and replan.** Real test orders plus calibrated demo telemetry make the first
   pricing response underperform. The verifier records the outcome and replans without a merchant
   approval.
6. **Conversion harm and rollback.** The existing accelerated low-intent session sequence drives a
   conversion incident. A harmful storefront response is verified and rolled back in Shopify
   before the local restore. The feed labels the sessions `DEMO_TELEMETRY` and the action and
   reversal `SHOPIFY_REAL`.
7. **Bundle opportunity.** The historical pair sits immediately below threshold. One paid
   co-purchase in Shopify crosses it, demonstrating that an ordinary purchase can change the
   agent's decision. Any resulting bundle write is applied in Shopify.
8. **Final report.** Accelerated business time reaches the goal horizon and produces the existing
   operating summary: material changes, replan, rollback, margin, inventory, model usage and cost.

The exact selected tool remains agent-controlled. Scenario preparation shapes facts and product
eligibility; it never orders the agent to reduce a price, create a bundle or restock.

## Stimulus adapters

Connected `weekly_autopilot` replaces direct public endpoint injection with closed adapters:

### Shopify stimulus adapter

Allowed demo-store operations:

- create a paid test order through Shopify Admin API when a reproducible order is needed;
- make a concurrency-safe inventory adjustment at the configured location; and
- read Shopify facts needed to verify that the webhook or agent write landed.

The adapter resolves identity only through active `shopify_links`. It never writes Margvia's order
or inventory documents. After each operation it waits for the corresponding Shopify webhook and
fails honestly on timeout rather than injecting a substitute event.

### Demo telemetry adapter

An internal authenticated route accepts only the session and checkout shapes needed by the current
weekly scenario. It is mounted only when both Shopify and the demo-harness flags are true. It:

- rejects orders, inventory, product, cost and campaign mutations;
- stamps `source=demo_telemetry` and the active demo run ID;
- uses the normal session/checkout ingestion handlers and detector pipeline; and
- is absent in ordinary connected deployments.

### Demo clock adapter

Only the demo harness may advance business time. Production Shopify mode continues to use real time
and Cloud Scheduler. Shopify webhook receipt time and upstream timestamps remain preserved as
source metadata; the accelerated business timestamp is recorded separately and is never presented
as Shopify time.

## Failure and recovery behavior

- Invalid credentials, domain, location or scopes leave the connection `DEGRADED` with an
  actionable error and no partial bootstrap claim.
- Catalog pages are fetch-first and validate-first; an invalid later page commits none of the new
  snapshot.
- If an expected Shopify webhook does not arrive, the harness remains `WAITING_FOR_SHOPIFY` until
  timeout and then fails that step. It never forges a replacement.
- Pending orders do not count as revenue; an unmapped line is recorded without partial order
  projection.
- Duplicate and out-of-order Shopify deliveries converge through existing webhook IDs, resource
  keys and inventory watermarks.
- A failed Shopify tool write prevents the local commit. A local commit failure after a Shopify
  write invokes the existing external compensation path.
- Rollback reverses Shopify first. A rejected reversal leaves the local document unchanged and
  records `EXTERNAL_STORE_REJECTED`.
- Historical backfill is retry-safe and does not change current inventory.
- Missing eligible products or insufficient scopes fail preflight before the harness mutates
  Shopify. The harness flag is the explicit operator authorization to mutate the configured demo
  shop.

## Deployment and secret boundary

For the Cloud Run demo, Shopify configuration must be added to deployment wiring. The commerce API
is the only service that needs the Admin token and webhook secret. Signal Worker needs a non-secret
commerce-authority setting so it projects Shopify inventory correctly; it should not receive
Shopify credentials. Agent Runtime reaches Shopify only through the commerce API Tool Gateway.

Secrets live in Secret Manager and never in Terraform state, repository files, logs, traces or
browser responses. The harness uses internal authentication and is never exposed as a public
commerce mutation surface.

## Verification strategy

Tests remain minimal and boundary-focused:

1. **Bootstrap integration:** synchronized Shopify products appear in `GET /v1/storefront`; real
   history imports first; demo backfill uses only synchronized SKUs and leaves inventory unchanged.
2. **Continuous purchase:** one paid Shopify order webhook produces one canonical order/event,
   updates revenue and persists detector evaluations; exact redelivery is deduplicated.
3. **Connected inventory shock:** the Shopify adapter changes inventory, local state changes only
   after the authenticated webhook, and a material snapshot can open an incident.
4. **Observer feed:** a manual Shopify event not requested by the harness appears in the active run
   and affects the same snapshot/detectors as any other live event.
5. **Provenance boundary:** only Shopify input/read-back receives `SHOPIFY_REAL`; backfill and
   telemetry cannot claim it.
6. **Demo-route closure:** flag-off preserves the current demo; Shopify-on/harness-off exposes no
   synthetic mutation route; the demo telemetry route refuses orders and inventory.
7. **Connected weekly behavior:** the dynamic scenario completes with at least three material
   changes, one replan, one store-backed rollback, margin at or above the goal floor, no stockout
   and a complete causal/cost trail.
8. **Registry and store reversal gates:** the existing Shopify map, writer and reversal suites stay
   green, followed once by the repository's complete Definition of Done before integration.

## Acceptance criteria

- Starting the configured deployment automatically makes the demo store's Shopify products visible
  in Margvia and reports connection readiness.
- A purchase performed directly in Shopify is visible once in Margvia without opening or arming the
  harness.
- Margvia shows that every live event was evaluated, including a deterministic no-action reason.
- The Shopify-native week uses real products, orders, current inventory, agent writes and rollback.
- The demo explicitly labels synthetic history, session/checkout telemetry and accelerated time.
- The harness can lower or raise inventory only by asking Shopify and waiting for its webhook.
- The agent, not the harness, selects the pricing, bundle, restock or storefront action.
- Disabling Shopify restores the existing demo behavior unchanged.
- Disabling the demo harness while Shopify remains connected leaves a continuously operating real
  store with no synthetic mutation surface.
