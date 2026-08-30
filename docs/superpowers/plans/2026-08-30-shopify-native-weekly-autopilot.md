# Shopify-native Weekly Autopilot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the existing `weekly_autopilot` run against the configured Shopify development
store: real catalog, paid orders, inventory changes, agent writes and rollback, with only history,
session/checkout telemetry and time acceleration labelled as demo data.

**Architecture:** Preserve the existing flag-off Scenario Engine. When both Shopify and the new
demo-harness flag are enabled, prepare a non-destructive connected run, bind scenario roles to
synchronized products, drive orders/inventory through Shopify Admin API, and wait for Shopify
webhooks. The existing run-window reads remain the observer; provenance is added to the read model
and UI rather than by relabelling upstream events.

**Tech Stack:** Python 3.13, FastAPI, Pydantic, httpx, Shopify Admin GraphQL 2026-07,
Firestore/in-memory `DocumentStore`, Next.js 16, React 19, TypeScript, Vitest, pytest.

**Spec:** `docs/superpowers/specs/2026-08-30-shopify-native-weekly-autopilot-design.md`

## Global Constraints

- `MARGVIA_SHOPIFY_ENABLED=false` must remain byte-for-byte compatible at public behavior level.
- `MARGVIA_SHOPIFY_DEMO_HARNESS_ENABLED` defaults to `false` and requires Shopify enabled.
- Shopify remains authoritative for current products, paid orders and inventory.
- The harness may never write an order or inventory document directly in connected mode.
- A missing Shopify webhook fails the step; no fallback event may be forged.
- Historical imports never publish to the bus or adjust current inventory.
- Only sessions/checkouts may enter through the connected demo-telemetry adapter.
- Persisted provenance is one of `SHOPIFY_REAL`, `SHOPIFY_REAL_HISTORY`, `DEMO_BACKFILL`,
  `DEMO_TELEMETRY` or `DEMO_TIME`.
- All product bindings are deterministic and use active `shopify_links`; no SKU guessing.
- The model proposes; deterministic code controls role binding, Shopify stimuli and execution.
- Keep new tests minimal and boundary-focused; run the complete repository Definition of Done once.
- Before changing `apps/web`, read `apps/web/AGENTS.md` and the relevant bundled Next.js docs.

---

## File map

### New files

- `packages/platform/margvia_platform/shopify/demo.py` — bounded Admin API operations used only by
  the connected demo: paid test order, available-quantity read/set, granted scopes.
- `packages/platform/tests/test_shopify_demo.py` — exact GraphQL variables, concurrency and error
  translation for the demo Admin adapter.
- `services/commerce_api/margvia_commerce/domain/shopify_demo.py` — provenance constants, product
  role binding, deterministic history generation, preflight and Shopify-webhook waits.
- `services/commerce_api/tests/test_shopify_demo.py` — role/backfill/preflight unit and integration
  boundaries.
- `scenarios/weekly_autopilot/shopify.scenario.json` — reduced connected timeline using roles and
  explicit `shopify` / `demo_telemetry` sources; no campaign metrics.
- `apps/web/src/components/lab/ProvenanceChip.tsx` — one presentation component for live/history/
  telemetry origin.
- `apps/web/src/components/lab/ProvenanceChip.test.tsx` — label and accessibility contract.

### Modified files

- `packages/platform/margvia_platform/settings.py` — harness flag and validation.
- `services/commerce_api/margvia_commerce/app.py` — attach demo Admin adapter during lifespan.
- `services/commerce_api/margvia_commerce/domain/scenario_engine.py` — select connected definition,
  non-destructive preparation, dynamic payload resolution, source-specific stimulus dispatch and
  webhook observation.
- `services/commerce_api/margvia_commerce/domain/shopify_bridge.py` — preserve Shopify upstream time
  while stamping active demo business time and run identity.
- `services/commerce_api/margvia_commerce/domain/causal_feed_service.py` — include typed provenance
  on triggers/read model.
- `services/commerce_api/margvia_commerce/routes/scenario.py` — permit connected weekly controls only
  when the demo-harness capability is enabled.
- `services/commerce_api/tests/test_scenario_engine.py` — connected reset/run boundaries.
- `services/commerce_api/tests/test_shopify_bridge.py` — active-run business-time projection.
- `services/commerce_api/tests/test_causal_feed.py` — provenance on Shopify and demo events.
- `apps/web/src/lib/types.ts` — connected-run mode and provenance wire types.
- `apps/web/src/lib/causal-feed.ts` — provenance field on feed triggers.
- `apps/web/src/components/lab/CausalFeed.tsx` — render provenance chips.
- `apps/web/src/components/lab/ScenarioCard.tsx` — connected preparation wording; no destructive
  reset claim.
- `apps/web/src/lib/api.ts` — preparation step wording for connected bootstrap.
- `infra/terraform/variables.tf`, `infra/terraform/run.tf`, `infra/terraform/iam.tf` — flag and
  Shopify Secret Manager refs on commerce-api only.
- `docs/shopify-connection.md`, `docs/demo-script.md`, `README.md`, `.env.example` — runbook and
  honest demo story.

---

### Task 1: Capability flag and timeline source contract

**Files:**
- Modify: `packages/platform/margvia_platform/settings.py`
- Modify: `services/commerce_api/margvia_commerce/domain/scenario_engine.py`
- Modify: `packages/platform/tests/test_settings.py`
- Modify: `tests/test_scenarios.py`

**Interfaces:**
- Produces: `Settings.shopify_demo_harness_enabled: bool`
- Produces: `TimelineSource = Literal["local", "shopify", "demo_telemetry"]`
- Produces: `TimelineEntry.source: TimelineSource`
- Produces: `ScenarioDefinition.connected: bool`

- [ ] **Step 1: Write failing settings tests**

```python
def test_shopify_demo_harness_defaults_off():
    assert Settings().shopify_demo_harness_enabled is False


def test_shopify_demo_harness_requires_shopify():
    with pytest.raises(ValueError, match="shopify_demo_harness_enabled requires shopify_enabled"):
        Settings(shopify_demo_harness_enabled=True)
```

- [ ] **Step 2: Write failing scenario-schema tests**

```python
def test_connected_timeline_accepts_only_closed_sources():
    entry = TimelineEntry(kind="event", endpoint="/v1/sessions", source="demo_telemetry")
    assert entry.source == "demo_telemetry"
    with pytest.raises(ValidationError):
        TimelineEntry(kind="event", endpoint="/v1/sessions", source="unknown")


def test_demo_telemetry_cannot_carry_order_or_inventory():
    with pytest.raises(ValidationError, match="demo_telemetry supports sessions and checkouts"):
        ScenarioDefinition.model_validate(
            {
                "scenario_id": "bad",
                "title": "bad",
                "connected": True,
                "timeline": [
                    {
                        "kind": "event",
                        "source": "demo_telemetry",
                        "endpoint": "/v1/orders",
                    }
                ],
            }
        )
```

- [ ] **Step 3: Run the tests and confirm the new fields are absent**

Run:

```powershell
uv run pytest packages/platform/tests/test_settings.py tests/test_scenarios.py -q
```

Expected: failures naming `shopify_demo_harness_enabled`, `source` or `connected`.

- [ ] **Step 4: Add the setting and validator**

```python
shopify_demo_harness_enabled: bool = False

@model_validator(mode="after")
def _demo_harness_requires_shopify(self) -> "Settings":
    if self.shopify_demo_harness_enabled and not self.shopify_enabled:
        raise ValueError("shopify_demo_harness_enabled requires shopify_enabled")
    return self
```

- [ ] **Step 5: Add the timeline source and connected validation**

```python
TimelineSource = Literal["local", "shopify", "demo_telemetry"]

class TimelineEntry(BaseModel):
    ...
    source: TimelineSource = "local"

class ScenarioDefinition(BaseModel):
    ...
    connected: bool = False

    @model_validator(mode="after")
    def validate_connected_sources(self) -> "ScenarioDefinition":
        for entry in self.timeline:
            if entry.source == "demo_telemetry" and entry.endpoint not in {
                "/v1/sessions", "/v1/checkouts"
            }:
                raise ValueError("demo_telemetry supports sessions and checkouts only")
            if entry.source != "local" and not self.connected:
                raise ValueError("non-local timeline source requires connected=true")
        return self
```

- [ ] **Step 6: Run focused tests**

Run: `uv run pytest packages/platform/tests/test_settings.py tests/test_scenarios.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add packages/platform/margvia_platform/settings.py services/commerce_api/margvia_commerce/domain/scenario_engine.py packages/platform/tests/test_settings.py tests/test_scenarios.py
git commit -m "feat(shopify): define connected demo capability"
```

---

### Task 2: Bounded Shopify demo Admin adapter

**Files:**
- Create: `packages/platform/margvia_platform/shopify/demo.py`
- Create: `packages/platform/tests/test_shopify_demo.py`
- Modify: `packages/platform/margvia_platform/shopify/__init__.py`

**Interfaces:**
- Consumes: an object implementing `async graphql(query: str, variables: dict | None) -> dict`
- Produces: `DemoOrderLine(variant_gid: str, quantity: int, unit_price: Decimal)`
- Produces: `ShopifyDemoAdmin.granted_scopes() -> set[str]`
- Produces: `ShopifyDemoAdmin.create_paid_order(lines, currency="USD") -> str`
- Produces: `ShopifyDemoAdmin.get_available(inventory_item_gid) -> int`
- Produces: `ShopifyDemoAdmin.set_available(inventory_item_gid, quantity, idempotency_key) -> int`

- [ ] **Step 1: Write recording-client tests for exact GraphQL operations**

```python
@pytest.mark.asyncio
async def test_create_paid_order_uses_shopify_as_order_authority():
    api = RecordingGraphQL(order_gid="gid://shopify/Order/91")
    admin = ShopifyDemoAdmin(api, location_gid="gid://shopify/Location/7")
    order_gid = await admin.create_paid_order(
        [DemoOrderLine("gid://shopify/ProductVariant/4", 2, Decimal("16.50"))]
    )
    assert order_gid == "gid://shopify/Order/91"
    variables = api.only("orderCreate")
    assert variables["options"]["inventoryBehaviour"] == "DECREMENT_OBEYING_POLICY"
    assert variables["order"]["lineItems"] == [
        {"variantId": "gid://shopify/ProductVariant/4", "quantity": 2}
    ]


@pytest.mark.asyncio
async def test_set_available_compares_the_quantity_and_is_idempotent():
    api = RecordingGraphQL(available=40)
    admin = ShopifyDemoAdmin(api, location_gid="gid://shopify/Location/7")
    before = await admin.set_available(
        "gid://shopify/InventoryItem/3", 12, idempotency_key="scn:4"
    )
    assert before == 40
    variables = api.only("inventorySetQuantities")
    assert variables["key"] == "scn:4"
    assert variables["input"]["quantities"][0]["changeFromQuantity"] == 40
```

- [ ] **Step 2: Run tests and confirm import failure**

Run: `uv run pytest packages/platform/tests/test_shopify_demo.py -q`

Expected: FAIL because `margvia_platform.shopify.demo` does not exist.

- [ ] **Step 3: Implement the closed adapter**

```python
@dataclass(frozen=True, slots=True)
class DemoOrderLine:
    variant_gid: str
    quantity: int
    unit_price: Decimal


class ShopifyDemoAdmin:
    def __init__(self, api: ShopifyGraphQL, *, location_gid: str) -> None: ...
    async def granted_scopes(self) -> set[str]: ...
    async def create_paid_order(
        self, lines: Sequence[DemoOrderLine], *, currency: str = "USD"
    ) -> str: ...
    async def get_available(self, inventory_item_gid: str) -> int: ...
    async def set_available(
        self, inventory_item_gid: str, quantity: int, *, idempotency_key: str
    ) -> int: ...
```

Use the exact `orderCreate` and `inventorySetQuantities @idempotent` shapes already certified in
`gauntlet/_api.py`; translate GraphQL `userErrors` to `ShopifyApiError` without retrying an
ambiguous mutation response.

- [ ] **Step 4: Run adapter and existing Shopify client tests**

Run:

```powershell
uv run pytest packages/platform/tests/test_shopify_demo.py packages/platform/tests/test_shopify_client.py -q
```

Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add packages/platform/margvia_platform/shopify packages/platform/tests/test_shopify_demo.py
git commit -m "feat(shopify): add bounded demo store stimuli"
```

---

### Task 3: Deterministic Shopify role binding and demo backfill

**Files:**
- Create: `services/commerce_api/margvia_commerce/domain/shopify_demo.py`
- Create: `services/commerce_api/tests/test_shopify_demo.py`
- Modify: `services/commerce_api/margvia_commerce/domain/history_import.py`

**Interfaces:**
- Produces: `Provenance` string constants and `provenance_for_event(event) -> str`
- Produces: `ShopifyDemoRoles` with five product/SKU/link bindings
- Produces: `bind_shopify_roles(platform) -> ShopifyDemoRoles`
- Produces: `build_demo_backfill(platform, roles, anchor) -> DemoBackfill`
- Produces: `ingest_demo_backfill(events, backfill) -> dict[str, int]`

- [ ] **Step 1: Write failing deterministic binding tests**

```python
@pytest.mark.asyncio
async def test_role_binding_uses_only_active_linked_products_and_is_deterministic(platform):
    await seed_connected_products(platform)
    first = await bind_shopify_roles(platform)
    second = await bind_shopify_roles(platform)
    assert first == second
    assert len({binding.sku for binding in first.model_dump().values()}) == 5
    assert first.inventory_risk_product.sku == "RS-A"


@pytest.mark.asyncio
async def test_missing_role_fails_before_store_mutation(platform):
    await seed_connected_products(platform, count=3)
    with pytest.raises(ShopifyDemoPreflightError, match="bundle_product_b"):
        await bind_shopify_roles(platform)
```

- [ ] **Step 2: Write failing backfill boundary test**

```python
@pytest.mark.asyncio
async def test_backfill_uses_bound_skus_and_never_moves_inventory(platform, events):
    roles = await bind_shopify_roles(platform)
    before = await inventory_quantities(platform)
    batch = await build_demo_backfill(platform, roles, anchor=platform.clock.now())
    counts = await ingest_demo_backfill(events, batch)
    assert counts["orders"] > 0 and counts["sessions"] > 0
    assert await inventory_quantities(platform) == before
    stored = await platform.store.query("events")
    assert {e["source"] for e in stored if e["event_id"].startswith("evt_demo_")} == {
        "demo_backfill"
    }
    assert not platform.bus.published
```

- [ ] **Step 3: Run tests and confirm missing symbols**

Run: `uv run pytest services/commerce_api/tests/test_shopify_demo.py -q`

Expected: FAIL on missing role/backfill interfaces.

- [ ] **Step 4: Implement models and binder**

```python
class ShopifyProductBinding(BaseModel):
    product_id: str
    sku: str
    product_gid: str
    variant_gid: str
    inventory_item_gid: str
    price: float
    unit_cost: float
    on_hand: int


class ShopifyDemoRoles(BaseModel):
    inventory_risk_product: ShopifyProductBinding
    overstock_pricing_product: ShopifyProductBinding
    bundle_product_a: ShopifyProductBinding
    bundle_product_b: ShopifyProductBinding
    conversion_surface_product: ShopifyProductBinding
```

Join `products`, `inventory` and active `shopify_links` by `product_id`/SKU, sort by SKU, require
positive price/cost and tracked inventory, and select distinct bindings in role order.

- [ ] **Step 5: Implement deterministic history generation**

Generate thirty days with `random.Random(20260830)`, current product economics, stable IDs and
business timestamps ending the day before `anchor`. Keep the bundle pair one co-purchase below the
existing detector threshold. Feed the generated `OrderIn`, `SessionIn` and `CheckoutIn` values to
`HistoryBatchImport.ingest`; use `adjust_inventory=False`, `publish=False` through that existing
service.

- [ ] **Step 6: Run focused history and Shopify demo tests**

Run:

```powershell
uv run pytest services/commerce_api/tests/test_shopify_demo.py services/commerce_api/tests/test_history.py -q
```

Expected: PASS.

- [ ] **Step 7: Commit**

```powershell
git add services/commerce_api/margvia_commerce/domain/shopify_demo.py services/commerce_api/margvia_commerce/domain/history_import.py services/commerce_api/tests/test_shopify_demo.py
git commit -m "feat(shopify): prepare real catalog demo history"
```

---

### Task 4: Connected scenario definition and non-destructive preparation

**Files:**
- Create: `scenarios/weekly_autopilot/shopify.scenario.json`
- Modify: `services/commerce_api/margvia_commerce/domain/scenario_engine.py`
- Modify: `services/commerce_api/margvia_commerce/app.py`
- Modify: `services/commerce_api/tests/test_scenario_engine.py`

**Interfaces:**
- Consumes: `ShopifyDemoAdmin`, `ShopifyDemoRoles`, `DemoBackfill`
- Produces: `ScenarioEngine.attach_shopify_demo(admin: ShopifyDemoAdmin) -> None`
- Produces connected run fields: `mode="shopify_observer"`, `product_roles`, `provenance_counts`
- Produces: connected `reset()` that never calls `DocumentStore.clear()`

- [ ] **Step 1: Write failing definition-selection test**

```python
def test_shopify_week_selects_connected_definition(shopify_engine):
    definition = shopify_engine.load_scenario("weekly_autopilot")
    assert definition.connected is True
    assert {entry.source for entry in definition.timeline} >= {"shopify", "demo_telemetry"}
    assert all("cmp_active_skin_ritual" not in str(entry.payload) for entry in definition.timeline)
```

- [ ] **Step 2: Write failing non-destructive reset test**

```python
@pytest.mark.asyncio
async def test_connected_prepare_preserves_shopify_documents(shopify_client, shopify_app, platform):
    await platform.store.put("products", "keep", connected_product("keep"))
    response = await shopify_client.post("/v1/scenarios/weekly_autopilot/reset")
    assert response.status_code == 200
    run = response.json()
    assert run["mode"] == "shopify_observer"
    assert await platform.store.get("products", "keep") is not None
    assert run["product_roles"]["inventory_risk_product"]["sku"]
```

- [ ] **Step 3: Run tests and confirm the current 409/clear behavior**

Run:

```powershell
uv run pytest services/commerce_api/tests/test_scenario_engine.py -k "shopify or connected" -q
```

Expected: connected reset returns `SHOPIFY_AUTHORITATIVE_MODE` or clears/omits new fields.

- [ ] **Step 4: Add connected definition selection**

In `load_scenario`, choose `shopify.scenario.json` only when Shopify and the harness are enabled;
otherwise retain `scenario.json`. List summaries through the same selection so the UI receives the
connected entry count and copy.

- [ ] **Step 5: Extract one run-document constructor**

Create `_new_run_doc(definition, *, seed_counts, mode, product_roles=None)` from the current reset
body. Simulated reset calls it after `clear()`/full seed. Connected reset calls it after:

1. `load_seed(configuration_only=True)`;
2. catalog sync through the attached Shopify client;
3. real Shopify order-history import;
4. deterministic demo backfill when the real import is insufficient;
5. second catalog sync; and
6. role binding.

Do not clear the store. Cancel/replace any prior scenario task and return the same `wiped_goal`
shape after cancelling the current demo goal through its normal lifecycle service or an extracted
domain helper, not a raw status patch.

- [ ] **Step 6: Attach the adapter in application lifespan**

```python
if settings.shopify_enabled and settings.shopify_demo_harness_enabled:
    app.state.scenario_engine.attach_shopify_demo(
        ShopifyDemoAdmin(
            app.state.shopify_client,
            location_gid=settings.shopify_location_id,
        )
    )
```

- [ ] **Step 7: Create the connected timeline**

Use at most four real Shopify order entries, two Shopify inventory entries, the existing compressed
session/checkout waves, seven `advance_day` entries and expectations. Payloads reference roles, not
SKU literals:

```json
{
  "kind": "event",
  "source": "shopify",
  "endpoint": "/v1/inventory/adjustments",
  "payload": {"role": "inventory_risk_product", "strategy": "recoverable_shortfall"}
}
```

The overstock entry uses `strategy="overstock"`; the bundle order carries `role_items` for A/B.
Remove every campaign-metrics entry.

- [ ] **Step 8: Run scenario-definition and preparation tests**

Run:

```powershell
uv run pytest services/commerce_api/tests/test_scenarios.py services/commerce_api/tests/test_scenario_engine.py -q
```

Expected: PASS in both simulated and connected fixtures.

- [ ] **Step 9: Commit**

```powershell
git add scenarios/weekly_autopilot/shopify.scenario.json services/commerce_api/margvia_commerce/domain/scenario_engine.py services/commerce_api/margvia_commerce/app.py services/commerce_api/tests/test_scenario_engine.py
git commit -m "feat(shopify): prepare connected weekly autopilot"
```

---

### Task 5: Shopify stimuli, webhook wait and demo telemetry dispatch

**Files:**
- Modify: `services/commerce_api/margvia_commerce/domain/shopify_demo.py`
- Modify: `services/commerce_api/margvia_commerce/domain/scenario_engine.py`
- Modify: `services/commerce_api/margvia_commerce/domain/shopify_bridge.py`
- Modify: `services/commerce_api/margvia_commerce/routes/scenario.py`
- Modify: `services/commerce_api/tests/test_shopify_demo.py`
- Modify: `services/commerce_api/tests/test_shopify_bridge.py`
- Modify: `services/commerce_api/tests/test_scenario_engine.py`

**Interfaces:**
- Produces: `ShopifyDemoHarness.create_paid_order(run, role_items) -> event_id`
- Produces: `ShopifyDemoHarness.change_inventory(run, role, strategy) -> event_id`
- Produces: `ShopifyDemoHarness.ingest_telemetry(entry, occurred_at) -> event_id`
- Produces run statuses `WAITING_FOR_SHOPIFY` and `failed` with stable error messages

- [ ] **Step 1: Write failing order/webhook observation test**

```python
@pytest.mark.asyncio
async def test_connected_order_is_committed_only_by_shopify_webhook(harness, platform):
    task = asyncio.create_task(
        harness.create_paid_order(run_doc(), [{"role": "bundle_product_a", "quantity": 1}])
    )
    await harness.admin.wait_until_called("orderCreate")
    assert await platform.store.query("orders") == []
    await deliver_paid_shopify_webhook(platform, order_id=91, sku="RS-A")
    assert await task == "evt_shop_webhook-91"
```

- [ ] **Step 2: Write failing inventory/webhook observation test**

```python
@pytest.mark.asyncio
async def test_connected_inventory_waits_for_authoritative_snapshot(harness, platform):
    before = await platform.store.get("inventory", "RS-A")
    task = asyncio.create_task(
        harness.change_inventory(run_doc(), "inventory_risk_product", "recoverable_shortfall")
    )
    await harness.admin.wait_until_called("inventorySetQuantities")
    assert await platform.store.get("inventory", "RS-A") == before
    await deliver_inventory_webhook(platform, sku="RS-A", available=12)
    event_id = await task
    assert event_id.startswith("evt_shop_")
```

- [ ] **Step 3: Write failing route and telemetry-closure tests**

```python
@pytest.mark.asyncio
async def test_shopify_week_allowed_only_with_harness_flag(shopify_client):
    response = await shopify_client.post("/v1/scenarios/weekly_autopilot/reset")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "SHOPIFY_DEMO_HARNESS_DISABLED"


@pytest.mark.asyncio
async def test_connected_telemetry_refuses_order_shape(connected_engine):
    entry = TimelineEntry(
        kind="event", source="demo_telemetry", endpoint="/v1/orders", payload={}
    )
    with pytest.raises(ValidationError):
        await connected_engine._inject_event(entry, connected_engine.clock.now(), ...)
```

- [ ] **Step 4: Run tests and confirm missing connected dispatch**

Run:

```powershell
uv run pytest services/commerce_api/tests/test_shopify_demo.py services/commerce_api/tests/test_shopify_bridge.py services/commerce_api/tests/test_scenario_engine.py -k "connected or harness or business_time" -q
```

Expected: FAIL.

- [ ] **Step 5: Implement closed source dispatch**

In `_inject_event`:

```python
if entry.source == "shopify":
    return await self._shopify_demo.apply(entry, run_id=run_id, occurred_at=occurred_at)
if entry.source == "demo_telemetry":
    return await self._inject_demo_telemetry(entry, occurred_at, scenario_id, run_id)
return await self._inject_local_event(...)
```

`_inject_demo_telemetry` accepts only `SessionIn` and `CheckoutIn`, stamps
`source="demo_telemetry"`, and publishes normally so detectors see the accelerated live wave.

- [ ] **Step 6: Implement Shopify waits and honest timeout**

After `orderCreate`, poll for `orders/ord_shop_<gid-tail>` and its canonical event. After inventory
mutation, poll the bound inventory document for the target `on_hand`, a newer
`shopify_updated_at`, and the canonical inventory event. Use a 90-second timeout, 500-ms testable
poll interval and `WAITING_FOR_SHOPIFY` run status. Timeout raises
`ScenarioError(504, "Shopify did not deliver ...")`; no fallback ingestion exists.

- [ ] **Step 7: Map active Shopify webhooks to demo business time**

When a connected run is `running` or `WAITING_FOR_SHOPIFY`, `ShopifyBridgeService` preserves the
upstream timestamp under `source_context.shopify_occurred_at`, stamps the current run business time
as the canonical `occurred_at`, and adds only observational `scenario_run_id`/`scenario_day`
metadata. Outside an active connected run, webhook behavior remains unchanged.

- [ ] **Step 8: Replace the blanket route guard**

Simulated mode remains allowed. Shopify mode returns `SHOPIFY_DEMO_HARNESS_DISABLED` unless both
the flag and the selected scenario definition are connected. All other scenarios remain 409.

- [ ] **Step 9: Run focused backend tests**

Run:

```powershell
uv run pytest services/commerce_api/tests/test_shopify_demo.py services/commerce_api/tests/test_shopify_bridge.py services/commerce_api/tests/test_scenario_engine.py -q
```

Expected: PASS.

- [ ] **Step 10: Commit**

```powershell
git add services/commerce_api/margvia_commerce/domain/shopify_demo.py services/commerce_api/margvia_commerce/domain/scenario_engine.py services/commerce_api/margvia_commerce/domain/shopify_bridge.py services/commerce_api/margvia_commerce/routes/scenario.py services/commerce_api/tests/test_shopify_demo.py services/commerce_api/tests/test_shopify_bridge.py services/commerce_api/tests/test_scenario_engine.py
git commit -m "feat(shopify): drive weekly stimuli through the store"
```

---

### Task 6: Provenance in the causal feed and Scenario Lab

**Files:**
- Modify: `services/commerce_api/margvia_commerce/domain/causal_feed_service.py`
- Modify: `services/commerce_api/tests/test_causal_feed.py`
- Modify: `apps/web/src/lib/types.ts`
- Modify: `apps/web/src/lib/causal-feed.ts`
- Create: `apps/web/src/components/lab/ProvenanceChip.tsx`
- Create: `apps/web/src/components/lab/ProvenanceChip.test.tsx`
- Modify: `apps/web/src/components/lab/CausalFeed.tsx`
- Modify: `apps/web/src/components/lab/ScenarioCard.tsx`
- Modify: `apps/web/src/lib/api.ts`

**Interfaces:**
- Produces wire field: `trigger.provenance: Provenance`
- Produces TS type: `"SHOPIFY_REAL" | "SHOPIFY_REAL_HISTORY" | "DEMO_BACKFILL" |
  "DEMO_TELEMETRY" | "DEMO_TIME"`
- Produces accessible labels: `Live from Shopify`, `Demo history`, `Demo telemetry`, `Demo time`

- [ ] **Step 1: Read mandatory web guidance**

Run:

```powershell
Get-Content -Raw apps/web/AGENTS.md
Get-Content -Raw apps/web/node_modules/next/dist/docs/app/building-your-application/rendering/client-components.md
```

If the exact bundled path differs, use `rg --files apps/web/node_modules/next/dist/docs` to locate
the Client Components and data-fetching documents before editing.

- [ ] **Step 2: Write failing backend provenance test**

```python
async def test_causal_feed_labels_shopify_and_demo_origins(platform, run):
    await put_event(platform, source="shopify", event_id="evt_shop_1")
    await put_event(platform, source="demo_telemetry", event_id="evt_demo_1")
    feed = await assemble_causal_feed(platform, run)
    by_id = {cycle["trigger"]["event_id"]: cycle for day in feed["days"] for cycle in day["cycles"]}
    assert by_id["evt_shop_1"]["trigger"]["provenance"] == "SHOPIFY_REAL"
    assert by_id["evt_demo_1"]["trigger"]["provenance"] == "DEMO_TELEMETRY"
```

- [ ] **Step 3: Write failing component test**

```tsx
test("renders a live Shopify source without implying an action", () => {
  render(<ProvenanceChip provenance="SHOPIFY_REAL" />);
  expect(screen.getByText("Live from Shopify")).toBeDefined();
});
```

- [ ] **Step 4: Run tests and confirm missing provenance**

Run:

```powershell
uv run pytest services/commerce_api/tests/test_causal_feed.py -q
pnpm --dir apps/web test -- ProvenanceChip.test.tsx
```

Expected: FAIL.

- [ ] **Step 5: Add deterministic backend mapping**

Map event sources exactly:

```python
PROVENANCE_BY_SOURCE = {
    "shopify": "SHOPIFY_REAL",
    "shopify_history": "SHOPIFY_REAL_HISTORY",
    "demo_backfill": "DEMO_BACKFILL",
    "demo_telemetry": "DEMO_TELEMETRY",
    "scenario_lab": "DEMO_TIME",
}
```

Unknown existing sources retain the existing UI with no chip; do not mislabel them.

- [ ] **Step 6: Add types and component**

```tsx
const LABELS: Record<Provenance, string> = {
  SHOPIFY_REAL: "Live from Shopify",
  SHOPIFY_REAL_HISTORY: "Shopify history",
  DEMO_BACKFILL: "Demo history",
  DEMO_TELEMETRY: "Demo telemetry",
  DEMO_TIME: "Demo time",
};
```

Render the chip beside the trigger heading in `CausalFeed`; update connected preparation copy from
“resetting demo data” to “syncing Shopify and preparing demo history”.

- [ ] **Step 7: Run backend/web focused tests**

Run:

```powershell
uv run pytest services/commerce_api/tests/test_causal_feed.py -q
pnpm --dir apps/web test -- ProvenanceChip.test.tsx CausalFeed.test.tsx ScenarioCard.test.tsx
```

Expected: PASS.

- [ ] **Step 8: Commit**

```powershell
git add services/commerce_api/margvia_commerce/domain/causal_feed_service.py services/commerce_api/tests/test_causal_feed.py apps/web/src/lib/types.ts apps/web/src/lib/causal-feed.ts apps/web/src/components/lab/ProvenanceChip.tsx apps/web/src/components/lab/ProvenanceChip.test.tsx apps/web/src/components/lab/CausalFeed.tsx apps/web/src/components/lab/ScenarioCard.tsx apps/web/src/lib/api.ts
git commit -m "feat(lab): show Shopify and demo provenance"
```

---

### Task 7: Cloud Run Shopify secret wiring

**Files:**
- Modify: `infra/terraform/variables.tf`
- Modify: `infra/terraform/run.tf`
- Modify: `infra/terraform/iam.tf`
- Modify: `packages/platform/margvia_platform/settings.py`
- Modify: `tests/test_registry_sync.py`
- Modify: `.env.example`

**Interfaces:**
- Terraform vars: `shopify_enabled`, `shopify_demo_harness_enabled`,
  `shopify_shop_domain`, `shopify_location_id`, `shopify_admin_token_secret_id`,
  `shopify_webhook_secret_id`
- Commerce API receives Shopify secrets; Signal Worker receives only
  `MARGVIA_COMMERCE_AUTHORITY=shopify`; Agent Runtime receives neither Shopify secret.

- [ ] **Step 1: Write failing static Terraform test**

```python
def test_shopify_secrets_mount_only_on_commerce_api(terraform_text):
    commerce = cloud_run_block(terraform_text, "commerce_api")
    signal = cloud_run_block(terraform_text, "signal_worker")
    agent = cloud_run_block(terraform_text, "agent_runtime")
    assert "MARGVIA_SHOPIFY_ADMIN_TOKEN" in commerce
    assert "MARGVIA_SHOPIFY_WEBHOOK_SECRET" in commerce
    assert "MARGVIA_SHOPIFY_ADMIN_TOKEN" not in signal + agent
    assert "MARGVIA_COMMERCE_AUTHORITY" in signal
```

- [ ] **Step 2: Run static infra test and confirm missing wiring**

Run: `uv run pytest tests/test_registry_sync.py -q`

Expected: FAIL.

- [ ] **Step 3: Add non-secret authority setting**

Add `commerce_authority: Literal["simulated", "shopify"] = "simulated"`. In local shared-env mode,
the Shopify validator sets/validates the effective authority. Signal Worker reads this setting
instead of `shopify_enabled` when projecting inventory.

- [ ] **Step 4: Add Terraform variables, Secret Manager data refs and IAM**

Mount token/secret only in the commerce-api container. Grant `secretAccessor` only to the
commerce-api service account. Set non-secret enabled/domain/location/authority on the appropriate
services. Count-gate every Shopify data source and IAM resource so a default deployment does not
resolve absent secrets.

- [ ] **Step 5: Validate Terraform and tests**

Run:

```powershell
terraform -chdir=infra/terraform fmt -check
terraform -chdir=infra/terraform validate
uv run pytest tests/test_registry_sync.py packages/platform/tests -q
```

Expected: all commands exit 0.

- [ ] **Step 6: Commit**

```powershell
git add infra/terraform packages/platform/margvia_platform/settings.py packages/platform/tests tests/test_registry_sync.py .env.example
git commit -m "feat(infra): wire Shopify demo secrets to Cloud Run"
```

---

### Task 8: Connected weekly end-to-end behavior and documentation

**Files:**
- Modify: `tests/e2e/test_scenarios.py`
- Modify: `gauntlet/scenarios.py`
- Modify: `gauntlet/README.md`
- Modify: `docs/shopify-connection.md`
- Modify: `docs/demo-script.md`
- Modify: `docs/reference.md`
- Modify: `README.md`

**Interfaces:**
- Produces one E2E assertion over the connected run's business boundaries.
- Produces one real-store gauntlet scenario `shopify_weekly_autopilot` for live certification.

- [ ] **Step 1: Write a failing connected E2E test**

```python
@pytest.mark.asyncio
async def test_shopify_week_observes_store_and_finishes_with_replan_and_rollback(connected_stack):
    run = await connected_stack.prepare("weekly_autopilot")
    await connected_stack.activate_goal()
    await connected_stack.run(run["scenario_run_id"])
    final = await connected_stack.wait(run["scenario_run_id"])
    assert final["status"] == "completed"
    feed = await connected_stack.causal_feed(run["scenario_run_id"])
    assert feed["provenance_counts"]["SHOPIFY_REAL"] > 0
    summary = await connected_stack.goal_summary()
    assert summary["counts"]["replans"] >= 1
    assert summary["counts"]["rollbacks"] >= 1
    assert summary["financials"]["gross_margin_pct"] >= 0.30
```

- [ ] **Step 2: Run the E2E test and confirm missing connected fixture/behavior**

Run: `uv run pytest tests/e2e/test_scenarios.py -k shopify_week -q`

Expected: FAIL.

- [ ] **Step 3: Add the smallest connected-stack fake**

Use the recording Shopify GraphQL fake plus authenticated webhook delivery. The fixture must prove
that scenario order/inventory documents remain unchanged until webhook delivery and that outbound
agent actions carry a Shopify receipt. Do not replace the production Scenario Engine path.

- [ ] **Step 4: Add the live gauntlet scenario**

The live scenario runs `--prepare`, starts the connected weekly route, polls the run, reads the
causal feed and verifies:

- at least one real paid-order webhook;
- at least one real inventory webhook;
- at least one autonomous Shopify write receipt;
- a real Shopify read-back after pricing/bundle/restock action;
- a successful Shopify reversal when rollback occurs; and
- every non-Shopify fact labelled demo history/telemetry/time.

Any missing write scope makes the scenario `FINDINGS`; it must not degrade this flagship scenario
to synthetic input.

- [ ] **Step 5: Run E2E and registry baselines**

Run:

```powershell
uv run pytest tests/test_registry_sync.py -q
uv run pytest tests/e2e/test_scenarios.py -k "shopify_week or weekly_autopilot" -q
uv run pytest gauntlet/tests -q
```

Expected: PASS.

- [ ] **Step 6: Update documentation with only verified behavior**

Document the two flags, bootstrap order, exact scopes, provenance labels, connected weekly command,
GCP secrets and the honest distinction between Shopify facts and demo support. Replace the video
script's simulated week with the connected story and keep the four-minute/Cloud Run proof.

- [ ] **Step 7: Run final repository gates**

Run:

```powershell
uv run python scripts/check.py
uv run python evals/runner.py --backend fake
```

Expected: both exit 0; evals report 100% green.

- [ ] **Step 8: Live-store certification**

With the configured development store, deployed/tunneled webhook endpoint and required scopes:

```powershell
uv run python -m gauntlet.runner --prepare
uv run python -m gauntlet.runner --scenario shopify_weekly_autopilot
uv run python -m gauntlet.evidence
```

Expected: `CERTIFIED`, all flagship checks `REAL`, and a new frozen evidence bundle. If credentials
or external services are unavailable, report this step as unverified rather than substituting a
fake result.

- [ ] **Step 9: Commit**

```powershell
git add tests/e2e/test_scenarios.py gauntlet docs README.md
git commit -m "docs(demo): certify Shopify-native weekly autopilot"
```

---

## Final review checklist

- [ ] `git diff origin/main...HEAD --check` exits 0.
- [ ] Every commit is limited to one task's independently reviewable boundary.
- [ ] Simulated-mode behavior and tests remain unchanged.
- [ ] Connected order/inventory writes occur only in Shopify and return by webhook.
- [ ] Provenance labels are derived, not caller-controlled.
- [ ] Shopify credentials exist only on commerce-api.
- [ ] Full CI, fake evals and live-store evidence are reported separately and honestly.
