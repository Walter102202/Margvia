# Shopify real-store correctness remediation — design

**Date:** 2026-08-23

**Status:** approved by user; implemented on `fix/shopify-correctness`

**Base:** PR #31 `feat/shopify-groundwork` at
`2108c4034da4a155b43f5f24131b7ddf56e68cc6`

**Delivery branch:** `fix/shopify-correctness`

## Motivation

PR #31 proves the valuable end-to-end path: a signed event from a Shopify development store
can enter Margvia's existing commerce pipeline and reach the dashboard and detectors. The
current bridge nevertheless assumes webhook ordering, conflates per-location inventory with a
store-wide quantity, accepts incomplete commercial facts, and treats catalog sync as a blind
overwrite. Those assumptions make the enabled path non-convergent even though the default-off
simulated path remains healthy.

This remediation keeps the pitch — real Shopify facts drive the same deterministic pipeline —
while restoring the architecture rule that external events are proposals/facts and code owns
state transitions. It deliberately optimizes for one development store and one configured
location, the scope approved for the hackathon demo.

## Goals

1. Every supported Shopify webhook payload matches Shopify's real contract and is typed before
   it reaches business logic.
2. Orders, cancellations, and inventory snapshots converge to the same state regardless of
   delivery order or redelivery.
3. Shopify is the authoritative writer of real-store `inventory.on_hand`; Shopify order events
   never apply a second inventory delta.
4. Only paid Shopify orders become realized Margvia orders/revenue, and an order is never
   partially ingested.
5. Catalog sync is a complete, repeatable reconciliation: it paginates every variant, preserves
   Margvia-owned operational fields, and resolves SKU renames/deletions without stale links.
6. The configured shop domain and single location are enforced in code.
7. Shopify clients have bounded retry and an explicit lifecycle.
8. With Shopify disabled, routes, imports, and simulated behavior remain unchanged.

## Non-goals

- Multiple Shopify locations.
- Outbound Admin API writes, merchant approval, or remote rollback. Those belong to the next PR.
- Partial refunds and order edits. The runbook must state this limitation until those topics are
  modeled explicitly.
- A durable asynchronous webhook queue or scheduled reconciliation job. The manual catalog sync
  remains the recovery mechanism for this development-store demo.
- Generalizing `EventService` around arbitrary commerce providers.

## Invariants

1. HMAC verification runs over the raw request bytes before parsing or trusting any header.
2. A valid HMAC does not authorize another shop or location.
3. `X-Shopify-Webhook-Id` is the delivery idempotency key.
4. Shopify order/cancellation projections never modify `inventory.on_hand`.
5. Inventory snapshots are absolute and monotonic by upstream `updated_at`.
6. A cancellation tombstone prevents any delayed create/paid delivery from resurrecting an
   order.
7. An order either maps every line and applies once, or applies nothing.
8. API-fetch/validation failures happen before catalog mutation.
9. Secrets never appear in code, committed fixtures, exception text, or logs.

## Architecture

The HTTP route becomes an adapter rather than the home of Shopify semantics:

```text
raw webhook
  -> raw-body HMAC
  -> exact shop/topic/location validation
  -> typed topic payload
  -> ShopifyBridgeService
       -> Shopify order projection state
       -> EventService (commercial event, no Shopify inventory delta)
       -> EventService inventory snapshot (absolute value)
  -> store + event bus + existing detector pipeline
```

### Route layer

`routes/shopify_webhooks.py` owns only:

- raw-body authentication;
- exact domain and topic extraction;
- topic-specific Pydantic parsing;
- dependency lookup;
- translating a bridge result into a stable HTTP response.

It does not calculate inventory deltas, silently drop lines, or encode order state transitions.

### `ShopifyBridgeService`

A focused domain service owns Shopify-specific orchestration:

- stable external identifiers and mapping lookup;
- financial-state gating;
- cancellation tombstones;
- monotonic snapshot handling;
- all-or-nothing order mapping;
- delivery-level result metadata.

The service receives a platform, the existing `EventService`, and the catalog-link repository.
It never imports the Admin client unless reconciliation needs it.

### `EventService` seam

The public `OrderIn` schema must not expose an `adjust_inventory` field. Instead,
`EventService.ingest_order` gains a code-controlled keyword argument such as
`adjust_inventory: bool = True`. Storefront and simulator callers use the default. The Shopify
bridge passes `False` for both creation and cancellation.

Inventory gets a typed internal `InventorySnapshotIn` / `ingest_inventory_snapshot` path. It
compares the upstream timestamp, applies an absolute value with optimistic versioning, computes
the derived delta for the existing `inventory.adjusted` event, and records the source metadata.

## Supported topics

### `checkouts/create`

- Use Shopify's `token` as the stable checkout id; `id` is not required.
- Persist only the existing Margvia checkout fields and non-sensitive source metadata.
- Deduplicate by webhook id.

### `orders/create`

- Resolve every line by `variant_id` through a stable Shopify link. External SKU is a fallback,
  never the primary identity.
- If every line resolves and `financial_status == "paid"`, create the Margvia order once with
  `adjust_inventory=False`.
- If the order is not paid, persist/update its Shopify projection but do not emit
  `order.created` or realized revenue.
- If any line cannot resolve, persist a safe operational failure result and apply none of the
  order.
- If a cancellation tombstone already exists, do not create the order.

### `orders/paid`

Add this subscription and mapping. A paid delivery projects a previously pending order into
Margvia. If `orders/create` already arrived paid, the natural Shopify order id and projection
state make this a no-op. It never mutates inventory.

### `orders/cancelled`

- Persist the cancellation state/tombstone before attempting the local projection.
- If the local order exists, cancel it with `adjust_inventory=False`.
- If it does not exist, keep the tombstone and return an applied, pending-projection result.
- Delayed create/paid deliveries observe the tombstone and cannot resurrect the order.

### `inventory_levels/update`

- Require the configured location id.
- Reject a different location without mutation.
- Require a non-null integer `available` and upstream `updated_at`.
- Apply `available` as the absolute Margvia `on_hand` snapshot for the approved simplified
  single-location model.
- Ignore older or identical snapshots without emitting another event.
- Record the upstream timestamp and location in inventory source metadata.

## Shopify projection state

Add a `shopify_order_states` collection keyed by stable Shopify order id. A document contains:

- `order_id` / upstream order id;
- financial and cancellation status;
- last upstream `updated_at`;
- last webhook id;
- whether the paid commercial projection has been applied;
- schema version and store id.

The projection state is operational metadata, not an LLM input. It exists solely to make
out-of-order and duplicate deliveries deterministic.

## Stable catalog links

`shopify_links` must be keyed by stable variant identity rather than SKU. Each link contains:

- product, variant, and inventory-item GIDs;
- internal SKU and external Shopify SKU;
- configured location id;
- Margvia product id, store id, and schema version.

Lookup helpers support variant id and inventory-item id. A changed external SKU updates one
stable link instead of creating a second link for the same variant.

## Catalog reconciliation

### Fetch phase

- Paginate all variants; do not embed an unpageable `variants(first: 50)` connection.
- Fetch the configured location's quantity rather than a store-wide total.
- Complete every API page before any document mutation.
- Validate IDs, quantities, duplicate SKUs, and pageInfo before applying.

For the small development store, a global paginated `productVariants` query is preferred over
nested product/variant pagination because every node carries its parent product and stable
variant identity.

### Identity and SKU policy

- A unique, non-empty external SKU remains the internal SKU for merchant-readable output.
- A blank or duplicated external SKU receives a deterministic synthetic internal SKU based on
  variant id; the original external value remains metadata.
- Orders resolve by variant id, so a missing external SKU never forces partial ingestion.

### Apply phase

The fetch/validation phase builds a complete desired snapshot first. Reconciliation then:

- updates Shopify-owned product fields and the absolute quantity;
- preserves Margvia-owned `reserved`, `safety_stock`, `inbound`, and operational timestamps;
- migrates those local fields if an internal SKU key changes;
- updates the single stable link for a renamed SKU;
- marks products missing upstream inactive, removes their active Shopify link, and makes their
  inventory non-sellable without discarding local audit fields;
- returns deterministic counts for created, updated, deactivated, synthetic-SKU, and skipped
  records.

The operation is idempotent. An upstream/API failure produces zero writes. A store failure may
interrupt the apply phase, but rerunning the same validated snapshot safely converges.

## Configuration

When `shopify_enabled=true`, settings validation requires:

- shop domain;
- Admin API token;
- webhook HMAC secret;
- location GID.

The domain is normalized and matched exactly. `shopify_write_enabled` and `approval_required`
are removed from this PR because they have no consumers. The next outbound-write PR introduces
them together with their actual behavior and validation.

## Shopify client lifecycle and retry

- Construct the production `ShopifyClient` once in the FastAPI lifespan when Shopify is enabled
  and Admin configuration is present.
- Close it during lifespan shutdown.
- Preserve test injection through `app.state.shopify_client`.
- Retry boundedly on HTTP 429 and 5xx, honoring `Retry-After` when present.
- Do not retry permanent GraphQL `errors` or mutation `userErrors`.
- Never include token/header values in errors.

## HTTP and error contract

- Missing/invalid HMAC: `401`.
- Authenticated webhook from another configured shop: `403`.
- Unsupported topic: `200`, `applied=false`.
- Wrong location, stale/no-change snapshot, pending payment, or safely unprojectable business
  fact: `200` with a stable non-secret result and no partial mutation.
- Authenticated but invalid JSON/topic schema: persist a safe failure result and return `200`,
  `applied=false`, because retrying the same deterministic payload cannot repair it.
- Transient store/client failure: `5xx`, allowing Shopify retry.
- Redelivery: `200`, `deduplicated=true`.

Expected business rejections are logged without payload contents. Unexpected exceptions keep
their traceback but never raw secrets or full webhook bodies.

## Documentation contract

Update `docs/shopify-connection.md`, `docs/reference.md`, `.env.example`, and the operational
skill to claim only what PR #31 actually implements:

- inbound Shopify events;
- catalog reconciliation;
- one configured development store/location;
- paid-order revenue;
- manual recovery sync.

Approval, outbound writes, and remote rollback are labeled follow-up work. The runbook adds
`orders/paid`, location configuration, and the real checkout token shape. No credential values
enter docs, fixtures, commits, PR text, or logs.

## Testing strategy

Implementation is test-driven. Each regression test is observed failing before production code
changes.

### Webhook contract tests

- Official checkout shape with `token` succeeds.
- Order-before-inventory and inventory-before-order converge to the same inventory.
- Cancellation-before-create and create-before-cancellation converge to cancelled/no revenue.
- Pending create then paid applies revenue once.
- Paid create followed by `orders/paid` applies once.
- Redelivery of every mapped topic is idempotent.
- Wrong shop/location cannot mutate.
- Older inventory snapshot cannot overwrite newer state.
- Variant id maps a line with no external SKU.
- One unresolvable line rejects the entire order.

### Catalog/client tests

- More than 50 variants and multiple pages are all reconciled.
- API failure on a later page causes zero writes.
- Resync preserves local operational fields.
- SKU rename leaves one stable link and migrates local fields.
- Upstream deletion deactivates the local product and removes the active link.
- Duplicate/blank SKUs get stable synthetic internal SKUs.
- Location-specific quantity is used.
- Client retry, permanent error, injection, and shutdown-close paths are covered without network.

### Regression and acceptance battery

- Shopify-disabled route/import guard.
- Focused platform and commerce tests while iterating.
- `uv run python scripts/check.py` before completion: Ruff, all Python tests/evals, web lint,
  web tests, and web build.
- Final live smoke only after automated verification: sync, paid order, redelivery,
  cancellation, inventory convergence, and tampered HMAC. Live credentials remain only in the
  ignored environment file and are never printed.

## Delivery

Work occurs in `fix/shopify-correctness`, based on David's PR head. Planned commits:

1. `fix(commerce): make Shopify webhooks convergent and truthful`
2. `fix(shopify): reconcile catalog and client lifecycle safely`
3. `docs(shopify): align real-store claims and runbook`

The correction PR targets `feat/shopify-groundwork`, not `main`. After David integrates it, PR
#31 receives the commits, reruns CI, receives a final review/live smoke, and only then merges to
`main`.

## Acceptance criteria

1. Every regression listed above is automated and green.
2. All event-order permutations produce the same terminal state.
3. No Shopify order path changes inventory locally.
4. No partial/unpaid order contributes realized revenue.
5. Repeated syncs preserve local fields and remove stale active mappings.
6. Shopify-disabled behavior remains unchanged.
7. Documentation contains no claims for unimplemented outbound behavior.
8. The full repository Definition of Done passes on the correction branch.
