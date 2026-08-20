# Margvia Local-First Build — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. In this session the plan is executed through Workflow orchestration (ultracode); each workflow agent receives one task from this plan plus the PRD sections it cites.

**Goal:** Implement everything in `Margvia_PRD_v2.0.md` that does not require GCP credentials, so that connecting GCP is a pure configuration step (credentials + terraform apply + env switch) with zero code changes.

**Architecture:** Hexagonal (ports & adapters). Every GCP dependency (Firestore, Pub/Sub, Cloud Tasks, Cloud Scheduler, Vertex AI Gemini, Cloud Trace export) sits behind a typed port in `packages/platform`. Local adapters (in-memory store, in-process/HTTP-push bus, asyncio task queue with accelerated virtual time, deterministic FakeGeminiLlm, console/OTLP telemetry) are the default and make the full product runnable end-to-end locally. GCP adapters are fully implemented, unit-tested with fakes, and selected purely via environment variables.

**Tech Stack:** Python 3.13 + uv workspace, Pydantic v2, FastAPI, google-adk 2.7.1, OpenTelemetry SDK, numpy; Next.js 15 + TypeScript + Tailwind (pnpm); Terraform for infra (written, not applied).

**Spec:** `Margvia_PRD_v2.0.md` (v2.0, 2026-08-19). This plan argues from the spec; executors read both. Section references like §13.3 refer to the PRD.

## Global Constraints

- All code, comments, UI copy and docs in **English** (PRD §3, §33.11).
- No code copied from any previous project (PRD §3).
- Primary model string: `gemini-3.7-flash` via Vertex AI; agent framework: **Google ADK** (PRD §8) — the ADK graph must be the real execution path locally too, with only the model backend swapped.
- The LLM proposes; code controls (PRD §7.4). No raw event invokes Gemini (PRD §33.7).
- Max plan size: 3 sequential atomic actions; max replans per incident: 2; max schema-repair retries: 1 (PRD §8, §26).
- Every artifact carries the causal envelope: `correlation_id`, `root_trigger_id`, `causation_ref`, `producer`, `schema_version` (PRD §12).
- No hidden chain-of-thought, no full prompt/response bodies persisted by default (PRD §24.8).
- Model cost from response `usage_metadata` + versioned pricing catalog; never an extra LLM call (PRD §24.7).
- Firestore(-equivalent) audit write is mandatory; telemetry export is best-effort and can never block or alter a business decision (PRD §7.12, §26).
- Synthetic data only, deterministic seeds, USD, one store `demo_store`, 12 products / 3 categories / 60 days history (PRD §4, §8).
- Python tests always run from the root env: `uv run pytest <path-to-package-tests>` per package, `uv run pytest` for everything. Lint: `uv run ruff check .`.

---

## Locked cross-cutting contracts

Every task below depends on these. They are the inter-agent interface freeze.

### ID conventions

`new_id(prefix: str) -> str` in `margvia_domain.ids` returns `f"{prefix}_{uuid4().hex[:12]}"`.
Prefixes: `evt` (event), `goal`, `detector` (detector_run), `sig` (signal), `inc` (incident), `plan`, `act` (action), `ver` (verification), `run` (workflow_run), `llm` (model_call), `corr` (correlation), `scn` (scenario_run), `tc` (tool_call), `ord` (order), `ses` (session), `chk` (checkout), `cmp` (campaign), `bnd` (bundle), `snap` (business_snapshot).

### Collections (PRD §20 verbatim)

`stores, products, inventory, orders, sessions, checkouts, campaigns, bundles, goals, business_snapshots, events, detector_runs, signals, incidents, plans, actions, verifications, agent_runs, model_calls, pricing_catalog, scenario_runs`. Every document carries `store_id`, `_version: int` (optimistic concurrency, managed by the store) and `_updated_at` (ISO-8601 UTC).

### Service ports & env

| Service | Port | Import package | Env var for URL |
| --- | --- | --- | --- |
| commerce_api | 8001 | `margvia_commerce` | `MARGVIA_COMMERCE_API_URL` |
| signal_worker | 8002 | `margvia_signals` | `MARGVIA_SIGNAL_WORKER_URL` |
| agent_runtime | 8003 | `margvia_agents` | `MARGVIA_AGENT_RUNTIME_URL` |
| web (Next.js) | 3000 | — | `NEXT_PUBLIC_API_URL` → `http://localhost:8001` |

### Settings (`margvia_platform.settings.Settings`, pydantic-settings, env prefix `MARGVIA_`)

```python
class Settings(BaseSettings):
    mode: Literal["local", "gcp"] = "local"
    store: Literal["memory", "firestore"] = "memory"
    bus: Literal["local", "pubsub"] = "local"
    tasks: Literal["local", "cloudtasks"] = "local"
    model_backend: Literal["fake", "vertex"] = "fake"
    telemetry: Literal["off", "console", "otlp", "gcp"] = "off"
    time_scale: float = 1.0            # >1 accelerates delays (Scenario Lab)
    store_id: str = "demo_store"
    commerce_api_url: str = "http://localhost:8001"
    signal_worker_url: str = "http://localhost:8002"
    agent_runtime_url: str = "http://localhost:8003"
    google_cloud_project: str | None = None
    google_cloud_location: str = "us-central1"
    topic_commerce_events: str = "commerce-events"
    topic_business_signals: str = "business-signals"
    topic_agent_run_events: str = "agent-run-events"
    queue_verification: str = "verification-tasks"
    queue_retry: str = "retry-tasks"
    internal_token: str = "local-dev-token"   # demo-only signed token, local mode (PRD §21)
    full_content_capture: bool = False         # PRD §24.8; may only be true when mode == "local"
    model_config = SettingsConfigDict(env_prefix="MARGVIA_", env_file=".env")
```

### Platform ports (`margvia_platform.ports`)

```python
class VersionConflictError(Exception): ...
class DocumentStore(Protocol):
    async def get(self, collection: str, doc_id: str) -> dict | None: ...
    async def put(self, collection: str, doc_id: str, data: dict, *, expected_version: int | None = None) -> int: ...
    async def patch(self, collection: str, doc_id: str, fields: dict, *, expected_version: int | None = None) -> int: ...
    async def query(self, collection: str, filters: Sequence[tuple[str, str, Any]] = (), *,
                    order_by: str | None = None, descending: bool = False, limit: int | None = None) -> list[dict]: ...
    async def run_transaction(self, fn: Callable[["Txn"], Awaitable[T]]) -> T: ...
# Txn exposes the same get/put/patch bound to the transaction.
# Filter ops: "==", "!=", "<", "<=", ">", ">=", "in", "array_contains".

class EventBus(Protocol):
    async def publish(self, topic: str, payload: dict, attributes: dict[str, str]) -> None: ...
# attributes always include: correlation_id, root_trigger_id, event_type (or signal type),
# traceparent/tracestate when a trace is active (PRD §19.6).

class TaskQueue(Protocol):
    async def enqueue(self, queue: str, target_url: str, payload: dict,
                      delay_seconds: float, headers: dict[str, str]) -> str: ...
# Local adapter divides delay_seconds by settings.time_scale before sleeping.

class Clock(Protocol):
    def now(self) -> datetime: ...        # timezone-aware UTC

@dataclass
class Platform:
    settings: Settings
    store: DocumentStore
    bus: EventBus
    tasks: TaskQueue
    clock: Clock

def build_platform(settings: Settings | None = None, *,
                   http_client_factory: Callable[[], httpx.AsyncClient] | None = None) -> Platform: ...
# http_client_factory lets tests inject an ASGI-transport client so the local bus/queue
# deliver to in-process apps.
```

Local bus delivery map (Pub/Sub-push-compatible envelope `{"message": {"data": <b64 json>, "attributes": {...}}, "subscription": "local"}`):

- `commerce-events` → POST `{signal_worker_url}/internal/events/push`
- `business-signals` → POST `{agent_runtime_url}/internal/agent-runs/push`
- `agent-run-events` → no local subscriber; log at DEBUG.

All internal endpoints require header `X-Margvia-Internal: {settings.internal_token}` in local mode (GCP mode will use OIDC service-to-service auth; middleware accepts either).

### Event flow (identical local and GCP)

```
commerce_api: mutation → RawEvent persisted (events collection) → bus.publish("commerce-events", event)
signal_worker: /internal/events/push → idempotent state update → detectors → DetectorRun persisted
             → (if triggered) Signal persisted + incident open/update → bus.publish("business-signals", signal)
agent_runtime: /internal/agent-runs/push → ADK workflow run → tool calls via commerce_api
               /internal/actions/{tool} → action ledger + generated events → tasks.enqueue(verification)
agent_runtime: /internal/verifications/{id}/run → outcome → maintain/replan/rollback
```

### FakeGeminiLlm contract

`margvia_agents.llm.fake.FakeGeminiLlm(BaseLlm)` (subclass of `google.adk.models.base_llm.BaseLlm`, `model="fake-gemini"`), implements `generate_content_async`. It routes on a stage marker line `MARGVIA_STAGE: <ObjectiveCompiler|CommerceDirector|ActionPlanner|RiskAuditor|VerifierSummary>` that each agent's instruction template embeds, and returns deterministic, schema-valid JSON derived from the structured context in the request (never invented numbers — it echoes/derives from provided evidence). It fabricates deterministic `usage_metadata` (prompt_tokens = ceil(chars/4), candidates 120–400 by stage, thoughts_token_count included) so the entire cost pipeline runs locally. Switching to Vertex = `MARGVIA_MODEL_BACKEND=vertex` → agents get model string `gemini-3.7-flash` and env `GOOGLE_GENAI_USE_VERTEXAI=1` + project/location.

---

## File structure (target)

```
margvia/
├── pyproject.toml                  # uv workspace root (created Phase 0, owns nothing but dev deps)
├── uv.lock
├── .env.example
├── ruff.toml
├── pytest.ini                      # rootdir config, asyncio_mode = auto
├── scripts/
│   ├── dev_all.py                  # runs 3 uvicorn servers in ONE process (shared memory store) + seeds
│   └── seed.py                     # loads scenarios/seed_store output into the store
├── packages/
│   ├── platform/        margvia_platform/   {settings,ports,factory,local/{store,bus,tasks,clock},gcp/{firestore_store,pubsub_bus,cloudtasks_queue}}
│   ├── domain_models/   margvia_domain/     {ids,entities,goal,incident,plan,action,verification,summaries,enums}
│   ├── event_schemas/   margvia_events/     {envelope,types,factory}
│   ├── pricing_catalog/ margvia_pricing/    {catalog,cost,data/pricing_v1.json}
│   ├── observability/   margvia_obs/        {telemetry,spans,propagation,logging}
│   ├── forecasting/     margvia_forecasting/{formulas,forecast,montecarlo,affinity}
│   ├── detectors/       margvia_detectors/  {base,registry,materiality,cooldown,detectors/*7}
│   ├── simulator/       margvia_sim/        {effects,simulate}
│   ├── policy_engine/   margvia_policy/     {gate,ranking,reasons}
│   └── tool_gateway/    margvia_tools/      {params,catalog,executor,compensation,tools/*12}
├── services/
│   ├── commerce_api/    margvia_commerce/   {app,deps,routes/{goals,dashboard,incidents,actions,commerce,scenario,internal_actions},domain/{goal_service,event_service,dashboard_service,scenario_engine},security}
│   ├── signal_worker/   margvia_signals/    {app,ingest,state,pipeline}
│   └── agent_runtime/   margvia_agents/     {app,graph,agents/{objective_compiler,commerce_director,action_planner,risk_auditor},llm/{fake,factory},context,recorder,verifier,runner}
├── apps/web/                        # Next.js 15 (created Phase 0 via create-next-app, pnpm)
├── scenarios/
│   ├── seed_store/{generate.py,data/*.json}
│   ├── inventory_risk/scenario.json … checkout_friction/scenario.json (7)
│   └── weekly_autopilot/scenario.json
├── evals/{runner.py,diagnosis|planning|policy_compliance|tool_trajectories/cases/*.json}
├── docs/{architecture.md,gcp-connection.md,demo-script.md,build-log.md,devpost-story.md}
├── infra/terraform/*.tf  infra/deploy/{Dockerfile.*,deploy.md}
└── README.md
```

Each package/service has `pyproject.toml` (hatchling, flat layout) + `tests/`. All pyprojects are created in Phase 0 with dependencies pre-declared so parallel agents never touch shared files or the lockfile.

---

## Phase 0 — Workspace bootstrap (inline, no subagents)

- [ ] Root `pyproject.toml` (uv workspace, members `packages/*`, `services/*`; dev deps: pytest, pytest-asyncio, ruff, httpx).
- [ ] Per-package/service `pyproject.toml` ×13 with pinned deps (pydantic>=2.8, pydantic-settings, fastapi, uvicorn, httpx, numpy, google-adk==2.7.1, opentelemetry-sdk, opentelemetry-exporter-otlp, opentelemetry-exporter-gcp-trace, google-cloud-firestore, google-cloud-pubsub, google-cloud-tasks) and workspace-source cross-deps.
- [ ] `pytest.ini` (`asyncio_mode = auto`), `ruff.toml` (line-length 100, target py313), `.gitignore`, `.env.example`.
- [ ] `uv sync --all-packages` → lockfile.
- [ ] `pnpm create next-app apps/web` (TS, Tailwind, App Router, ESLint) + `swr` dep.
- [ ] Placeholder `__init__.py` per package so imports resolve before agents fill them.
- [ ] Commit: `chore: bootstrap uv workspace, package skeletons and Next.js app`.

## Phase 1 — Foundation packages (Workflow WF1, 5 parallel agents)

### Task 1.1: `packages/platform` (margvia_platform)
**Files:** Create `settings.py`, `ports.py`, `factory.py`, `local/store.py`, `local/bus.py`, `local/tasks.py`, `local/clock.py`, `gcp/firestore_store.py`, `gcp/pubsub_bus.py`, `gcp/cloudtasks_queue.py`, `tests/` (≥1 test module per adapter).
**Interfaces:** Produces exactly the contracts in "Locked cross-cutting contracts". GCP imports must be lazy (inside functions/`__init__` of the adapter) so local mode never imports google-cloud libs.
**Key behaviors:** InMemoryDocumentStore: per-collection dicts, `_version` starts at 1 and increments on write; `expected_version` mismatch → `VersionConflictError`; `run_transaction` = global asyncio lock + buffered writes with rollback on exception. LocalEventBus: builds the Pub/Sub-push envelope and POSTs to the delivery map via injected client factory; delivery failures are logged, never raised to the publisher (matches Pub/Sub decoupling). LocalTaskQueue: `asyncio.create_task(sleep(delay/time_scale) → POST)`; returns task id; keeps a registry for tests to flush (`await drain()`). Firestore adapter maps `run_transaction` to `AsyncClient.transaction()`, `_version` via read-check-write; honors `FIRESTORE_EMULATOR_HOST`. Pub/Sub adapter publishes with attributes; CloudTasks adapter creates HTTP tasks with OIDC token config read from settings (audience = target_url).
**Tests:** version conflict raised; transaction rollback restores state; local bus delivers pub/sub envelope to an ASGI test app; task queue honors time_scale; GCP adapters unit-tested with mocked clients (no network).
**Steps:** write failing tests → implement → `uv run pytest packages/platform/tests` → green.

### Task 1.2: `packages/domain_models` (margvia_domain)
**Files:** Create `ids.py`, `enums.py`, `entities.py` (Product, InventoryItem, Order+OrderItem, WebSession, Checkout, Campaign, Bundle, CustomerSegment, StorefrontConfig), `goal.py` (GoalContract per PRD §10.2 exactly: Objective, Horizon, HardConstraints, RiskConstraints, `allowed_actions: list[ToolName]`, `autonomy_mode`, `status: GoalStatus`, `version`), `incident.py` (Incident with state machine per §18: statuses OPEN, PLANNING, POLICY_BLOCKED, EXECUTING, MONITORING, RESOLVED, REPLANNING, ROLLING_BACK, ROLLED_BACK, FAILED; `transition(to)` validating §18 edges; priority enum §18; `locked_entity_ids`), `plan.py` (CandidatePlan §16.1, PlanStep, VerificationPolicy, SimulationResult §16.2, PolicyResult with `reason_codes: list[str]` + `evaluated_values: dict`), `action.py` (ActionRecord = full ledger §18 field list), `verification.py` (VerificationRun §24.4; outcomes SUCCESS, UNDERPERFORMING, HARMFUL, INCONCLUSIVE, POLICY_BREACH), `summaries.py` (ModelCallSummary §24.5 exactly incl. usage categories + `pricing_catalog_version` + `estimated_cost_usd`; AgentRunSummary §24.6; DetectorRun §13.3 exactly; BusinessSignal §13.1 exactly; BusinessSnapshot), `tests/`.
**Interfaces:** `ToolName` = Literal of the 12 tool names (§17 table). `DetectorDecision` = TRIGGERED, UPDATED_EXISTING_INCIDENT, SUPPRESSED, NO_MATERIAL_CHANGE. `ReasonCode` includes the 8 detector codes (§13.3) plus policy codes (Task 2.4). All models `model_config = ConfigDict(extra="forbid")`, serialized with `model_dump(mode="json")`.
**Tests:** GoalContract §10.3 validation rules (horizon 3–14 days, margin ∈ (0,1), budget ≥ 0, risk bounds, unregistered action, contradiction check, unsupported metric ⇒ `UNSUPPORTED_GOAL` error type); incident transition matrix legal/illegal; round-trip of every PRD JSON example (§10.2, §13.1, §13.3, §16.1, §16.2) parses without loss.

### Task 1.3: `packages/event_schemas` (margvia_events)
**Files:** Create `envelope.py` (RawEvent per §12.1: event_id, event_type, store_id, entity_ids, occurred_at, source, source_context, correlation_id, root_trigger_id, causation_ref `{artifact_type, artifact_id} | None`, trace_context `{trace_id, span_id} | None`, producer `{service, version}`, schema_version=1, payload), `types.py` (EventType literal of the 20 §12.2 types), `factory.py`.
**Interfaces (Produces):**
```python
def new_root_event(event_type, store_id, entity_ids, payload, *, source, producer_service, producer_version, occurred_at) -> RawEvent   # correlation_id=new corr id, root_trigger_id=own event_id, causation_ref=None
def new_child_event(parent: CausalCarrier, event_type, store_id, entity_ids, payload, *, source, producer_service, producer_version, occurred_at, causation: tuple[str, str]) -> RawEvent
# CausalCarrier = any object/dict with correlation_id + root_trigger_id
def action_caused_event(action_id, correlation_id, root_trigger_id, ...) -> RawEvent  # §12.5 shape
def envelope_attributes(event) -> dict[str,str]  # bus attributes incl. trace context via margvia_obs? NO — keep obs-free; caller merges.
```
**Tests:** root event self-references root_trigger_id; child inherits corr/root; tool event matches §12.5 example; unknown event_type rejected.

### Task 1.4: `packages/pricing_catalog` (margvia_pricing)
**Files:** Create `catalog.py`, `cost.py`, `data/pricing_v1.json`, `tests/`.
**Interfaces:** `PricingVersion(pricing_version_id, model_pattern, effective_from, usd_per_1m: {prompt, candidate, cached_content, tool_use_prompt, thought})`; `PricingCatalog.load_default()`, `catalog.resolve(model, at) -> PricingVersion`, `estimate_cost(usage: UsageBreakdown, model: str, at: datetime, catalog) -> CostEstimate(estimated_cost_usd: Decimal, pricing_catalog_version: str)`; `UsageBreakdown` mirrors §24.5 usage keys; missing usage ⇒ status `USAGE_UNAVAILABLE`, cost None. Seed data: two versions (v1 effective 2026-08-01, v2 effective 2026-09-15 with different prices) for `gemini-3.7-flash` with clearly-marked demo prices ($0.30/1M prompt, $2.50/1M candidate+thought, $0.075/1M cached, $0.30/1M tool_use — configurable demo values).
**Tests:** version resolution by effective date; deterministic Decimal math; historical recompute only via explicit flag (PRD §24.7); unknown model raises.

### Task 1.5: `packages/observability` (margvia_obs)
**Files:** Create `telemetry.py`, `spans.py`, `propagation.py`, `logging.py`, `tests/`.
**Interfaces:** `setup_telemetry(service_name: str, settings) -> None` (idempotent; telemetry mode off/console/otlp/gcp; gcp path lazily imports `opentelemetry-exporter-gcp-trace`); `business_span(name: str, ids: dict) -> ContextManager` adding `margvia.*` attributes (only IDs and numbers, never payload bodies — PRD §26 Security); `current_trace_ids() -> tuple[str|None, str|None]`; `inject_headers(headers: dict) -> dict` / `extract_context(headers) -> Context` (W3C traceparent); `attrs_inject(attributes: dict) -> dict` / `attrs_extract(attributes)` for bus messages; `setup_json_logging(service_name)` producing one-line JSON logs with §28 dimensions taken from a contextvar `log_context` (helper `bind_log_context(**ids)`); export failure must never raise (wrap exporters; test with a failing exporter).
**Tests:** span attribute filtering; traceparent round-trip via headers and via attributes; failing exporter does not propagate; JSON log contains bound ids.

Phase 1 gate: `uv run pytest packages` green; `uv run ruff check packages` clean. Commit `feat: foundation packages (platform ports, domain, events, pricing, observability)`.

## Phase 2 — Business-logic packages (WF2: forecasting first, then 4 parallel)

### Task 2.1: `packages/forecasting` (margvia_forecasting)
**Files:** `formulas.py`, `forecast.py`, `montecarlo.py`, `affinity.py`, `tests/`.
**Interfaces (Produces — all pure functions, §11 formulas verbatim):**
```python
def net_revenue(items: Iterable[LineItem]) -> Decimal            # Σ(price×qty − item_discount)
def cogs(items) -> Decimal;  def gross_margin_pct(net_rev, cogs) -> float
def available_inventory(on_hand: int, reserved: int) -> int
def forecast_daily_demand(recent_velocity: float, same_weekday_baseline: float) -> float   # 0.70/0.30
def adjusted_forecast(base: float, *, promotion_factor=1.0, price_effect_factor=1.0, placement_factor=1.0, seasonality_factor=1.0) -> float
def price_effect_factor(old_price, new_price, elasticity: float) -> float   # (new/old) ** elasticity, elasticity < 0
def projected_stockout_date(daily_forecasts: list[tuple[date, float]], available: int, inbound: list[tuple[date,int]], safety_stock: int) -> date | None
def stockout_probability(adjusted_daily_forecasts: list[float], available: int, safety_stock: int, *, seed: int, draws: int = 500) -> float   # numpy Poisson MC
def conversion_rate(completed_orders, eligible_sessions) -> float | None    # None if 0 sessions
def checkout_completion_rate(completed, started) -> float | None
def days_of_supply(available: int, adjusted_daily: float) -> float          # denom max(x, 0.1)
def campaign_incremental_profit(attributable_revenue, blended_margin_pct, spend) -> Decimal
def support(a_and_b, total) -> float; def confidence(a_and_b, with_a) -> float; def lift(conf, b_share) -> float
```
**Tests:** every formula against hand-computed values; MC determinism (same seed ⇒ same probability, seed=42 documented value asserted); edge cases (zero denominators).

### Task 2.2: `packages/detectors` (margvia_detectors) — after 2.1
**Files:** `base.py`, `registry.py`, `materiality.py`, `cooldown.py`, `detectors/{inventory_risk,conversion_drop,margin_floor,campaign_underperforming,bundle_opportunity,overstock,checkout_friction}.py`, `tests/` (one module per detector + gate + cooldown).
**Interfaces:**
```python
@dataclass
class DetectorContext:      # deterministic snapshot; built by signal_worker
    store_id: str; goal: GoalContract | None; state_version: int
    snapshot: BusinessSnapshot; open_incidents: list[Incident]
    cooldowns: dict[str, datetime]     # deduplication_key -> cooldown_until
    input_event_ids: list[str]; root_trigger_id: str; correlation_id: str
    now: datetime; config: DetectorConfig   # thresholds from scenario seed (§13.2 note)
class Detector(Protocol):
    name: ClassVar[str]; signal_type: ClassVar[str]
    def evaluate(self, ctx: DetectorContext) -> DetectorOutcome: ...
@dataclass
class DetectorOutcome:
    detector_run: DetectorRun            # ALWAYS produced (§13.3), decision+reason_code set
    signal: BusinessSignal | None        # only when decision == TRIGGERED / UPDATED_EXISTING_INCIDENT
REGISTRY: dict[str, Detector]            # all seven
def run_detectors(ctx) -> list[DetectorOutcome]
```
Materiality gate (§13.2): `estimated_impact >= max(100.0, 0.02 * projected_weekly_revenue)` AND affects goal AND eligible_actions>0 AND no equivalent open incident AND cooldown clear (or severity increased). Reason codes exactly §13.3. Hysteresis pairs per §13.4 (e.g. inventory activate >0.65 / resolve <0.40) live in `DetectorConfig` defaults matching §14 trigger tables (conversion: ≥100 sessions & ≥25% below baseline; margin: below min+0.01; campaign: ≥4 sim-hours & (≥100 recipients or ≥$20) & (profit<0 or conv ≥30% below); bundle: support≥.05, conf≥.20, lift≥1.5 + stock + margin-feasible; overstock: DoS>45 & age≥30 & not mitigated; checkout: ≥50 starts & ≥15pt below & ≥40% same reason). Cooldown defaults: 6h reactive / 24h opportunity (bundle_opportunity, overstock).
**Tests:** per detector: triggering fixture, below-threshold, below-materiality, cooldown-suppressed, duplicate-incident, severity-bypass; every outcome asserts persisted reason code + observed/threshold values.

### Task 2.3: `packages/simulator` (margvia_sim) — after 2.1
**Files:** `effects.py`, `simulate.py`, `tests/`.
**Interfaces:** `simulate_plan(plan: CandidatePlan, snapshot: BusinessSnapshot, goal: GoalContract, config: SimulationConfig, *, seed: int) -> SimulationResult` (§16.2 fields incl. `risk_adjusted_score` left 0 — ranking owns it). `effects.py`: per-tool deterministic effect models using seed-config elasticities/factors (price change → demand via elasticity & margin recompute; discount → demand uplift & margin hit; bundle create/pause → attach-rate effect; reorder/feature → placement_factor; campaign → reach×conv×AOV, spend; shipping threshold → completion uplift & shipping cost; checkout message → small completion uplift). Steps compose sequentially over a copied snapshot. `expected_downside` = pessimistic branch (configurable pessimism factor, default effects×0.25 minus costs); `confidence` = table per tool family from config.
**Tests:** each effect direction & magnitude vs hand-computed; 3-step composition; determinism under same seed; margin recomputation correct.

### Task 2.4: `packages/policy_engine` (margvia_policy) — after 1.2 (parallel w/ 2.2)
**Files:** `gate.py`, `ranking.py`, `reasons.py`, `tests/`.
**Interfaces:** `evaluate_plan(plan, sim: SimulationResult, goal: GoalContract, *, remaining_budget: Decimal, locked_entity_ids: set[str], registered_tools: set[str], rollback_available: bool = True) -> PolicyResult` — checks the nine §16.3 rules; reason codes: `MARGIN_BELOW_MINIMUM, BUDGET_EXCEEDED, PRICE_CHANGE_LIMIT, DISCOUNT_LIMIT, STOCKOUT_RISK_LIMIT, DOWNSIDE_LIMIT, CONFIDENCE_BELOW_MINIMUM, TOOL_NOT_ALLOWED, RESOURCE_LOCKED, NO_ROLLBACK_STRATEGY`; each failed rule records `{rule, limit, observed}` in `evaluated_values`. `rank_plans(scored: list[tuple[CandidatePlan, SimulationResult, PolicyResult]], *, downside_weight=0.5, action_cost_per_step=5.0) -> Ranking` computing §16.4 `risk_adjusted_score = rev×conf − 0.5×downside − op_cost`; returns `selected: CandidatePlan | None` (None ⇒ NO_ACTION when best ≤ 0 or none feasible) + full ordering.
**Tests:** one test per rule (pass + fail boundary); auditor-cannot-override is structural (gate runs before auditor — asserted in agent_runtime tests); NO_ACTION when best score ≤ 0; ranking arithmetic.

### Task 2.5: `packages/tool_gateway` (margvia_tools) — after 1.1/1.2/1.3 (parallel w/ 2.2)
**Files:** `params.py` (12 pydantic param models), `catalog.py`, `executor.py`, `compensation.py`, `tools/*.py` (one module per tool), `tests/`.
**Interfaces:**
```python
@dataclass
class ToolCallRequest:   # §17 required fields
    tool: ToolName; parameters: dict; action_id: str; plan_id: str; goal_id: str
    incident_id: str; signal_id: str | None; workflow_run_id: str; tool_call_id: str
    correlation_id: str; root_trigger_id: str; idempotency_key: str
    expected_resource_version: int | None
@dataclass
class ToolCallResult:    # §17 response fields
    status: Literal["SUCCESS","FAILED","SKIPPED_IDEMPOTENT"]; tool_call_id: str
    before_state: dict; after_state: dict; resource_version: int
    emitted_event_ids: list[str]; rollback_payload: dict; latency_ms: int
    error_code: str | None; trace_id: str | None; span_id: str | None
class ToolGateway:
    def __init__(self, platform: Platform, producer_version: str): ...
    async def execute(self, req: ToolCallRequest) -> ToolCallResult
    async def execute_plan(self, plan, ctx) -> PlanExecutionResult   # sequential; stop on failure;
        # compensate prior successes in reverse (own tool_call records); FAILED_PARTIAL if compensation fails
    async def rollback_action(self, action_id: str, *, requested_by: str) -> ToolCallResult
```
Each tool: validate typed params → preconditions (§17 table) → read current doc(s) with version check → capture before-state → mutate via `store.put(expected_version=...)` → build rollback payload (inverse op + before values) → emit child event(s) via `margvia_events.action_caused_event` + `bus.publish` → write immutable action-ledger record (`actions` collection, §18 field list) → wrap in `business_span("tool.execute", ids)`. Idempotency: `actions` queried by `idempotency_key`; hit ⇒ return stored result with status SKIPPED_IDEMPOTENT, no second effect. Tool→event map: price→`product.price_changed`, discount→`product.price_changed`, bundle ops→`storefront.layout_changed`, reorder/feature→`storefront.layout_changed`, campaign create/pause→`campaign.started`/`campaign.paused`, threshold/message→`storefront.layout_changed`.
**Tests:** per tool happy path + precondition failure; duplicate idempotency key ⇒ single effect; version conflict ⇒ FAILED `VERSION_CONFLICT`; 3-step plan with step-2 failure ⇒ step-1 compensated, statuses recorded; rollback restores before-state; every emitted event has §12.5 causation.

Phase 2 gate: all package tests green; commit `feat: business logic packages (forecasting, detectors, simulator, policy, tools)`.

## Phase 3 — Services (WF3, 3 parallel agents)

### WF3 frozen inter-service contracts (addendum, locked after Phase 2)

1. **business-signals message payload** (published by signal_worker, consumed by agent_runtime push endpoint):
   `{"trigger_type": "signal"|"daily_review"|"goal_activated", "store_id", "goal_id", "signal_id": str|null, "incident_id": str|null, "correlation_id", "root_trigger_id", "occurred_at"}` — attributes: `envelope_attributes`-style ids + `attrs_inject` trace context. signal_worker maps: `goal.activated` event → `goal_activated`; `goal.daily_review_due` → `daily_review` (only when §9.3 conditions warrant an agent run; otherwise persist a `NO_AGENT_NEEDED` DetectorRun-style skip record in `agent_runs`? No — record decision in a `detector_runs` doc with detector_name `daily_review_gate`); TRIGGERED detector signal → `signal`.
2. **commerce_api internal endpoints** (beyond §21): `POST /internal/plans/execute` body `{"plan": CandidatePlan, "context": PlanExecutionContext fields}` → `PlanExecutionResult` (ToolGateway.execute_plan server-side); `POST /internal/actions/rollback` body `{"action_id", "requested_by"}` → ToolCallResult. `POST /internal/actions/{tool_name}` body = ToolCallRequest JSON (path tool must match body tool). All internal routes require `X-Margvia-Internal` token.
3. **Snapshot pointer doc:** signal_worker maintains `business_snapshots/current_{store_id}` (latest BusinessSnapshot fields + `state_version`); history snapshots use `snap_*` ids. commerce_api dashboard reads the pointer doc.
4. **Config docs:** `stores/{store_id}` document carries fields `storefront` (per tool_gateway docstrings), `detector_config` (margvia_detectors DetectorConfig dump) and `simulation_config` (margvia_sim SimulationConfig dump), loaded from the scenario seed.
5. **Goal compile proxy:** commerce_api `POST /v1/goals/compile` → agent_runtime `POST /internal/compile` `{"source_text", "store_id"}` → GoalContract draft JSON (status `draft`) or `{"error": "UNSUPPORTED_GOAL", "explanation"}`.
6. **Verification scheduling:** agent_runtime creates the `verifications` doc, then `tasks.enqueue(queue_verification, f"{agent_runtime_url}/internal/verifications/{ver_id}/run", payload with causal ids, delay = window seconds)`. Local queue divides by `time_scale`.
7. **Write ownership:** commerce collections (products, inventory, orders, sessions, checkouts, campaigns, bundles, stores) are written ONLY via commerce_api/ToolGateway. signal_worker writes business_snapshots, detector_runs, signals, incidents(+events processed markers). agent_runtime writes plans, actions? NO — actions ledger is written by ToolGateway inside commerce_api; agent_runtime writes agent_runs, model_calls, verifications, plans, and incident status transitions (optimistic versions).

### Task 3.1: `services/commerce_api` (margvia_commerce)
**Files:** `app.py` (FastAPI factory `create_app(platform: Platform | None = None)`), `security.py`, `routes/goals.py`, `routes/dashboard.py`, `routes/incidents.py`, `routes/actions.py`, `routes/commerce.py`, `routes/scenario.py`, `routes/internal_actions.py`, `domain/goal_service.py`, `domain/event_service.py`, `domain/dashboard_service.py`, `domain/scenario_engine.py`, `tests/`.
**Endpoints:** ALL of §21 verbatim. Merchant: goals compile (proxies to agent_runtime `POST /internal/compile` and returns draft), goals CRUD/lifecycle (validator from margvia_domain; activation persists goal + emits `goal.activated` root event), `GET /v1/goals/current`, `GET /v1/goals/{id}/costs` (aggregates model_calls/agent_runs: per day + total; §24.7 levels), dashboard (§22.2 fields from snapshot + goal + incidents + cost aggregates), incidents list/detail, `GET /v1/incidents/{id}/trace` (assembles the full §22.3 timeline: events → detector_runs → signal → incident → agent_run(s) + model_calls → plans+sims+policy → actions → generated events → verifications, ordered, with trace refs), action detail, manual rollback (delegates to ToolGateway.rollback_action, records human intervention). Commerce events: §21 list — each persists domain change + RawEvent (envelope via margvia_events) + publish. Scenario Lab: §21 list (engine below). Internal: `POST /internal/actions/{tool_name}` → ToolGateway (auth middleware). Health: `GET /healthz`.
**Scenario engine:** loads `scenarios/<id>/scenario.json` (schema in Task 4.1); `reset` clears store collections & reseeds from seed_store; `run` plays timeline asynchronously with `time_scale`; `step` advances one timeline entry; `pause`; run state doc in `scenario_runs` (injected events, emitted signals, incidents, cost totals, status). Scenario events go through the NORMAL ingestion path (Core rule §23: raw events only). Daily reviews: timeline entries of type `advance_day` emit `goal.daily_review_due` root events.
**Tests (httpx ASGI + in-memory platform):** goal lifecycle incl. §25 goal criteria (single active goal, no action before confirm, pause semantics); each commerce endpoint persists event with valid envelope; idempotent event POST (same event_id) no-ops; dashboard math; incident trace endpoint returns complete ordered chain on a fixture; internal auth rejects missing token.

### Task 3.2: `services/signal_worker` (margvia_signals)
**Files:** `app.py`, `ingest.py`, `state.py`, `pipeline.py`, `tests/`.
**Behavior:** `POST /internal/events/push` (accepts Pub/Sub push envelope; extracts trace context from attributes) → `ingest.handle(event)`: idempotency guard (processed marker per event_id inside transaction), transactional aggregate updates in `state.py` (BusinessSnapshot doc in `business_snapshots` + `current` pointer: rolling 7d revenue/COGS/margin, sales velocity per SKU (7d + same-weekday 60d), conversion window (current vs baseline), checkout window + abandon reasons, campaign metrics, marketing spend, inventory ages, `state_version` increment) → build `DetectorContext` (config from store doc `stores/demo_store.detector_config`, seeded) → `run_detectors` → persist every DetectorRun → for TRIGGERED: persist signal, open/update incident transactionally (dedup key §13.4, one open incident per key, severity/evidence update path, priority §18), publish signal to `business-signals` with trace + causal attributes → for suppressed: persist DetectorRun only. `POST /healthz`.
**Tests:** replay same event twice ⇒ identical state, one DetectorRun set (§25 monitoring criteria); each aggregate update vs hand-computed; incident dedup (second signal same key updates, not duplicates); trace context propagates from attributes into spans (span exists w/ extracted parent — use in-memory exporter); 1,000-event batch produces 0 model calls (structural: worker has no LLM dep) and <5s eval per event.

### Task 3.3: `services/agent_runtime` (margvia_agents)
**Files:** `app.py`, `graph.py`, `agents/objective_compiler.py`, `agents/commerce_director.py`, `agents/action_planner.py`, `agents/risk_auditor.py`, `agents/schemas.py` (strict output schemas: Diagnosis, CandidatePlanSet, RiskAudit, CompiledGoal, VerifierSummary), `llm/fake.py` (FakeGeminiLlm per locked contract), `llm/factory.py` (`get_model(settings)` → FakeGeminiLlm() | "gemini-3.7-flash"), `context.py` (LoadContext: builds §15.4 structured context from store), `recorder.py` (ADK callbacks/hooks → ModelCallSummary per model response using `usage_metadata` + margvia_pricing; AgentRunSummary lifecycle — run cannot complete until summary finalized §15.5), `runner.py` (bounded run: new `workflow_run_id`, maps ADK session/invocation ids, OTel trace via margvia_obs, sequence: LoadContext → CommerceDirector → ActionPlanner → per-candidate simulate (margvia_sim) → policy gate (margvia_policy) → RiskAuditor (only surviving plans; cannot resurrect failures — structural) → PlanSelector (ranking) → ActionExecutor (HTTP to commerce_api `/internal/actions/{tool}` per step with §17 headers/fields) → ScheduleVerification (tasks.enqueue → `/internal/verifications/{id}/run`, delay from plan.verification window ÷ time_scale) → finalize summaries; schema violation ⇒ 1 repair retry ⇒ `FAILED_SCHEMA`, no tools §15.3), `verifier.py` (deterministic metric evaluation vs baseline → outcome §9.5; SUCCESS resolve; UNDERPERFORMING replan (max 2, counter on incident); HARMFUL rollback+replan; INCONCLUSIVE extend once; POLICY_BREACH rollback+critical; each verification is a NEW bounded trace linked via ids + span link §9.5/§24.3), `tests/`.
**Endpoints:** `POST /internal/agent-runs/push` (signal envelope), `POST /internal/agent-runs` (direct trigger: `{trigger_type: "signal"|"daily_review"|"goal_activated", ref_id}`), `POST /internal/compile` (Objective Compiler; deterministic validator after LLM draft; unsupported ⇒ `UNSUPPORTED_GOAL`), `POST /internal/verifications/{verification_id}/run`, `GET /healthz`.
**FakeGeminiLlm outputs:** ObjectiveCompiler: parses the §1 demo sentence pattern via regex into §10.2 contract (margin %, budget $, stockout aversion); CommerceDirector: diagnosis echoing signal evidence + urgency from severity; ActionPlanner: 2–4 candidates derived from `eligible_actions` on the signal (templates per signal type mirroring §14 principal actions; always includes NO_ACTION when config `include_no_action`); RiskAuditor: flags plans whose steps touch entities in `locked_entity_ids` or duplicate steps; VerifierSummary: one-sentence outcome summary. All JSON, schema-valid, deterministic given input.
**Tests:** full run over a fixture signal (in-memory platform + ASGI commerce_api stub or real app): produces AgentRunSummary with model_call_count == persisted ModelCallSummaries, tool calls == ledger entries, tokens sum correctly, cost = Σ(call costs) (§27 traceability tests); schema-repair path (fake returns invalid once) ⇒ retry then FAILED_SCHEMA on second failure, zero tool calls; daily review NO_ACTION path; verification outcomes each mapped to correct next step; replan cap = 2 enforced; policy-blocked plans never reach auditor input set.

Phase 3 gate: service tests green; `scripts/dev_all.py` runs and `curl localhost:8001/healthz` etc. Commit `feat: commerce api, signal worker and ADK agent runtime`.

## Phase 4 — Seeds, scenarios, web app (WF4)

### Task 4.1: Seed store + 8 scenario definitions
**Files:** `scenarios/seed_store/generate.py` + committed `data/{products,inventory,segments,campaigns_history,orders_60d,sessions_60d,checkouts_60d,storefront,detector_config,simulation_config}.json`; `scenarios/<name>/scenario.json` ×8; `scripts/seed.py`.
**Seed content:** 12 personal-care products, 3 categories (hair/skin/body), costs/prices/stock/safety_stock/elasticity per product; 60 days of orders+sessions+checkouts generated with `numpy.random.default_rng(20260819)` with weekday seasonality and product affinities (documented pairs so bundle detector has real lift); 3 segments; 2 historical campaigns.
**scenario.json schema:** `{scenario_id, title, description, goal_text (the §1 sentence), timeline: [{at_offset_s | day, kind: "event"|"advance_day"|"expect", endpoint, payload, note}], time_scale, expected: {signal_type, min_actions, ...}}`. The 7 individual scenarios inject the §14 trigger conditions via raw events ONLY (e.g. inventory_risk: burst of orders + `inventory.adjusted` shrinkage). `weekly_autopilot`: activation → 7 accelerated days → ≥3 material changes, 1 forced replan (campaign turns bad), 1 forced rollback (harmful conversion effect), final report (§23).
**Tests:** generator determinism (hash of outputs stable); seed loads into memory store; each scenario.json validates against schema.

### Task 4.2: Web app — storefront + API client (sequential base)
**Files:** `apps/web/src/lib/api.ts` (typed client for every §21 endpoint), `src/lib/types.ts` (mirror of wire DTOs), `src/app/(storefront)/page.tsx`, `product/[id]/page.tsx`, `src/components/storefront/*`, `src/components/motion/SmoothScrollProvider.tsx`; layout/nav.
**Behavior:** §22.5 — grid ordered by storefront config, featured hero, bundle cards with pricing, discount badges, free-shipping banner + checkout message from config; SWR polling (2s) so tool mutations are visibly live.
**Motion (locked decision):** deps `gsap`, `@gsap/react`, `lenis` are already installed. Lenis smooth scroll applies to the **storefront route group ONLY** via `SmoothScrollProvider` ('use client', `lenis/react`), synced to GSAP's ticker (`gsap.ticker.add(t => lenis.raf(t * 1000))`; `lenis.on('scroll', ScrollTrigger.update)`; `gsap.ticker.lagSmoothing(0)`). Use `useGSAP` for lifecycle. Hero/bundle reveals with ScrollTrigger; product reorder and featured swap animate with GSAP FLIP when SWR data changes. Call `ScrollTrigger.refresh()` after data-driven height changes. Respect `prefers-reduced-motion`: disable Lenis and collapse tweens to instant. Inner `overflow` containers get `data-lenis-prevent`.

### Task 4.3: Web app — Merchant Console (after 4.2)
**Files:** `src/app/console/{page,goal/page,incidents/page,incidents/[id]/page,actions/[id]/page}.tsx`, `src/components/console/*`.
**Motion:** NO Lenis on Console routes (native scroll; data-dense operational UI). GSAP micro-animations only: dashboard counter ticks on value change, sequential stage reveal in the incident timeline, subtle status-badge transitions. All gated by `prefers-reduced-motion`.
**Behavior:** Goal page §22.1 (NL objective, parsed editable contract fields, confirm-to-activate, pause/resume/cancel); Dashboard §22.2 (all 12 items incl. model calls + estimated cost); Incident timeline §22.3 (exact stage sequence rendered from `/v1/incidents/{id}/trace`); Plan detail §22.4 (root trigger, evidence, candidates + sims + rejections w/ reason codes + evaluated values, model calls per stage w/ tokens+cost, before/after, generated events, verification, rollback button, Cloud Trace deep-link `https://console.cloud.google.com/traces/list?tid={trace_id}` rendered whenever trace_id exists). Concise rationales only — no CoT (§22.4).

### Task 4.4: Web app — Scenario Lab (after 4.2, parallel w/ 4.3)
**Files:** `src/app/lab/{page,runs/[id]/page}.tsx`, `src/components/lab/*`.
**Behavior:** §23 controls: scenario list, reset/run/step/pause buttons, live run view (injected raw events w/ payload viewer, current state, DetectorRuns incl. suppressions w/ reason codes, signals, incident links, model calls/tokens/cost totals, tool calls, business trace + technical trace refs). Developer-level detail lives here (§22.4 note). Motion: same rule as Console — no Lenis, GSAP micro-animations only (e.g. new-event slide-in on the live feed), gated by `prefers-reduced-motion`.

Phase 4 gate: `pnpm --dir apps/web build` passes; manual smoke via dev_all + pnpm dev. Commit.

## Phase 5 — Integration, evals, E2E scenario validation (WF5)

### Task 5.1: Cross-service integration test harness
**Files:** `tests/integration/conftest.py` (root-level `tests/` dir wired in root pytest config; builds ONE shared in-memory Platform, mounts the three ASGI apps, injects ASGI client factory into bus/tasks), `tests/integration/test_pipeline.py`, `test_traceability.py`, `test_verification.py`.
**Covers (§27 integration list):** raw event → state; state → DetectorRun; DetectorRun → signal/suppression; signal → incident; incident → plan; plan → sim → policy; plan → tools → ledger; tools → causally-linked events; action → task → verification; verification → terminal state; trace propagation over HTTP/bus/tasks (in-memory span exporter asserts same trace parentage); deferred verification new-trace-with-link; model call → ModelCallSummary → AgentRunSummary roll-up; cost roll-ups exact (call→run→incident→goal, no double counting §27); orphan check (every action/verification/model_call reachable from its goal); no full prompt bodies in any persisted doc (scan).

### Task 5.2: Scenario E2E runner + fixes
**Files:** `tests/e2e/test_scenarios.py` — parametrized over the 7 scenarios + weekly_autopilot, executed through the scenario engine at high time_scale against the in-process trio.
**Asserts the §25 "Seven workflows" 23-point definition of done** per scenario, and for weekly_autopilot the §5 demo goals (≥3 materially different plans, ≥1 replan, ≥1 rollback/replacement, margin ≥30%, spend ≤$300, no stockout, revenue ≥ baseline+5% on seeded data, full causal trail, no manual approvals). This task is a fix-loop: agents iterate seeds/thresholds/fake-planner templates until green.

### Task 5.3: Evals
**Files:** `evals/runner.py` (+ `evals/README.md`), `evals/{diagnosis,planning,policy_compliance,tool_trajectories}/cases/*.json` (≥6 cases each incl. no-action cases and a poisoned tool-allowlist case).
**Interfaces:** `uv run python evals/runner.py [--suite X] [--backend fake|vertex]` → per-case PASS/FAIL + summary table + JSON report; case schema `{case_id, suite, input: {signal|context}, expected: {schema|selected_tools|decision|violations}}`. Runs green on fake backend; vertex backend is the GCP-day switch.

Phase 5 gate: `uv run pytest` fully green at root. Commit.

## Phase 6 — Infra-as-code + docs (WF6, parallel; nothing applied)

### Task 6.1: Terraform + deploy artifacts
**Files:** `infra/terraform/{versions.tf,variables.tf,apis.tf,firestore.tf,pubsub.tf,tasks.tf,scheduler.tf,run.tf,iam.tf,monitoring.tf,outputs.tf}`, `infra/deploy/{Dockerfile.commerce_api,Dockerfile.signal_worker,Dockerfile.agent_runtime,Dockerfile.web,build.ps1,build.sh,deploy.md}`, `.dockerignore`.
**Content:** enable services (run, firestore, pubsub, cloudtasks, cloudscheduler, aiplatform, trace, logging, monitoring, telemetry OTLP, secretmanager); Firestore native DB + §20 composite indexes; 3 topics + push subscriptions (commerce-events→signal_worker, business-signals→agent_runtime) with OIDC; 2 Task queues; Scheduler jobs (daily review cron → commerce_api emit endpoint, horizon check); 4 Cloud Run services min-instances 0 (§26) with per-service least-privilege SAs (§26 security: agent SA has NO firestore write on commerce collections — datastore.viewer + invoker only); billing alert (budget resource, variable-gated); outputs = service URLs. `terraform validate` must pass with dummy project var. Dockerfiles: uv-based multi-stage for Python (`uv sync --frozen --package …`), node multi-stage for web.

### Task 6.2: Docs + runbook
**Files:** `README.md` (quickstart local: `uv sync`, `uv run python scripts/dev_all.py`, `pnpm --dir apps/web dev`, run a scenario; test commands; repo map; hackathon checklist §32 status table), `docs/architecture.md` (+ mermaid diagrams: service topology, event flow, ADK graph §15.1, 3-layer observability §24.2), `docs/gcp-connection.md` (**the "solo conectar GCP" runbook**: prerequisites; `gcloud auth`; terraform apply; build/push images; env matrix table — exactly which MARGVIA_* / GOOGLE_* vars flip each port from local→gcp; Vertex smoke test; scheduler activation; Cloud Trace verification; what was already tested locally vs what needs first-time-on-GCP validation), `docs/demo-script.md`, `docs/build-log.md`, `docs/devpost-story.md` (skeleton, facts-only rule §7.10).

## Phase 6.5 — GCP-day code gaps found by the infra agent (fix before/within WF7)

- [x] (a) `signal_worker` internal auth only accepts the exact `X-Margvia-Internal` header; Pub/Sub push cannot send custom headers. Add gcp-mode bearer acceptance (same conditional `agent_runtime` already has) to its require_internal. Done: `require_internal` accepts an `Authorization: Bearer` request when `settings.mode == "gcp"`; local mode unchanged (3 tests: gcp bearer accepted, gcp no-credentials 401, local bearer-only 401).
- [x] (b) `margvia_platform.factory` never passes `service_account_email` to `CloudTasksQueue`; the Cloud Tasks API requires it for HTTP-target OIDC. Add a settings field (e.g. `tasks_service_account_email: str | None`) threaded through build_platform. Done: `MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL` → `Settings.tasks_service_account_email` → `build_platform` → `CloudTasksQueue(service_account_email=...)`, which adds the key to the task's `oidc_token` only when set (audience-only otherwise). `run.tf` populates it from `google_service_account.agent_runtime.email`; `iam.tf` already had the actAs + run.invoker grants.
- [x] (c) commerce_api's goal-compile proxy sends no Google ID token while agent_runtime ingress is IAM-gated on GCP. Add a gcp-mode id-token client (google.auth fetch, lazy import) to the proxy call path. Done: `margvia_commerce/idtoken.py` (`GoogleIdTokenProvider` + `internal_call_headers`), lazy `google.auth` import, per-audience cache with 300s refresh slack, audience = the agent_runtime base URL; credential failure returns 503 `AGENT_RUNTIME_AUTH_UNAVAILABLE` instead of an unauthenticated call. Local-mode headers byte-for-byte unchanged.
- [x] (d) Docs reconciliation: `docs/gcp-connection.md` §3–4 described Terraform/Dockerfiles by intent (they did not exist yet); update references to the real files in infra/, and un-flag the evals commands once evals/runner.py lands. Done: §3 is now a per-file map of the 11 real `.tf` files (incl. the secret-first / two-phase apply order and the honest `datastore.user` caveat), §4 documents the real `build.sh` / `build.ps1` + the four Dockerfiles, §5 gained `MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL` and the three `os.environ`-only vars `run.tf` sets, §6 carries the real `evals/runner.py` contract (suites, exit codes, `evals/out/report.json`, vertex caveats) and §7 states the real Scheduler target + its PRD deviation.
- [x] (e) Optional GCP-day optimization noted: apps/web `next.config.ts` lacks `output: "standalone"` (Dockerfile.web ships full node_modules). Done: `output: "standalone"` set (build re-verified, emits `.next/standalone/server.js`); `infra/deploy/Dockerfile.web` runner now copies `.next/standalone` + `.next/static` + `public` and runs `node server.js` with `HOSTNAME=0.0.0.0`.

## Phase 7 — Adversarial review & acceptance audit (WF7)

- [ ] Review agents (correctness, PRD-acceptance §25/§27, security §26, traceability §24.9) sweep the diff; findings verified adversarially; confirmed issues fixed.
- [ ] Run full battery: `uv run pytest`, `uv run ruff check .`, `pnpm --dir apps/web build`, `terraform validate`.
- [ ] Final commit.

## What remains GCP-only (by design)

1. Create GCP project + billing; `gcloud auth application-default login`.
2. `terraform apply` (infra 100% written).
3. Build & push the 4 images; deploy Cloud Run (scripts written).
4. Flip env: `MARGVIA_MODE=gcp MARGVIA_STORE=firestore MARGVIA_BUS=pubsub MARGVIA_TASKS=cloudtasks MARGVIA_MODEL_BACKEND=vertex MARGVIA_TELEMETRY=gcp` + `GOOGLE_CLOUD_PROJECT`.
5. First real Gemini 3.7 Flash smoke test + eval suite on `--backend vertex`.
6. Cloud Scheduler jobs live; Cloud Trace/Logging visual proof for the demo video.
