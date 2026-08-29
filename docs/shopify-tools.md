# Shopify outbound writes — the Tool Gateway against a real store

Companion to [`docs/shopify-connection.md`](shopify-connection.md), which covers the **inbound**
half (webhooks, HMAC, catalog sync, the read-only simulation boundary, configuration and secrets)
and is not repeated here. Everything below is the **outbound** half: how a decision Margvia makes
becomes a change in the merchant's shop.

Same deviation notice applies. PRD section 6 lists a production commerce integration — OAuth, App
Store distribution, multiple merchants, production data — as an explicit non-goal; this is a deliberate, documented hackathon deviation against one Shopify development
store and one inventory location, entirely behind `MARGVIA_SHOPIFY_ENABLED`, which defaults off.
With the flag off, `ApplyInput.shopify is None` in every tool and the simulated path is unchanged.

## 1. What changed

Until this work the integration was inbound-only: Shopify's orders, checkouts and inventory levels
flowed into Margvia, detectors fired on real data, the agent decided — and the decision stopped at
Margvia's own document store. `docs/shopify-connection.md` certifies that inbound half and stops there. Now every merchandising tool writes through:
`update_product_price`, `update_product_discount`, `update_product_status`,
`update_free_shipping_threshold`, `update_checkout_message`, `reorder_storefront`,
`set_featured_product`, `create_campaign`, `pause_campaign`, `request_restock`, `create_bundle` and
`pause_bundle` apply the change in the store **before** committing it locally, and record what they
did in the store on the action-ledger row. `replace_bundle_product` is the one tool that never
writes through (section 4). Four of the twelve write *conditionally* and can complete with no store
mutation at all — `create_bundle` when the bundle implies no discount, `pause_bundle` when the
bundle carries no discount id, and `reorder_storefront` / `set_featured_product` when the store has
no `frontpage` collection (section 4). In those cases the tool commits locally, reports `SUCCESS`
and emits its event while the shop is untouched; the ledger row carries no `shopify` key, which is
how the case is told apart afterwards.

## 2. The field map

`packages/domain_models/margvia_domain/shopify_map.py` is the one registry both directions read.
The inbound catalog sync and the outbound operations are independently written code paths; when
they disagree the agent reasons about a store that does not exist, and every forecast, detector
threshold and verification metric is computed from the Margvia side. So the translation lives once,
as data, and `tests/test_shopify_map.py` holds registry, operations and writer to each other. The
transformations below are the exact arithmetic, not a paraphrase.

| Margvia field | Shopify field | Direction | Transformation |
| --- | --- | --- | --- |
| `products.sku` | `ProductVariant.sku` | both | identity when the Shopify SKU is non-empty and unique in the store; otherwise a synthetic `SHOPIFY-{variant_id_tail}`, so a blank or duplicated SKU can never collide two products into one. Assigned at catalog time, never rewritten |
| `products.name` | `Product.title` | inbound | identity; falls back to `Shopify variant {id_tail}` when absent. Read-only: how a product is called to customers is the merchant's own copy, not a lever the agent pulls |
| `products.category` | `Product.productType` | both | lowercased; `general` when the product type is blank |
| `products.price` | `ProductVariant.compareAtPrice ?? ProductVariant.price` | both | **list price** — see the trap below |
| `products.discount_pct` | `1 - price / compareAtPrice` | both | fraction in `[0, 1)`; `0.0` inbound when `compareAtPrice` is absent or not above `price`. Outbound it is expressed as the price/compareAtPrice pair, never as a Shopify discount object |
| `products.unit_cost` | `InventoryItem.unitCost.amount` | inbound | identity when Shopify carries a cost, else `price * 0.6` (`DEFAULT_COST_RATIO`). Read-only outbound: what a unit costs the business is the merchant's cost accounting, an input Margvia reasons *from*; writing it back would let the agent move the margin floor it is measured against. Recomputed on every resync, so a cost fed through `POST /v1/products/{id}/cost` survives until the next catalog sync |
| `products.active` | `Product.status` | both | `active == (status == ACTIVE)`; outbound writes `ACTIVE` or `DRAFT`, never `ARCHIVED` (not reversible in one call) |
| `products.elasticity` | — | margvia-only | price elasticity of demand; Shopify has no such concept. `DEFAULT_ELASTICITY = -1.5` — the same number as the simulator's `SimulationConfig.default_elasticity` — written only for a product Margvia has not seen before; a tuned value is read back and preserved on every resync |
| `inventory.on_hand` | `InventoryLevel.quantities(names: ['available'])` | both | identity, at the single location in `MARGVIA_SHOPIFY_LOCATION_ID`. Inbound writes an absolute value under the document's expected version; outbound sets it with `changeFromQuantity` |
| `inventory.inbound` | `InventoryTransfer` / `InventoryShipment` line quantities | outbound | units on the way; Margvia books them on a restock and creates the matching Shopify transfer. Not read back — the arrival lands as an ordinary available-quantity change |
| `inventory.reserved` | — | margvia-only | units committed to open orders. Shopify has a separate `committed` quantity name, but Margvia's available projection already subtracts reserved from `on_hand`, so mirroring it would subtract twice |
| `inventory.safety_stock` | — | margvia-only | buffer below which the plan is at risk — a policy choice, not a store fact. `DEFAULT_SAFETY_STOCK`, survives every resync |
| `inventory.stocked_at` | — | margvia-only | when the current stock arrived; drives the overstock detector's minimum-age gate. Shopify does not expose it, so the sync stamps it with the clock's now at first sync and carries it forward unchanged afterwards. It uses the real clock, which in this mode is also the business clock — no scenario run can exist while Shopify is authoritative |
| `stores.storefront.featured_ids` | `Collection(handle: 'frontpage').products` | outbound | the featured collection's manual order; products are joined to the collection and reordered with `collectionReorderProducts`, which requires `sortOrder: MANUAL` |
| `stores.storefront.free_shipping_threshold` | `DiscountAutomaticFreeShipping.minimumRequirement.subtotal` | outbound | one automatic discount titled `Margvia free shipping`, found by title and updated in place; the first change in a store creates it, every later one updates it |
| `stores.storefront.checkout_message` | `Shop.metafield(namespace: 'margvia', key: 'checkout_message')` | outbound | a shop metafield the theme reads; Shopify has no first-class checkout-message field outside Plus scripts |
| `campaigns.campaign_id` | `MarketingActivity.remoteId` | outbound | identity — Margvia's campaign id **is** the `remoteId` |
| `campaigns.status` | `MarketingActivity.status` | outbound | `ACTIVE` / `PAUSED`, one-to-one with `MarketingActivityExternalStatus` |
| `campaigns.daily_budget` | `MarketingActivity.budget.total` (`budgetType: DAILY`) | outbound | identity, in the shop's currency |
| `campaigns.spend` | `MarketingEngagement.adSpend` | outbound | spend to date, reported per engagement day |
| `bundles.bundle_id` | `DiscountAutomaticNode.id` (buy-X-get-Y) | outbound | a bundle is an automatic buy-X-get-Y discount over the member products; the discount id is stored back on the bundle document as `external_discount_id`, which is how `pause_bundle` addresses it later |
| `bundles.active` | `DiscountAutomaticNode` status | outbound | pausing deactivates the discount; it is never deleted, so the same id can be reactivated |
| `orders.order_id` | `Order.id` | inbound | `ord_shop_{numeric id}` — the natural key that makes a webhook redelivery idempotent |
| `orders.revenue` | `Order.totalPrice` (`financial_status: paid`) | inbound | identity, and only for fully paid orders |
| `checkouts.checkout_id` | `Checkout.token` | inbound | `chk_shop_{token}`; the official `checkouts/create` payload carries `token`, not `id` |

### The list-price trap

Shopify's `ProductVariant.price` is **what the customer pays**. Margvia's `products.price` is the
**list price**, because Margvia carries the markdown separately in `products.discount_pct` and every
consumer computes `effective = price * (1 - discount_pct)` (`margvia_sim.effects`,
`update_product_discount`). A variant on sale in Shopify therefore maps to two Margvia fields:

```
to_shopify_price(list_price, discount_pct)
    -> price        = round(list_price * (1 - discount_pct), 2)
       compareAtPrice = list_price   when discount_pct > 0, else None

from_shopify_price(price, compare_at)
    -> (compare_at, 1 - price / compare_at)   when compare_at > price > 0
       (price, 0.0)                            otherwise
```

Two ways to get this wrong, both silent:

- Reading `price` straight into `products.price` *and* deriving `discount_pct` from
  `compareAtPrice` applies the markdown twice — every downstream margin, forecast and policy check
  then reasons about a price the store never charged.
- `compareAtPrice` is returned as `None` rather than omitted when there is no markdown. Shopify
  keeps the previous compare-at until it is explicitly cleared, so omitting it leaves a
  strikethrough advertising a discount that no longer exists.

`tests/test_shopify_map.py` round-trips the pair and asserts that clearing a discount clears the
strikethrough.

### The four Margvia-only fields

`MARGVIA_ONLY` is closed and tested (`test_the_four_invented_fields_are_the_ones_we_think`). Each is
a value Shopify does not hold, invented by a stated rule:

| Field | Rule that invents it |
| --- | --- |
| `products.elasticity` | `DEFAULT_ELASTICITY = -1.5`, the simulator's own default; written only for an unseen product, preserved on every resync |
| `inventory.reserved` | not mirrored at all — Shopify's `committed` quantity would be subtracted a second time by Margvia's available projection |
| `inventory.safety_stock` | `DEFAULT_SAFETY_STOCK`; a policy choice, carried forward by every resync |
| `inventory.stocked_at` | the clock's now at first sync, carried forward by every resync |

**Exactly what survives a resync.** `ShopifyCatalogSync._apply_snapshot` reads the current product
document for its `elasticity` and writes that value back; only an unseen product gets the default.
The `inventory/{sku}` document is merged: `reserved`, `safety_stock`, `inbound` and `stocked_at` come
from the current document, and only `on_hand` plus the Shopify bookkeeping fields come from the
snapshot. All four Margvia-only fields therefore survive. `unit_cost` does not, and is not in that
list: it is recomputed every run from Shopify's `unitCost` when the merchant records one there, else
`price * 0.6`. A cost fed through `POST /v1/products/{id}/cost` — the route the simulation boundary
leaves unguarded precisely because costs have no Shopify equivalent — therefore lasts until the next
catalog sync. The durable fix is the merchant's own cost in Shopify.

A defaulted `unit_cost` (`price * 0.6`) is not in this list because Shopify *can* carry a cost — but
when it does not, every margin figure Margvia reports is an estimate, and the merchant entering real
costs in Shopify is what makes the margin floor trustworthy.

`field_map("<collection>.<field>")` raises on an unmapped field rather than guessing, but be precise
about what the registry buys. It has **one** production call site: `ShopifyWriter.set_price`, where
it asserts that the `products.price` row still names `set_variant_price`. The other eleven writer
compositions and the whole inbound sync hardcode their Shopify shapes. What is actually enforced is
what `tests/test_shopify_map.py` checks — every outbound row names an operation that exists, every
operation declares a write scope and an inverse that exists or is explicitly `None`, `MARGVIA_ONLY`
is closed, the price pair round-trips, and a rollback payload can only name a writer method. The
registry is the single place the two directions are *stated*, and a partial guard on their staying
equal; it cannot by itself stop one side from drifting.

## 3. The operations

`packages/tool_gateway/margvia_tools/shopify/operations.py` holds seventeen atomic operations: one
Admin mutation each, nothing bundled. Nothing in that module knows about incidents, plans or
policy — a tool composes operations, and the composition is the only place business meaning lives.

| Operation | Admin mutation | Scope | Inverse |
| --- | --- | --- | --- |
| `set_variant_price` | `productVariantsBulkUpdate` | `write_products` | itself |
| `set_product_status` | `productUpdate` | `write_products` | itself |
| `set_product_collections` | `productUpdate` | `write_products` | itself |
| `set_inventory_quantity` | `inventorySetQuantities` | `write_inventory` | itself |
| `adjust_inventory_quantity` | `inventoryAdjustQuantities` | `write_inventory` | itself |
| `create_inventory_transfer` | `inventoryTransferCreate` | `write_inventory_transfers` | none |
| `create_free_shipping_discount` | `discountAutomaticFreeShippingCreate` | `write_discounts` | `set_discount_inactive` |
| `update_free_shipping_discount` | `discountAutomaticFreeShippingUpdate` | `write_discounts` | itself |
| `create_bxgy_discount` | `discountAutomaticBxgyCreate` | `write_discounts` | `set_discount_inactive` |
| `set_discount_active` | `discountAutomaticActivate` | `write_discounts` | `set_discount_inactive` |
| `set_discount_inactive` | `discountAutomaticDeactivate` | `write_discounts` | `set_discount_active` |
| `set_collection_sort_manual` | `collectionUpdate` | `write_products` | itself |
| `reorder_collection_products` | `collectionReorderProducts` | `write_products` | itself |
| `set_shop_metafield` | `metafieldsSet` | `write_products` | itself |
| `upsert_marketing_activity` | `marketingActivityUpsertExternal` | `write_marketing_events` | itself |
| `delete_marketing_activity` | `marketingActivityDeleteExternal` | `write_marketing_events` | none |
| `report_marketing_engagement` | `marketingEngagementCreate` | `write_marketing_events` | none |

"Inverse: itself" means the operation is its own undo when replayed with the previous values;
"none" means the Admin API offers no reversal (a transfer, a deletion, a reported engagement).
`REQUIRED_SCOPES` is the union of the scope column — `write_products`, `write_inventory`,
`write_inventory_transfers`, `write_discounts`, `write_marketing_events` — additional to the read
scopes the inbound doc lists. `test_every_operation_declares_a_write_scope` rejects a read scope on
a mutation, because that failure would otherwise surface the first time the agent tries to change
the store.

A created discount is reversed by deactivating it, never by deleting it — the same id can then be
reactivated and the merchant keeps a record of what ran on their storefront, which is also PRD
section 17.8's pause-never-delete rule.

`test_every_operation_is_composed_by_a_writer_method` fails any operation no `ShopifyWriter` method
composes, against one named exception: `report_marketing_engagement`, the write behind
`campaigns.spend` that no tool reports yet. Two more are composed but not reached —
`set_inventory_quantity` and `adjust_inventory_quantity` live in `set_inventory` / `adjust_inventory`,
which no tool calls (section 4) — so `create_inventory_transfer` is the only inventory mutation the
agent actually issues.

## 4. How a tool composes them

Two layers sit between a tool and a mutation.

`ShopifyWriter` (`shopify/writer.py`) joins Margvia's vocabulary to Shopify's global ids, and it is
the only place that join happens. Identity comes from the `shopify_links` documents the catalog sync
maintains (`sku -> product_gid, variant_gid, inventory_item_gid, location_gid`), never from querying
Shopify for a SKU at write time: the link is the identity Margvia already agreed with the store, so
a rename or a duplicated SKU cannot silently retarget a write. No link means
`ShopifyIdentityError`, not a guess. Each method returns a `Receipt` naming every operation it ran
and the external ids it touched.

`write_through` / `commit` (`tools/common.py`) are what a tool calls:

```python
receipt = await write_through(
    inp,
    lambda writer: writer.set_price(sku, list_price=new_price, discount_pct=discount_pct),
)
version = await commit(
    inp, PRODUCTS, product_id, data, expected,
    undo_external=lambda writer: writer.set_price(
        sku, list_price=old_price, discount_pct=discount_pct
    ),
)
...
constraint_evaluation={..., **({"shopify": receipt} if receipt else {})}
```

`write_through` returns `None` when `inp.shopify is None` (simulated mode), so a tool that ignores
the receipt behaves exactly as it did before Shopify existed — which is what keeps flag-off
byte-identical and what the whole simulated-mode suite pins. The receipt, when there is one, lands
on the action-ledger row under `constraint_evaluation["shopify"]`.

Where a change has no single Shopify mutation, the writer composes: a free-shipping threshold is a
discount that must be found by title and created or updated; the featured row is a collection that
may first need `sortOrder: MANUAL`, then product joins, then a reorder — three operations in one
receipt.

Two things about that featured-row composition are one-way changes to the merchant's own
arrangement, and nothing later undoes them: the frontpage collection's `sortOrder` is switched to
`MANUAL` from whatever the merchant had chosen (BEST_SELLING, CREATED, …), and every named product
is joined to that collection. The conflict-path inverse is another `reorder_featured`, which
restores the order and neither of those two. And when the store has **no** collection with the
handle `frontpage`, `reorder_featured` issues no mutation at all and returns
`Receipt(applied=False, detail={"reason": "no frontpage collection"})`: `reorder_storefront` and
`set_featured_product` then commit locally, report `SUCCESS`, emit `storefront.layout_changed` and
are verified against Margvia's own documents while the shop is untouched.

| Tool | Writer method | Operations issued |
| --- | --- | --- |
| `update_product_price` | `set_price` | `set_variant_price` |
| `update_product_discount` | `set_price` | `set_variant_price` |
| `update_product_status` | `set_product_active` | `set_product_status` (`ACTIVE` / `DRAFT`, never `ARCHIVED`) |
| `update_free_shipping_threshold` | `set_free_shipping_threshold` | `update_free_shipping_discount`, or `create_free_shipping_discount` the first time |
| `update_checkout_message` | `set_shop_metafield` | `set_shop_metafield` (`namespace: margvia`, `key: checkout_message` — a stock theme does not render it; see below) |
| `reorder_storefront` | `reorder_featured` | `set_collection_sort_manual` (if needed), `set_product_collections`, `reorder_collection_products` |
| `set_featured_product` | `reorder_featured` | same three |
| `create_campaign` | `upsert_campaign` | `upsert_marketing_activity` |
| `pause_campaign` | `upsert_campaign` | `upsert_marketing_activity` (status `PAUSED`) |
| `request_restock` | `create_transfer` | `create_inventory_transfer` |
| `create_bundle` | `create_bundle_discount` | `create_bxgy_discount` |
| `pause_bundle` | `set_discount_active` | `set_discount_inactive` |
| `replace_bundle_product` | — | **none: the one tool that still does not write through** |

A Margvia bundle is an automatic buy-X-get-Y discount over the member products: buying every member
but the last earns a percentage off that last one. `create_bundle` derives that percentage from the
bundle price against what the members cost bought separately — net of their standing markdowns,
because that is the price Shopify charges for them — clamped into `[0, 1)`. Shopify concentrates
the saving on one member instead of spreading it, so the storefront advertises the bundle's depth
rather than reproducing its exact total. A bundle priced at or above its members implies no
percentage at all, and then nothing is written to the store; `constraint_evaluation` records the
skip. The created discount's global id comes back on the receipt and is kept on the bundle document
as `external_discount_id`, which is the only way `pause_bundle` can address that discount later.
Pausing deactivates it and never deletes it, so the same id can be switched back on. A bundle
carrying no id — one created before this existed, or priced too high to imply a discount — pauses
locally and completely, which is the correct outcome rather than a failure.

`replace_bundle_product` is the remaining exception, and for a concrete reason: changing a live
buy-X-get-Y discount's members needs a `discountAutomaticBxgyUpdate` mutation this codebase does
not implement. A component swap therefore changes the bundle in Margvia and leaves the store's
discount pointing at the members it was created with.

`update_checkout_message` writes where a stock theme does not read. Shopify has no first-class
checkout-message field outside Plus scripts, so the copy lands on a shop metafield. Unless the
merchant's theme has been edited to render that metafield, the new copy is invisible to every
shopper while the tool reports `SUCCESS`, the verifier measures against Margvia's own document and
the Console tells the merchant the checkout message changed.

`ShopifyWriter.set_inventory` and `adjust_inventory` are likewise unreachable from any tool: they
exist for rollback payloads, and no tool records an inverse that names them. So of the seventeen
operations, `set_inventory_quantity` and `adjust_inventory_quantity` are vocabulary the agent never
issues today — `create_inventory_transfer` is the only inventory mutation that actually reaches the
store. They stay because `INVERTIBLE_IN_STORE` names them: a future tool that sets stock has its
inverse ready. `report_marketing_engagement` is the one remaining operation no writer method
composes; `tests/test_shopify_map.py` names it explicitly so the exception cannot quietly grow.

## 5. Execution order and failure

**The store is written before the local document.** Shopify is the likeliest thing to refuse a
change — a stale quantity, a missing scope, a price it will not take, a SKU the catalog sync never
linked — and refusing first means nothing happened anywhere: the tool fails cleanly and the action
ledger's row is true. The reverse order would leave the store changed while the ledger recorded a
failure, which is the one outcome an audit trail must never produce.

What each failure does, in `margvia_tools/executor.py`:

| Failure | Status / error code | State |
| --- | --- | --- |
| tool not in the catalog | `FAILED` / `UNKNOWN_TOOL` | nothing touched |
| parameters fail validation | `FAILED` / `INVALID_PARAMETERS` | nothing touched |
| PRD section 17 precondition fails | `FAILED` / `PRECONDITION_FAILED` | nothing touched (preconditions run before the external write) |
| Shopify returns `userErrors`, or no `shopify_links` row for the SKU | `FAILED` / `EXTERNAL_STORE_REJECTED` | nothing touched — the store refused, and the local commit never ran |
| HTTP or GraphQL-level failure: ungranted scope (`ACCESS_DENIED`), bad/expired token, a 429 that outlived the retry, a 5xx, a transport error | `FAILED` / `EXTERNAL_STORE_REJECTED` | nothing touched **unless the response was lost after Shopify applied it** — `operations.execute` translates any transport exception into `ShopifyWriteError`, and cannot tell a refusal from a lost reply |
| local `store.put` hits a version conflict | `FAILED` / `VERSION_CONFLICT` | the store **was** changed; `commit` calls `undo_external` to reverse it, where the tool named one |
| anything else | `FAILED` / `TOOL_EXECUTION_ERROR` | unspecified |

The translation happens in `operations.execute` / `operations.fetch` — the two lines that touch the
connection — rather than in the executor's handler, because `margvia_tools` must never import
`margvia_platform.shopify` to name its error type: the transport is known only structurally, so its
failures are known only as "whatever it raised". That is the right answer for the merchant, because a
missing scope really is the store refusing Margvia. It has one honest cost: a **lost response** looks
identical to a refusal. If Shopify applied the mutation and the reply never arrived, the call fails
`EXTERNAL_STORE_REJECTED`, the local commit does not run, and Margvia's documents and the shop
disagree until the next write or catalog sync reconciles them — and for the two `create` mutations,
a duplicate can be left behind (section 6).

`EXTERNAL_STORE_REJECTED` is deliberately distinct from `PRECONDITION_FAILED`: the merchant can act
on it (grant a scope, resync the catalog), and it proves the store, not Margvia, refused. It carries
`constraint_evaluation = {"failed_check": "SHOPIFY_WRITE_REJECTED", "message": ...}`. A `userErrors`
entry is a rejected business change, not a transport failure — the store is unchanged and the same
input would be rejected the same way — so `operations.execute` raises `ShopifyWriteError` and the
tool fails rather than retrying. Failed attempts are still written to the ledger.

The `undo_external` window is small but real, and each tool names the reversal that fits it:
`update_product_price` and `update_product_discount` rewrite the previous price pair;
`update_product_status` puts the product back to the status it had;
`pause_campaign` re-activates the campaign, because a pause that never committed here must not leave
the merchant's campaign stopped; `create_campaign` **deletes** the activity it just created, rather
than leaving it spending budget behind a campaign that does not exist in Margvia;
`update_free_shipping_threshold` and `set_featured_product` pass `None` when there was no previous
value to return to; `create_bundle` deactivates the discount it just opened and `pause_bundle`
re-activates the one it just switched off; `request_restock` passes none at all, because a transfer
has no inverse in this API — the order really was placed, and the honest record is that it stands
for the merchant to close. If the undo itself fails it is logged, not raised: the version conflict is the error worth
reporting.

Two honest caveats on this path. First, `undo_external=None` is not only `request_restock`: the four
conditional cases above pass it too, and in exactly those cases the change this call just made
survives the conflict — `update_free_shipping_threshold` leaves the discount it just created live on
the storefront, and `set_featured_product` leaves the new lead in the frontpage collection. Second,
the conflict leaves **no trace of the store write on the audit row**. `VersionConflictError`
propagates out of the tool before its `ApplyOutput` is built, so the receipt `write_through` returned
is discarded and the row records only `{"failed_check": "RESOURCE_VERSION", ...}`. An auditor reading
the `actions` collection cannot tell that the store was written and reversed inside that call; only
the shop's own history shows it.

### Rollback reverses the store first

`rollback_action` mirrors the forward path. `ToolGateway._apply_rollback_tool` calls
`_reverse_in_store(payload["store_inverses"])` **before** `apply_restore_operations` touches
Margvia's documents: if the shop refuses the inverse, Margvia has not yet claimed the decision was
undone. Inverses are replayed newest change first, and the receipts land on the rollback action's
`after_state["shopify"]["reversed"]`.

A rollback payload is data read back from the ledger, possibly days later and by a different
process, so what it can ask the store to do is closed: `store_inverse(method, **kwargs)` refuses any
method outside `INVERTIBLE_IN_STORE`, and `_reverse_in_store` raises a `ROLLBACK_STORE_INVERSE`
precondition error rather than resolving an arbitrary attribute name.
`test_rollback_can_only_name_methods_the_writer_has` checks the set against `ShopifyWriter`.

The ordering closes one hazard and leaves its mirror open. If the local restore then hits a version
conflict — another actor touched the same document between the inverse and the restore —
`apply_restore_operations` raises, the store has already been reverted while Margvia's documents keep
the change, and the rollback is recorded `VERSION_CONFLICT`. Nothing compensates that direction. The
ordering is still the right one: a store left changed under a ledger claiming it was undone is the
worse of the two, and this direction shows up as a disagreement between Margvia and the shop rather
than as a silent lie.

Honest limitation: **only `update_product_price`, `update_product_status`, `create_bundle` and
`pause_bundle` record `store_inverses` today** — and the two bundle tools only when a discount id
was actually involved. Rolling back any of the other eight write-through tools restores Margvia's
documents and leaves the store as it was left. The mechanism is general; its coverage is four tools.
Three consequences are worth naming rather than leaving to be found:

- A rolled-back `create_campaign` leaves the Shopify marketing activity `ACTIVE`, with its daily
  budget still in the merchant's marketing report — precisely the hazard the conflict-path inverse
  above exists to prevent, standing on the rollback path.
- A rolled-back `update_checkout_message`, `update_free_shipping_threshold`, `reorder_storefront` or
  `set_featured_product` leaves the storefront as the action left it while the Console reports the
  change reversed; a rolled-back `request_restock` cancels the local lot and leaves the Shopify
  transfer open.
- `update_product_price`'s recorded inverse freezes `discount_pct` as read at forward-execution time,
  while the local restore deliberately touches `price` only. After a late rollback that follows an
  intervening discount change, Margvia and the shop sit on different effective prices until the next
  write reconciles them.

And one that can block a rollback outright: `update_product_status`'s inverse is `set_product_active`,
which resolves the SKU through an **active** `shopify_links` row — but the catalog sync writes that
row's `active` from the product's Shopify status (`active = status == "ACTIVE"`), not from whether the
SKU is linked. Run a catalog sync while a product is off sale and its link is marked inactive; a later
rollback of the action that took it off sale then fails `EXTERNAL_STORE_REJECTED` on
`ShopifyIdentityError`. Store and documents are both left unchanged, so nothing is lost but the
reversal itself.

## 6. Idempotency

Three independent layers, because none of them covers the others.

**Margvia's ledger key.** The `actions` collection is queried by `idempotency_key`; a prior
`SUCCESS` short-circuits to `SKIPPED_IDEMPOTENT` with the stored result and no second effect, so a
redelivered plan step never reaches the writer twice. The plan-step key is
`{workflow_run_id}:{plan_id}:step-N`, only as stable as the run id — which
`margvia_agents.runner.derive_workflow_run_id` derives deterministically from the trigger's
identity. A rollback is keyed on the action it reverts (`rollback_idempotency_key`), independent of
any run id. A prior `FAILED` attempt does not block a retry.

**Shopify's `@idempotent` directive.** The Admin API has no request-level idempotency key; it has a
field-level directive on specific mutations. All three inventory mutations carry it:

```graphql
mutation MargviaSetInventory($input: InventorySetQuantitiesInput!, $key: String!) {
  inventorySetQuantities(input: $input) @idempotent(key: $key) { ... }
}
```

The key Margvia passes is the action URI, `margvia://action/{action_id}`, so a retry of the same
action cannot double-apply. (`request_restock` falls back to `margvia://restock/{sku}/{eta}` if the
executor supplied no action URI.) The same URI is carried into the shop as a human-readable
back-reference, but by a different field per mutation: `referenceDocumentUri` on
`inventorySetQuantities` and `inventoryAdjustQuantities`, and `referenceName` on
`inventoryTransferCreate`, whose `InventoryTransferCreateInput` has no `referenceDocumentUri` field.
Of the three, only `inventoryTransferCreate` is reachable from a tool (section 4).

**Natural idempotency where the API allows it.** `marketingActivityUpsertExternal` is addressed by
`remoteId`, and Margvia's campaign id *is* the `remoteId`: a redelivered create updates the one
activity instead of opening a second. The free-shipping discount is addressed by the stable title
`Margvia free shipping`, found before every write, so repeated threshold changes edit one discount
instead of stacking competing ones on the storefront — within the bounds of the lookup:
`_find_automatic_discount` reads the first five results of a `title:'...'` search and matches through
an inline fragment on `DiscountAutomaticFreeShipping` only, so a same-titled discount of another type,
or one pushed past the fifth result, returns `None` and a second discount is created. An absolute
inventory set states the quantity it expects to find, so a replay against a shelf that has moved is
rejected rather than applied.

**What the three layers do not cover.** The two `create` mutations that address nothing existing sit
outside all of them: `discountAutomaticFreeShippingCreate` (the first threshold change in a store) and
`discountAutomaticBxgyCreate` (every `create_bundle`). The ledger key stops a redelivered *plan step*,
not a retry inside one call; neither discount mutation accepts `@idempotent`; and neither create is
addressed by a key the store already holds. `ShopifyClient.graphql` re-POSTs the same document up to
five times on an `httpx.TransportError`, a 429 or a 5xx — including after Shopify applied the mutation
but the response was lost — so the store can end with two discounts where the ledger records one. The
call itself then fails `EXTERNAL_STORE_REJECTED` (section 5), so the second discount is referenced by
no Margvia document and is invisible to `pause_bundle` and to rollback.
The threshold case is partly self-correcting, because the next threshold change finds one of the two
by title and edits it; the bundle case is not. Cleaning up a duplicate is a manual act in the
merchant's admin.

## 7. Importing history

`require_simulated_store` answers `409 SHOPIFY_AUTHORITATIVE_MODE` on the public commerce, sandbox
and Scenario Lab mutation routes while Shopify is authoritative, and it is right to: a simulated
purchase would book revenue the shop never took and move stock the shop owns.

Historical import is a different thing. Every detector compares now against a baseline — velocity,
conversion, days of supply, margin — so a store connected this morning has no baseline and the agent
is blind until weeks of traffic accumulate. Stating what already happened is not mutating the
present, and the import never touches inventory (`ingest_order(..., adjust_inventory=False)`): the
stock those orders consumed is already absent from the quantity the catalog sync read out of
Shopify, so replaying their effect would subtract it twice. Both routes are therefore exempt from the
guard, and internal-only, because stating a store's past is an operator action. Only one of the two
is usable in both modes: `import` states history from its body and works either way, while
`import-shopify-orders` reads the connected store and answers `409` when real-store mode is off.

| Route | What it does |
| --- | --- |
| `POST /internal/history/import-shopify-orders?days=60` | reads the store's own paid orders from the Admin API (`created_at:>={since} financial_status:paid`, 50 per page, cursor-paginated) and ingests them through the normal event pipeline. Returns `{orders, skipped_unpaid, skipped_unlinked, line_items}`. `409` when real-store mode is off, `503` when no client is attached |
| `POST /internal/history/import` | ingests **stated** history — orders, sessions and checkouts supplied in the body |

A line item with no resolvable SKU skips the whole order rather than importing it partially, because
an unattributable line would distort the order's margin; unpaid orders are skipped outright.
`POST /internal/history/bootstrap-configuration` sits beside these two and loads only Margvia's own
configuration — storefront layout, segments, detector thresholds, simulation constants.

**Sessions cannot be imported from Shopify.** Visit-level traffic lives in the analytics product,
not the Admin API, so the conversion baseline cannot be seeded the way orders can. Real-store mode
fills it from `checkouts/create` webhooks going forward, which means conversion and
checkout-friction detection stay partial on a freshly connected store. The batch route exists for
the one caller that legitimately needs to state history directly — the certification suite building
a known-shaped past to test detectors against.

## 8. What was learned against the live API

Every mutation and input shape in `operations.py` was verified against a live development store on
API version **2026-07**. Three demands the documentation does not lead with, each of which cost real
time:

1. **`changeFromQuantity` is required per entry.** `inventorySetQuantities` and
   `inventoryAdjustQuantities` both require every entry to state the quantity it expects to find at
   the location. This is not ceremony — it is what makes a write reject a shelf that moved under it,
   and it is the only protection against overwriting a sale that landed between the read and the
   write. `ShopifyWriter.set_inventory` and `adjust_inventory` take `expected_from` for exactly this
   reason.
2. **The `@idempotent(key:)` directive is not optional.** `inventorySetQuantities`,
   `inventoryAdjustQuantities` and `inventoryTransferCreate` are rejected outright without the
   field-level directive. It reads as an optional hardening in the docs; it is a hard requirement in
   practice.
3. **`marketingActivityUpsertExternal` demands UTM.** It rejects a non-hierarchical activity that
   carries neither UTM parameters nor a URL parameter value. Every campaign write therefore sends
   `utm: {campaign, medium, source}` alongside the `remoteUrl`.

Two smaller ones, recorded in the same code: `collectionReorderProducts` requires the collection's
`sortOrder` to be `MANUAL` (so `reorder_featured` sets it first when it is not), and a product can
only be moved inside a collection it already belongs to (so the reorder joins the products first).

## 9. Verifying it

Registry consistency, offline, no store required — this is the gate that catches a half-finished
mapping:

```bash
uv run pytest tests/test_shopify_map.py     # map <-> operations <-> writer <-> rollback set
uv run python scripts/check.py              # every gate CI runs
```

Against a real store, with the stack, tunnel and webhook subscriptions up per
`docs/shopify-connection.md` and the `shopify-real-store` skill, and the custom app granted the
write scopes in section 3:

```bash
uv run python -m gauntlet.runner --prepare                              # build the world
uv run python -m gauntlet.runner --scenario decision_reaches_the_store  # the write-through proof
uv run python -m gauntlet.runner                                        # every scenario + report
uv run python -m gauntlet.evidence                                      # freeze the bundle
```

`decision_reaches_the_store` is the scenario that proves this document's claim. It drives one
`update_product_price` call through `/internal/actions/update_product_price` — the same route the
agent runtime uses — then reads the variant's price back **from Shopify**, not from Margvia's
documents, which would prove nothing. It then rolls the action back through
`/internal/actions/rollback` and reads Shopify again. Three checks: the gateway call succeeded, the
Shopify price is the decided price, and the rollback reverted the store rather than just the model.

`CERTIFIED` is the runner's verdict when **every check in every scenario passed** — it is not a
score. Any failed check makes the verdict `FINDINGS` and the process exits 1. The report is written
to `gauntlet/report/<timestamp>.json` with each scenario's stimulus labelled `REAL` (the Admin API
drove Shopify and Shopify emitted the webhooks), `SYNTHETIC` (signed forge deliveries, used where
Shopify has no API or a write scope is missing) or `OBSERVATION` (nothing was driven at all — the
scenario only reads what the agent did), so the verdict can never quietly rest on simulated input.

Two honesty notes on the evidence:

- The bundle that certifies the outbound path is
  `gauntlet/evidence/20260827T234620Z-certified.json`: `CERTIFIED` at 22 of 22 checks across ten
  scenarios against `margvia-dev.myshopify.com`, including `decision_reaches_the_store` and
  `autonomous_change_lands_in_shopify`, both with a `REAL` stimulus. The earlier
  `20260825T075048Z-certified.json` records a `CERTIFIED` run of **seven** scenarios that predates
  those two and does not certify the outbound path; it is kept as the inbound record.
- The certification's live proof of the store round trip covers two tools, not twelve:
  `decision_reaches_the_store` for `update_product_price` (price read back out of Shopify, before and
  after a rollback) and `autonomous_change_lands_in_shopify` for `request_restock` (a real
  `create_inventory_transfer` id on the executed action's ledger row). The other ten write-through
  tools are covered by the registry tests and by the composition fake, not against the store.
- The bundle tools are the only ones with unit coverage of the write-through path
  (`test_tools_bundles.py`, driven by the `shopify_gateway` fixture and a recording Admin API fake).
  Every other tool test pins simulated mode (`ApplyInput.shopify is None`), which is what guarantees
  flag-off behaviour is unchanged. A fake proves the composition, never the store: the outbound
  path's live verification is the gauntlet, and no gauntlet scenario drives a bundle yet.
