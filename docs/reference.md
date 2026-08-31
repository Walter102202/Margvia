# Reference card

One page of the registries and surfaces you otherwise grep for. Everything here is
extracted from the code (paths given per section); the cross-registry relationships are
guarded by `tests/test_registry_sync.py`. Deeper reading: `docs/architecture.md`,
`docs/prd-index.md`, `docs/gcp-connection.md`.

## Names: directory ≠ distribution ≠ import

The pyproject **distribution** name (dashes — what Dockerfiles and `uv` speak) differs
from the **import** name (underscores) for every member:

| Directory | Distribution | Import |
| --- | --- | --- |
| `packages/detectors` | `margvia-detectors` | `margvia_detectors` |
| `packages/domain_models` | `margvia-domain` | `margvia_domain` |
| `packages/event_schemas` | `margvia-events` | `margvia_events` |
| `packages/forecasting` | `margvia-forecasting` | `margvia_forecasting` |
| `packages/observability` | `margvia-obs` | `margvia_obs` |
| `packages/platform` | `margvia-platform` | `margvia_platform` |
| `packages/policy_engine` | `margvia-policy` | `margvia_policy` |
| `packages/pricing_catalog` | `margvia-pricing` | `margvia_pricing` |
| `packages/simulator` | `margvia-sim` | `margvia_sim` |
| `packages/tool_gateway` | `margvia-tools` | `margvia_tools` |
| `services/agent_runtime` | `margvia-agents` | `margvia_agents` |
| `services/commerce_api` | `margvia-commerce` | `margvia_commerce` |
| `services/signal_worker` | `margvia-signals` | `margvia_signals` |

## The 14 gateway tools

`packages/tool_gateway/margvia_tools/catalog.py` (`TOOL_CATALOG`); the PRD section 17
dozen plus `request_restock` (the one tool that resolves a supply constraint instead
of dampening demand around it) and `update_product_status` (the one that concedes it —
stop selling what the store cannot ship — and a product off sale forecasts zero demand in
every later run: its pre-pause velocity is held as paused demand that only a plan putting it
back on sale releases, `margvia_sim.effects.build_state`; the verifier reads it the same way).
All are reversible except `rollback_action`,
which is system-initiated (never merchant-granted, hence absent from
`COMPILER_ALLOWED_ACTIONS`):

`update_product_price` · `update_product_discount` · `create_bundle` · `pause_bundle` ·
`replace_bundle_product` · `reorder_storefront` · `set_featured_product` ·
`create_campaign` · `pause_campaign` · `update_free_shipping_threshold` ·
`update_checkout_message` · `request_restock` · `update_product_status` · `rollback_action`

## The Shopify outbound registries (real-store mode)

Three registries in `packages/tool_gateway/margvia_tools/` — `shopify/operations.py`,
`compensation.py` at the package root, `shopify/reversal.py` — held to each other and to the
field map (`margvia_domain/shopify_map.py`) by `tests/test_shopify_map.py`; PRD section
35.11–35.14, `docs/shopify-tools.md` for the prose.

**The 19 atomic operations** (`shopify/operations.py`, `OPERATIONS`; one Admin mutation each,
scope and inverse declared):

`set_variant_price` · `set_product_status` · `set_product_collections` ·
`set_inventory_quantity` · `adjust_inventory_quantity` · `create_inventory_transfer` ·
`delete_inventory_transfer` · `create_free_shipping_discount` · `update_free_shipping_discount` ·
`create_bxgy_discount` · `update_bxgy_discount` · `set_discount_active` ·
`set_discount_inactive` · `set_collection_sort_manual` · `reorder_collection_products` ·
`set_shop_metafield` · `upsert_marketing_activity` · `delete_marketing_activity` ·
`report_marketing_engagement`

Three have no inverse (`delete_inventory_transfer`, `delete_marketing_activity`,
`report_marketing_engagement`); `report_marketing_engagement` is the one operation no writer
method composes, named in the test so the exception cannot grow.

**`INVERTIBLE_IN_STORE`** (`compensation.py`): the closed set of `ShopifyWriter` methods a
rollback may call — `set_price`, `set_product_active`, `set_inventory`, `adjust_inventory`,
`set_free_shipping_threshold`, `set_shop_metafield`, `upsert_campaign`, `delete_campaign`,
`reorder_featured`, `set_discount_active`, `update_bundle_discount`, `delete_transfer`. The
executor refuses any other name (`ROLLBACK_STORE_INVERSE`).

**`STORE_REVERSALS`** (`shopify/reversal.py`): one entry per reversible tool (13) naming its
document family and the fields it changes; `project_store_state` turns the document a rollback
restores into the store calls that make the store equal to it. Families: `products`
(price/discount/status tools), `bundles` (create, pause, replace), `storefront` (reorder,
featured, threshold, checkout message), `campaigns` (create, pause), `inventory`
(`request_restock`). `NO_STORE_REVERSAL` must stay empty. Point 10 of the tool checklist in
`CLAUDE.md`: a tool missing here rolls back in Margvia and leaves the store changed, and
`test_every_reversible_tool_has_a_store_reversal` names it.

## The 9 policy-gate rules (10 reason codes)

`packages/policy_engine/margvia_policy/reasons.py`; PRD section 16.3. Nine rules map to
ten codes because the price/discount limit rule splits per change family:

| Reason code | Rule |
| --- | --- |
| `MARGIN_BELOW_MINIMUM` | Expected gross margin is below the minimum. |
| `BUDGET_EXCEEDED` | Total projected marketing spend exceeds the remaining budget. |
| `PRICE_CHANGE_LIMIT` | A price change exceeds its limit. |
| `DISCOUNT_LIMIT` | A discount change exceeds its limit. |
| `STOCKOUT_RISK_LIMIT` | Post-action stockout probability exceeds the maximum. |
| `DOWNSIDE_LIMIT` | Expected downside exceeds the merchant's limit. |
| `CONFIDENCE_BELOW_MINIMUM` | Confidence is below the minimum. |
| `TOOL_NOT_ALLOWED` | A requested tool is not allowed. |
| `RESOURCE_LOCKED` | A product or campaign is locked by a higher-priority incident. |
| `NO_ROLLBACK_STRATEGY` | A step lacks a valid rollback strategy when rollback is required. |

## The 7 detectors

`packages/detectors/margvia_detectors/registry.py` (PRD section 14 order). Careful:
`detector.name` ≠ `detector.signal_type`, and two pairs of detectors share a priority.
An active hard-constraint breach overrides any of these to `HARD_CONSTRAINT_BREACH` (1);
`GOAL_OFF_TRACK_DAILY_REVIEW` (6) is reserved for the daily review — no run mints it today (daily-review runs are incident-less).

| Detector (`name`) | Emits (`signal_type`) | Incident priority |
| --- | --- | --- |
| `inventory_risk` | `inventory_plan_at_risk` | `IMMINENT_STOCKOUT_OR_HARMFUL_ACTION` (2) |
| `conversion_drop` | `conversion_drop_detected` | `CHECKOUT_OR_CONVERSION_DEGRADATION` (4) |
| `margin_floor` | `margin_floor_at_risk` | `MARGIN_RISK` (3) |
| `campaign_underperforming` | `campaign_underperforming` | `CAMPAIGN_UNDERPERFORMANCE` (5) |
| `bundle_opportunity` | `bundle_opportunity_detected` | `PROACTIVE_OPPORTUNITY` (7) |
| `overstock` | `overstock_risk_detected` | `PROACTIVE_OPPORTUNITY` (7) |
| `checkout_friction` | `checkout_friction_detected` | `CHECKOUT_OR_CONVERSION_DEGRADATION` (4) |

Every signal type also has goal-relevance wording (direct constraint vs indirect
net-revenue effect) in `margvia_domain.summaries` — `DIRECT_CONSTRAINT_BY_SIGNAL` /
`INDIRECT_EXPLANATION_BY_SIGNAL`, shared by the materiality gate, the v1-signal
backfill and the eval fixtures. A new detector needs an entry there too
(`test_registry_sync.py` fails otherwise).

## HTTP surface (as served, not as specced)

Dumped from the FastAPI apps' OpenAPI. `/internal/*` routes require the
`X-Margvia-Internal` token; everything else is the public PRD section 21 surface.
Route-order gotcha: `/internal/actions/rollback` is declared before
`/internal/actions/{tool_name}` — keep it that way.

**commerce_api :8001** (`margvia_commerce.app`)

```
POST /v1/goals/compile            POST /v1/goals
POST /v1/goals/{id}/activate      POST /v1/goals/{id}/pause
POST /v1/goals/{id}/resume        POST /v1/goals/{id}/cancel
GET  /v1/goals/current            GET  /v1/goals/{id}/costs
GET  /v1/goals/{id}/summary       GET  /v1/goals/{id}/marketing-ledger
GET  /v1/goals/{id}/briefs        GET  /v1/goals/{id}/briefs/{business_date}
GET  /v1/dashboard                GET  /v1/dashboard/sales
GET  /v1/dashboard/today          (today's orders/units/revenue/top sellers vs same weekday last week, same elapsed window)
GET  /v1/incidents                GET  /v1/incidents/{id}
GET  /v1/incidents/{id}/trace     GET  /v1/detector-runs
POST /v1/incidents/{id}/messages  GET  /v1/incidents/{id}/thread
POST /v1/goals/{id}/amendments/{amendment_id}/confirm
POST /v1/goals/{id}/amendments/{amendment_id}/decline
GET  /v1/operating-summary        GET  /v1/decisions
GET  /v1/decisions/{id}
GET  /v1/actions/{id}             POST /v1/actions/{id}/rollback
POST /v1/orders                   POST /v1/sessions
POST /v1/checkouts                POST /v1/inventory/adjustments
POST /v1/inventory/inbound        POST /v1/products/{id}/cost
POST /v1/campaigns/{id}/metrics   GET  /v1/storefront
POST /v1/storefront/purchases
GET  /v1/scenarios                GET  /v1/scenarios/runs/{run_id}
GET  /v1/scenarios/runs/{run_id}/events
GET  /v1/scenarios/runs/{run_id}/causal-feed
POST /v1/scenarios/{id}/reset     POST /v1/scenarios/{id}/run
POST /v1/scenarios/{id}/step      POST /v1/scenarios/{id}/pause
POST /v1/scenarios/{id}/continue
GET  /v1/sandbox/perturbations    POST /v1/sandbox/perturbations/{recipe_id}
POST /internal/actions/rollback   POST /internal/actions/{tool_name}
POST /internal/plans/execute      POST /internal/reviews/daily-due
POST /internal/goals/{id}/amendments
POST /internal/history/bootstrap-configuration
POST /internal/history/import     POST /internal/history/import-shopify-orders
POST /v1/shopify/webhooks         POST /internal/shopify/sync-catalog
GET  /v1/shopify/activity         (recent Shopify events + the detector runs they triggered; empty capability when the flag is off)
GET  /healthz
```

The three `/internal/history/*` routes (`routes/history.py`, PRD section 35.15) state a
store's past and are exempt from `require_simulated_store`; all three answer
`{"status": "ok", "counts": {...}}` and none publishes on the bus.
`bootstrap-configuration` runs `ScenarioEngine.load_seed(configuration_only=True)` —
segments, detector thresholds, simulation constants, the storefront with its product
references blank; no products, inventory, campaigns or history — and answers
`{segments}`. `import` takes an `extra="forbid"` body of `orders`/`sessions`/`checkouts`
(the public ingestion payloads) and answers `{orders, sessions, checkouts,
already_imported}`. `import-shopify-orders?days=N` (default 60) reads the connected
store's paid orders and answers `{orders, already_imported, skipped_unpaid,
skipped_unlinked, skipped_malformed, line_items}`; it is the only one of the three that is
real-store-mode-only — 409 when the flag is off, 503 when no Admin client is attached.

The two `shopify` routes exist only when `MARGVIA_SHOPIFY_ENABLED=true`
(flag-gated real-store mode, docs/shopify-connection.md): the webhook route is
authenticated by the Shopify HMAC over the raw body rather than the internal
token, then restricted to the configured shop and single inventory location;
the sync route is a normal `/internal` route. Only paid Shopify orders become
realized revenue, and Shopify inventory snapshots—not order deltas—own real-store
`on_hand`.

**Outbound merchant channel** (`margvia_agents.channels`, design extension;
docs/telegram-channel.md): `ConsoleThreadChannel` (default) or `TelegramChannel`
(`MARGVIA_TELEGRAM_ENABLED=true`), selected in `agent_runtime` `app.py`. Fired by
code at exactly four points — `ACTION_EXECUTED` after a successful plan
execution, `ROLLED_BACK` after the verifier's rollback, `POLICY_BLOCKED` through
the existing intervention request, and `STOCK_EXHAUSTED` when a storefront purchase
drains a SKU to zero (a business fact sent by the push handler with no ADK run,
`margvia_agents.notices.announce_stock_exhausted`) — never a tool the model can pick,
outbound only, best-effort; the delivery outcome is persisted (`incidents.notifications`
/ `intervention_requests.channel_delivery`) and shown as the `notification_sent`
trace stage. A bounded run's `workflow_run_id` is derived from the trigger
identity (`margvia_agents.runner.derive_workflow_run_id`), so a redelivery maps
to the same Tool Gateway idempotency keys.

`GET /v1/storefront` includes business-time `as_of`, `purchases_enabled`, and
`inventory_by_sku` (`available` plus `in_stock`/`out_of_stock`). Simulated mode credits inbound
lots whose ETA has arrived without materializing them into `on_hand`; Shopify mode exposes only
authoritative synchronized `on_hand - reserved`. `POST /v1/storefront/purchases` accepts a UUID,
product ID and quantity 1–5. It commits order + inventory + root event atomically, answers 201 (or
200 for an exact replay), and publishes after the shopper response is prepared. A retry with an
unprocessed event republishes it; the Signal Worker marker prevents duplicate downstream work.

When Shopify is enabled the storefront still shows stock but returns `PURCHASES_DISABLED` and
hides purchase controls. Public simulated orders, inventory adjustment/inbound, Scenario Lab
reset/run/step/continue and sandbox injection return `SHOPIFY_AUTHORITATIVE_MODE`; verified
Shopify webhooks bypass that public-route guard. None of these paths is a Shopify Admin write.

`GET /v1/goals/{id}/summary` is the PRD 9.6 end-of-horizon summary
(`goal_summary_service.build_goal_summary`): a deterministic projection over the
persisted snapshots, detector runs, signals, incidents, plans, actions,
verifications, intervention requests, agent runs, model calls and events — no
model call, no invented value (PRD 24.10). Computed on demand, persisted to
`goal_summaries/{goal_id}` (recomputing replaces) and returned; `partial` is true
until business time reaches `horizon.end_at` (with `day_index`/`total_days`), and
the closing snapshot is the last one whose `as_of` is inside the horizon.
`autonomy.approvals_required` is 0 by construction (PRD 9.1) and is reported
apart from `autonomy.review_requests_opened`, the real count of intervention
requests. `autonomy.human_interventions` counts each merchant act once — manual
rollbacks (the `actions` record and the incident's `human_interventions` twin
with the same `action_id` are one click), merchant messages
(`merchant_instructions`) and confirmed `goal_amendments`; `counts.plans.maintained`
is the number of SUCCESS verifications (the verifier's keep decision, PRD 9.5).
An unchanged recomputation is not re-written. `GET /v1/goals/{id}/costs`
additionally partitions the call set `by_stage` (PRD 9.6 "model calls by agent
stage"). The two query shapes the summary adds (`business_snapshots` store_id +
as_of, `events` store_id + occurred_at) and the business clock's `scenario_runs`
store_id + virtual_start have composite indexes in `infra/terraform/firestore.tf`,
guarded by `tests/test_registry_sync.py`.

`GET /v1/goals/{id}/marketing-ledger` is the audit behind the Console's budget card
(`marketing_ledger_service.build_goal_marketing_ledger`; 404 on an unknown goal). The goal's
marketing constraint is scoped to the goal, not to the store: at `goal.activated` the signal
worker freezes `goals.marketing_spend_baseline` — `{campaign_id: spend}` over **every** campaign
document then present, any status — beside `baseline_weekly_revenue`, and every reader charges the
goal `Σ max(0, spend_now − spend_at_activation)` (`margvia_domain.marketing_ledger`,
design extension). Campaigns that ended before activation contribute `$0`; the clamp is per
campaign, so a corrected metrics sync can never credit budget back. The five readers are
`dashboard_service` (`marketing_spend` / `remaining_budget`), `goal_summary_service._financials`,
the PRD 9.3 daily-review gate (`remaining_budget`), `agent_runtime.context` (policy rule 2 and the
planner's constraint projection) and the verifier's PRD 9.5 `POLICY_BREACH` read.
`BusinessSnapshot.marketing_spend_total` is unchanged and still means the store's lifetime spend;
a goal activated before the freeze existed has no baseline and falls back to it
(`baseline_missing: true` on the ledger). The ledger's lines attribute each charged dollar to a
decision — `kept_at_activation` (the successful `goal_activated` run left the campaign running),
`paused` or `created` (the latest executed `pause_campaign` / `create_campaign` action of the
goal) — which is why the ActionPlanner prompt (`v9`) asks a `goal_activated` run to keep or pause
each inherited campaign. A pause is always verified on `gross_margin_pct`, never on
`campaign_incremental_profit`: `state.compute_snapshot` projects only ACTIVE campaigns, so a
paused campaign's own profit stops being readable the instant the pause executes (the prompt and
`llm/fake._inherited_campaign_plan` both carry the rule).
Every ledger line whose decision has an id links to that decision's page:
`incident_id` when the pause came out of a detected situation, otherwise
`workflow_run_id` — which is a decision id too, because a goal activation and a daily
review are listed in Decisions as incident-less strategic runs (`MarketingLedgerPanel.decisionHref`).
So "Kept running by Margvia at activation" is checkable rather than a claim, and a line
links nowhere only when no decision explains it at all.

`POST /v1/scenarios/{id}/continue` resumes the business clock past a completed
timeline → run status `extended` (see "The business clock" below).

`/v1/sandbox/perturbations` is the Scenario Lab palette (PRD 23 "The sandbox
palette"): server-side recipes that synthesize raw commerce events through the
ordinary ingestion path; the POST answers 409 unless the latest scenario run is
`running` or `extended`.

`GET /v1/scenarios/runs/{run_id}/causal-feed` is the run's operations journal
(PRD 23 "The causal feed"): every persisted detector run grouped into causal
cycles by `correlation_id`, material cycles (`TRIGGERED` /
`UPDATED_EXISTING_INCIDENT`) told end to end — trigger event, detector runs,
incident, actions, verification — and non-material cycles collapsed into one
per-day quiet aggregate; the `daily_review_gate` outcome is pinned to the day
it reviewed (the event's `payload.virtual_day`, not its midnight `occurred_at`).
Sandbox-injected cycles are labeled merchant-caused. A pure read model over the
audit collections (single-equality store queries, aggregated in memory) — the
route that bypasses the 500-row cap of `/v1/detector-runs`. The sibling `/events`
read includes every supported raw commerce event in the run's business-time
interval, regardless of whether it came from the timeline, sandbox,
product-detail storefront, or a direct commerce API call. The projection is
store-scoped, time-bounded, and deduplicated by `event_id`; seed history predates
`virtual_start` and is excluded. Source identity and the actual business
timestamp are preserved, so a live 04:00 purchase remains a 04:00 storefront
event rather than becoming sandbox or generated scenario flow.

Committed scenarios declare named `arrival_profiles`; orders, sessions, and checkouts opt into a profile
with `TimelineEntry.arrival_profile`. `scenarios/intraday.py` deterministically compiles each fixed authored
count through a conditional non-homogeneous Poisson process over the profile's hourly rates. Stable
scenario/profile seeds make the committed JSON reproducible. Fixed operational anchors do not opt in and
retain their explicit offsets. Generated arrivals between 00:00 and 02:00 carry the server-owned authored
`source_context.scenario_day`, which the activity grid and causal feed prefer; live events without that
marker continue to bucket from their actual business time.

`TimelineEntry.action_observer` is the closed demo-harness bridge from a decision to later raw facts. A
`promotion_purchase` observer finds the newest successful `create_campaign`, `create_bundle`,
`update_product_discount`, or `update_product_price` action for the active goal and submits an ordinary order for
that action's current product(s), carrying the action id in `source_context`. Successful rollbacks exclude the
original action, and the current product, bundle or campaign must still be active. A `campaign_metrics` observer
finds only an active, unreversed `create_campaign`, derives its spend from the configured daily budget and its
attributed revenue from those persisted orders, and submits an ordinary campaign metrics event. A paused goal or no
matching action skips the entry; the harness never invents a model decision. Planner context exposes customer
segments only when `allowlisted is True`, as sorted `{segment_id, size}` rows — never names, descriptions,
malformed consent values or non-consenting groups. On provider-backed runs, the ActionPlanner's context-bound
post-validator requires both pause-only and pause-then-create replacement candidates when the failing campaign has
a typed target and those two tools are eligible; missing either candidate enters the normal schema-repair retry.

`POST /internal/reviews/daily-due` is Cloud Scheduler's daily-review entry
point (PRD 9.3): it emits the `goal.daily_review_due` root event through the
same emission helper the Scenario Lab's `advance_day` entries use
(`EventService.emit_daily_review_due`), so the signal_worker `daily_review_gate`
always decides whether the agent runs. With no active goal it answers 200 and
emits nothing (documented no-op).

`GET /v1/dashboard` carries `last_daily_review` — the newest `daily_review_gate`
detector run for the store, **queried by `detector_name`** (two equality filters,
in-memory max: no `order_by` mixed with a filter, so no composite index) —
`{evaluated_at, decision, reason_code, gate: {realized_revenue, target_pace,
underperforming, remaining_budget, reason, opportunities_count}, decision_id}`.
`decision_id` is the `workflow_run_id` of the run the gate triggered (null when
suppressed). It exists because the Console derived this line from the 500-row
`/v1/detector-runs` list, where the gate rows fall out of the window about three
business days into a run and the "Last review" line simply vanished.

### Decision kinds (`/v1/decisions`)

`narrative_service.DECISION_KINDS` — one registry, three values:

| kind | `decision_id` | source |
| --- | --- | --- |
| `incident` | incident id | a detected business situation |
| `goal_activation` | `workflow_run_id` | `agent_runs.trigger_type == "goal_activated"` |
| `daily_review` | `workflow_run_id` | `agent_runs.trigger_type == "daily_review"` (+ `day_index`) |

The last two are **strategic runs**: the agent acting on the goal itself, with no
signal and no incident behind it (PRD 9.2 point 5, 9.3). They are listed when the
run status is `SUCCESS` or `NO_ACTION` (`STRATEGIC_RUN_STATUSES`) — a deliberate
no-action review is a decision the merchant is entitled to read; every other
status is a failed run, not a decision. The Objective Compiler run is excluded too: it is
recorded under `trigger_type = "goal_activated"` with `trigger_ref = "compile:{store_id}"`
(PRD 10.3) so its model calls are priced with the activation, but it reads the merchant's
sentence and decides nothing (`COMPILE_TRIGGER_REF_PREFIX`). A strategic run has **no IncidentStatus**:
its merchant status is derived from its verification through
`_STRATEGIC_STATUS_BY_OUTCOME`, which reuses the `_MERCHANT_STATUS` wording.
Every entry in that table is **settled** wording, and `tests/test_registry_sync.py`
enforces it: the verifier's follow-up steps are defined per incident, so a run
without one never replans (`ReplanSkippedNoIncident`) and has nothing left to
schedule after the single window extension — in-flight wording there ("Adjusting
strategy", "Measuring results") would promise work that never comes and pin the
decision to the top of the inbox forever. The two genuinely ongoing states are
decided before the lookup: no verdict yet, and an `INCONCLUSIVE` read whose one
allowed extension is still pending (`_measurement_continues`, read off
`extension_count` + `business_due_at`). "Change reversed" additionally requires
the ledger to show the compensating call landed (`_reversal_failed`) — an
incident records a failed rollback by going FAILED; a strategic run has no state
to record it in.
`trace_service.assemble_run_trace` builds the timeline for a run without an
incident (same `STAGE_ORDER`; the `incident_opened` / `terminal_decision` stages
simply have nothing to emit). It reads what the run *produced* by
`workflow_run_id` but what happened to its decision *afterwards* — the action
ledger and the verifications — by `plan_id`: the verifier evaluates in its own
bounded run and rewrites the verification's `workflow_run_id` to that run, and
files the rollback ledger row under it too, so the run id answers for neither
(an incident trace reaches both through `incident_id`, which a strategic run has
not got). Strategic decisions never count as "situations":
`compose_operating_summary` buckets incidents only and reports strategic work
through `changes_sentence` ("Since activation Margvia made N changes; latest: …"),
`ConsoleDashboard.tsx` filters them out of "what Margvia is handling", and the
Lab's `RunStory.tsx` filters them out of its story panel — its stage rail walks
each story's *incident-keyed* artifacts, so a strategic decision would render at
"Situation found" however far its change had actually got.

Fan-out when adding a decision kind: `narrative_service` (`DECISION_KINDS`,
`STRATEGIC_KIND_BY_TRIGGER`, the projection), `apps/web/src/lib/types.ts`
(`DecisionKind`), `apps/web/src/lib/console.ts` (`DECISION_KIND_LABELS`), this
table, and `tests/test_registry_sync.py`.

**signal_worker :8002** (`margvia_signals.app`)

```
POST /internal/events/push        GET|POST /healthz
POST /internal/goals/amendments/{id}/reevaluate
```

**agent_runtime :8003** (`margvia_agents.app`)

```
POST /internal/agent-runs         POST /internal/agent-runs/push
POST /internal/compile            POST /internal/verifications/{id}/run
POST /internal/merchant-instructions/{id}/compile
POST /internal/merchant-instructions/{id}/dispatch
GET  /healthz
```

## Merchant intervention registries (design extension)

This surface is a design extension built on the PRD's GoalContract (section 10),
causal identity (section 12.3), deterministic policy gate (section 16.3), and
decision workspace (section 22.3); it is not presented as a new PRD section.

- Closed directive kinds: `EXECUTE_ACTION`, `REQUEST_REPLAN`,
  `ACCEPT_AND_CLOSE`, `REQUEST_EXPLANATION`, `AMEND_GOAL_CONTRACT`.
- Natural language ends at `DirectiveCompilation`: `READY`,
  `NEEDS_CLARIFICATION`, or `UNSUPPORTED`. Only typed output reaches deterministic
  validation; “ignore policy” cannot create a waiver or bypass field.
- First-class collections: `intervention_requests`, `merchant_instructions`,
  `merchant_instruction_keys`, `goal_amendments`, and `goal_revisions`. Like every
  mutable document, stored rows carry `store_id`, `_version`, and `_updated_at`.
- A confirmed amendment keeps the same `goal_id`, writes contract version `N+1`,
  and preserves the exact horizon and frozen baseline. `_version` remains the
  independent optimistic-concurrency revision of each stored document.
- The next run cites the `merchant_instruction` (or confirmed amendment) as its
  cause and still traverses simulation, policy, Risk Auditor, Tool Gateway,
  verification, idempotency, and rollback.
- `REQUEST_REPLAN` changes only the next run's typed tool preferences; it does not
  mutate the goal. `AMEND_GOAL_CONTRACT` always pauses at explicit confirmation.
- A directed action is verified by the latest persisted plan contract, else by the
  closed per-signal fallback in `margvia_agents.intervention_verification`. No
  fallback may name `campaign_incremental_profit`: it is the only metric in the
  closed `VerificationMetric` set scoped to an entity that its own mitigation
  removes from observation (`state.compute_snapshot` projects ACTIVE campaigns
  only), so `campaign_underperforming` falls back to `gross_margin_pct` — the
  same rule the ActionPlanner prompt (`v9`) and `llm/fake` carry.

## The daily review and the morning brief

The PRD 9.3 gate (`signal_worker/pipeline.evaluate_daily_review_gate`, persisted as the
`daily_review_gate` detector run) decides whether the agent **plans** — never whether the
merchant is told how the store is doing. Documented deviation from §9.3: `ingest.py`
publishes the `daily_review` trigger for **both** gate outcomes whenever a goal is active,
carrying `gate_decision`, `gate_reason_code`, the `gate` facts block, the gate's
`detector_run_id` and (in the Scenario Lab) `day_index`. In `agent_runtime`:

| Gate decision | What runs | Run status |
| --- | --- | --- |
| `TRIGGERED` | LoadContext → the full planning/execution sequence → `MorningBriefWriter` | the decision's own status |
| `SUPPRESSED` | LoadContext → `MorningBriefWriter` only | `NO_ACTION` |
| no active goal | nothing is published | — |

`MorningBriefWriter` (`agents/morning_brief.py`, schema `MorningBrief`: headline ≤ 120
chars, 2–4 paragraphs of ≤ 320 chars) writes one `daily_briefs/{brief_id}` document, id
derived from `(goal_id, business_date)` so a redelivered review is never written or billed
twice. That `business_date` is the business day of the review's own `occurred_at` — never
the clock as it reads once the run is over, which would make the document's identity a
function of how long the run took. It is prose: a schema failure after the single repair retry persists the brief as
`FAILED_SCHEMA` and leaves the run's decision, status and executed tools untouched. Its one
hard contract is `mentions ⊆ context` — a product, campaign, bundle or incident id the
writer was not shown is a schema violation, not a sentence.

`GET /v1/dashboard` exposes the brief as `morning_brief` (plus `todays_brief_id`, which
survives the window for the "Read today's morning brief" link); the Goal tab lists every
brief of the goal. Visibility is business time, computed in `dashboard_service`
(`morning_brief_window`): the window opens at 08:00 of the brief's business date — or at
the moment the brief was written when the review already fired later than that, because a
Scenario Lab day starts at the run's `virtual_start`, never at UTC midnight — and lasts
whichever is longer, half an hour of business time or 90 real seconds converted at the
clock's speed (at 300× a business half hour is six real seconds; at 1× the floor is inert).
The window is judged on its own, so a stretched one may run past midnight into the next
calendar date; `todays_brief_id` is judged on the *business* day containing the clock
(`business_clock.business_day_date`), which likewise runs `virtual_start` → `virtual_start`,
so the link lives exactly as long as the day it belongs to.

## One sentence, two authors

`margvia_domain.latest_change`. Two merchant-facing surfaces answer "how much has
Margvia done this week, and what was the last thing": the Console's operating summary
(`narrative_service._changes_made` → `changes_sentence` / `changes_count` on
`GET /v1/operating-summary`) and the morning brief the model writes at the end of every
daily review (`context.morning_brief_context` → the `changes_made` block). They read
different documents — projected decision stories on one side, the goal's action ledger on
the other — so the rule that turns those into a count and a "latest" lives in one module
both import.

| Rule | Why |
| --- | --- |
| One executed **decision** is one change: `incident_id`, else `workflow_run_id` (`action_decision_id`) | That is exactly what the Console lists — one row per incident, one per strategic run. Grouping by plan would count an incident that replanned once as two |
| `rollback_action` rows are skipped | A rollback undoes a counted change; it is not a second one |
| A decision whose calls all failed is not a change | The store never moved |
| `plan_id`, then `action_id`, are last resorts | The projection stays total for a legacy or directed row and never merges two unrelated calls |
| `count_word` spells 1–7, digits above | The goal horizon is a week |

The brief's context carries the goal's budget the same way, and for the same reason:
`budget = {maximum_marketing_spend, spent_since_activation, remaining}` from the marketing
ledger, with `snapshot.marketing_spend_total` **removed from that stage's snapshot block**
(`context._brief_snapshot_context`). Leaving the store's lifetime figure in the context of a
stage that writes prose is how the merchant ends up reading "$100 of your $300 is gone"
beside a card that says "$60.00 used so far".

`margvia_domain.tracked_products` is the same shape for a number rather than a sentence:
the **M** in "N of M products at risk". The Console's goal contract hero reads it from
`dashboard_service._stockout_risk` (`GET /v1/dashboard`) and the goal's closing summary
from `goal_summary_service._financials` (`GET /v1/goals/{id}/summary`); both take the
`stock` map off the same snapshot, so only the rule that decides which of its SKUs the
merchant is being told about could ever make them disagree. That rule is one line —
**a product still on sale** — because a listing the merchant took down cannot stock out
in a way that costs a sale. A SKU stays in `stocked_out_skus` either way: that is a fact
about the shelf, not about the listing.

## The business clock

`margvia_domain.business_clock` derives one virtual "now" — shared by all three
services — as a pure function of the latest `scenario_runs` doc plus the real clock.
The scenario engine maintains the bookkeeping on the run doc (`virtual_now`,
`next_virtual_at`, `virtual_end_at`, `clock_anchor_at`, `total_virtual_days`); run
status drives the mode (`running` advances capped at the next entry, `paused`/`failed`/
`completed` freeze, `extended` advances uncapped). The API payload exposes that cap as
`until` — while `running` it is the ISO instant clients must not extrapolate past
(`next_virtual_at`, falling back to `virtual_end_at`), so a ticking display can never
overshoot the server clock and jump backwards on the next poll; every other mode
carries `until: null`. A fresh `ready` run freezes at `virtual_start`, but a manual
step first publishes that entry's virtual instant into `virtual_now` and only then
injects the event, so downstream reads observe the current entry rather than the
previous one. Business time stamps tool-gateway
effect events, commerce-event defaults, `goal.activated` and replan triggers, and sets
the compiled goal horizon; it also determines inbound-lot maturity for storefront, detector,
sandbox, agent-context and tool stock reads. Agent artifacts additionally carry merchant-facing
`business_*` display stamps (`business_started_at`, `business_created_at`,
`business_scheduled_for`, `business_evaluated_at`, `business_resolved_at`) that the
incident trace prefers, while their real-clock twins stay untouched.
`GET /v1/dashboard` returns the clock as `business_clock` and
computes `next_daily_review` on it (during a run: the next `virtual_start + N days`
review instant of the timeline — 08:00 UTC, the opening of the next business day, since
`reset` anchors `virtual_start` at `business_day_open(clock.now())` and every timeline
`at_offset_s` counts from that opening). A business *day* follows the same boundary:
`business_day_start` / `business_day_date` / `business_day_index` answer "which day is this?"
from `virtual_start`, so anything keyed on a day (the morning brief's identity, the
dashboard's "today") never disagrees with the run. Without a run the business day is the
UTC calendar day — identity, again. The scenario compiler's 08:00–02:00 Poisson window
applies only to pre-authored commerce flow; it does not restrict ingestion. A live
storefront, sandbox, or direct commerce event at 04:00 is accepted, stamped 04:00, and
contributes normally to inventory and detector state. Deliberately NOT on business time: LoadContext's
`now` and the verifier's remaining-horizon read stay on the real clock — the
interpolated virtual clock varies with real scheduling jitter × time_scale, and
deterministic simulation/verification outcomes must never depend on machine load.
Without any scenario run the business clock is the real clock — identity, so the
GCP/production path is unchanged.

## ADK orchestration mode

`MARGVIA_AGENT_ORCHESTRATOR` selects `legacy` or `workflow`. Local development defaults to
`legacy` so the prior path remains an immediate rollback option; Terraform pins `workflow` for
the Cloud Run submission revision. In workflow mode:

- `margvia_agents.workflows.decision` constructs a fixed, single-terminal ADK 2 `Workflow`
  topology per invocation, with explicit route maps and `max_concurrency=1`.
- `RecordedStageAdapter` preserves `StageInvoker`'s raw-response accounting, last-JSON-object
  extraction, contextual validation and exactly one schema-repair call inside model-calling
  `FunctionNode` handlers; these are not direct `LlmAgent` graph nodes.
- directed actions expose simulation, policy, passing-only audit, outcome memory, persistence,
  execution and scheduling as routed nodes. Deferred verification exposes a normal metric/outcome/
  summary/next-decision route and a separate model-free post-rollback attribution route. Goal and
  directive compilation plus the brief remain one-stage roots; replans are new decision workflows.
- the run summary's `adk_invocation_id` is the outer workflow invocation. Each model-call document
  still carries the invocation/event ids of the recorded stage call.
- Apps enable ADK resumability and emit checkpoint events, but current entrypoints always start a fresh
  invocation and never resume a prior invocation id. Sessions are also in-memory. Durable at-least-once
  behavior remains owned by the document store's run identities and leases plus Tool Gateway idempotency.
  `RunRecorder.start()` resumes prior totals from `model_calls`, and scheduled verifications derive their
  id from `(workflow_run_id, plan_id)` and use a named queue task per attempt.

## Stage message protocol

`services/agent_runtime/margvia_agents/graph.py`. Every stage message carries three
markers, which is how the deterministic eval double (and any log reader) knows what it is looking at:

- `MARGVIA_STAGE: <name>` — one of `ObjectiveCompiler`, `IncidentDirectiveCompiler`,
  `CommerceDirector`, `ActionPlanner`, `RiskAuditor`, `VerifierSummary`, `MorningBriefWriter`
  (the seven `StageSpec`s; the fake LLM's `_STAGE_GENERATORS` must cover exactly this set).
- `MARGVIA_CONTEXT_JSON:` — header of the structured stage context; instructions stay
  constant, all variability lives in this block.
- `MARGVIA_SCHEMA_REPAIR:` — header of the single repair retry after a schema-invalid
  output; a second failure is `FAILED_SCHEMA` and no tools execute.

`StageSpec.post_validate` is the seam for a contract the output schema cannot state on its
own because it depends on the run's context. It runs right after schema validation and
inside the same guard, so raising there enters the same single repair retry. One stage uses
it today: `MorningBriefWriter` binds `mentions ⊆ context`.

Fan-out when adding a stage: `agents/<name>.py` (the `StageSpec`) + its output model in
`agents/schemas.py`, `agents/__init__.py`, `llm/fake.py` (`_STAGE_GENERATORS` **and** the two
token tables `STAGE_CANDIDATE_TOKENS` / `STAGE_THOUGHT_TOKENS` — a stage the fake cannot
generate is never exercised locally, and one absent from the token tables prices at zero),
`runner.py` where it runs, `tests/test_registry_sync.py::test_fake_llm_generates_for_every_adk_stage`,
an `evals/<suite>` with its entry in `evals/runner.py` and `tests/test_evals_runner.py`
(`MINIMUM_CASES`), this section's stage list — and `trace_service.STAGE_ORDER` only if the
stage emits a timeline entry (`MorningBriefWriter` does not: its output is a document the
decision page renders, not a step of the run).

## Entity outcome memory (PRD 15.4)

`services/agent_runtime/margvia_agents/memory.py`. The model is stateless (one
ADK session per run, `include_contents="none"`); the ledger is the memory.

| Surface | What |
| --- | --- |
| `prior_outcomes` (director, planner and auditor context) | The goal's most recent 25 actions joined with their verification, rollback and post-rollback read: `{action_id, tool, entity_ids, params_summary, direction, status, verification_outcome, observed_delta, rolled_back, rolled_back_at, attribution, post_rollback_delta, at, verified_at}`; every string token-projected |
| `attribution` | The rollback experiment's verdict on a rolled-back row: `null` (never rolled back), `pending` (read missing or unobservable), `action` (the metric recovered once the change was undone — the change was the cause), `environment` (it did not — the decline outlived the change). Only `environment` lifts the bar; `post_rollback_delta = {metric, baseline, observed}` carries the numbers |
| `post_rollback` verification kind | `verifications` document `kind` written by the verifier's HARMFUL branch after a successful rollback (`verifier.py::_schedule_post_rollback_read`), id `{harmful verification id}:post_rollback`, `source_verification_id`, `rollback_action_id`, the harmful verification's `baseline_value`, same window horizon-bounded; evaluated once by `_run_post_rollback` (`decide_attribution`, no model call), never an `outcome` / `next_decision`. Documents without `kind` are outcome verifications |
| `REPEATS_HARMFUL_ACTION` | Concern-token prefix of a `block` audit flag: the plan repeats a `(tool, entity, direction)` that verified `HARMFUL` or was rolled back within the goal (opposite direction = different call). Rows that carry an attribution append `[attribution=action|pending]` and say `…; the metric recovered once it was undone` / `…; rolled back, recovery not yet measured` — the token, not the prose, is the contract (`concern_attribution`, and `narrative_service._reason_not_selected`) |
| `BoundedRunEngine.apply_outcome_memory` | The deterministic guard, after the policy gate, merged into the RiskAuditor verdict; the plan persists as `REJECTED_AUDIT` with the flag, so the Console shows it as an alternative the safety review stopped |
| `evals` `expected.excluded_tools` (planning suite) | Absence check driven by `input.context.prior_outcomes` (`pl-011`, attribution `action`); `pl-012` asserts the opposite with `selected_tools` (attribution `environment`) |
| `ENTITY_PARAMETER_KEYS`, `SUMMARY_PARAMETER_KEYS`, `DIRECTIONAL_TOOLS` | Per-tool maps the projection and the guard read (which parameters name the entity, which are summarised, which carry a direction); a new tool must be added here or the memory skips it — `tests/test_registry_sync.py` names the miss |

## Model backends

Executable runtimes call `margvia_agents.llm.factory.get_model`, switched by
`MARGVIA_MODEL_BACKEND`:

| Backend | What runs | Extra env |
| --- | --- | --- |
| `vertex` | Gemini on Vertex AI (the GCP-day switch) | `GOOGLE_CLOUD_PROJECT`, `MARGVIA_VERTEX_MODEL_LOCATION` (default `global`), `GOOGLE_GENAI_USE_VERTEXAI=1` |
| `litellm` (default) | Any LiteLLM model via ADK's wrapper (real local execution; the submission runs on Vertex) | `MARGVIA_LITELLM_MODEL` (default `openai/gpt-5.6-luna`), `OPENAI_API_KEY` |

`FakeGeminiLlm` remains a private deterministic test/eval double. Tests inject it through
the private app-assembly seam and `evals/runner.py --backend fake` constructs it directly;
`Settings` rejects `MARGVIA_MODEL_BACKEND=fake`, and the production model factory neither
imports nor returns it. Vertex and LiteLLM are lazily imported, and local infrastructure
mode never imports `google.cloud` (test-enforced).

The Vertex adapter transports Pydantic contracts through a normalized native
`response_schema`, then validates the returned payload against the
original strict Pydantic model. Provider-only normalization never weakens the
domain contract or bypasses the single schema-repair limit.
The two shapes Vertex cannot express within its complexity limits are bounded
as nested JSON strings: planner step parameters and the incident directive
union. The adapter rehydrates them before ADK emits the event, so the unchanged
Pydantic and gateway validators still see ordinary typed dictionaries.

Every stage's output is bounded (`generate_content_config.max_output_tokens`):
`MARGVIA_MODEL_MAX_OUTPUT_TOKENS` (default 8192) for every stage and
`MARGVIA_MODEL_PLANNER_MAX_OUTPUT_TOKENS` (default 16384) for the ActionPlanner, which
reasons over 2-4 candidate plans first. A thinking model draws its reasoning tokens from
this same budget before the JSON is emitted — Gemini counts thoughts against the bound too
— so raise them, never lower them, when a stage ends `FAILED_SCHEMA` with an output cut
mid-object (`margvia_agents.graph.output_token_limit`). The planner's bound is meant to stay
at least the general one — raising `MARGVIA_MODEL_MAX_OUTPUT_TOKENS` above the planner's
makes the stage with the most to say the smaller one — and nothing enforces it.

## PRD notes (next revision)

What the next PRD revision has to absorb, in section order. The PRD is the authority;
nothing here is a specification until a revision adopts it. Every entry recorded up to
2026-08-30 was adopted by `Margvia_PRD_v4.0.md` — Appendix A.7 of that document says where
each landed — so the list starts empty again.

- (nothing pending)
