# Shopify store reversal — every decision the agent can undo, it undoes in the store — design

**Date:** 2026-08-28

**Status:** approach and three design sections approved in chat (Walter, 2026-08-28); spec awaiting review

**Base:** `origin/feat/shopify-outbound-writes` at `c376080ae6f056dac917ed8af15050c569532187`
(PR #55, stacked on #54 → #53)

**Design branch:** `fix/shopify-store-reversal`, PR against `feat/shopify-outbound-writes` (fourth
layer of the stack, so the fix lands inside #55 before the stack reaches `main`)

## Motivation

PR #55 closes the outbound half of real-store mode: twelve of the fourteen gateway tools now apply
their change to the connected Shopify store *before* committing Margvia's own document, a store
refusal fails the tool cleanly (`EXTERNAL_STORE_REJECTED`), and a rollback reverses the store first.
The review of that PR found that the last sentence is true for four tools only.

- `update_product_price`, `update_product_status`, `create_bundle` and `pause_bundle` record
  `store_inverses` on their rollback payload. The other eight tools that write the store —
  `update_product_discount`, `update_free_shipping_threshold`, `update_checkout_message`,
  `reorder_storefront`, `set_featured_product`, `create_campaign`, `pause_campaign` and
  `request_restock` — restore Margvia's document on rollback and leave the store as the action left
  it. A rolled-back markdown stays on the storefront; a rolled-back campaign keeps spending.
- The mechanism the four tools use freezes the inverse's arguments at execution time.
  `update_product_price` stores `discount_pct` as it was when the price changed, while the local
  restore is field-scoped to `price`. A discount change between the action and its rollback is
  overwritten in the store and kept in the document: the two sides drift, which is the exact failure
  the field map (`margvia_domain.shopify_map`) exists to prevent.
- `replace_bundle_product` is the one proposable tool that writes nothing: a member swap leaves the
  store's buy-X-get-Y discount pointing at the members it was created with.
- `request_restock` was declared irreversible in the store because "the API has no inverse". The
  Admin API 2026-07 has `inventoryTransferDelete`.
- The two discount `create` mutations can be applied twice: `ShopifyClient.graphql` re-POSTs any
  `httpx.TransportError` up to five times, including a lost reply after Shopify applied the mutation,
  and neither create is addressed by a key the store already holds.

Why this matters more than a missing feature: the rollback is Margvia's natural experiment (PR #49).
After a `HARMFUL` verdict the verifier reads the same metric once more and attributes the harm to
the `action` (the metric came back) or to the `environment` (it did not). In real-store mode that
metric is made of the store's real orders and checkouts. When the store did not go back, the
post-rollback read measures a shop still carrying the change, and the attribution — which feeds the
entity memory that stops the agent from repeating a harmful action — can say `environment` about
an action that is still live.

Walter confirmed the direction of #55 (the product operates one connected development store end to
end) and chose the scope below: close the findings, and close every outbound gap of PRD §35.8 that
the Admin API allows.

## Goals

1. Every gateway tool that writes the store reverses that write on rollback: 12 of 12.
2. One rule, stated once and enforced once: **after a rollback, the store equals the restored
   document, translated by the field map.** The store call is computed at rollback time from the
   document the rollback produces — never frozen into the payload.
3. `replace_bundle_product` writes through, with the same rollback rule.
4. `request_restock` is reversible in the store (the draft transfer is deleted).
5. A retried or lost-reply `create` never leaves a second discount in the store.
6. A local version conflict after the store was already reverted is compensated, not merely named.
7. Flag-off behaviour is byte-identical: no projection runs when `ApplyInput.shopify is None`.
8. A registry guard makes the silent miss impossible: a tool that is locally reversible and has no
   store reversal entry fails `tests/test_shopify_map.py`.
9. The docstrings, `docs/shopify-tools.md` and PRD §35 say what the code does, and the gauntlet
   certifies the round trip (write → read Shopify → rollback → read Shopify) for all twelve tools.

## Non-goals

- Merchant approval of outbound changes (a product feature with its own UI and channel; separate
  spec).
- Multiple Shopify locations, partial-refund and order-edit reconciliation, session import — PRD
  §35.8 keeps them as scope.
- Exercising verifier → `HARMFUL` → rollback live against the store inside the gauntlet: with
  `MARGVIA_TIME_SCALE=1` an observation window is hours long. The unit tests of
  `verifier.decide_outcome` and the gauntlet's internal-route rollback cover the two halves.
- Changing how a bundle is expressed in Shopify (the concentrated buy-X-get-Y saving) or making a
  stock theme render the checkout metafield.
- The findings of PRs #53 and #54 that are not part of the store write path (gauntlet test
  collection, history-import tests, the JSON extractor, the output-token bound). They follow in a
  separate change once this one lands.

## Design

### 1. The reversal rule and the projection module

`packages/tool_gateway/margvia_tools/shopify/reversal.py` (new) holds one pure function and one
closed registry.

```python
@dataclass(frozen=True)
class StoreCall:
    method: str          # a name in margvia_tools.compensation.INVERTIBLE_IN_STORE
    kwargs: dict[str, Any]

@dataclass(frozen=True)
class Projection:
    calls: list[StoreCall]   # in execution order
    skipped: list[str]       # one sentence per call the projection could not build

def project_store_state(
    tool: str,
    restored: Mapping[str, Mapping[str, Any]],  # "{collection}/{doc_id}" -> document after restore
    current: Mapping[str, Mapping[str, Any]],   # the same documents as they are now (bundle deltas)
    external_ids: Mapping[str, str],            # from the ledger row's shopify receipt
    catalog: Mapping[str, Mapping[str, Any]],   # product_id -> product doc (sku, price, discount_pct)
    now_iso: str,                               # starts_at for a re-pointed free-shipping discount
) -> Projection: ...
```

The function is pure: the executor reads the documents and the catalog once and passes them in
(`now_iso` too — the projection never reads a clock).
`current` is needed only by the `bundles` family (the member deltas of `update_bundle_discount`);
`catalog` supplies the SKU behind a product id for the storefront projections and the member prices
`bundle_depth` needs.

Projection is defined **per document family**, not per tool, because several tools touch the same
document and the store must mirror *the document*, not the tool that last changed it. The registry
`STORE_REVERSALS: dict[str, ReversalSpec]` maps each tool to its family and the fields it touches,
so a projection emits only the store writes those fields imply.

| Family | Document | Projection of the restored document | Tools |
| --- | --- | --- | --- |
| `products` | `products/{id}` | `set_price(sku, list_price=price, discount_pct=discount_pct)` when the tool touched `price` or `discount_pct` (Shopify's pair is one write); `set_product_active(sku, active=active)` when it touched `active` | `update_product_price`, `update_product_discount`, `update_product_status` |
| `bundles` | `bundles/{id}` | `set_discount_active(discount_gid, active=(status == "active"))`; `update_bundle_discount(discount_gid, skus_before=<current>, skus_after=product_skus, discount_pct=<depth of product_skus>)` when the tool touched `product_skus`. No discount gid → no call | `create_bundle`, `pause_bundle`, `replace_bundle_product` |
| `storefront` | `stores/{store_id}.storefront` | `reorder_featured([sku of featured_ids…])` for `featured_ids`; `reorder_featured([sku of featured_product_id])` for `featured_product_id`, nothing when it is `None`; `set_free_shipping_threshold(threshold)` for a non-`None` threshold, `set_discount_active(discount_gid, active=False)` when the restored threshold is `None` (the action created the discount); `set_shop_metafield("checkout_message", checkout_message or "")` | `reorder_storefront`, `set_featured_product`, `update_free_shipping_threshold`, `update_checkout_message` |
| `campaigns` | `campaigns/{id}` | `upsert_campaign(campaign_id, title=name, active=(status == "active"), daily_budget=offer.daily_budget)` | `create_campaign`, `pause_campaign` |
| `inventory` | `inventory/{sku}` | `delete_transfer(transfer_gid)` — the lot the restore removes is the transfer the action opened | `request_restock` |

Where identity comes from, in order: the document itself (`bundles.external_discount_id`), the
original action's ledger row (`constraint_evaluation.shopify.external_ids`: `discount`,
`transfer`), and `shopify_links` through the writer for SKU-addressed calls. A projection that needs
an id it cannot find emits nothing and says so in the receipt (`skipped: <reason>`), which is the
same honest outcome the conditional writes already report on the forward path.

Two cases the rule settles that PR #55 listed as gaps: a hero restored to `None` emits nothing (the
membership of the `frontpage` collection is not undone, as today); a free-shipping threshold
restored to `None` deactivates the discount the action created instead of leaving it live.

`INVERTIBLE_IN_STORE` gains `update_bundle_discount` and `delete_transfer`. It stays the closed set
of writer methods a rollback may call; the projection produces names from that set and nothing
else, so the executor's `_reverse_in_store` guard is unchanged.

### 2. Two-phase restore and the executor flow

Today `rollback_action.apply_restore_operations` reads, merges and writes each document in one
loop. It is split into two functions with the same merge semantics (`_merge_restore`,
`AT_ROLLBACK_TIME`, `REMOVE_ITEMS` untouched):

```python
@dataclass
class PlannedRestore:
    collection: str
    doc_id: str
    current: dict[str, Any] | None
    restored: dict[str, Any]     # _merge_restore(current, restore), stamped
    version: int                 # the version read; commit asserts it

async def plan_restore(store, clock, operations) -> list[PlannedRestore]: ...   # reads only
async def commit_restore(store, planned) -> list[RestoreResult]: ...            # patch per doc
```

`ToolGateway._apply_rollback_tool` becomes:

1. read the original action, validate status and payload (unchanged);
2. `planned = plan_restore(...)`;
3. `calls = project_store_state(tool, restored, current, external_ids, catalog)` — `restored` and
   `current` come straight from the `PlannedRestore` list, `external_ids` from the original row's
   `constraint_evaluation.shopify`, `catalog` from one `products` query — when
   `self._shopify is not None` and the tool is in `STORE_REVERSALS`; otherwise, and only for ledger
   rows written before this change, the legacy `payload["store_inverses"]` list — the projection
   wins whenever both exist;
4. `reversed = await self._reverse_in_store(calls)` — the store first, exactly as on the forward
   path: a refusal raises `ShopifyWriteError` / `ShopifyIdentityError`, the executor's existing
   handler records `FAILED / EXTERNAL_STORE_REJECTED`, and nothing local has been touched;
5. `results = commit_restore(...)`; events and `after_state["shopify"] = {"reversed": [...]}` as
   today.

**Conflict compensation (the mirror hazard).** If step 5 raises `VersionConflictError`, the store
has already been reverted while the document keeps its pre-rollback state. The executor re-reads
the documents, runs `project_store_state` on the **current** documents, executes those calls, and
re-raises the conflict. The ledger row is `FAILED / VERSION_CONFLICT` with
`constraint_evaluation.shopify = {"reversed": [...], "reprojected": [...]}`, so the store and the
document agree again and the row says exactly what happened twice. One exception:
`request_restock`, whose reversal deleted a transfer that cannot be recreated under its original
identity — there the row records the divergence (`reprojected: skipped`) and the lot's arrival or
the verifier's read is the reconciliation — never the catalog sync, which copies `inbound` from the
local document — as PR #55 already documents for a lost reply.

`build_rollback_payload` drops the `store_inverses` parameter and the four tools stop passing it.
`_reverse_in_store` keeps accepting the field so rows already on the development store's ledger
still roll back.

### 3. Two new operations and the writer methods

`margvia_tools/shopify/operations.py` gains two `ShopifyOperation`s, probed live against
`margvia-dev.myshopify.com` on API `2026-07` before the PR is opened, like the seventeen before them
(the probe's findings go into `docs/shopify-tools.md`):

- `update_bxgy_discount` → `discountAutomaticBxgyUpdate(id, automaticBxgyDiscount)`; scope
  `write_discounts`; payload key `discountAutomaticBxgyUpdate`; inverse: itself. Member changes are
  sent as `productsToAdd` / `productsToRemove` on `customerBuys.items.products` and
  `customerGets.items.products`.
- `delete_inventory_transfer` → `inventoryTransferDelete(id)`; scope `write_inventory_transfers`;
  payload key `inventoryTransferDelete`; inverse: none. `CREATE_INVENTORY_TRANSFER.inverse` becomes
  `"delete_inventory_transfer"`. `inventoryTransferCreate` opens a DRAFT; if the merchant has since
  marked it in transit or received, Shopify refuses the delete and the rollback fails
  `EXTERNAL_STORE_REJECTED` with the store's own words on the ledger — the goods are moving, and the
  honest record is that the local lot cannot be cancelled either.

`ShopifyWriter` gains:

- `update_bundle_discount(discount_gid, *, skus_before, skus_after, discount_pct)` — resolves links
  for both lists, computes the add/remove deltas for the "buy" side (`skus[:-1]`) and the "get" side
  (`skus[-1:]`) separately (a swap keeps the substitute in the old member's position, so it changes
  exactly one side), and sends the new
  `discount_pct` so a swap that changes the members' combined price keeps the depth honest.
- `delete_transfer(transfer_gid)`.
- `_find_automatic_discount(title)` closes its two documented holes: it matches through the
  `DiscountAutomatic` interface (`... on DiscountAutomatic { title }`) so any automatic discount type
  is found, and it pages until the query is exhausted instead of reading the first five nodes.
- `create_bundle_discount(...)` looks the title `Margvia bundle {bundle_id}` up before creating; when
  the discount exists it is reused and brought to the requested members and depth with
  `update_bundle_discount`. This is the free-shipping pattern applied to the second create.

`margvia_domain/shopify_map.py` gains one row: `bundles.product_skus` (outbound, `write_op=
"update_bxgy_discount"`, transform: "the buy-X-get-Y members: every member but the last on the buy
side, the last on the get side; a swap sends the side that changed"). `tests/test_shopify_map.py` then
requires the operation to exist and a writer method to compose it. `UNCOMPOSED_OPERATIONS` is
unchanged (`report_marketing_engagement` only).

### 4. `replace_bundle_product` writes through

Preconditions are unchanged. The depth calculation of `create_bundle` (bundle price against the
members' combined effective price, clamped to `MAX_DISCOUNT_PCT`) moves to
`tools/common.py::bundle_depth(products, bundle_price) -> float` and both tools call it.

Flow, mirroring the other write-through tools: load the bundle → validate → compute
`discount_pct` from the new members → if the bundle carries `external_discount_id`,
`write_through(update_bundle_discount(gid, skus_before=skus, skus_after=new_skus,
discount_pct=...))` → `commit(..., undo_external=<the reverse update>)` → receipt under
`constraint_evaluation.shopify`. A bundle without a discount id swaps locally and completely, the
same rule `pause_bundle` already follows. Rollback is the `bundles` projection of the restored
`product_skus`.

### 5. Creates without duplicates, and the transport retry

`ShopifyClient.graphql` (`margvia_platform/shopify/client.py`) retries a transport failure on a
mutation only when no byte provably left the client: `httpx.ConnectError`, `httpx.ConnectTimeout`
and `httpx.PoolTimeout`. Any other `httpx.TransportError` (`ReadTimeout`, `RemoteProtocolError`, …)
on a mutation raises `ShopifyApiError` at once. A read (a document that does not open with
`mutation`) is re-sent on any transport error — a repeated query changes nothing in the store, and
a slow page must not abort the catalog sync or the history import. The 429 / 5xx retry is
unchanged. The two transport tests introduced by #54 use exactly the retried exceptions and stay
green; more pin that a `ReadTimeout` on a mutation is not retried and on a read is.

With that, the three idempotency layers cover every mutation: the ledger key stops a redelivered
plan step; `@idempotent(key:)` covers the three inventory mutations; `remoteId` covers the
campaign upsert; absolute sets cover prices, status, metafield and collection order; and
lookup-before-create covers both discount creates. A lost reply after a create still fails the tool
`EXTERNAL_STORE_REJECTED`, but the next execution finds the discount by title and reuses it instead
of adding a second one.

### 6. Error handling

| Where | Failure | Outcome |
| --- | --- | --- |
| rollback, step 4 | store refuses a reversal (`userErrors`, scope, expired token) | `FAILED / EXTERNAL_STORE_REJECTED`; nothing restored locally; the merchant can act (grant a scope, resync) |
| rollback, step 3 | a SKU the action changed no longer has an active `shopify_links` row (deleted in Shopify after the action) | `ShopifyIdentityError` → same code; the catalog sync is the fix |
| rollback, step 3 | an id the projection needs is absent (no discount gid, no transfer gid) | the call is skipped and the receipt says why; the local restore proceeds — the store never held that object |
| rollback, step 5 | `VersionConflictError` after the store was reverted | re-projection of the current documents, then `FAILED / VERSION_CONFLICT` with both receipts (§2); `request_restock` records the divergence instead |
| rollback, step 3 | legacy payload names a method outside `INVERTIBLE_IN_STORE` | `PreconditionError("ROLLBACK_STORE_INVERSE")`, unchanged |
| `replace_bundle_product` | store refuses the member update | `FAILED / EXTERNAL_STORE_REJECTED`, nothing committed |
| any tool, flag off | — | `ApplyInput.shopify is None`: no projection, no receipt, no `shopify` key on the row — the simulated suite's contract |

### 7. Testing

All offline, on the `RecordingShopify` / `shopify_gateway` fixtures of
`packages/tool_gateway/tests/conftest.py` (extended with a bundle carrying `external_discount_id`,
an inventory row with a transfer id on its ledger row, and a storefront without a threshold).

- `tests/test_shopify_map.py`
  - every `TOOL_CATALOG` entry with `reversible=True` has a `STORE_REVERSALS` entry, or is named in
    an explicit `NO_STORE_REVERSAL` set that must stay empty — the guard against the silent miss;
  - every method a projection can emit is in `INVERTIBLE_IN_STORE` and is a coroutine on
    `ShopifyWriter`;
  - the `bundles.product_skus` row names an implemented, composed operation.
- `packages/tool_gateway/tests/test_store_reversal.py` (new) — for each of the twelve tools:
  execute, roll back, assert the recorded store calls equal the projection of the restored
  document; plus:
  - **the drift case**: price change, then discount change, then rollback of the price change — the
    `set_price` call carries the *current* discount;
  - free-shipping threshold created by the action → rollback deactivates the discount;
  - `request_restock` → rollback deletes the transfer named on the ledger row;
  - `replace_bundle_product` → rollback updates the discount back to the previous members;
  - conflict after reversal → re-projection calls recorded, row `FAILED / VERSION_CONFLICT` with
    both receipts; the restock exception;
  - a legacy row with `store_inverses` still rolls back;
  - flag off → zero store calls, no `shopify` key.
- `packages/tool_gateway/tests/test_tools_bundles.py` — `replace_bundle_product` write-through
  (deltas on both sides, depth recomputed), lookup-before-create reuse on `create_bundle`.
- `packages/tool_gateway/tests/test_executor.py` — the two-phase restore keeps the existing
  rollback contract (before/after state, events, `SKIPPED_IDEMPOTENT` on a second rollback).
- `packages/platform/tests/test_shopify_client.py` — `ReadTimeout` on a mutation is not retried,
  on a read it is; `ConnectError` / `ConnectTimeout` / `PoolTimeout` still are.
- `tests/test_registry_sync.py` — unchanged; the tool checklist in `CLAUDE.md` gains point 10
  (`STORE_REVERSALS`) and the sync test names the miss through `test_shopify_map`.

TDD throughout: each projection, the two operations and the client change start from a failing
test.

### 8. Documentation

- Docstrings of the eight tools whose rollback sentence is false today, and of the four whose
  `store_inverses` disappear.
- `docs/shopify-tools.md`: the failure table (§5), the rollback section (four tools → twelve, the
  projection rule, conflict compensation), the idempotency section (§6: lookup-before-create, the
  narrowed retry), the operations table (19).
- `Margvia_PRD_v3.0.md`: §35.8 loses the `replace_bundle_product`, restock-reversal and
  duplicate-create gaps; §35.12 counts nineteen operations; §35.13 names the compensated conflict
  path; §35.14 states the projection rule and coverage 12/12; §35.16 records lookup-before-create
  and the retry scope; §17.8's real-store sentence follows. No subsection is renumbered (Appendix C).
- `docs/prd-index.md`, `docs/reference.md` (operations count, the new checklist point), `README.md`
  (the "rollback reverses the shop first" sentence becomes unconditional).
- `CLAUDE.md`: point 10 of "Adding a gateway tool" — `STORE_REVERSALS` in
  `margvia_tools/shopify/reversal.py` (**silent if missed: the tool rolls back in Margvia and leaves
  the store changed**), guarded by `tests/test_shopify_map.py`.

### 9. Certification

`gauntlet/scenarios.py::decision_reaches_the_store` becomes a matrix over the twelve write-through
tools: execute through the internal route → read the fact back from Shopify → roll back through
the internal route → read it again. What is read per family: variant price pair, product status,
discount active state and members, shop metafield value, `frontpage` order, marketing activity
status, and the absence of the transfer. `replace_bundle_product` is exercised as its own round
trip (swap → members read back → rollback → members restored). The evidence bundle is regenerated
and committed with the new `CERTIFIED n/n`.

The evidence states the limit explicitly: at `time_scale=1` the verifier's `HARMFUL` path is not
driven live; the rollback is requested through the same internal route the verifier calls.

### 10. Compatibility and rollout

- Ledger rows written by the current #55 code keep working (legacy `store_inverses` path).
- No change to prompts, schemas, the tool catalog or the fake planner: the agent's vocabulary is
  untouched.
- Flag off: byte-identical; the simulated suite pins it.
- `uv run python scripts/check.py` green before the PR; the two new mutations probed live and their
  findings recorded; gauntlet re-certified.
- Merge order of the stack stays #53 → #54 → #55, with this PR merged into #55's branch first.
  Walter re-reviews the whole stack before any merge.

## Decisions taken

- **Projection over frozen kwargs (approach B over A and C).** Frozen kwargs cannot express "the
  document as it will be after the restore"; resolvable references inside the payload would put the
  truth in two places. Computing the store state from the restored document at rollback time gives
  one rule, one function and one registry.
- **Per family, not per tool.** Two tools writing the same document must reverse to the same store
  state; a per-tool inverse would let them disagree.
- **Store first on rollback, as on the forward path**, and the conflict window compensated by
  re-projecting the current document — the same function, no second mechanism.
- **`request_restock` is the one uncompensated conflict**: a deleted transfer has no identity to
  restore. Stated, not hidden.
- **Retry only what never left the client.** A lost reply is indistinguishable from a refusal at
  the transport; lookup-before-create makes the ambiguity harmless for the two mutations that could
  duplicate.
- **Branch against #55's branch, not `main`.** The fix belongs to the change it corrects; the stack
  merges in order.

## Open questions

None blocking. One fact the live probe settles: whether `inventoryTransferDelete` accepts only
`DRAFT` transfers on `2026-07`. Either answer is handled (§3); the probe decides what the docs say.
