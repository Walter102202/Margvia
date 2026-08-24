# Shopify Real-Store Correctness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make PR #31's single-store, single-location Shopify ingress and catalog sync
convergent, truthful, complete, and safe to merge.

**Architecture:** Shopify is authoritative for real-store inventory. A focused
`ShopifyBridgeService` validates and projects typed Shopify facts into the existing
`EventService`; Shopify orders use a code-controlled no-inventory-delta seam, while absolute
inventory snapshots are monotonic by upstream time. Catalog reconciliation uses stable variant
identity, complete pagination, and preserves Margvia-owned fields.

**Tech Stack:** Python 3.13, FastAPI, Pydantic 2, httpx, Margvia `DocumentStore`, pytest,
Shopify Admin GraphQL API 2026-07.

**Spec:** `docs/superpowers/specs/2026-08-23-shopify-correctness-design.md`

## Global Constraints

- Work only on `fix/shopify-correctness`, based on PR #31 SHA
  `2108c4034da4a155b43f5f24131b7ddf56e68cc6`.
- Support exactly one configured Shopify development store and one configured location.
- Shopify order/cancellation paths never change `inventory.on_hand`.
- Shopify `inventory_levels/update` is an absolute, monotonic inventory snapshot.
- An order maps every line or applies nothing; only paid orders become realized revenue.
- Keep the Shopify-disabled import/route/simulation path unchanged.
- Do not add outbound writes, approval, remote rollback, partial refunds, or multi-location.
- Never print, commit, fixture, or include real credentials in commands or logs.
- Every behavior change follows red-green-refactor with one focused regression test per boundary.
- Run `uv run python scripts/check.py` before completion.

---

## File map

- `packages/platform/margvia_platform/settings.py`: enabled-mode configuration contract.
- `packages/platform/margvia_platform/shopify/client.py`: paginated variant query, bounded retry,
  lifecycle.
- `services/commerce_api/margvia_commerce/domain/shopify_sync.py`: snapshot fetch/validation,
  stable links, reconciliation.
- `services/commerce_api/margvia_commerce/domain/event_service.py`: internal no-inventory order
  seam and absolute inventory snapshot ingestion.
- `services/commerce_api/margvia_commerce/domain/shopify_bridge.py`: typed Shopify payloads,
  order projection/tombstones, all-or-nothing mapping.
- `services/commerce_api/margvia_commerce/routes/shopify_webhooks.py`: raw authentication and
  transport-to-bridge adapter.
- `services/commerce_api/margvia_commerce/app.py`: lifecycle-owned Shopify client/service.
- Existing platform/commerce test modules: focused contract coverage.
- Shopify docs, env example, and operational skill: truthful runbook.

---

### Task 1: Make enabled configuration and request authentication explicit

**Files:**
- Modify: `packages/platform/margvia_platform/settings.py`
- Modify: `packages/platform/tests/test_settings.py`
- Modify: `services/commerce_api/tests/test_shopify_bridge.py`

**Interfaces:**
- Produces: a `Settings` object where `shopify_enabled=True` guarantees non-empty
  `shopify_shop_domain`, `shopify_admin_token`, `shopify_webhook_secret`, and
  `shopify_location_id`.
- Removes: unused `shopify_write_enabled` and `approval_required` settings from this PR.

- [ ] **Step 1: Write failing settings tests**

Add a parametrized test asserting each required field causes `ValidationError` when missing,
plus an exact valid configuration test. Remove tests that claim unused write/approval flags work.

```python
@pytest.mark.parametrize(
    "missing",
    [
        "shopify_shop_domain",
        "shopify_admin_token",
        "shopify_webhook_secret",
        "shopify_location_id",
    ],
)
def test_shopify_enabled_requires_complete_connection(missing):
    values = {
        "shopify_enabled": True,
        "shopify_shop_domain": "demo.myshopify.com",
        "shopify_admin_token": "test-token",
        "shopify_webhook_secret": "test-secret",
        "shopify_location_id": "gid://shopify/Location/42",
    }
    values[missing] = None
    with pytest.raises(ValidationError, match=missing):
        Settings(_env_file=None, **values)
```

- [ ] **Step 2: Run settings tests and observe RED**

Run: `uv run pytest packages/platform/tests/test_settings.py -q`

Expected: missing-field cases do not raise, and removed-field expectations conflict.

- [ ] **Step 3: Implement the exact settings validator**

Replace the write-only validator with one enabled-mode validator:

```python
@model_validator(mode="after")
def _shopify_enabled_requires_connection(self) -> "Settings":
    if not self.shopify_enabled:
        return self
    required = (
        "shopify_shop_domain",
        "shopify_admin_token",
        "shopify_webhook_secret",
        "shopify_location_id",
    )
    missing = [name for name in required if not getattr(self, name)]
    if missing:
        raise ValueError(f"shopify_enabled requires {', '.join(missing)}")
    self.shopify_shop_domain = self.shopify_shop_domain.strip().lower()
    return self
```

Remove the two unused fields; do not introduce replacement flags.

- [ ] **Step 4: Run settings and flag-off import tests GREEN**

Run:

```powershell
uv run pytest packages/platform/tests/test_settings.py `
  packages/platform/tests/test_no_shopify_imports.py -q
```

- [ ] **Step 5: Commit**

```powershell
git add packages/platform/margvia_platform/settings.py `
  packages/platform/tests/test_settings.py
git commit -m "fix(shopify): require complete enabled configuration"
```

---

### Task 2: Replace the truncated client query and add bounded retry/lifecycle contracts

**Files:**
- Modify: `packages/platform/margvia_platform/shopify/client.py`
- Modify: `packages/platform/tests/test_shopify_client.py`
- Modify: `services/commerce_api/margvia_commerce/app.py`
- Modify: `services/commerce_api/tests/test_app.py`

**Interfaces:**
- Produces:
  `ShopifyClient.get_variants_page(cursor: str | None, location_id: str) -> dict[str, Any]`.
- `ShopifyClient(..., max_attempts: int = 3, sleep: AsyncSleep = asyncio.sleep)` supports
  deterministic retry tests.
- `create_app` owns one production client in lifespan and closes only clients it created.

- [ ] **Step 1: Write failing client query and retry tests**

Test that the GraphQL request:

- queries `productVariants(first: 100, after: $cursor)`;
- sends `$locationId`;
- requests `inventoryItem.inventoryLevel(locationId: $locationId).quantities(names: ["available"])`;
- returns `data["productVariants"]`;
- retries `429`/`503` up to three attempts and honors numeric `Retry-After` through injected
  `sleep`;
- does not retry `401` or GraphQL `errors`;
- never includes the token in raised messages.

```python
async def test_variants_page_is_paginated_and_location_specific():
    seen = {}
    client = make_client(handler_that_records_json(seen, variant_page()))
    page = await client.get_variants_page("cursor-1", "gid://shopify/Location/42")
    assert page["pageInfo"]["endCursor"] == "cursor-2"
    assert seen["variables"] == {
        "cursor": "cursor-1",
        "locationId": "gid://shopify/Location/42",
    }
    assert "productVariants(first: 100" in seen["query"]
    assert "inventoryLevel(locationId: $locationId)" in seen["query"]
```

- [ ] **Step 2: Run client tests RED**

Run: `uv run pytest packages/platform/tests/test_shopify_client.py -q`

- [ ] **Step 3: Implement paginated query and bounded retry**

Use this query shape:

```graphql
query VariantsPage($cursor: String, $locationId: ID!) {
  productVariants(first: 100, after: $cursor) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id sku price compareAtPrice
      product { id title status productType }
      inventoryItem {
        id unitCost { amount }
        inventoryLevel(locationId: $locationId) {
          quantities(names: ["available"]) { name quantity }
        }
      }
    }
  }
}
```

Loop in `graphql` only for status `429` and `>=500`, cap attempts, and parse `Retry-After` as a
non-negative float. Keep GraphQL/user errors permanent.

- [ ] **Step 4: Write failing app-lifespan client close test**

Inject a fake client factory or monkeypatch the lazy client constructor, enter
`app.router.lifespan_context(app)`, assert one client is installed on `app.state`, then assert
`aclose()` was called on exit. Verify a test-injected client is not replaced or unexpectedly
closed.

- [ ] **Step 5: Implement lifespan ownership and run focused tests GREEN**

Create the client only when Shopify is enabled; set an ownership marker and close only the owned
instance in `finally` after `yield`.

Run:

```powershell
uv run pytest packages/platform/tests/test_shopify_client.py `
  services/commerce_api/tests/test_app.py -q
```

- [ ] **Step 6: Commit**

```powershell
git add packages/platform/margvia_platform/shopify/client.py `
  packages/platform/tests/test_shopify_client.py `
  services/commerce_api/margvia_commerce/app.py `
  services/commerce_api/tests/test_app.py
git commit -m "fix(shopify): paginate variants and own client lifecycle"
```

---

### Task 3: Reconcile catalog through stable variant links

**Files:**
- Modify: `services/commerce_api/margvia_commerce/domain/shopify_sync.py`
- Modify: `services/commerce_api/tests/test_shopify_bridge.py`
- Create: `services/commerce_api/tests/test_shopify_sync.py`

**Interfaces:**
- `ShopifyCatalogSync.sync(client) -> dict[str, int]` fetches every variant page before writes.
- `link_for_variant(variant_id: str) -> dict | None` and
  `link_for_inventory_item(inventory_item_id: str) -> dict | None` return only active links.
- Link doc id: `variant_<gid-tail>`; link fields include `sku`, `external_sku`, `variant_gid`,
  `product_gid`, `inventory_item_gid`, `location_gid`, and `active`.

- [ ] **Step 1: Add RED pagination/no-partial-write tests**

Use a fake client with two pages totaling 101 variants. Assert all links/products/inventory docs
exist. A second fake raises on page two; assert all three collections remain empty.

```python
async def test_fetches_every_variant_before_writing(platform):
    client = FakePagedClient([page(first_100, True), page(last_one, False)])
    result = await ShopifyCatalogSync(platform).sync(client)
    assert result["variants"] == 101
    assert len(await platform.store.query("shopify_links")) == 101
```

- [ ] **Step 2: Add RED preservation/rename/delete/synthetic-SKU tests**

Cover:

- resync keeps existing `reserved`, `safety_stock`, `inbound`, `stocked_at`;
- a variant's external SKU rename leaves one active link and migrates local fields;
- absent upstream variant marks product inactive, link inactive, and inventory `on_hand=0`;
- blank and duplicate external SKUs receive deterministic `SHOPIFY-<variant-tail>` keys;
- configured location quantity is used.

- [ ] **Step 3: Run sync tests RED**

Run: `uv run pytest services/commerce_api/tests/test_shopify_sync.py -q`

- [ ] **Step 4: Implement fetch/validate/apply reconciliation**

Introduce private helpers with explicit responsibilities:

```python
async def _fetch_snapshot(self, client: Any) -> list[dict[str, Any]]: ...
def _normalize_variants(self, nodes: list[dict[str, Any]]) -> list[CatalogVariant]: ...
async def _apply_snapshot(self, variants: list[CatalogVariant]) -> dict[str, int]: ...
```

Use a frozen dataclass `CatalogVariant` so validation completes before any store mutation. Query
existing links by `store_id`, choose internal SKUs after duplicate detection, preserve local
fields from the old SKU document, and patch old artifacts inactive rather than requiring a new
delete operation on the store port.

- [ ] **Step 5: Run sync and existing bridge tests GREEN**

Run:

```powershell
uv run pytest services/commerce_api/tests/test_shopify_sync.py `
  services/commerce_api/tests/test_shopify_bridge.py -q
```

- [ ] **Step 6: Commit**

```powershell
git add services/commerce_api/margvia_commerce/domain/shopify_sync.py `
  services/commerce_api/tests/test_shopify_sync.py `
  services/commerce_api/tests/test_shopify_bridge.py
git commit -m "fix(shopify): reconcile catalog by stable variant identity"
```

---

### Task 4: Add code-controlled Shopify order and absolute inventory seams

**Files:**
- Modify: `services/commerce_api/margvia_commerce/domain/event_service.py`
- Modify: `services/commerce_api/tests/test_commerce_events.py`

**Interfaces:**
- `EventService.ingest_order(body: OrderIn, *, adjust_inventory: bool = True) -> dict`.
- `InventorySnapshotIn(EventEnvelopeIn)` fields:
  `sku: str`, `on_hand: int >= 0`, `source_updated_at: datetime`, `location_id: str`.
- `EventService.ingest_inventory_snapshot(body: InventorySnapshotIn) -> dict` returns
  `applied`, `before`, `after`, `event_id`, and `deduplicated`.

- [ ] **Step 1: Write RED no-inventory order tests**

Create/cancel the same order once with the default and once with `adjust_inventory=False`.
Assert storefront semantics still decrement/restore, while the Shopify seam leaves inventory
unchanged and still emits order events.

- [ ] **Step 2: Write RED absolute/monotonic snapshot tests**

Start at 40, apply snapshot 38 at `12:00`, then snapshot 39 at `11:59`; assert final 38 and only
one event. Apply 38 again with a new delivery; assert no extra event.

- [ ] **Step 3: Run event tests RED**

Run the exact new test nodes with `uv run pytest ... -q` and confirm the missing keyword/model
failures.

- [ ] **Step 4: Implement minimal seams**

Thread `adjust_inventory` into `_create_order` and `_cancel_order`; guard only their
`_shift_on_hand` loops. Implement snapshot comparison and patch through
`DocumentStore.run_transaction`, then emit the existing `inventory.adjusted` event only when
the transaction reports a real change.

- [ ] **Step 5: Run event tests GREEN and commit**

```powershell
uv run pytest services/commerce_api/tests/test_commerce_events.py -q
git add services/commerce_api/margvia_commerce/domain/event_service.py `
  services/commerce_api/tests/test_commerce_events.py
git commit -m "fix(commerce): add authoritative inventory snapshot seam"
```

---

### Task 5: Project typed Shopify webhooks through `ShopifyBridgeService`

**Files:**
- Create: `services/commerce_api/margvia_commerce/domain/shopify_bridge.py`
- Modify: `services/commerce_api/margvia_commerce/routes/shopify_webhooks.py`
- Modify: `services/commerce_api/margvia_commerce/app.py`
- Modify: `services/commerce_api/tests/test_shopify_bridge.py`

**Interfaces:**
- Topic payload models use `ConfigDict(extra="ignore")` for Shopify's full resource payload.
- `ShopifyWebhookContext(topic, webhook_id, shop_domain)` carries authenticated headers.
- `ShopifyBridgeService.handle(context, payload) -> dict[str, Any]` dispatches typed topics.
- Collection `shopify_order_states`, keyed `ord_shop_<id>`.

- [ ] **Step 1: Replace synthetic checkout fixture with official-shape RED test**

Use `{"token": "checkout-token", "total_price": "50.00"}` and assert 200/applied plus stored
`chk_shop_checkout-token`.

- [ ] **Step 2: Add RED authentication/location tests**

After valid HMAC, wrong `X-Shopify-Shop-Domain` returns 403. A different location returns
200/applied false and leaves inventory unchanged.

- [ ] **Step 3: Add RED order truthfulness and all-or-nothing tests**

Cover pending create, `orders/paid`, paid create plus paid redelivery, variant-id mapping with
blank SKU, and one unmappable line rejecting the whole order.

- [ ] **Step 4: Add RED event-order permutation tests**

Run fresh app/store instances for each ordering:

```python
@pytest.mark.parametrize(
    "topics",
    [
        ("inventory_levels/update", "orders/create"),
        ("orders/create", "inventory_levels/update"),
    ],
)
async def test_order_inventory_permutations_converge(topics, ...): ...
```

Also cover cancellation-before-create versus create-before-cancellation. Assert same terminal
order status/revenue and inventory.

- [ ] **Step 5: Run bridge tests RED**

Run: `uv run pytest services/commerce_api/tests/test_shopify_bridge.py -q`

- [ ] **Step 6: Implement typed models and bridge service**

Define:

```python
class ShopifyLineItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int | str
    variant_id: int | None = None
    sku: str | None = None
    quantity: int = Field(ge=1)
    price: float = Field(ge=0)
    total_discount: float = Field(default=0, ge=0)

class ShopifyOrderPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int
    financial_status: str | None = None
    updated_at: datetime | None = None
    line_items: list[ShopifyLineItem] = Field(default_factory=list)
```

Add equivalent checkout and inventory models. Persist order projection/tombstone state before
local cancellation. Resolve every line before calling `EventService`. Pass
`adjust_inventory=False` for Shopify create/cancel.

- [ ] **Step 7: Reduce route to authentication/validation/dispatch**

Verify HMAC first, then exact normalized domain. Select the payload model from an allowlist,
return stable 200 failures for deterministic invalid business payloads, and allow transient
unexpected failures to remain 5xx. Add `orders/paid` dispatch.

- [ ] **Step 8: Run bridge/event/security tests GREEN and commit**

```powershell
uv run pytest services/commerce_api/tests/test_shopify_bridge.py `
  services/commerce_api/tests/test_commerce_events.py `
  packages/platform/tests/test_security.py -q
git add services/commerce_api/margvia_commerce/domain/shopify_bridge.py `
  services/commerce_api/margvia_commerce/routes/shopify_webhooks.py `
  services/commerce_api/margvia_commerce/app.py `
  services/commerce_api/tests/test_shopify_bridge.py
git commit -m "fix(commerce): make Shopify webhook projection convergent"
```

---

### Task 6: Make documentation truthful and verify the whole repository

**Files:**
- Modify: `.env.example`
- Modify: `docs/shopify-connection.md`
- Modify: `docs/reference.md`
- Modify: `.claude/skills/shopify-real-store/SKILL.md`
- Modify: `docs/superpowers/specs/2026-08-23-shopify-correctness-design.md` only if an
  implementation discovery changes an approved interface.

**Interfaces:**
- The runbook claims only inbound events, one location, paid revenue, and manual sync.
- Approval/outbound writes/remote rollback remain explicitly follow-up work.

- [ ] **Step 1: Update configuration and subscriptions**

Remove unused write/approval variables, make location required, and add `orders/paid` to the
subscription list. Use empty example values only.

- [ ] **Step 2: Correct current-state and demo claims**

Describe the real demonstrated inbound path without claiming an approval gate or Admin write
mirror. State the partial-refund/order-edit and single-location limits.

- [ ] **Step 3: Run focused and static verification**

```powershell
uv run ruff check packages/platform/margvia_platform/settings.py `
  packages/platform/margvia_platform/shopify/client.py `
  services/commerce_api/margvia_commerce
uv run pytest packages/platform/tests/test_settings.py `
  packages/platform/tests/test_shopify_client.py `
  services/commerce_api/tests/test_shopify_sync.py `
  services/commerce_api/tests/test_shopify_bridge.py `
  services/commerce_api/tests/test_commerce_events.py -q
git diff --check
```

- [ ] **Step 4: Run the repository Definition of Done**

Run: `uv run python scripts/check.py`

Expected: Ruff, 100% Python tests/evals, web lint, web tests, and web build all pass.

- [ ] **Step 5: Run a secret-safe live smoke**

Read credentials only from the ignored `.env`; do not print environment or curl headers.
Exercise catalog sync, one paid order, redelivery, cancellation, inventory convergence, and a
locally computed tampered-signature rejection. Record only non-secret status/count assertions.

- [ ] **Step 6: Commit docs and verification evidence**

```powershell
git add .env.example docs/reference.md docs/shopify-connection.md `
  .claude/skills/shopify-real-store/SKILL.md
git commit -m "docs(shopify): align real-store claims and runbook"
```

- [ ] **Step 7: Final branch audit**

```powershell
git status --short --branch
git log --oneline origin/feat/shopify-groundwork..HEAD
git diff --stat origin/feat/shopify-groundwork...HEAD
```

Confirm no `.env`, token, secret, generated eval report, or unrelated user file is staged.
