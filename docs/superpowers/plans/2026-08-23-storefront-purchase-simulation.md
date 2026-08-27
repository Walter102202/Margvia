# Storefront Purchase Simulation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a shopper simulate a stock-checked purchase from a product page, persist the order,
inventory change, and root commerce event atomically, then let the existing deterministic signal
pipeline decide whether an LLM-backed agent run is warranted.

**Architecture:** A pure domain projection becomes the single business-time stock truth. A focused
`StorefrontPurchaseService` owns server-controlled pricing, deterministic idempotency, atomic
order/inventory/event persistence, and replay recovery. FastAPI returns after commit and publishes
the event in a response background task. Existing Signal Worker gates remain the only path from a
raw purchase to Agent Runtime. Shopify mode stays authoritative and read-only for every simulated
mutation surface. The Next.js storefront consumes one additive aggregate contract for live stock
and purchases.

**Tech Stack:** Python 3.13, Pydantic 2, FastAPI, Margvia `DocumentStore`, httpx, pytest, Next.js
16 App Router, React 19, TypeScript, SWR, Vitest, Testing Library.

**Spec:** `docs/superpowers/specs/2026-08-23-storefront-purchase-simulation-design.md`

## Global Constraints

- Work only in an isolated `feat/storefront-purchase-simulation` worktree based on the approved
  docs branch; never work directly on `main`.
- Preserve “the LLM proposes; code controls”: a raw purchase only reaches the deterministic Signal
  Worker; it never calls a model or Agent Runtime directly.
- Keep order, inventory, and root event in one transaction; publish only after commit.
- Treat `purchase_id` as the sole browser-supplied identity. Price, cost, stock, event shape,
  causal IDs, and source are always server controlled.
- Replays with the same payload return the original result; conflicting reuse returns 409.
- Use business time for inbound maturity and storefront `as_of`.
- Never materialize matured inbound silently into `on_hand`; preserve exact inbound-lot audit and
  rollback representation.
- Shopify mode displays synchronized stock but rejects all simulated commerce, scenario, and
  sandbox mutations.
- Keep new tests minimal and high-signal: one focused behavior test per important boundary.
- Follow red-green-refactor for every behavior change and run `uv run python scripts/check.py`
  before completion.

---

## File map

- `packages/domain_models/margvia_domain/inventory.py`: pure business-time stock projection and
  consumption.
- `packages/domain_models/margvia_domain/__init__.py`: public stock API.
- `services/signal_worker/margvia_signals/state.py`: `BusinessSnapshot` stock reader.
- `services/agent_runtime/margvia_agents/context.py`: structured catalog stock reader.
- `packages/tool_gateway/margvia_tools/tools/common.py`: tool stock precondition reader.
- `services/commerce_api/margvia_commerce/domain/sandbox_service.py`: stock-aware recipe sizing.
- `packages/platform/margvia_platform/local/bus.py` and `local/tasks.py`: bounded long-running local
  HTTP delivery defaults.
- `packages/platform/margvia_platform/gcp/firestore_store.py`: explicit transaction read cache.
- `services/commerce_api/margvia_commerce/domain/storefront_purchase_service.py`: atomic purchase,
  deterministic identity, replay, and dispatch preparation.
- `services/commerce_api/margvia_commerce/domain/event_service.py`: shared canonical event builder,
  stock-aware default negative mutations, and publish helper.
- `services/commerce_api/margvia_commerce/routes/storefront.py`: aggregate stock read and purchase
  route/background dispatch.
- `services/commerce_api/margvia_commerce/deps.py` and `app.py`: service wiring.
- `services/commerce_api/margvia_commerce/routes/commerce.py`, `scenario.py`, and `sandbox.py`:
  Shopify-authority mutation guards.
- `services/commerce_api/margvia_commerce/domain/scenario_engine.py`: include product-detail
  purchases in current-run event evidence.
- `apps/web/src/lib/types.ts`, `api.ts`, and `storefront.ts`: additive wire types, mutation helper,
  and stock lookup.
- `apps/web/src/components/storefront/StockLevel.tsx`: shared stock presentation.
- `apps/web/src/components/storefront/PurchaseForm.tsx`: accessible idempotent purchase control.
- Existing storefront components: stock and capability propagation.
- Commerce/platform/domain/web/integration tests: focused regression and full-chain proof.
- `Margvia_PRD_v2.0.md` and `docs/reference.md`: public behavior and operational reference.

---

### Task 1: Establish one business-time stock truth

**Files:**
- Create: `packages/domain_models/margvia_domain/inventory.py`
- Create: `packages/domain_models/tests/test_inventory.py`
- Modify: `packages/domain_models/margvia_domain/__init__.py`
- Modify: `services/signal_worker/margvia_signals/state.py`
- Modify: `services/signal_worker/tests/test_state.py`
- Modify: `services/agent_runtime/margvia_agents/context.py`
- Modify: `services/agent_runtime/tests/test_context_projection.py`
- Modify: `packages/tool_gateway/margvia_tools/tools/common.py`
- Modify: `packages/tool_gateway/tests/test_tools_bundles.py`
- Modify: `services/commerce_api/margvia_commerce/domain/sandbox_service.py`
- Modify: `services/commerce_api/tests/test_sandbox.py`

**Interfaces:**
- Produces `project_inventory(item, as_of, authority="simulated") -> InventoryProjection`.
- Produces `consume_inventory(item, quantity, as_of) -> InventoryItem`.
- Produces `apply_inventory_delta(item, delta, as_of) -> InventoryItem` for default simulated
  mutations; positive deltas add stored `on_hand`, negative deltas consume projected availability.

- [ ] **Step 1: Write the pure projection/consumption regression tests**

Cover future versus matured lots, reserved stock, missing safety stock, Shopify authority, raw
`on_hand`-first consumption, matured-lot fallback, future-lot preservation, and insufficient
availability. The central example must assert no silent materialization:

```python
def test_consumption_uses_raw_stock_then_matured_lots_without_materializing():
    item = InventoryItem(
        sku="HAIR-OIL-100",
        store_id="demo_store",
        on_hand=7,
        reserved=5,
        safety_stock=4,
        inbound=[
            InboundLot(eta=date(2026, 8, 22), quantity=6),
            InboundLot(eta=date(2026, 8, 30), quantity=9),
        ],
    )

    changed = consume_inventory(item, quantity=5, as_of=date(2026, 8, 23))

    assert changed.on_hand == 5
    assert [lot.quantity for lot in changed.inbound] == [3, 9]
    assert changed.reserved == 5
    assert changed.safety_stock == 4
    assert project_inventory(changed, date(2026, 8, 23)).available == 3
```

- [ ] **Step 2: Run domain tests and observe RED**

Run: `uv run pytest packages/domain_models/tests/test_inventory.py -q`

Expected: import/module failures because the stock seam does not exist.

- [ ] **Step 3: Implement the pure stock API**

Use immutable result data and the existing `InventoryItem`/`InboundLot` models:

```python
Authority = Literal["simulated", "shopify"]

@dataclass(frozen=True, slots=True)
class InventoryProjection:
    effective_on_hand: int
    reserved: int
    available: int
    safety_stock: int
    matured_inbound_units: int
    matured_inbound: Sequence[InboundLot]
    future_inbound: Sequence[InboundLot]

def project_inventory(
    item: InventoryItem,
    as_of: date | datetime,
    *,
    authority: Authority = "simulated",
) -> InventoryProjection:
    business_date = as_of.date() if isinstance(as_of, datetime) else as_of
    matured = tuple(lot for lot in item.inbound if lot.eta <= business_date)
    future = tuple(lot for lot in item.inbound if lot.eta > business_date)
    matured_units = sum(lot.quantity for lot in matured)
    credited = matured_units if authority == "simulated" else 0
    effective = item.on_hand + credited
    return InventoryProjection(
        effective_on_hand=effective,
        reserved=item.reserved,
        available=max(effective - item.reserved, 0),
        safety_stock=item.safety_stock,
        matured_inbound_units=matured_units,
        matured_inbound=matured,
        future_inbound=future,
    )
```

`consume_inventory` must reject negative quantity and quantity above projected `available`, consume
`max(on_hand - reserved, 0)` first, then only matured units above any uncovered reserve, preserve
lot order, and return `item.model_copy(update={"on_hand": changed, "inbound": lots})`.

- [ ] **Step 4: Run domain tests GREEN**

Run: `uv run pytest packages/domain_models/tests -q`

- [ ] **Step 5: Write one regression at each migrated reader boundary**

Use one stock document with a matured and a future lot. Assert Signal Worker, Agent Runtime,
tool preconditions, and sandbox sizing all see the same simulated `available`; add one Shopify-mode
assertion where the reader supports authority selection.

- [ ] **Step 6: Replace handwritten formulas with the shared projection**

Parse stored inventory once through `InventoryItem.model_validate`, pass the current business
instant/date and authority, and consume `projection.available`. Signal Worker must pass
`projection.future_inbound` into `SkuStock` so matured lots are not double counted. Do not alter
simulator/verifier formulas, which already consume snapshot values.

- [ ] **Step 7: Run all affected suites GREEN**

```powershell
uv run pytest packages/domain_models/tests services/signal_worker/tests/test_state.py `
  services/agent_runtime/tests/test_context_projection.py `
  packages/tool_gateway/tests/test_tools_bundles.py services/commerce_api/tests/test_sandbox.py -q
```

- [ ] **Step 8: Commit**

```powershell
git add packages/domain_models services/signal_worker/margvia_signals/state.py `
  services/signal_worker/tests/test_state.py services/agent_runtime/margvia_agents/context.py `
  services/agent_runtime/tests/test_context_projection.py `
  packages/tool_gateway/margvia_tools/tools/common.py `
  packages/tool_gateway/tests/test_tools_bundles.py `
  services/commerce_api/margvia_commerce/domain/sandbox_service.py `
  services/commerce_api/tests/test_sandbox.py
git commit -m "feat(inventory): unify business-time stock projection"
```

---

### Task 2: Make local delivery and Firestore transactions purchase-ready

**Files:**
- Modify: `packages/platform/margvia_platform/local/bus.py`
- Modify: `packages/platform/margvia_platform/local/tasks.py`
- Modify: `packages/platform/margvia_platform/gcp/firestore_store.py`
- Modify: `packages/platform/tests/test_local_bus.py`
- Modify: `packages/platform/tests/test_local_tasks.py`
- Modify: `packages/platform/tests/test_gcp_firestore.py`

**Interfaces:**
- The default local bus HTTP client uses the 300-second timeout shared by the GCP Pub/Sub
  acknowledgement deadline and agent-runtime Cloud Run request timeout.
- The default local task HTTP client uses `httpx.Timeout(120.0, connect=5.0)`.
- `_FirestoreTxn.get` caches explicit reads, including missing documents; subsequent version checks
  never issue a native read after the transaction's first write.

- [ ] **Step 1: Write failing timeout contract tests**

For the bus, assert the default client timeout matches both the Pub/Sub acknowledgement deadline
and agent-runtime Cloud Run request timeout. For the task queue, assert the default client has a
120-second read/overall value and 5-second connect value. Preserve injected client factories
unchanged.

- [ ] **Step 2: Run local adapter tests RED**

Run: `uv run pytest packages/platform/tests/test_local_bus.py packages/platform/tests/test_local_tasks.py -q`

- [ ] **Step 3: Add the bounded timeout values to both adapters**

```python
# LocalEventBus: kept in lockstep with GCP delivery infrastructure.
DELIVERY_TIMEOUT_SECONDS = 300.0

# LocalTaskQueue: bounded verification delivery with fast connect failure.
LOCAL_DELIVERY_TIMEOUT = httpx.Timeout(120.0, connect=5.0)

def _default_bus_client_factory() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=DELIVERY_TIMEOUT_SECONDS)

def _default_task_client_factory() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=LOCAL_DELIVERY_TIMEOUT)
```

Keep the bus timeout's Terraform drift guard plus publish/enqueue failure isolation and logging
unchanged.

- [ ] **Step 4: Write a strict Firestore reads-before-writes test**

The fake native transaction must set `wrote = True` on `set` and raise if any later document
`get(transaction=txn)` occurs. In one `run_transaction` callback explicitly `get` an existing
inventory document and a missing event, then `put` an order, `patch` inventory, and `put` the
pre-read event. Assert all versions and documents match memory-store behavior.

- [ ] **Step 5: Run the strict adapter test RED**

Run: `uv run pytest packages/platform/tests/test_gcp_firestore.py -q`

Expected: `put`/`patch` re-read a document after the first queued write.

- [ ] **Step 6: Implement explicit read caching**

```python
_MISSING = object()

class _FirestoreTxn:
    def __init__(self, store: FirestoreDocumentStore, transaction: Any) -> None:
        self._store = store
        self._transaction = transaction
        self._buffer: dict[tuple[str, str], dict] = {}
        self._reads: dict[tuple[str, str], dict | object] = {}

    async def _read(self, collection: str, doc_id: str) -> dict | None:
        key = (collection, doc_id)
        if key in self._buffer:
            return dict(self._buffer[key])
        if key in self._reads:
            cached = self._reads[key]
            return None if cached is _MISSING else dict(cast(dict, cached))
        value = await FirestoreDocumentStore._read_in_txn(
            self._store._ref(collection, doc_id), self._transaction
        )
        self._reads[key] = _MISSING if value is None else dict(value)
        return None if value is None else dict(value)
```

- [ ] **Step 7: Run all platform tests GREEN and commit**

```powershell
uv run pytest packages/platform/tests -q
git add packages/platform
git commit -m "fix(platform): harden local delivery and transaction reads"
```

---

### Task 3: Persist and dispatch a storefront purchase atomically

**Files:**
- Create: `services/commerce_api/margvia_commerce/domain/storefront_purchase_service.py`
- Modify: `services/commerce_api/margvia_commerce/domain/event_service.py`
- Modify: `services/commerce_api/margvia_commerce/routes/storefront.py`
- Modify: `services/commerce_api/margvia_commerce/deps.py`
- Modify: `services/commerce_api/margvia_commerce/app.py`
- Modify: `services/commerce_api/tests/conftest.py`
- Modify: `services/commerce_api/tests/test_storefront.py`
- Modify: `services/commerce_api/tests/test_commerce_events.py`

**Interfaces:**
- `POST /v1/storefront/purchases` accepts strict `{purchase_id: UUID, product_id, quantity: 1..5}`.
- New purchase responds 201; exact replay responds 200 with original values.
- `StorefrontPurchaseService.purchase(body) -> PreparedPurchase` performs all writes atomically and
  tells the route whether a post-response dispatch is needed.
- `GET /v1/storefront` adds `inventory_by_sku`, `purchases_enabled`, and business-time `as_of`.

- [ ] **Step 1: Write API contract tests first**

Cover happy path, effective discounted price, deterministic ID example, exact atomic documents,
missing/inactive product, missing/insufficient stock, UUID/quantity/extra-field validation,
same-payload replay, changed-payload conflict, concurrent last-unit attempts, Shopify-disabled
capability, and business-time stock read. Assert the canonical example exactly:

```python
payload = {
    "purchase_id": "9664b9e4-2a85-4c66-a1eb-3427146b0564",
    "product_id": "prod_hair_oil",
    "quantity": 2,
}
response = await client.post("/v1/storefront/purchases", json=payload)
assert response.status_code == 201
assert response.json()["order_id"] == "ord_9e6ccf7cb616"
assert response.json()["event_id"] == "evt_9e6ccf7cb616"
```

Use an injected recording bus whose `publish` blocks on an event to prove the ASGI response is
available before delivery completes, then release and inspect the background publication.

- [ ] **Step 2: Run storefront tests RED**

Run: `uv run pytest services/commerce_api/tests/test_storefront.py -q`

- [ ] **Step 3: Add strict request/result/error models and stable identities**

```python
class StorefrontPurchaseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purchase_id: UUID
    product_id: str = Field(min_length=1)
    quantity: int = Field(ge=1, le=5)

def purchase_suffix(store_id: str, purchase_id: UUID) -> str:
    raw = f"{store_id}:{str(purchase_id)}".encode()
    return sha256(raw).hexdigest()[:12]
```

Define `StorefrontPurchaseError(code, status_code, message, details={})`, a typed response, and an
immutable `PreparedPurchase(result, event, publish_attributes, should_dispatch)`.

- [ ] **Step 4: Expose canonical event construction without duplicating envelope logic**

Refactor `EventService` only enough to provide a synchronous/pure builder for a server-owned root
`order.created` event plus a `publish_event(event, attributes=None)` helper. Existing ingestion
must keep the same event shapes and behavior. Do not make the purchase call `ingest_order`, because
that path performs non-atomic writes and immediate publication.

- [ ] **Step 5: Implement the purchase transaction**

Outside the retryable callback resolve business time, IDs, correlation ID, and trace-injected bus
attributes. Inside the callback:

```python
existing_event = await txn.get("events", event_id)
existing_order = await txn.get("orders", order_id)
product = await txn.get("products", body.product_id)
inventory = await txn.get("inventory", str(product["sku"])) if product else None
# No writes occur before all four reads above.
```

For an existing event, compare persisted `source_context.purchase_id/product_id/quantity` and
return the original response from its event payload. If the event lacks `signal_worker`, set
`should_dispatch=True`; otherwise false. For a new event, validate store and active product,
validate projected stock, derive price/cost, call `consume_inventory`, build `Order` and
`RawEvent`, then `put` order, `patch` inventory with an expected version, and `put` event.

Persist `inventory_available_after` in the event payload. Strip `_version`, `_updated_at`, and
`signal_worker` before `RawEvent.model_validate` on replay.

- [ ] **Step 6: Add the route and post-response dispatch**

```python
@router.post("/storefront/purchases", response_model=StorefrontPurchaseResult)
async def create_storefront_purchase(
    body: StorefrontPurchaseIn,
    response: Response,
    background_tasks: BackgroundTasks,
    service: Annotated[StorefrontPurchaseService, Depends(get_storefront_purchase_service)],
) -> StorefrontPurchaseResult:
    prepared = await service.purchase(body)
    response.status_code = 200 if prepared.result.deduplicated else 201
    if prepared.should_dispatch:
        background_tasks.add_task(service.dispatch, prepared.event, prepared.publish_attributes)
    return prepared.result
```

Map domain errors to structured `detail={"code", "message", "available"}` where applicable. The dispatch task uses span
`commerce.storefront_purchase.dispatch` and logs event/correlation on failure; the request service
uses `commerce.storefront_purchase`.

- [ ] **Step 7: Make default simulated order/adjustment mutations stock-aware**

Resolve their event business instant before mutation. Negative order and adjustment deltas call
the shared consumption operation so matured stock is reduced consistently; positive adjustments
still add stored `on_hand`. Preserve Shopify bridge `adjust_inventory=False` and absolute inventory
snapshot behavior.

- [ ] **Step 8: Add stock/capability fields to the storefront aggregate**

Load products, inventory, and business time; project each product SKU using `authority="shopify"`
when enabled and `"simulated"` otherwise. Missing inventory returns
`{"available": 0, "status": "out_of_stock"}`.

- [ ] **Step 9: Run Commerce API tests GREEN and commit**

```powershell
uv run pytest services/commerce_api/tests/test_storefront.py `
  services/commerce_api/tests/test_commerce_events.py -q
git add services/commerce_api
git commit -m "feat(storefront): accept atomic simulated purchases"
```

---

### Task 4: Close Shopify mutation paths and Scenario Lab evidence gaps

**Files:**
- Modify: `services/commerce_api/margvia_commerce/routes/commerce.py`
- Modify: `services/commerce_api/margvia_commerce/routes/scenario.py`
- Modify: `services/commerce_api/margvia_commerce/routes/sandbox.py`
- Modify: `services/commerce_api/margvia_commerce/domain/scenario_engine.py`
- Modify: `services/commerce_api/tests/test_commerce_events.py`
- Modify: `services/commerce_api/tests/test_scenario_engine.py`
- Modify: `services/commerce_api/tests/test_sandbox.py`
- Modify: `services/commerce_api/tests/test_shopify_bridge.py`

**Interfaces:**
- Public simulated commerce writes answer 409 `SHOPIFY_AUTHORITATIVE_MODE` when Shopify is enabled.
- Scenario reset/run/step/continue and sandbox injection answer the same authority conflict.
- Verified Shopify webhook projection continues through `EventService` and remains functional.
- `GET /v1/scenario-runs/{run_id}/events` merges product-detail purchases made during the run.

- [ ] **Step 1: Write the authority-boundary tests RED**

In a Shopify-enabled app, assert rejection with no writes for:

- `POST /v1/orders`;
- `POST /v1/inventory/adjustments`;
- `POST /v1/inventory/inbound`;
- scenario reset/run/step/continue;
- sandbox recipe injection.

Keep one webhook order/snapshot test green to prove the internal verified bridge bypass is
intentional. Pause/read-only scenario views remain available.

- [ ] **Step 2: Add one shared route guard**

```python
def require_simulated_store(platform: Platform) -> None:
    if platform.settings.shopify_enabled:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "SHOPIFY_AUTHORITATIVE_MODE",
                "message": "Shopify owns commerce and inventory mutations in this mode.",
            },
        )
```

Apply it only at public simulated routes. Do not put it in `EventService`, because the verified
Shopify bridge calls that service directly.

- [ ] **Step 3: Write and implement run-event merge behavior**

Given a run's business-time interval, merge normal injected event IDs plus stored events with
`source="storefront"` and `source_context.surface="product_detail"` whose `occurred_at` belongs to
that run. De-duplicate by event ID and sort by `occurred_at`. Keep sandbox-only labeling derived
from `source_context.sandbox`; never label the purchase “injected by you.”

- [ ] **Step 4: Run focused suites GREEN and commit**

```powershell
uv run pytest services/commerce_api/tests/test_commerce_events.py `
  services/commerce_api/tests/test_scenario_engine.py `
  services/commerce_api/tests/test_sandbox.py `
  services/commerce_api/tests/test_shopify_bridge.py -q
git add services/commerce_api
git commit -m "fix(commerce): enforce Shopify authority boundaries"
```

---

### Task 5: Show live stock and simulate purchases in the Next.js storefront

**Files:**
- Modify: `apps/web/src/lib/types.ts`
- Modify: `apps/web/src/lib/api.ts`
- Modify: `apps/web/src/lib/storefront.ts`
- Create: `apps/web/src/components/storefront/StockLevel.tsx`
- Create: `apps/web/src/components/storefront/PurchaseForm.tsx`
- Create: `apps/web/src/components/storefront/PurchaseForm.test.tsx`
- Modify: `apps/web/src/components/storefront/ProductCard.tsx`
- Modify: `apps/web/src/components/storefront/ProductGrid.tsx`
- Modify: `apps/web/src/components/storefront/FeaturedHero.tsx`
- Modify: `apps/web/src/components/storefront/StorefrontHome.tsx`
- Modify: `apps/web/src/components/storefront/ProductDetail.tsx`

**Interfaces:**
- `StorefrontView.inventory_by_sku[sku]` exposes exact availability/status.
- `StorefrontView.purchases_enabled` controls the mutation capability.
- `purchaseProduct(input) -> Promise<StorefrontPurchaseResult>` preserves structured API errors.
- `StockLevel` is shared by shelf, hero, and detail.
- `PurchaseForm` owns quantity, one purchase UUID per attempt, pending/success/conflict behavior,
  and storefront SWR revalidation.

- [ ] **Step 1: Read the installed Next.js 16 client-component/data-fetching guides**

Read the relevant files under `apps/web/node_modules/next/dist/docs/` before editing TSX. Confirm
that this feature remains a client component using the existing SWR boundary; do not introduce a
second server-fetch path.

- [ ] **Step 2: Write the purchase interaction test RED**

Render a product detail with stock 7 and purchases enabled. Assert exact stock is visible,
quantity can reach 5 but not 6, total updates, submit disables while pending, request contains a
UUID/product/quantity only, success announces order/remaining stock, and SWR is revalidated.
Also cover insufficient stock clamping and `purchases_enabled=false` hiding the form.

- [ ] **Step 3: Add wire types and API helper**

```ts
export interface StockLevelView {
  available: number;
  status: "in_stock" | "out_of_stock";
}

export interface StorefrontPurchaseIn {
  purchase_id: string;
  product_id: string;
  quantity: number;
}

export interface StorefrontPurchaseResult extends StorefrontPurchaseIn {
  order_id: string;
  event_id: string;
  sku: string;
  unit_price: number;
  total: number;
  available_after: number;
  deduplicated: boolean;
}
```

Add `inventory_by_sku`, `purchases_enabled`, and required `as_of` to `StorefrontView`. Use the
existing API base/fetch error style rather than a second client abstraction.

- [ ] **Step 4: Implement `StockLevel` and propagate stock**

Render exact integer copy (`“7 in stock”`, `“Out of stock”`) with understated mono styling and an
accessible text node. Pass the SKU's stock into `ProductCard`, `FeaturedHero`, and `ProductDetail`;
include stock in the ProductGrid/hero animation signatures so live changes render immediately.

- [ ] **Step 5: Implement the idempotent `PurchaseForm`**

Keep one `crypto.randomUUID()` until success. Clamp quantity to `min(5, available)`, derive the
effective unit price from persisted product state, use an `aria-live="polite"` status, and call
SWR's `mutate` after success or stock conflict. On `INSUFFICIENT_STOCK`, read `available`, clamp,
and preserve the attempt ID for retry. At zero render an out-of-stock state. Never send free text.

- [ ] **Step 6: Run focused web tests and quality checks GREEN**

```powershell
pnpm --dir apps/web test -- PurchaseForm.test.tsx
pnpm --dir apps/web lint
pnpm --dir apps/web test
pnpm --dir apps/web build
```

- [ ] **Step 7: Commit**

```powershell
git add apps/web
git commit -m "feat(web): simulate stock-aware storefront purchases"
```

---

### Task 6: Prove the complete deterministic gate-to-LLM chain

**Files:**
- Create: `tests/integration/test_storefront_purchase.py`
- Modify only if the test exposes a real boundary defect: existing signal/agent/commerce files.

**Interfaces:**
- A small purchase persists and is evaluated by detectors without a reactive model run.
- Distinct purchases that cross the calibrated inventory-risk gate create an incident and one
  `trigger_type="signal"` agent run with model calls.
- Same-payload replay is one mutation; failed first dispatch plus replay is eventually processed
  once.

- [ ] **Step 1: Write the full-chain integration test**

Use the existing in-process integration harness and fake LLM. Reset/seed and activate the standard
inventory goal. Buy one Hair Oil unit and assert order/event/DetectorRun exist but no reactive
`trigger_type="signal"` run. Continue with distinct five-unit purchases until the existing medium
burst threshold is crossed (about 35 units total), then assert:

```python
assert signal["signal_type"] == "inventory_plan_at_risk"
assert incident["root_trigger_id"] in purchase_event_ids
assert agent_run["trigger_type"] == "signal"
assert agent_run["incident_id"] == incident["incident_id"]
assert model_calls
```

Exclude the goal-activation run when counting reactive work. Assert all artifacts preserve the
purchase event's correlation/root IDs.

- [ ] **Step 2: Add idempotent dispatch recovery coverage**

Make first bus delivery fail after commit, verify the shopper result remains successful, replay the
same purchase ID, then assert the persisted event is redelivered and Signal Worker's marker prevents
a second DetectorRun/signal/agent run. A subsequent replay after the marker must not republish.

- [ ] **Step 3: Run integration and eval gates GREEN**

```powershell
uv run pytest tests/integration/test_storefront_purchase.py -q
uv run python evals/runner.py
```

- [ ] **Step 4: Commit**

```powershell
git add tests/integration/test_storefront_purchase.py
git commit -m "test: prove storefront purchase signal flow"
```

---

### Task 7: Document, visually verify, and run the Definition of Done

**Files:**
- Modify: `Margvia_PRD_v2.0.md`
- Modify: `docs/reference.md`
- Modify if needed: existing runbook/reference links only.

- [ ] **Step 1: Update product and API documentation**

Document exact stock visibility, quantity 1–5, purchase/replay/error contracts, deterministic gate
semantics, Scenario Lab evidence, Shopify read-only boundary, business-time inbound projection, and
bounded background dispatch recovery. Explicitly state there is no Shopify write and no durable
outbox. Do not add Terraform, collections, indexes, topics, queues, or an ID prefix.

- [ ] **Step 2: Run narrow formatting/static checks**

```powershell
uv run ruff check .
pnpm --dir apps/web lint
```

- [ ] **Step 3: Run repository Definition of Done once**

Run: `uv run python scripts/check.py`

Expected: Python tests/lint, web lint/tests/build, registry/scenario checks, and deterministic evals
all pass. Record exact totals and warnings.

- [ ] **Step 4: Relaunch the complete local stack from this feature worktree**

Stop only the Margvia processes bound to ports 3000/8001/8002/8003 after resolving their PIDs and
paths. Start `uv run python scripts/dev_all.py` and `pnpm --dir apps/web dev` from the feature
worktree, with hidden background windows where required. Confirm all health endpoints and
`http://localhost:3000/` respond.

- [ ] **Step 5: Verify the shopper story in the browser**

Using the in-app browser at 1440×900 and a narrow mobile viewport:

- exact stock appears on hero, shelf, and detail;
- quantity/total/pending/success/out-of-stock states are legible and keyboard accessible;
- one click responds without waiting for downstream agent completion;
- stock updates without reload;
- Console records sales;
- Scenario Lab shows the clicked raw event and, after enough purchases, the causal LLM flow;
- Shopify capability hides purchase controls.

Save screenshots outside the repository unless the user explicitly requests committed assets.

- [ ] **Step 6: Inspect the final diff and commit docs/final fixes**

```powershell
git diff --check
git status --short
git add Margvia_PRD_v2.0.md docs/reference.md
git commit -m "docs: document storefront purchase simulation"
```

- [ ] **Step 7: Request code review and resolve only evidence-backed findings**

Run the repository review workflow over the complete branch diff, re-run affected narrow tests for
any fix, and finish with a clean status. Do not merge or push unless the user asks.

---

## Plan self-review checklist

- [ ] Every one of the design spec's 21 acceptance criteria maps to a task/test above.
- [ ] No direct raw-event-to-LLM call is introduced.
- [ ] Memory and Firestore-compatible atomicity are both covered.
- [ ] Replay response uses persisted `inventory_available_after`, not current stock.
- [ ] Background replay strips document metadata and the Signal Worker marker.
- [ ] Business time and Shopify authority are explicit at every stock reader.
- [ ] Scenario Lab purchase evidence is merged but not mislabeled as sandbox injection.
- [ ] UI capability and stock state come from the server contract.
- [ ] Placeholder scan for unfinished markers yields no implementation placeholders.
- [ ] Python/TypeScript types and wire-field names agree exactly.
