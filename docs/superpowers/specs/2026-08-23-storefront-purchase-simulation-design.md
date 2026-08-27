# Storefront purchase simulation and unified stock truth — design

**Date:** 2026-08-23

**Status:** approved in chat; revised after adjacent-system audit; awaiting final review

**Base:** `origin/main` at `9af5e4d37cbea49fbd709892843c939ae1e5e981`

**Design branch:** `docs/storefront-purchase-simulation`

## Motivation

Margvia already has the complete deterministic backend path for commerce facts:
`POST /v1/orders` persists an order and `order.created`, publishes it to the Signal Worker,
records every detector evaluation, and invokes the agent only when a material signal passes the
goal, action, duplicate, and cooldown gates. The storefront, however, is read-only. A viewer can
see the state that agent tools change but cannot create an ordinary shopper purchase and watch
that purchase travel through the real system.

This feature makes the storefront an honest input as well as an output. A shopper can buy one
product, the order consumes real simulated inventory, and the resulting raw event follows the
same path as scenario and sandbox orders. A purchase never calls the model directly. It may
produce only DetectorRuns, or it may cross a material threshold and lead to a signal, incident,
bounded ADK run, and tool execution.

The design also closes a stock-consistency gap discovered during analysis. Today the Signal
Worker treats inbound lots whose ETA has passed as available, while several other readers use
the raw `on_hand - reserved` fields. A storefront that displays exact stock cannot build on two
different answers. The feature therefore establishes one business-time stock projection and
uses it across the affected operational surfaces.

## Goals

1. Show exact available stock for every product on the storefront shelf and product detail page.
2. Let a shopper buy 1–5 units of one active product from its detail page.
3. Resolve price, cost, discount, product identity, and stock on the server; the browser supplies
   only purchase identity, product identity, and quantity.
4. Persist the order, inventory decrement, and root `order.created` event atomically.
5. Make retries idempotent without silently accepting a reused key with a different payload.
6. Feed each purchase through the existing event → state → DetectorRun → signal → incident →
   agent path without adding a direct model trigger.
7. Use one business-time projection for on-hand stock, reservations, and matured inbound lots.
8. Preserve the existing seed values, detector calibration, scenario recipes, prompts, ADK
   graph, tool policies, and model-call gates.
9. Keep Shopify real-store mode truthful: stock remains visible, but simulated purchases are
   disabled because Shopify is authoritative for real-store `on_hand`.
10. Prove both outcomes end to end: an ordinary purchase that does not invoke the model, and a
    material burst that does.
11. Return the shopper response after the commerce transaction, without making the browser wait
    for a potentially multi-stage agent run in local mode.
12. Keep generated order/event IDs inside the canonical `{prefix}_{12 hex}` registry contract.
13. Make a same-ID retry recover an event whose first bus dispatch did not reach Signal Worker.

## Non-goals

- A cart, cart persistence, multi-product checkout, customer account, payment, tax, shipping, or
  fulfillment simulation.
- Emitting `checkout.started`, `checkout.completed`, or `session.completed` for this MVP.
- Forcing a signal or model call for every purchase.
- Changing detector thresholds, materiality, cooldowns, action allowlists, prompts, seed
  quantities, or scenario calibration.
- Writing simulated orders or inventory changes back to Shopify.
- Shopify Admin API writes, remote rollback, or a second source of truth for Shopify inventory.
- Exposing detector, signal, incident, model, or trace terminology in shopper-facing copy.
- Generalizing all commerce ingestion around a new provider abstraction.
- A durable transactional outbox or a general rewrite of Pub/Sub/local-bus delivery. The purchase
  path adds bounded best-effort recovery using the existing event processing marker.
- Correcting unrelated Firestore transaction callbacks that do not participate in this feature.

## Invariants

1. A raw purchase event never invokes the LLM directly.
2. `available = max(effective_on_hand - reserved, 0)`.
3. `effective_on_hand = stored_on_hand + matured_inbound_units` at the current business date.
4. Safety stock is not subtracted from shopper availability. It remains a planning buffer so
   real purchases can move the store into a risk state that detectors must handle.
5. Future inbound stock is not sellable before its ETA.
6. A matured inbound lot is credited exactly once; consumption may reduce that lot's remaining
   quantity but never silently promotes it into stored `on_hand`.
7. The server, never the browser, determines effective unit price and unit cost.
8. A successful purchase cannot leave an order without its inventory mutation and root event.
9. Replaying the same `purchase_id` and payload changes nothing a second time.
10. Reusing a `purchase_id` with a different product or quantity is a conflict.
11. Quantity must be between one and five and cannot exceed current available stock.
12. Shopify-enabled mode never accepts a simulated purchase.
13. The storefront response never exposes `reserved`, `safety_stock`, inbound schedules, costs,
    detector evidence, or model state.
14. Existing public commerce endpoints and scenario definitions keep their contracts in the
    default simulated mode; Shopify-authoritative mode gains explicit mutation guards.
15. Generated `order_id` and `event_id` use registered `ord_` / `evt_` prefixes followed by
    exactly twelve lowercase hexadecimal characters.
16. The purchase HTTP body is sent before detector or agent delivery runs in the response's
    background task.
17. Background dispatch captures causal/trace attributes while the request span is active.
18. A repeated purchase may republish only while the event lacks Signal Worker's idempotency
    marker; downstream event handling remains the final duplicate guard.

## Existing stock model and calibration

`inventory/{sku}` already stores:

```text
sku
store_id
on_hand
reserved
safety_stock
inbound[] = { eta, quantity }
stocked_at
schema_version
```

The committed seed starts with `reserved = 0` for every SKU and these positions:

| Product | SKU | On hand | Safety stock | Future inbound |
| --- | --- | ---: | ---: | --- |
| Argan Repair Shampoo | `HAIR-SHAMPOO-250` | 160 | 16 | — |
| Argan Repair Conditioner | `HAIR-CONDITIONER-250` | 140 | 14 | — |
| Deep Repair Hair Mask | `HAIR-MASK-200` | 70 | 8 | — |
| Silk Finish Hair Oil | `HAIR-OIL-100` | 58 | 6 | — |
| Gentle Foam Cleanser | `SKIN-CLEANSER-150` | 120 | 12 | — |
| Rose Balancing Toner | `SKIN-TONER-200` | 90 | 10 | — |
| Vitamin C Serum | `SKIN-SERUM-30` | 110 | 10 | — |
| Hydra Day Cream | `SKIN-CREAM-50` | 120 | 12 | — |
| Citrus Body Wash | `BODY-WASH-400` | 180 | 18 | 120 units at anchor + 10 days |
| Shea Body Lotion | `BODY-LOTION-300` | 130 | 12 | — |
| Coffee Body Scrub | `BODY-SCRUB-250` | 140 | 10 | — |
| Cocoa Body Butter | `BODY-BUTTER-200` | 48 | 6 | — |

The seed contains 531 historical orders. Scenario reset preserves numeric positions but shifts
`stocked_at`, inbound ETAs, and history timestamps from the committed anchor to the runtime
business clock.

Current scenario calibration must remain unchanged:

- `demand_spike` buys 25%, 60%, or 85% of a product's available units in orders of at most five.
- `inventory_risk` consumes 26 units of Hair Oil and applies an eight-unit recount loss, moving
  it from 58 to 24 and producing an expected stockout probability near 0.972.
- `overstock` adds 150 Body Butter units and later sells 16, moving it from 48 to 182 while the
  aged-stock gate remains satisfied.
- The simulator caps revenue by sellable inventory, calculates seeded Monte Carlo stockout risk
  per SKU, respects safety stock, and credits inbound only on its arrival day.
- `request_restock` adds a future inbound lot; it does not increase stored `on_hand` immediately.

## Problems in the current implementation

1. `GET /v1/storefront` returns products, bundles, and layout but no inventory.
2. Default simulated order ingestion decrements `on_hand` and floors at zero; it does not reject
   a shopper request larger than available inventory.
3. Signal snapshots fold matured inbound into effective stock without mutating the inventory
   document. Raw readers in the sandbox catalog, agent catalog, and tool helpers do not.
4. After an inbound ETA, a naive storefront could display the lot as available while a naive
   purchase mutation still decrements only the old stored `on_hand`.
5. Shopify catalog/inventory sync makes Shopify authoritative for `on_hand`; a local simulated
   purchase in that mode would create a false divergence.
6. `LocalEventBus.publish` currently awaits Signal Worker, which may await the complete Agent
   Runtime workflow. Its default `httpx` client also retains the five-second read timeout that
   the goal-compile path already had to raise for real-model latency. A material purchase can
   therefore delay the shopper response and log a false delivery failure.
7. A three-document purchase transaction exercises Firestore's reads-before-writes rule. The
   current `_FirestoreTxn` buffers writes but does not cache explicit pre-reads, so successive
   `put` calls can perform a forbidden read after the first queued write.
8. IDs shaped like `evt_purchase_<uuid>` or `ord_purchase_<uuid>` would violate the repository's
   canonical ID registry even though `RawEvent` itself accepts arbitrary strings.
9. Materializing matured inbound into `on_hand` during purchase would silently change inventory
   without its own raw event and would invalidate the exact-lot rollback payload used by
   `request_restock`.
10. Scenario Lab's causal journal already discovers storefront purchase cycles through
    DetectorRuns, but its raw run-event list merges only playback IDs and `source="sandbox"`;
    manually clicked purchases would be absent from that evidence panel.
11. `LocalTaskQueue` uses the same five-second default client for delayed verification runs. A
    purchase-triggered plan can therefore execute successfully but lose its real-model
    verification delivery locally even after the initial bus timeout is corrected.
12. Hiding the new purchase control is not a complete Shopify boundary while the existing public
    simulation commerce routes remain mounted: a direct `POST /v1/orders` can still apply the
    default local inventory delta even though Shopify owns `on_hand`.
13. Scenario reset/playback and sandbox perturbations also remain mounted in Shopify mode; reset
    can replace the synchronized catalog with seed data and demand/inventory recipes can mutate
    authoritative stock locally.

## Adjacent-system impact map

| System | Existing relationship | Required treatment |
| --- | --- | --- |
| `margvia-domain` | Owns `InventoryItem`, `InboundLot`, and canonical IDs | Add pure projection/consumption; do not add an ID prefix |
| Memory/Firestore stores | Provide the atomic `Txn` port | Cache Firestore pre-reads; keep protocol and memory semantics |
| Local bus/task adapters | Deliver signal and verification HTTP synchronously | Use bounded long-read clients; purchase dispatch moves behind response |
| Commerce `EventService` | Owns order/inventory mutation and raw events | Reuse envelope/publication seams; use shared consumption for simulated negative deltas |
| Signal Worker | Builds the effective stock snapshot and all DetectorRuns | Replace local maturity math with shared projection; preserve detector formulas |
| Agent Runtime context | Shows raw `on_hand - reserved` in its product catalog | Read the shared, authority-aware projection; ADK graph/prompts stay unchanged |
| Simulator/verifier | Already consume `BusinessSnapshot` stock, safety, and inbound | No formula change; regression-only verification |
| Tool Gateway | Bundle/substitution checks use raw available stock; restock owns inbound rollback | Use projected availability; never silently materialize lots or rewrite rollback payloads |
| Scenario Engine/Sandbox | Generate ordinary orders/adjustments and expose run evidence | Keep recipe magnitudes; merge clicked purchases; guard mutations in Shopify mode |
| Causal feed | Finds all detector cycles and words `order.created` already | No new event wording; purchase is shopper activity, not sandbox injection |
| Dashboard/Decisions | Orders drive sales; incidents drive stories | No new projection record; sales/decisions update through existing polling |
| Shopify bridge/sync | Owns authoritative real-store `on_hand` | Ignore local inbound for shopper stock and block simulated mutation paths |
| Next.js storefront | Polls product/layout state every two seconds | Add stock map consumption, display components, purchase form, and revalidation |
| PRD/reference/infra | PRD is product authority; existing topics/queues already fit | Update contracts; no Terraform/topic/queue/index change |

## Architecture

```text
product detail
  -> POST /v1/storefront/purchases
  -> StorefrontPurchaseService
       -> business-time stock projection
       -> atomic order + inventory + RawEvent transaction
       -> capture commerce-events payload + trace attributes
  -> HTTP 201 response body sent to shopper
  -> response background task publishes commerce-events
  -> Signal Worker state update
  -> seven deterministic DetectorRuns
       -> no material signal: stop, evidence remains
       -> material signal: signal + incident + business-signals publish
  -> Agent Runtime bounded ADK run
  -> simulation + policy + typed tools + verification
```

The purchase is durable when the transaction commits. Starlette sends the response start/body
before awaiting a response background task, so a real browser receives confirmation without
waiting for detector or agent completion. The existing local/Pub/Sub bus remains the only
connection to downstream processing; the route does not call Signal Worker or Agent Runtime
directly.

The event document and fully injected bus attributes are captured while the request trace is
active, then passed as immutable values to the background task. This prevents the background
boundary from losing the purchase's causal trace context.

## Shared business-time stock projection

Add a pure stock-projection seam to `margvia-domain`, the lowest shared package already consumed
by Commerce API, Signal Worker, Agent Runtime, simulator, and tools.

The conceptual result is:

```python
InventoryProjection(
    effective_on_hand: int,
    reserved: int,
    available: int,
    safety_stock: int,
    matured_inbound_units: int,
    matured_inbound: list[InboundLot],
    future_inbound: list[InboundLot],
)
```

Given an `InventoryItem` and an `as_of` business date, projection:

1. partitions inbound lots into `eta <= as_of` and `eta > as_of`;
2. sums matured quantities into `effective_on_hand`;
3. calculates non-negative shopper availability;
4. preserves safety stock separately;
5. returns only future lots in `future_inbound`.

Projection is pure and does not mutate storage. It accepts an authority policy:

- simulated-store mode credits lots whose ETA has arrived;
- Shopify mode treats synchronized `on_hand` as authoritative and does not add Margvia-local
  inbound to shopper availability.

Consumption uses a second pure operation over the same projection. It subtracts from unreserved
stored `on_hand` first and, only when needed, reduces quantities in matured lots. It never moves a
lot silently from `inbound` into `on_hand`, never touches future lots, and never changes reserved
or safety-stock metadata. Safety stock remains sellable availability; consuming into that buffer
is what can make the deterministic risk detector react. The returned persistence fields reduce
projected availability by exactly the purchased quantity while preserving the existing
restock/rollback representation.

The following existing readers move to the shared projection:

- Signal Worker's `BusinessSnapshot` construction;
- Commerce API storefront inventory projection;
- sandbox product targets and stock-based recipe sizing;
- Agent Runtime's structured product catalog;
- stock preconditions used by tools that require available inventory.

The simulator continues to consume `BusinessSnapshot`; its Monte Carlo and inventory-capped
revenue formulas do not change.

Default simulated negative order and inventory-adjustment mutations use the shared consumption
operation at the event's business instant, so scenario and sandbox activity cannot leave
projected inbound stock untouched. Positive adjustments add to stored `on_hand`. Shopify order
projection continues to pass `adjust_inventory=False`, and absolute Shopify inventory snapshots
remain authoritative rather than being converted into local deltas.

This design intentionally does not invent an `inventory.inbound_received` event. An order event
explains the units consumed, and the underlying matured lot stays represented as the same lot
with its remaining quantity. A future dedicated receiving workflow could materialize arrivals
with its own event, but that is outside this feature.

## Storefront read contract

`GET /v1/storefront` remains additive. It gains a stock map and a capability flag:

```json
{
  "store_id": "demo_store",
  "storefront": {},
  "products": [],
  "bundles": [],
  "inventory_by_sku": {
    "HAIR-OIL-100": {
      "available": 58,
      "status": "in_stock"
    }
  },
  "purchases_enabled": true,
  "as_of": "2026-08-23T22:00:00Z"
}
```

Rules:

- `available` is an integer from the shared projection.
- `status` is `in_stock` when `available > 0`, otherwise `out_of_stock`.
- A missing inventory document projects to zero/out of stock.
- `as_of` uses business time, including Scenario Lab virtual time.
- `purchases_enabled` is false whenever `settings.shopify_enabled` is true.
- In Shopify mode, displayed availability is synchronized `on_hand - reserved`; local inbound is
  not added because Shopify's absolute inventory is authoritative.
- Internal fields remain server-only.

The map is keyed by SKU so persisted product documents keep their existing type and ownership.

## Purchase API contract

Add:

```text
POST /v1/storefront/purchases
```

Creation answers HTTP `201` after the commerce transaction commits; an idempotent replay answers
HTTP `200` with `deduplicated = true`.

Request:

```json
{
  "purchase_id": "9664b9e4-2a85-4c66-a1eb-3427146b0564",
  "product_id": "prod_hair_oil",
  "quantity": 2
}
```

`purchase_id` is a UUID generated once by the browser for an attempt. Quantity is an integer in
`[1, 5]`. Extra fields are forbidden, so the client cannot supply price, cost, source, event
type, causal identity, stock, or shopper text.

Success response:

```json
{
  "purchase_id": "9664b9e4-2a85-4c66-a1eb-3427146b0564",
  "order_id": "ord_9e6ccf7cb616",
  "event_id": "evt_9e6ccf7cb616",
  "product_id": "prod_hair_oil",
  "sku": "HAIR-OIL-100",
  "quantity": 2,
  "unit_price": 32.0,
  "total": 64.0,
  "available_after": 56,
  "deduplicated": false
}
```

The response is shopper/order state only. It contains no promise that an agent ran.

The stable twelve-hex suffix is the first twelve lowercase hex characters of SHA-256 over
`store_id + ":" + canonical_uuid_string`. Pydantic's UUID value is converted back to its canonical
lowercase, hyphenated string before hashing. Prefixing the same suffix with registered `ord_` and
`evt_` preserves workspace ID shape while keeping retry lookup deterministic. A collision with a
different stored payload is handled as `IDEMPOTENCY_CONFLICT`, never as a successful replay.

### Error contract

- `404 PRODUCT_NOT_FOUND`: product does not exist in this store.
- `409 PRODUCT_INACTIVE`: product exists but is not currently sellable.
- `409 INSUFFICIENT_STOCK`: response detail includes current `available`; a missing inventory
  document is the safe zero-available form of this error.
- `409 IDEMPOTENCY_CONFLICT`: the purchase ID already belongs to another product/quantity.
- `409 PURCHASES_DISABLED`: Shopify mode is authoritative; simulated purchase is unavailable.
- `422`: invalid UUID, quantity, or request shape.

Network-level client retries reuse the same `purchase_id`. A new ID is generated only after a
successful purchase or when the shopper deliberately starts a new attempt.

## Atomic purchase transaction

`StorefrontPurchaseService` owns storefront-specific policy and the multi-document transaction.
It reuses an `EventService` helper for canonical order-event construction/publication rather than
forking the existing event envelope or bus logic. Route code only parses the request, resolves the
service, maps domain errors to HTTP, and attaches the prepared dispatch to `BackgroundTasks`.

The service:

1. rejects Shopify-enabled mode before any read or write;
2. resolves current business time;
3. derives canonical order/event IDs from the store-scoped purchase hash and mints one correlation
   ID outside the retryable callback;
4. starts a document-store transaction;
5. pre-reads the event, order, product, and resolved inventory documents before the first write;
6. returns the original result with `deduplicated = true` for the same payload or raises an
   idempotency conflict for a different payload;
7. validates the active product and inventory document for the configured store;
8. projects stock at business time and rejects quantity above availability;
9. resolves effective unit price, unit cost, and discount from persisted product state;
10. consumes exactly `quantity` through the shared operation, reducing unreserved `on_hand` and
    then matured-lot quantities only if necessary;
11. constructs the canonical `Order` and root `RawEvent` with the pre-minted causal identity;
12. writes order, updated inventory, and event in the same transaction;
13. returns the stable result plus the persisted event to the route;
14. captures injected bus attributes while the request trace is active;
15. sends HTTP `201`, then publishes the captured event in a response background task.

The event is ordinary system input:

```json
{
  "event_type": "order.created",
  "source": "storefront",
  "source_context": {
    "surface": "product_detail",
    "purchase_id": "9664b9e4-2a85-4c66-a1eb-3427146b0564",
    "product_id": "prod_hair_oil",
    "quantity": 2
  },
  "payload": {
    "order_id": "ord_9e6ccf7cb616",
    "net_revenue": 64.0,
    "inventory_available_after": 56,
    "items": [
      {
        "sku": "HAIR-OIL-100",
        "quantity": 2,
        "unit_price": 32.0,
        "unit_cost": 10.5,
        "item_discount": 0.0
      }
    ]
  }
}
```

It is a root event: `root_trigger_id == event_id`, has its own correlation ID, and has no direct
causation reference. Signal Worker remains responsible for deciding whether the event creates a
signal and incident. `inventory_available_after` is deterministic purchase evidence and lets an
idempotent replay reconstruct the original response even when later orders have changed current
stock; it is not accepted from the browser.

### Firestore transaction prerequisite

The purchase callback obeys Firestore's reads-before-writes rule. `_FirestoreTxn` gains a cache
for explicit `get` results, including missing documents, so later `put`/`patch` version checks use
the pre-read value instead of issuing a new native read after a queued write. The purchase service
must preload every key before its first mutation. A strict adapter test rejects any native read
after the first write; the existing permissive fake is not sufficient evidence.

This is an infrastructure prerequisite for the purchase's atomicity, not a rewrite of unrelated
transaction callbacks.

### Background dispatch and recovery

The existing bus contract remains decoupled: a delivery failure does not roll back a committed
commerce fact or turn an accepted purchase into an HTTP failure. The default LocalEventBus uses a
300-second timeout that mirrors the GCP Pub/Sub acknowledgement deadline and agent-runtime Cloud
Run request timeout. The default LocalTaskQueue uses `httpx.Timeout(120.0, connect=5.0)`, long
enough for bounded verification workflows while still failing quickly when a sibling service is
down. The shopper response is nevertheless fast because initial publication runs after the
response body is sent.

On an idempotent retry, the service inspects the persisted event's namespaced `signal_worker`
marker. If the marker is absent, the route schedules the persisted event for publication again.
If present, it returns the replay without another dispatch. Signal Worker's transactional event
marker remains the authoritative duplicate guard, so concurrent background deliveries cannot
create two signals or agent runs.

Redelivery reconstructs the strict `RawEvent` wire shape and strips document-store metadata plus
the processing marker; publishing the stored document verbatim would violate `RawEvent`'s
`extra="forbid"` contract at Signal Worker.

This is bounded recovery, not a durable outbox: without a client retry, a process loss between
commit and background dispatch can leave a persisted event awaiting operational replay.

## Observability and audit

The transaction runs inside `commerce.storefront_purchase`; background delivery uses
`commerce.storefront_purchase.dispatch`. Both carry store, order, event, correlation, product,
and quantity attributes, but no client-controlled free text. Dispatch failure logs the persisted
event and correlation IDs so the audit gap is discoverable.

The root event remains the business audit source of truth. Bus trace attributes continue the
bounded Signal Worker/Agent Runtime path, and existing `AgentRunSummary` / `ModelCallSummary`
records account for any resulting model work. The purchase response and storefront UI do not
expose trace IDs or model accounting.

## Storefront UX

### Shelf

Every active product card and the featured-product hero show exact shopper availability:

- `24 in stock` when positive;
- `Out of stock` at zero.

Stock uses the existing storefront polling interval, so purchases, scenario activity, inventory
adjustments, restocks reaching ETA, and Shopify syncs update without a page reload.

### Product detail

The detail page shows availability next to SKU and category. When sandbox purchases are enabled
and stock is positive, it adds a focused purchase form:

- labeled quantity control, minimum 1;
- maximum `min(5, available)`;
- live order total from current effective price;
- `Buy now` primary action;
- disabled controls and `Placing order…` state during submission.

At zero stock, the form becomes an `Out of stock` state. In Shopify mode, stock remains visible
but the simulated purchase control is absent; the surface does not imply Margvia can place a
Shopify order.

On success, an accessible live region confirms product, quantity, total, and order number. The
form resets to quantity one, receives a new purchase ID for a later attempt, and revalidates the
storefront SWR key so every stock label reflects `available_after` promptly.

On `INSUFFICIENT_STOCK`, the UI refreshes stock, clamps quantity to the new maximum, and states
how many units remain. Other failures use concise shopper language. Internal URLs, exception
strings, detector codes, model state, and traces never appear.

## Frontend boundaries

The frontend adds:

- `StockLevel`, a presentational component shared by cards and detail;
- `PurchaseForm`, the only stateful purchase component;
- TypeScript request/response/stock contracts in `lib/types.ts`;
- `api.purchaseProduct(...)` in the existing typed client;
- an exported storefront SWR key or revalidation helper so purchase success/error can refresh the
  canonical read without inventing a second cache.

`ProductCard` receives its stock projection explicitly. `ProductGrid`, `FeaturedHero`, and
`ProductDetail` resolve stock through `inventory_by_sku`; components do not fetch inventory
independently.

## Downstream behavior

For every accepted purchase, Signal Worker recomputes the business snapshot and records all seven
DetectorRuns. Outcomes remain deterministic:

- no active goal: runs persist with goal-related suppression and no business-signal publish;
- active goal but below threshold/materiality: runs persist and no model call occurs;
- material eligible signal: signal and incident persist, then `business-signals` starts one
  bounded Agent Runtime run;
- duplicate incident or active cooldown: evidence updates/suppresses according to existing rules.

The surfaces divide proof according to their existing roles:

- Console reflects realized sales immediately and shows a Decision when a material incident is
  opened; it does not become a raw-event browser.
- During an active/ready/extended Scenario Lab run, the causal journal already discovers the
  purchase through its DetectorRuns and shows material or quiet evaluation.
- The run's raw-event read additionally merges events whose server-generated
  `source_context.surface == "product_detail"`, so a clicked purchase appears alongside playback
  and sandbox events without being mislabeled `injected by you`.
- Without a scenario run, a below-threshold purchase remains inspectable through persisted event
  and DetectorRun APIs, while the shopper and Console show only order/sales state.

The storefront confirmation never claims which downstream branch occurred and never links to a
technical trace.

## Shopify mode

When `MARGVIA_SHOPIFY_ENABLED=true`:

- catalog/inventory sync and webhooks remain authoritative;
- `GET /v1/storefront` still publishes the stock map from synchronized `on_hand - reserved`;
- shared stock readers receive the Shopify authority policy and do not auto-credit local inbound
  lots into authoritative on-hand inventory;
- `purchases_enabled` is false;
- direct `POST /v1/storefront/purchases` returns `409 PURCHASES_DISABLED`;
- the web app never renders `Buy now`;
- public `POST /v1/orders`, `POST /v1/inventory/adjustments`, and
  `POST /v1/inventory/inbound` reject writes while Shopify is enabled; the verified Shopify
  bridge continues calling `EventService` directly and is unaffected;
- Scenario Lab mutating controls (`reset`, `run`, `step`, `continue`) and sandbox perturbation
  injection reject Shopify mode; read-only operational views remain available;
- Shopify orders continue entering through verified webhooks and do not apply a second local
  inventory delta.

This is a safety boundary, not a feature flag for outbound Shopify writes.

Existing simulation routes use `409 SHOPIFY_AUTHORITATIVE_MODE`; the purchase adapter retains its
shopper-specific `409 PURCHASES_DISABLED`. Both are deterministic capability errors, not transient
service failures.

The existing experimental limitation remains explicit: `request_restock` is not a Shopify Admin
write. This feature must not present a local inbound lot as shopper-visible Shopify stock or claim
that a Margvia replenishment changed the remote store.

## Product and reference documentation

Because `Margvia_PRD_v2.0.md` is the product authority, implementation updates it alongside code:

- event processing describes storefront purchase background dispatch without implying a direct
  model call;
- Commerce API lists additive `GET /v1/storefront` stock fields and
  `POST /v1/storefront/purchases`;
- Storefront UX requires exact product availability and the bounded single-product purchase;
- Scenario Lab documents product-detail purchases as ordinary shopper events, not sandbox
  perturbations;
- Shopify mode documents the simulated-ingress and Scenario Lab mutation guards;
- reliability/performance notes record idempotent redelivery and the sub-500 ms non-agent response
  target.

`docs/reference.md` receives the concise endpoint/configuration contract. No README, demo, or
submission claim may say the feature runs end to end until the acceptance battery is green.

## Testing strategy

Implementation is test-driven. Every production behavior begins with a focused failing test.

### Stock projection tests

One table-driven domain test covers:

- ordinary `on_hand - reserved`;
- non-negative availability;
- future inbound excluded;
- matured inbound included in simulated mode but not Shopify-authoritative mode;
- mixed matured/future lots on the same SKU;
- consumption reduces unreserved `on_hand` first and matured-lot quantities second;
- consumption leaves future inbound, reserved, and safety-stock metadata unchanged.

Existing Signal Worker maturation tests remain green after switching to the shared helper.

### Commerce API behavior tests

A small set of high-signal API/service tests proves:

- storefront read joins all product SKUs with exact projected stock and capability state;
- one purchase atomically writes order, consumed inventory, and root event, then prepares one
  background dispatch;
- unit price/cost comes from the current product, including active discount;
- generated order/event IDs follow registered twelve-hex shapes;
- same-ID replay returns the same result with no second mutation;
- a replay with a Signal Worker marker does not republish, while an unprocessed replay schedules
  safe redelivery;
- replay dispatch strips `_version`, `_updated_at`, and `signal_worker` from the strict wire event;
- same-ID/different-payload conflicts;
- overstock request returns current availability without writes;
- two distinct concurrent purchases against the last units commit at most the available quantity,
  with the loser receiving `INSUFFICIENT_STOCK`;
- matured inbound can be purchased without silently moving the lot into `on_hand`;
- missing/inactive product and missing inventory are safe;
- Shopify mode is read-only for simulated purchases and does not credit local inbound;
- Shopify mode rejects alternate public simulated order/inventory ingress, not merely the new UI
  endpoint;
- Shopify mode rejects Scenario Lab reset/playback and sandbox stock perturbations;
- Scenario Lab's run-event response includes product-detail purchases without labeling them as
  sandbox injections.

### Platform adapter tests

- A strict Firestore fake raises on a native read after any queued write. Preloading all purchase
  keys and using the transaction read cache passes this guard for the three-document commit.
- Memory and Firestore transaction tests produce the same versions and rollback behavior.
- Default local bus and local task clients have a bounded long read timeout and short connect
  timeout.
- Captured bus attributes retain the purchase trace context across the background boundary.

### Frontend behavior test

One product-purchase behavior test covers the important UI boundary:

- stock visible on the card/detail;
- quantity bounded by stock and five-unit cap;
- out-of-stock disables purchase;
- submission payload excludes commercial/internal fields;
- pending state prevents duplicate clicks;
- success confirmation and SWR revalidation;
- `409` refreshes and clamps availability;
- Shopify capability hides the form.

Pure formatting already covered elsewhere is not duplicated.

### Full-chain integration test

Use the existing in-memory integration harness, real Commerce API/Signal Worker/Agent Runtime, and
fake deterministic LLM:

1. reset to the committed seed and activate an inventory-protecting goal;
2. submit one ordinary Hair Oil purchase and prove `order.created` plus DetectorRuns exist while
   no reactive model run exists if the material gate is not crossed;
3. continue with distinct five-unit storefront purchases to the existing medium-burst magnitude;
4. assert `inventory_plan_at_risk`, one open incident, a bounded agent run, and model-call records;
5. follow stable causal IDs from the threshold-crossing purchase through DetectorRun, signal,
   incident, and the `trigger_type="signal"` agent run, explicitly excluding the goal-activation
   strategy run;
6. replay one processed purchase ID and prove counts, dispatches, and inventory are unchanged;
7. simulate one failed first dispatch, replay while the marker is absent, and prove eventual
   processing occurs once.

The test does not call a signal endpoint or sandbox perturbation endpoint. Purchases must earn the
downstream result through the public storefront route and deterministic gates.

### Definition of Done

During iteration, use narrow owner tests. Before completion run the repository check entry point:

```text
uv run python scripts/check.py
```

This must leave Ruff, all Python tests, evals, web lint, all 103+ web tests, and the Next.js build
green. Browser verification then exercises the live shopper flow, confirms the order response is
rendered without waiting for downstream agent completion, and inspects Console/Scenario Lab for
both a suppressed purchase and a material purchase burst.

Baseline before the design document:

- Python: 1515 passed, one upstream ADK deprecation warning.
- Web: 103 passed. An initial concurrent Python+web run caused one five-second UI-test timeout
  and a cascading duplicate-DOM failure; the affected file passed 16/16 alone and the full web
  suite passed 103/103 when rerun without CPU contention.

## Migration and compatibility

- No seed regeneration or document migration is required.
- Existing inventory documents already contain every input needed by projection.
- Missing inventory projects to zero, making old/incomplete catalogs safe by default.
- `GET /v1/storefront` is additive; existing consumers can ignore the new fields.
- Existing `POST /v1/orders` and scenario JSON contracts remain unchanged in the default simulated
  mode; public simulated commerce writes are intentionally unavailable in Shopify mode.
- Historical raw events are unchanged.
- No new model schema or prompt is introduced.
- No new ID prefix is introduced; deterministic purchase artifacts still use registered `ord_`
  and `evt_` shapes.
- Firestore's transaction adapter gains read caching but its public `Txn` protocol is unchanged.
- No new Firestore collection, composite index, Pub/Sub topic, Cloud Task queue, or Terraform
  resource is required.

## Delivery

The approved design is committed first on `docs/storefront-purchase-simulation`. After user review,
the implementation plan will define red/green checkpoints and exact file edits. Feature work will
use a `feat/storefront-purchase-simulation` worktree based on the approved design commit so the
spec travels with the implementation.

Suggested implementation commit boundaries:

1. `fix(platform): support bounded purchase dispatch and preloaded transactions`
2. `feat(inventory): unify business-time stock projection and consumption`
3. `feat(commerce): accept atomic storefront purchases`
4. `feat(web): show stock and simulate product purchases`
5. `test(integration): prove purchase-to-agent gating`
6. `docs: align storefront purchase and stock contracts`

No push or PR is part of design approval alone.

## Acceptance criteria

1. All twelve seeded products show exact available stock on the shelf and detail pages, and the
   featured product shows it in the hero.
2. Simulated stock labels use business time and update after purchases, scenario events,
   adjustments, and matured inbound; Shopify labels use authoritative synchronized stock.
3. A shopper can buy 1–5 available units of one active product.
4. A purchase cannot oversell and cannot trust client-supplied price/cost/source data.
5. Order, inventory, and root event commit atomically in memory and Firestore-compatible
   transactions.
6. Same-payload retry is idempotent; changed-payload retry conflicts; an unprocessed replay safely
   republishes once processing is still absent.
7. Every normally dispatched purchase records DetectorRuns.
8. A below-gate purchase creates no reactive model run.
9. A calibrated purchase burst can create `inventory_plan_at_risk`, an incident, and a bounded
   fake-LLM agent run through the existing bus path.
10. Causal identity is reconstructable from the threshold-crossing event to the agent run.
11. The storefront never displays agent/detector/trace terminology.
12. Safety stock remains an internal planning buffer, not hidden shopper unavailability.
13. Matured inbound is credited and consumed exactly once without silent materialization.
14. Shopify mode shows authoritative stock but rejects/hides every public simulated purchase or
    stock-mutation path, including Scenario Lab/sandbox mutations; verified webhook projection
    remains available.
15. The shopper receives HTTP confirmation before the background detector/agent path completes;
    the non-agent purchase transaction targets the PRD p95 of less than 500 ms in the demo
    environment.
16. Purchase order/event IDs satisfy the canonical prefix-plus-twelve-hex contract.
17. A product-detail purchase appears in the current Scenario Lab raw-event list and causal
    journal without being labeled as a sandbox injection.
18. Real-model local bus and verification-task delivery have bounded timeouts long enough for the
    existing agent workflows.
19. Seed data, scenario calibration, detector thresholds, ADK graph, and eval behavior remain
    unchanged.
20. PRD and reference documentation describe only the implemented stock/purchase/mode behavior.
21. The full repository Definition of Done passes on the feature branch.
