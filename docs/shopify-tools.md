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
`set_featured_product`, `create_campaign`, `pause_campaign`, `request_restock`, `create_bundle`,
`pause_bundle` and `replace_bundle_product` apply the change in the store **before** committing it
locally, and record what they did in the store on the action-ledger row. Five of the thirteen write
*conditionally* and can complete with no store mutation at all — `create_bundle` when the bundle
implies no discount, `pause_bundle` and `replace_bundle_product` when the bundle carries no discount
id, and `reorder_storefront` / `set_featured_product` when the store has no `frontpage` collection
(section 4). In those cases the tool commits locally, reports `SUCCESS` and emits its event while
the shop is untouched; the ledger row carries no `shopify` key, which is how the case is told apart
afterwards.

And every tool that writes the store reverses that write on rollback. The store call a rollback
makes is not frozen on the ledger at execution time: it is computed at rollback time from the
document the rollback restores, so after a rollback the store equals the restored document,
translated by the field map (section 5, "Rollback reverses the store first").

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
| `products.active` | `Product.status` | both | `active == (status == ACTIVE)`; outbound writes `ACTIVE` or `DRAFT`, never `ARCHIVED` (not reversible in one call). The write is the status of the **whole** Shopify product, every variant with it, so in real-store mode `update_product_status` refuses a SKU whose product carries sibling variants (precondition `SINGLE_VARIANT_PRODUCT`) rather than take its siblings off sale with it |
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
| `bundles.bundle_id` | `DiscountAutomaticNode.id` (buy-X-get-Y) | outbound | a bundle is an automatic buy-X-get-Y discount over the member products; the discount id is stored back on the bundle document as `external_discount_id`, which is how `pause_bundle`, `replace_bundle_product` and the rollback projection address it later |
| `bundles.active` | `DiscountAutomaticNode` status | outbound | pausing deactivates the discount; it is never deleted, so the same id can be reactivated |
| `bundles.product_skus` | `DiscountAutomaticBxgy customerBuys.items / customerGets.items` | outbound | every member but the last is on the buy side, the last member on the get side; a swap sends `productsToAdd` / `productsToRemove` on the side(s) that changed, and the depth is recomputed from the new members (`margvia_tools.bundle_pricing`). A documented approximation: `customerBuys` carries `quantity: 1` over the buy-side set, which Shopify reads as *buy any one of those members* — buy-X-get-Y cannot express "one of each" — so the store's offer is looser than the simulated bundle and the live margin on it can sit below the simulated depth |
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
it asserts that the `products.price` row still names `set_variant_price`. The other thirteen writer
compositions and the whole inbound sync hardcode their Shopify shapes. What is actually enforced is
what `tests/test_shopify_map.py` checks — every outbound row names an operation that exists, every
operation declares a write scope and an inverse that exists or is explicitly `None`, `MARGVIA_ONLY`
is closed, the price pair round-trips, a rollback can only name a writer method from
`INVERTIBLE_IN_STORE`, and every tool that is reversible locally has a `STORE_REVERSALS` entry
(section 5). The registry is the single place the two directions are *stated*, and a partial guard
on their staying equal; it cannot by itself stop one side from drifting.

## 3. The operations

`packages/tool_gateway/margvia_tools/shopify/operations.py` holds nineteen atomic operations: one
Admin mutation each, nothing bundled. Nothing in that module knows about incidents, plans or
policy — a tool composes operations, and the composition is the only place business meaning lives.

| Operation | Admin mutation | Scope | Inverse |
| --- | --- | --- | --- |
| `set_variant_price` | `productVariantsBulkUpdate` | `write_products` | itself |
| `set_product_status` | `productUpdate` | `write_products` | itself |
| `set_product_collections` | `productUpdate` | `write_products` | itself |
| `set_inventory_quantity` | `inventorySetQuantities` | `write_inventory` | itself |
| `adjust_inventory_quantity` | `inventoryAdjustQuantities` | `write_inventory` | itself |
| `create_inventory_transfer` | `inventoryTransferCreate` | `write_inventory_transfers` | `delete_inventory_transfer` |
| `delete_inventory_transfer` | `inventoryTransferDelete` | `write_inventory_transfers` | none — live probe pending |
| `create_free_shipping_discount` | `discountAutomaticFreeShippingCreate` | `write_discounts` | `set_discount_inactive` |
| `update_free_shipping_discount` | `discountAutomaticFreeShippingUpdate` | `write_discounts` | itself |
| `create_bxgy_discount` | `discountAutomaticBxgyCreate` | `write_discounts` | `set_discount_inactive` |
| `update_bxgy_discount` | `discountAutomaticBxgyUpdate` | `write_discounts` | itself — live probe pending |
| `set_discount_active` | `discountAutomaticActivate` | `write_discounts` | `set_discount_inactive` |
| `set_discount_inactive` | `discountAutomaticDeactivate` | `write_discounts` | `set_discount_active` |
| `set_collection_sort_manual` | `collectionUpdate` | `write_products` | itself |
| `reorder_collection_products` | `collectionReorderProducts` | `write_products` | itself |
| `set_shop_metafield` | `metafieldsSet` | `write_products` | itself |
| `upsert_marketing_activity` | `marketingActivityUpsertExternal` | `write_marketing_events` | itself |
| `delete_marketing_activity` | `marketingActivityDeleteExternal` | `write_marketing_events` | none |
| `report_marketing_engagement` | `marketingEngagementCreate` | `write_marketing_events` | none |

"Inverse: itself" means the operation is its own undo when replayed with the previous values;
"none" means the Admin API offers no reversal (a withdrawn transfer, a deletion, a reported
engagement). The two rows marked *live probe pending* are the ones added for the store reversal
(`update_bxgy_discount` moves a bundle discount to new members; `delete_inventory_transfer`
withdraws the draft transfer a restock opened) and are composed and unit-tested against the
recording fake, but their live probe is **pending**: unlike the seventeen before them, their input
shapes have not been exercised against `margvia-dev.myshopify.com` on API `2026-07` (`operations.py`
marks both *probe pending*). The probe is Task 9 of
`docs/superpowers/plans/2026-08-28-shopify-store-reversal.md`, and its findings replace this note
when it lands (section 8).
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
which no tool calls (section 4) — so `create_inventory_transfer` on the forward path and
`delete_inventory_transfer` on rollback are the only inventory mutations the agent actually issues.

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
| `update_product_status` | `set_product_active` | `set_product_status` (`ACTIVE` / `DRAFT`, never `ARCHIVED`). The status is the whole product's, so in real-store mode only a SKU whose product carries sibling variants is refused before any write with precondition `SINGLE_VARIANT_PRODUCT` — observed `{"sku", "sibling_skus"}`, message `'SKU-SHAMPOO' is one variant of a Shopify product that also carries ['SKU-SHAMPOO-XL']; Shopify has no per-variant availability, so changing its status would take them off sale too` ("put them on sale too" when activating). `ShopifyWriter.sibling_skus(sku)` resolves the link through any status, then every other link of the store with the same `product_gid`, sorted; `[]` when the SKU has no link A variant Shopify deleted keeps its link tombstoned by the sync (`variant_gone`) and counts neither as a sibling nor as an identity to write through, so a product that became single-variant can be paused again |
| `update_free_shipping_threshold` | `set_free_shipping_threshold` | `update_free_shipping_discount`, or `create_free_shipping_discount` the first time |
| `update_checkout_message` | `set_shop_metafield` | `set_shop_metafield` (`namespace: margvia`, `key: checkout_message` — a stock theme does not render it; see below) |
| `reorder_storefront` | `reorder_featured` | `set_collection_sort_manual` (if needed), `set_product_collections`, `reorder_collection_products` |
| `set_featured_product` | `reorder_featured` | same three |
| `create_campaign` | `upsert_campaign` | `upsert_marketing_activity` |
| `pause_campaign` | `upsert_campaign` | `upsert_marketing_activity` (status `PAUSED`) — an upsert by Margvia's campaign id, so a known edge: pausing a campaign created while the flag was off, which has no activity in Shopify, *creates* one already `PAUSED`, with budget `0.00` when the campaign's `offer.daily_budget` is absent |
| `request_restock` | `create_transfer` | `create_inventory_transfer` |
| `create_bundle` | `create_bundle_discount` | `create_bxgy_discount`, or `update_bxgy_discount` when a discount already carries the bundle's title (section 6) |
| `pause_bundle` | `set_discount_active` | `set_discount_inactive` |
| `replace_bundle_product` | `update_bundle_discount` | `update_bxgy_discount` (when the bundle carries a discount id) |

A Margvia bundle is an automatic buy-X-get-Y discount over the member products: buying every member
but the last earns a percentage off that last one. `create_bundle` and `replace_bundle_product`
both derive that percentage through `margvia_tools.bundle_pricing.bundle_depth` — the bundle price
against what the members cost bought separately, net of their standing markdowns, because that is
the price Shopify charges for them — clamped into `[0, MAX_DISCOUNT_PCT]`, so a bundle keeps the
same depth whether it was just created or just had a member swapped. Shopify concentrates the saving
on one member instead of spreading it, so the storefront advertises the bundle's depth rather than
reproducing its exact total. The buy side is looser still: `customerBuys` carries `quantity: 1`
over all-but-the-last members, which Shopify reads as *any one of them*, so a shopper earns the
get-side percentage with a single member in the cart rather than every member, and the live margin
on that offer can sit below the simulated bundle's — a documented approximation, since buy-X-get-Y
cannot express "one of each". A bundle priced at or above its members implies no percentage at all,
and then nothing is written to the store; `constraint_evaluation` records the skip. The created
discount's global id comes back on the receipt and is kept on the bundle document as
`external_discount_id`, which is how `pause_bundle`, `replace_bundle_product` and the rollback
projection address that discount later. Pausing deactivates it and never deletes it, so the same id
can be switched back on. A bundle carrying no id — one created before this existed, or priced too
high to imply a discount — pauses locally and completely, which is the correct outcome rather than a
failure.

`replace_bundle_product` writes through by the same rule. When the bundle carries a discount id the
tool moves the discount to the new members with `update_bundle_discount`, which resolves the links
of both member lists, computes the add/remove deltas for the buy side (every member but the last)
and the get side (the last member) separately — a swap keeps the substitute in the old member's
position, so it changes exactly one side — and sends only the side that changed, together with the
depth recomputed from the new members, so a
swap that changes the members' combined price keeps the advertised saving honest. The conflict-path
inverse is the same update in the other direction, at the previous depth. A bundle without a
discount id swaps locally and completely and records the skip under
`constraint_evaluation["store_discount"]`, the same rule `pause_bundle` follows.

`update_checkout_message` writes where a stock theme does not read. Shopify has no first-class
checkout-message field outside Plus scripts, so the copy lands on a shop metafield. Unless the
merchant's theme has been edited to render that metafield, the new copy is invisible to every
shopper while the tool reports `SUCCESS`, the verifier measures against Margvia's own document and
the Console tells the merchant the checkout message changed.

`ShopifyWriter.set_inventory` and `adjust_inventory` are likewise unreachable from any tool: no tool
calls them and no rollback projection emits them. So of the nineteen operations,
`set_inventory_quantity` and `adjust_inventory_quantity` are vocabulary the agent never issues
today — `create_inventory_transfer` and, on rollback, `delete_inventory_transfer` are the only
inventory mutations that actually reach the store. They stay because `INVERTIBLE_IN_STORE` names
them: a future tool that sets stock has its inverse ready. `report_marketing_engagement` is the one
remaining operation no writer method composes; `tests/test_shopify_map.py` names it explicitly so
the exception cannot quietly grow.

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
| any failure of the local commit — a version conflict, or anything else the write raises | `FAILED` / `VERSION_CONFLICT` for the version race, else the failure's own code | the store **was** changed; `commit` catches every exception, calls `undo_external` to reverse it where the tool named one, and re-raises the original error — the undo's own failure is logged, never what propagates, and lands on the row as `constraint_evaluation.shopify = {"store_keeps_the_change": true, "undo_failed": "..."}`: a `FAILED` row over a store that kept the change states the divergence, as the rollback path does |
| rollback: the store refuses a reversal (`userErrors`, scope, expired token), or a SKU the action changed no longer has an active `shopify_links` row | `FAILED` / `EXTERNAL_STORE_REJECTED` | nothing restored locally — the store is reverted first, and the local restore never ran; the merchant can act (grant a scope, resync the catalog) |
| rollback: an id the projection needs is absent (no discount gid, no transfer gid) | `SUCCESS`, the call skipped | the store never held that object; the receipt says why (`after_state["shopify"]["skipped"]`) and the local restore proceeds |
| rollback: the action reached the store, but the rollback runs with no store connection attached (the flag switched off since, or no writer attached) | `SUCCESS`, the store call skipped | Margvia's documents are restored; `after_state["shopify"]` is `{"reversed": [], "skipped": ["the action reached the connected store, but this rollback has no store connection; the store keeps the change"]}` — written only when the original row's receipt applied something (`constraint_evaluation.shopify.applied` truthy); a flag-off action rolled back flag-off still carries no `shopify` key |
| rollback: the local restore hits a version conflict after the store was reverted | `FAILED` / `VERSION_CONFLICT` | the store is re-projected from the documents as they stand, so store and document agree again; the row carries both receipts under `constraint_evaluation["shopify"]` — `reversed` and `reprojected` (`request_restock`, a legacy row whose tool has no `STORE_REVERSALS` entry, or a re-projection that itself failed, records the divergence instead; see "Rollback reverses the store first") |
| rollback: a legacy payload names a method outside `INVERTIBLE_IN_STORE` | `FAILED` / `PRECONDITION_FAILED` (`ROLLBACK_STORE_INVERSE`) | nothing touched |
| anything else | `FAILED` / `TOOL_EXECUTION_ERROR` | unspecified before the store write; after it, the store is undone where the tool names an undo (the local-commit row above); after the local commit landed nothing fails the call any more — the read-back of the committed document (`read_back`) answers from the write when the store does not answer, so a change applied everywhere is never filed `FAILED` |

The translation happens in `operations.execute` / `operations.fetch` — the two lines that touch the
connection — rather than in the executor's handler, because `margvia_tools` must never import
`margvia_platform.shopify` to name its error type: the transport is known only structurally, so its
failures are known only as "whatever it raised". That is the right answer for the merchant, because a
missing scope really is the store refusing Margvia. It has one honest cost: a **lost response** looks
identical to a refusal. If Shopify applied the mutation and the reply never arrived, the call fails
`EXTERNAL_STORE_REJECTED`, the local commit does not run, and Margvia's documents and the shop
disagree until the next write or catalog sync reconciles them. For the two `create` mutations a
lost reply once could leave a duplicate behind; the client no longer re-sends a request that may
have reached the store, and both creates look their title up before creating, so the next execution
reuses the discount instead of adding a second (section 6).

`EXTERNAL_STORE_REJECTED` is deliberately distinct from `PRECONDITION_FAILED`: the merchant can act
on it (grant a scope, resync the catalog), and it proves the store, not Margvia, refused. It carries
`constraint_evaluation = {"failed_check": "SHOPIFY_WRITE_REJECTED", "message": ...}`. A `userErrors`
entry is a rejected business change, not a transport failure — the store is unchanged and the same
input would be rejected the same way — so `operations.execute` raises `ShopifyWriteError` and the
tool fails rather than retrying. Failed attempts are still written to the ledger.

The `undo_external` window is small but real. `commit` runs the undo on **any** failure of the
local commit — a version conflict, or anything else the write raises — catching the exception,
undoing, and re-raising the original, and each tool names the reversal that fits it:
`update_product_price` and `update_product_discount` rewrite the previous price pair;
`update_product_status` puts the product back to the status it had;
`pause_campaign` re-activates the campaign, because a pause that never committed here must not leave
the merchant's campaign stopped; `create_campaign` **deletes** the activity it just created, rather
than leaving it spending budget behind a campaign that does not exist in Margvia;
`update_free_shipping_threshold` points the discount back at the previous subtotal, or — on a store
that carried no threshold — switches off the discount the receipt in hand names
(`set_discount_active(active=False)`), the same reversal the rollback projection makes for a
threshold restored to `None`; `set_featured_product` passes `None` when there was no previous hero
to return to; `create_bundle` deactivates the discount it just opened, `pause_bundle`
re-activates the one it just switched off and `replace_bundle_product` moves the discount back to
the previous members at the previous depth; `request_restock` passes none on this path — the
transfer it opened stands, and nothing in Margvia withdraws it: a conflicted action is `FAILED`,
never rolled back, so the reversal below that deletes a transfer never runs for it, and the
merchant closes the transfer in the admin. If the undo itself fails it is logged, not raised — the
original failure is the error worth reporting — and the row records that the store keeps the
change (`constraint_evaluation.shopify.undo_failed`).

Two honest caveats on this path. First, `undo_external=None` is not only `request_restock`: four
conditional cases pass it too, and in exactly those cases the change this call just made survives
the conflict — `set_featured_product` with no previous hero leaves the new lead in the frontpage
collection (the three bundle cases made no store write to begin with). The free-shipping case is
not among them; note only that the id it switches off is whichever discount the title lookup
returned — the one this call created, or one an earlier call updated when the store already carried
a `Margvia free shipping` discount Margvia recorded no threshold for — and deactivating it is right
either way, since the document the conflict leaves standing holds no threshold. Second, when the
undo succeeds the failure leaves **no trace of the store write on the audit row**. It propagates
out of the tool before its `ApplyOutput` is built, so the receipt `write_through` returned is
discarded and the row records only its own error — `{"failed_check": "RESOURCE_VERSION", ...}` for
a version conflict. An auditor reading the `actions` collection cannot tell from the row alone that
the store was written and reversed inside that call; only the shop's own history shows it. Only a
failed undo leaves a trace: `commit()` sets `shopify = {"store_keeps_the_change": true,
"undo_failed": "..."}` on the propagating error and the executor copies it onto the `FAILED` row's
`constraint_evaluation`. The rollback path does better on both counts, as the next section states.

### Rollback reverses the store first

`rollback_action` mirrors the forward path: the store is reverted **before** the local restore
touches Margvia's documents, so if the shop refuses the reversal, Margvia has not yet claimed the
decision was undone. What the store is asked to do is not read from the ledger as frozen arguments.
It is computed at rollback time, by one pure function, from the document the rollback is about to
produce — and the rule is one sentence:

> **After a rollback, the store equals the restored document, translated by the field map.**

`margvia_tools/shopify/reversal.py::project_store_state(tool, restored, current, external_ids,
catalog, now_iso)` is that function. It reads nothing: `ToolGateway._apply_rollback_tool` plans the
local restore first (`rollback_action.plan_restore` reads every document the payload names and
computes what each will become, without writing), hands the planned documents, the original ledger
row's external ids and one `products` query to the projection, executes the projected calls through
`_reverse_in_store`, and only then commits the restore (`commit_restore`, asserting the versions
`plan_restore` read). The receipts land on the rollback action's `after_state["shopify"]` as
`{"reversed": [...], "skipped": [...]}`.

Projection is defined **per document family**, not per tool, because several tools touch the same
document and the store must mirror *the document*, not the tool that last changed it: two tools
that change the same document reverse to the same store state. `STORE_REVERSALS` maps each of the
thirteen reversible tools to its family and the fields it changes, so a projection emits only the
store writes those fields imply.

| Family | Document | Projection of the restored document | Tools |
| --- | --- | --- | --- |
| `products` | `products/{id}` | `set_price(sku, list_price=price, discount_pct=discount_pct)` when the tool touched `price` or `discount_pct` (Shopify's pair is one write); `set_product_active(sku, active=active)` when it touched `active` | `update_product_price`, `update_product_discount`, `update_product_status` |
| `bundles` | `bundles/{id}` | `set_discount_active(discount_gid, active=(status == "active"))` when the tool touched `status`; `update_bundle_discount(discount_gid, skus_before=<current members>, skus_after=product_skus, discount_pct=<depth of product_skus>)` when it touched `product_skus`. No discount gid → no call | `create_bundle`, `pause_bundle`, `replace_bundle_product` |
| `storefront` | `stores/{store_id}.storefront` | `reorder_featured([sku of featured_ids…])` for `featured_ids`; `reorder_featured([sku of featured_product_id])` for `featured_product_id`, nothing when it is `None`; `set_free_shipping_threshold(threshold, starts_at=now)` for a non-`None` threshold, `set_discount_active(discount_gid, active=False)` when the restored threshold is `None` (the action created the discount); `set_shop_metafield("checkout_message", checkout_message or "")` | `reorder_storefront`, `set_featured_product`, `update_free_shipping_threshold`, `update_checkout_message` |
| `campaigns` | `campaigns/{id}` | `upsert_campaign(campaign_id, title=name, active=(status == "active"), daily_budget=offer.daily_budget)` | `create_campaign`, `pause_campaign` |
| `inventory` | `inventory/{sku}` | `delete_transfer(transfer_gid)` — the lot the restore removes is the transfer the action opened | `request_restock` |

Where identity comes from, in order: the document itself (`bundles.external_discount_id`), the
original action's ledger row (`constraint_evaluation.shopify.external_ids`: `discount`,
`transfer`), and `shopify_links` through the writer for SKU-addressed calls. A projection that needs
an id it cannot find emits nothing and says so in the receipt (`skipped: <reason>`) — the same
honest outcome the conditional writes report on the forward path, because the store never held
that object. Two cases the rule settles: a hero restored to `None` emits nothing (the membership of
the `frontpage` collection is not undone, as on the forward path), and a free-shipping threshold
restored to `None` deactivates the discount the action created instead of leaving it live.

One more skip is about the connection rather than an id. A rollback of an action that reached the
store, run while no store connection is attached — the flag switched off since the action, or no
writer attached to the gateway — restores Margvia's documents and writes
`after_state["shopify"] = {"reversed": [], "skipped": ["the action reached the connected store, but
this rollback has no store connection; the store keeps the change"]}` (`NO_STORE_CONNECTION_SKIPPED`
in the executor): the ledger states the divergence instead of claiming a reversal that did not
happen, and the merchant reads it there. The receipt appears only when the original row's receipt
actually applied something (`constraint_evaluation.shopify.applied` truthy); a flag-off action
rolled back flag-off still carries no `shopify` key, exactly as before.

Because the call is built from the restored document, a payload cannot go stale. Rolling back a
price change after a *later* action changed the discount sends `set_price` with the discount as it
stands now, while the local restore still touches `price` only: the two sides end on the same
effective price, which is exactly the drift the field map exists to prevent.

What a rollback may ask the store to do stays closed. Every method a projection can emit is a name
in `INVERTIBLE_IN_STORE` and a coroutine on `ShopifyWriter`, and `_reverse_in_store` refuses any
other name with a `ROLLBACK_STORE_INVERSE` precondition error rather than resolving an arbitrary
attribute. `tests/test_shopify_map.py` holds the three registries to each other: every tool the
catalog marks `reversible` has a `STORE_REVERSALS` entry (or is named in `NO_STORE_REVERSAL`, a set
that must stay empty — a name there is a documented decision, not a shortcut), every method a
projection can emit is invertible and exists on the writer, and the `bundles.product_skus` row
names an implemented, composed operation. The miss that guard closes is silent otherwise: a tool
without an entry would roll back in Margvia and leave the store changed.

**The conflict window is compensated, not merely named.** If the local commit hits a version
conflict — another actor touched the same document between the store reversal and the restore —
the store has already been reverted while the document keeps its pre-rollback state. The executor
re-reads the documents, runs `project_store_state` on the documents **as they stand**, executes
those calls, and re-raises the conflict. The ledger row is `FAILED / VERSION_CONFLICT` with
`constraint_evaluation.shopify = {"reversed": [...], "reprojected": [...]}`: the store and the
document agree again, and the row says exactly what happened twice. Three cases record a divergence
instead of a list. `request_restock`, whose reversal deleted a transfer that cannot be recreated
under its original identity, writes `reprojected: {"skipped": ...}`; so does a legacy row (below)
whose tool has no `STORE_REVERSALS` entry — its frozen inverses were replayed and there is no
projection to run the other way; a re-projection that itself fails is logged, not raised — the
conflict is the error worth reporting — and writes
`reprojected: {"error": "<ExceptionType>: ..."}`. In each, the reconciliation is the rollback's
redelivery: a `FAILED` row does not block the verifier's or the merchant's next request, and every
projected write is an absolute set the redelivery simply makes again — except the transfer delete,
which the store refuses a second time. There the redelivery reads the withdrawal off the failed
row's receipt, skips the delete, says so on its own receipt (`skipped: transfer … was already
withdrawn by rollback …`) and completes the local restore, so the divergence lasts exactly one
attempt. The catalog sync does not stand in for that: it re-reads the mirrored product fields from
Shopify but copies `inbound` from the local document.

**Legacy payloads.** Rows written before the projection existed carry `store_inverses` on their
`rollback_payload` — frozen `{method, kwargs}` pairs from the four tools that once recorded them.
No tool writes the field any more, and `_plan_store_reversal` reads it **only for a row whose tool
has no `STORE_REVERSALS` entry**, replayed newest change first under the same closed-set check;
since every reversible tool has an entry, a row of any catalog tool — the rows already on the
development store's ledger included — is projected like any other and its frozen list is ignored:
the projection wins whenever both exist. A legacy row whose tool has no `STORE_REVERSALS` entry and that loses the
restore's version race after its inverses were replayed records `reprojected: {"skipped": ...}`
rather than a list — there is no projection to run the other way. No tool in the catalog reaches
that branch today, since every reversible tool has an entry.

One thing that can block a rollback outright, for every SKU-addressed reversal but one: the writer
resolves the SKU through an **active** `shopify_links` row, and the catalog sync writes that row's
`active` from the product's Shopify status (`active = status == "ACTIVE"`), not from whether the
SKU is linked. Run a catalog sync while a product is off sale and its link is marked inactive; a
rollback that then has to price, feature or restock that SKU fails `EXTERNAL_STORE_REJECTED` on
`ShopifyIdentityError`. Store and documents are both left unchanged, so nothing is lost but the
reversal itself, and the catalog sync is the fix. The exception is the product's status itself:
`update_product_status` moves a product between exactly the two states that flip the link, so
`set_product_active` addresses the SKU through its newest link of any state (an active one first)
in both directions — publishing through the link the sync drafted, and drafting again on the
rollback of that publish, when no sync has run in between and the link is still inactive. What
blocks a status reversal is a SKU with no link at all. Likewise `inventoryTransferCreate` opens a
`DRAFT`; if the merchant has since marked the transfer in transit or received, Shopify refuses the
delete and the rollback fails `EXTERNAL_STORE_REJECTED` with the store's own words on the ledger —
the goods are moving, and the honest record is that the local lot cannot be cancelled either.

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
activity instead of opening a second. Both discount creates look their title up before creating.
The free-shipping discount is addressed by the stable title `Margvia free shipping`, found before
every write, so repeated threshold changes edit one discount instead of stacking competing ones on
the storefront; a bundle's discount is addressed by the title `Margvia bundle {bundle_id}`, and
`create_bundle_discount` reuses a discount that already carries it — brought to the requested
members and depth with `update_bundle_discount`, the receipt marked `reused` — instead of creating
a second. The lookup, `_find_automatic_discount`, matches the title across every automatic discount
type — `DiscountAutomatic` is a union in the Admin API, so `title` is read through one inline
fragment per concrete type (`DiscountAutomaticBxgy`, `DiscountAutomaticFreeShipping`,
`DiscountAutomaticBasic`, `DiscountAutomaticApp`) — and pages the `title:'...'` search until it is
exhausted rather than reading the first five nodes. An absolute inventory set states the quantity
it expects to find, so a replay against a shelf that has moved is rejected rather than applied.

**Retry only what cannot apply twice.** A transport failure is ambiguous: a lost reply looks the
same as a request that never arrived, and Shopify may already have applied the mutation. So
`ShopifyClient.graphql` re-POSTs a **mutation** only on `httpx.ConnectError`, `httpx.ConnectTimeout`
and `httpx.PoolTimeout` — the cases in which no byte provably left the client. Any other
`httpx.TransportError` (`ReadTimeout`, `RemoteProtocolError`, …) on a mutation raises
`ShopifyApiError` at once, saying it was not retried because the request may have reached the store.
A **read** (a document that does not open with `mutation`: the catalog sync's variant pages, the
discount lookups, the history import) is re-sent on any transport error, because a repeated query
changes nothing in the store and a slow page must not abort a sync. The bounded 429 / 5xx retry is
unchanged. `packages/platform/tests/test_shopify_client.py` pins every half.

With that, the three layers cover every mutation: the ledger key stops a redelivered plan step;
`@idempotent(key:)` covers the three inventory mutations; `remoteId` covers the campaign upsert;
absolute sets cover prices, status, the metafield and the collection order; and lookup-before-create
covers both discount creates, `discountAutomaticFreeShippingCreate` (the first threshold change in
a store) and `discountAutomaticBxgyCreate` (every `create_bundle`) — the two mutations that address
nothing existing and accept no `@idempotent` directive. A lost reply after a create still fails the
tool `EXTERNAL_STORE_REJECTED` (section 5), but the next execution finds the discount by title and
reuses it instead of adding a second one, so the store cannot end with two discounts where the
ledger records one.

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
| `POST /internal/history/import-shopify-orders?days=60` | reads the store's own paid orders from the Admin API (`created_at:>={since} financial_status:paid`, 50 per page, cursor-paginated) and records them the way the seed loader records history: the order, its `order.created` event and the causal fields are written to the store, inventory is never moved and nothing is published on the bus — the detectors read the collections, so importing sixty days of orders cannot open incidents mid-import. Returns `{orders, already_imported, skipped_unpaid, skipped_unlinked, skipped_malformed, line_items}` (`already_imported`: an order the log already held — a retry or a wider window replays it, the ingest deduplicates it, and `orders` states what the run added rather than what Shopify answered; `skipped_unlinked`: a line Margvia cannot attribute, including a SKU the synced catalog no longer holds; `skipped_malformed`: a node without id, `createdAt` or a positive quantity). A page with an invalid or repeated `endCursor` fails the import (`500`), as the catalog sync does; pages already read stay imported. `409` when real-store mode is off, `503` when no client is attached |
| `POST /internal/history/import` | ingests **stated** history — orders, sessions and checkouts supplied in the body; returns `{orders, sessions, checkouts, already_imported}` — an event the log already holds (the same batch posted twice) counts under `already_imported`, never as imported |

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
API version **2026-07**, except the two the store reversal added — `discountAutomaticBxgyUpdate` and
`inventoryTransferDelete` — whose live probe is pending (section 3). One fact that probe settles is
recorded here when it lands: whether `inventoryTransferDelete` accepts only `DRAFT` transfers on
`2026-07`; either answer is handled the same way (section 5). Three demands the documentation does
not lead with, each of which cost real time:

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
uv run pytest tests/test_shopify_map.py                        # map <-> operations <-> writer <-> rollback set <-> STORE_REVERSALS
uv run pytest packages/tool_gateway/tests/test_reversal.py     # the projection, per family, on plain documents
uv run pytest packages/tool_gateway/tests/test_store_reversal.py   # execute -> roll back, for every tool, against the recording fake
uv run python scripts/check.py                                 # every gate CI runs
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

`decision_reaches_the_store` is the scenario that carries this document's claim. **Today it drives
one tool**: `update_product_price`, through `/internal/actions/update_product_price` — the same
route the agent runtime uses — then reads the variant's price back **from Shopify**, not from
Margvia's documents, which would prove nothing; it then rolls the action back through
`/internal/actions/rollback` and reads Shopify again. Three checks: the gateway call succeeded,
Shopify holds the decided price, and the rollback reverted the store rather than just the model.
The scenario states its own limit: at `time_scale=1` an observation window is hours long, so the
verifier's `HARMFUL` path is not driven live; the rollback is requested through the same internal
route the verifier calls, and the unit tests of `verifier.decide_outcome` cover the other half.

**Pending** (Task 9 of `docs/superpowers/plans/2026-08-28-shopify-store-reversal.md`, alongside the
live probe of section 3): the scenario becomes a matrix over the thirteen write-through tools,
`replace_bundle_product` among them as its own round trip (swap → members read back → rollback →
members restored), each row reading its family's fact back the same way — the variant's price pair,
the product status, the discount's active state and members, the shop metafield's value, the
`frontpage` order, the marketing activity's status, and the absence of the transfer — with the same
three checks per row. Until it lands, the live round trip is certified for the tools the frozen
bundle names below, and the other eleven write-through tools are proven against the recording fake
only (`test_store_reversal.py`).

`CERTIFIED` is the runner's verdict when **every check in every scenario passed** — it is not a
score. Any failed check makes the verdict `FINDINGS` and the process exits 1; a run in which no
check executed at all is `NO_CHECKS`, never `CERTIFIED` (`--scenario` rejects an unregistered name
before anything runs, and `gauntlet.evidence` refuses to freeze such a report). The report is written
to `gauntlet/report/<timestamp>.json` with each scenario's stimulus labelled `REAL` (the Admin API
drove Shopify and Shopify emitted the webhooks), `SYNTHETIC` (signed forge deliveries, used where
Shopify has no API or a write scope is missing) or `OBSERVATION` (nothing was driven at all — the
scenario only reads what the agent did), so the verdict can never quietly rest on simulated input.

Two honesty notes on the evidence:

- The bundle that certifies the outbound path today is
  `gauntlet/evidence/20260828T040552Z-certified.json`: `CERTIFIED` at 22 of 22 checks across ten
  scenarios against `margvia-dev.myshopify.com`, including `decision_reaches_the_store` and
  `autonomous_change_lands_in_shopify`, both with a `REAL` stimulus. The earlier
  `20260828T035206Z-certified.json` records a `CERTIFIED` run of **eight** scenarios that predates
  those two and does not certify the outbound path; it is kept as the inbound record.
- The matrix is pending, so the live proof of the store round trip covers two tools, not
  thirteen: `decision_reaches_the_store` for `update_product_price` (price read back out of
  Shopify, before and after a rollback) and `autonomous_change_lands_in_shopify` for
  `request_restock` (a real `create_inventory_transfer` id on the executed action's ledger row). The
  re-certification that follows the live probe of the two new mutations and the matrix replaces
  that bundle, and its `CERTIFIED n/n` is the number this note carries from then on.
- Every write-through tool has unit coverage of the round trip against the recording Admin API fake:
  `test_store_reversal.py` executes each tool through the `shopify_gateway` fixture, rolls it back,
  and asserts the recorded store calls — variables, not just names — equal the projection of the
  restored document, including the drift case (a discount changed between a price change and its
  rollback), the created free-shipping discount switched off, the transfer deleted, the member swap
  reversed, the compensated conflict and its `request_restock` exception, a legacy `store_inverses`
  row, and flag-off with zero store calls. `test_tools_bundles.py` covers the bundle compositions,
  `test_shopify_writer.py` the two new writer methods and lookup-before-create. Every other tool test
  pins simulated mode (`ApplyInput.shopify is None`), which is what guarantees flag-off behaviour is
  unchanged. A fake proves the composition, never the store: the outbound path's live verification
  is the gauntlet.
