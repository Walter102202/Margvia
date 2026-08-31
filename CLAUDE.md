# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Margvia — an autonomous commerce operator (hackathon project, Google ADK + Gemini via Vertex AI). The authoritative spec is `Margvia_PRD_v4.0.md` at the repo root — resolve any citation via `docs/prd-index.md` (one line per section) instead of reading the whole file. Code, docs and tests cite it by section number in three forms — bare "PRD N.M" (the most common), "PRD section N" and "PRD §N"; all three are findable by grepping for `PRD`. Core invariant: **the LLM proposes; code controls** — forecasts, detectors, policy checks, tool execution, idempotency and rollback are deterministic, and no raw event ever invokes the model.

## Repository workflow — never work on `main`

Every change lives on its own branch in its own worktree; `main` only ever moves
through a pull request. Before touching a file, check where you are (`git branch --show-current`)
and if the answer is `main`, create the worktree first:

```bash
uv run python scripts/new_worktree.py feat/<short-name>   # -> .worktrees/<short-name>, branch from origin/main
cd .worktrees/<short-name>
```

The script also provisions the new worktree (copies `.env`, runs `uv sync --all-packages`
and `pnpm --dir apps/web install`) so it is immediately usable; `--no-provision` skips that.

Branch prefixes follow the commit types (`feat/`, `fix/`, `chore/`, `docs/`); the worktree
directory is the branch name's last segment. Commit there, then `git push -u origin <branch>`
and open a PR. `.githooks/pre-push` rejects any push to `main` once a clone has run
`git config core.hooksPath .githooks` (one-time, per clone — hooks are not cloned). Full
contributor guide: `CONTRIBUTING.md`; the principles behind it: `CONSTITUTION.md`.

## Commands

Python side is a uv workspace (Python 3.13+); the web app uses pnpm.

```bash
uv sync --all-packages                 # install Python workspace
pnpm --dir apps/web install            # install web app

uv run python scripts/dev_all.py       # all 3 backend services in ONE process (:8001/:8002/:8003)
pnpm --dir apps/web dev                # Next.js app on :3000 (/ storefront, /console, /lab)
# the running store starts EMPTY — seed it once the stack is up:
#   curl -X POST localhost:8001/v1/scenarios/weekly_autopilot/reset

uv run python scripts/check.py         # ALL gates in one command (= what CI runs); Python and web lanes run concurrently; --py-only/--web-only/--skip-build
uv run pytest                          # full battery (packages + services + tests/ + gauntlet/), serial
uv run pytest -n 8                     # same battery on 8 xdist workers (~85s; what check.py runs on 8+ cores) — a single test is faster without -n
uv run pytest -m "not slow"            # quick loop (~50s): skips e2e + the evals subprocess
uv run pytest packages/platform/tests  # one package's tests
uv run pytest packages/platform/tests/test_settings.py::test_name   # single test
uv run ruff check .                    # lint (excludes apps/, infra/)
pnpm --dir apps/web lint               # web lint
pnpm --dir apps/web test               # web unit tests (vitest)
pnpm --dir apps/web build              # web production build (also the only TypeScript typecheck)

uv run python evals/runner.py                    # agent evals, fake backend (must be 100% green)
uv run python evals/runner.py --suite planning   # one suite; --backend vertex is the GCP-day switch
uv run python evals/runner.py --backend litellm  # same suites against OpenAI via LiteLLM (needs OPENAI_API_KEY)
uv run python scripts/seed.py                    # validate committed seed data

uv run python -m gauntlet.runner --prepare       # real-store certification, phase 0: build the world in the dev store
uv run python -m gauntlet.runner [--scenario X]  # the 10 live scenarios + report -> gauntlet/report/<ts>.json
# gauntlet.runner needs the stack running in Shopify mode plus a tunnel (gauntlet/README.md, skill
# `shopify-real-store`); `uv run pytest` only collects gauntlet/tests, which are offline — it never touches a live store.
```

pytest runs with `asyncio_mode = auto` (async tests need no decorator) and `--import-mode=importlib`. Ruff: py313, line length 100 (E501 ignored), rules E/F/I/UP/B.

## Architecture

Hexagonal (ports & adapters). Local mode and GCP mode run the **same code path** — only adapters swap, selected purely by env vars (see `.env.example`). Full detail with diagrams: `docs/architecture.md`; GCP switch runbook: `docs/gcp-connection.md`.

- `packages/platform` defines the ports (`DocumentStore`, `EventBus`, `TaskQueue`, `Clock`) in `ports.py`, local adapters in `local/`, GCP adapters (Firestore, Pub/Sub, Cloud Tasks) in `gcp/` — imported lazily so local mode never imports `google.cloud` (there is a test enforcing this). Each service receives one `Platform` object from `margvia_platform.factory.build_platform`.
- The local bus builds the exact Pub/Sub push envelope and POSTs it over real HTTP to the sibling service; the local task queue divides delays by `MARGVIA_TIME_SCALE` (how the Scenario Lab compresses a 7-day goal into minutes). `scripts/dev_all.py` runs all three services in one process sharing one in-memory platform, so cross-service state behaves like shared Firestore.
- Documents carry `store_id`, `_version` (optimistic concurrency; `VersionConflictError` on mismatch) and `_updated_at`.

Business pipeline (same stages and invariants; orchestration selected separately):

```
Raw events → state update → DetectorRun (always persisted, even suppressed) → Signal → Incident
  → bounded decision orchestration (`Workflow` when selected): LoadContext → CommerceDirector (LLM) → ActionPlanner (LLM)
    → DeterministicSimulation → PolicyGate (9 hard rules) → RiskAuditor (LLM, can remove, never resurrect)
    → deterministic ranking → Tool Gateway execution → scheduled verification
  → maintain / replan (≤2) / rollback
```

The goal also drives the agent without any event: `goal_activated` and `daily_review` are
**strategic runs** (no signal, no incident) and the Console lists them in Decisions like any
other decision. Two design extensions ride on the daily review — the PRD 9.3 gate decides
whether the agent *plans*, never whether the merchant is told how the store is doing, so
every review ends with a `MorningBriefWriter` call that writes one `daily_briefs` document
per `(goal_id, business_date)`; and the goal's marketing budget is charged from the baseline
frozen at activation, per campaign (`margvia_domain.marketing_ledger`), never from the
store's lifetime `marketing_spend_total`. `docs/reference.md` has both in full.

- **Services** (FastAPI): `commerce_api` :8001 (source of truth, public §21 API, Tool Gateway routes, Scenario Lab engine), `signal_worker` :8002 (event ingestion, aggregates, 7 detectors, incidents), `agent_runtime` :8003 (ADK graph, verifier). Internal endpoints require the `X-Margvia-Internal` token.
- **ADK orchestration**: `MARGVIA_AGENT_ORCHESTRATOR=workflow` selects the native ADK 2 `Workflow` roots in `margvia_agents/workflows/`; Terraform pins it for Cloud Run. `legacy` is the local default and rollback path. The decision workflow has a fixed, explicitly routed topology constructed per invocation, deterministic control nodes and one terminal output. Auxiliary flows are separate bounded roots. ADK session state is in-memory; persisted ids, leases and gateway keys remain the durable idempotency authority.
- **Model backend**: executable runtimes accept only `litellm` (default real local provider; needs `OPENAI_API_KEY`, model in `MARGVIA_LITELLM_MODEL`) or `vertex` (GCP submission target) through `margvia_agents.llm.factory.get_model`; startup fails closed when provider configuration is absent. `FakeGeminiLlm` is a deterministic ADK `BaseLlm` test/eval double injected through the private app-assembly seam or constructed directly by `evals/runner.py --backend fake`; runtime `Settings` reject it. Invalid model output gets exactly one repair retry, then the run is `FAILED_SCHEMA` and no tools execute.
- **Causality**: every artifact carries `correlation_id`, `root_trigger_id`, `causation_ref` (defined in `packages/event_schemas`), so an incident's full timeline is reconstructable. Business audit writes are mandatory; telemetry export is best-effort and must never block or alter a decision.
- **Cost accounting**: model cost = `usage_metadata` × versioned pricing catalog (`packages/pricing_catalog`), never an extra LLM call.

### Flag-gated integrations (default off; documented PRD deviations)

- **Shopify real store** — `MARGVIA_SHOPIFY_ENABLED=true` + `MARGVIA_SHOPIFY_*`: orders,
  checkouts and inventory arrive by webhook, the catalog syncs from the shop, and every tool
  write (and its rollback) hits the Admin API *before* the local record. Inbound half:
  `docs/shopify-connection.md`; outbound half and the one registry both directions read:
  `docs/shopify-tools.md`. Off: `ApplyInput.shopify is None`, routes and adapter imports absent.
- **Telegram outbound channel** — `MARGVIA_TELEGRAM_ENABLED=true` + bot token/chat id: one
  plain-text message per decision that leaves the product, deep-linking into the Console;
  outbound only. `docs/telegram-channel.md`.
- `.env.example` covers only the core adapter matrix; the flag-gated settings are declared in
  `packages/platform/margvia_platform/settings.py`.

### Directory name ≠ import name

Workspace member directories differ from their Python package/import names:

| Directory | Import as |
| --- | --- |
| `packages/domain_models` | `margvia_domain` |
| `packages/event_schemas` | `margvia_events` |
| `packages/observability` | `margvia_obs` |
| `packages/pricing_catalog` | `margvia_pricing` |
| `packages/policy_engine` | `margvia_policy` |
| `packages/simulator` | `margvia_sim` |
| `packages/tool_gateway` | `margvia_tools` |
| `services/commerce_api` | `margvia_commerce` |
| `services/signal_worker` | `margvia_signals` |
| `services/agent_runtime` | `margvia_agents` |

(`platform`, `detectors`, `forecasting` map to `margvia_<same>`.)

## Fan-out checklists

`docs/reference.md` is the one-page lookup for what these registries contain (tools,
policy rules, detectors, HTTP routes, name mappings). `tests/test_registry_sync.py`
guards these registries — run it first when adding a tool or
detector; it names the point you missed. The two SILENT points are the ones agents lose
hours on: a tool absent from `_EFFECTS` simulates as a no-op, and a tool/stage the fake
LLM doesn't know is simply never exercised locally.

**Adding a gateway tool** (PRD section 17) touches, in order:

1. `packages/domain_models/margvia_domain/enums.py` — `TOOL_NAMES`
2. `packages/tool_gateway/margvia_tools/params.py` — param model + `PARAM_MODELS`
3. `packages/tool_gateway/margvia_tools/tools/<name>.py` — the `apply` implementation
4. `packages/tool_gateway/margvia_tools/catalog.py` — `TOOL_CATALOG`
5. `packages/simulator/margvia_sim/effects.py` — `_EFFECTS` (**silent no-op if missed**)
6. `services/agent_runtime/margvia_agents/agents/schemas.py` — `COMPILER_ALLOWED_ACTIONS`
7. `services/agent_runtime/margvia_agents/llm/fake.py` — teach the fake planner (**silent:
   no local test or eval will ever propose the tool otherwise**)
8. `services/agent_runtime/margvia_agents/memory.py` — `ENTITY_PARAMETER_KEYS` +
   `SUMMARY_PARAMETER_KEYS` (+ `DIRECTIONAL_TOOLS` if the call has a direction): the
   entity outcome memory skips a tool it cannot name an entity for
9. `apps/web/src/lib/types.ts` (`ToolName`) + labels in `apps/web/src/lib/console.ts`
10. `packages/tool_gateway/margvia_tools/shopify/reversal.py` — `STORE_REVERSALS` (document family +
    the fields the tool changes; **silent if missed: the tool rolls back in Margvia and leaves the
    connected store changed**); `tests/test_shopify_map.py` names the miss

**Adding a detector** (PRD section 14) — note `detector.name` ≠ `detector.signal_type`
(e.g. `checkout_friction` emits `checkout_friction_detected`):

1. `packages/detectors/margvia_detectors/detectors/<name>.py` — the detector
2. `packages/detectors/margvia_detectors/detectors/__init__.py` — export
3. `packages/detectors/margvia_detectors/registry.py` — `REGISTRY`, in PRD section 14 order
4. `packages/domain_models/margvia_domain/enums.py` — `SIGNAL_TYPES` (+ `DETECTOR_REASON_CODES`
   if it emits new reason codes)
5. `packages/domain_models/margvia_domain/summaries.py` — goal-relevance wording
   (`DIRECT_CONSTRAINT_BY_SIGNAL` or `INDIRECT_EXPLANATION_BY_SIGNAL`; hard lookup on
   the emission path, and `tests/test_registry_sync.py` names the miss)
6. `services/signal_worker/margvia_signals/pipeline.py` — `PRIORITY_BY_SIGNAL_TYPE`
   (hard lookup: a missing entry is a runtime `KeyError`)
7. `scenarios/seed_store/data/detector_config.json` — thresholds
8. `scenarios/<id>/scenario.json` — one demo scenario per detector (`tests/test_scenarios.py`
   asserts the count; the directory name need not equal the detector name)
9. `apps/web/src/lib/types.ts` (`SignalType`) + web labels

**Adding an incident status** (PRD section 18) — the merchant reads this vocabulary
directly, so a missed point is a lie told to the merchant, not just a gap:

1. `packages/domain_models/margvia_domain/enums.py` — `IncidentStatus`
2. `packages/domain_models/margvia_domain/incident.py` — `LEGAL_TRANSITIONS` (a status
   with no entry is a `KeyError`); document it in the module docstring when it is an
   extension beyond the PRD 18 edges
3. the code that writes it — for terminal outcomes, `services/agent_runtime/margvia_agents/runner.py`
4. `services/commerce_api/.../narrative_service.py` — `_MERCHANT_STATUS` (**silent: a
   missing entry reads as the "Watching" fallback, which is false for any terminal
   state**), `_STATUS_RANK`, the story buckets, `_UNRESOLVED_INCIDENT_STATUSES`
5. the other status sets, each answering a different question: `trace_service.TERMINAL_STATUSES`
   (does the timeline close?), `dashboard_service.ACTIVE_INCIDENT_STATUSES` (is it live
   work?), `agent_runtime/context.OPEN_INCIDENT_STATUSES` (does it still hold resource
   locks?), `signal_worker/pipeline.REVISION_STATUSES` (does the daily loop revisit it?)
6. `apps/web/src/lib/types.ts` (`IncidentStatus`, `MerchantDecisionStatus`),
   `console.ts` (`INCIDENT_STATUSES`, `STATUS_TONES`), `causal-feed.ts`
   (`MERCHANT_STATUS_BY_INCIDENT`), `narrative.ts` (`SETTLED_STATUSES`,
   `NEEDS_REVIEW_STATUSES`, `merchantStatusTone`)

`tests/test_registry_sync.py` guards 1 ↔ 4 ↔ 6; points 3 and 5 are judgement calls it
cannot check for you.

**Adding an incident directive** (merchant-intervention design extension):

1. `margvia_domain/intervention.py` — `DirectiveKind`, typed model, closed reason/missing fields
2. `incident_directive_compiler.py` — prompt/schema; never add IDs, confirmation, waiver, or bypass
3. `margvia_agents/interventions.py` — deterministic state/parameter validation and dispatch
4. `margvia_agents/llm/fake.py` — parse it locally (**silent if missed**)
5. `evals/incident_directives` + runner strict keys — score intent/fields, never prose
6. web `types.ts`/`console.ts`/thread copy and `trace_service.STAGE_ORDER`
7. `docs/reference.md` + `tests/test_registry_sync.py`

**Adding an amendable goal field** (never horizon or baseline):

1. `ConstraintPath` + `AMENDABLE_CONSTRAINTS` — closed path and relaxation direction
2. `services/commerce_api/margvia_commerce/domain/goal_amendment_service.py` — before/after, effect, validation, immutable revision `N → N+1`
3. signal-worker reevaluation + plan/action/verification goal-version propagation and stale preflight
4. fake compiler + `incident_directives` eval case + Console before/after confirmation card
5. Firestore query index/docs when the field changes query shape; run registry sync

**Adding a decision kind** (`GET /v1/decisions`; a kind the web cannot label falls back
to "Situation", which presents a strategic run as a detected business situation):

1. `narrative_service.py` — `DECISION_KINDS`, `STRATEGIC_KIND_BY_TRIGGER`, the projection
2. `apps/web/src/lib/types.ts` (`DecisionKind`) + `console.ts` (`DECISION_KIND_LABELS`)
3. `docs/reference.md` "Decision kinds" table + `tests/test_registry_sync.py`
4. **Never** add an `IncidentStatus` for it: a run with no incident never replans, so its
   merchant status must resolve inside `_STRATEGIC_STATUS_BY_OUTCOME` — every value of
   which must be settled wording (registry sync enforces both)

**Adding an ADK stage** (a seventh exists today: `MorningBriefWriter`):

1. `services/agent_runtime/margvia_agents/agents/<name>.py` — the `StageSpec`
   (`post_validate` for a deterministic contract that needs the run's context; it shares
   the single PRD 15.3 repair retry) + its output model in `agents/schemas.py`
2. `agents/__init__.py` — export
3. `services/agent_runtime/margvia_agents/llm/fake.py` — `_STAGE_GENERATORS` (**silent:
   the stage is never exercised locally otherwise**) **and** `STAGE_CANDIDATE_TOKENS` +
   `STAGE_THOUGHT_TOKENS` (**silent: the call prices at zero**)
4. `runner.py` and the applicable `workflows/*.py` root — where the stage runs, its graph routing, and what happens when it fails schema
5. `evals/<suite>/` (≥ 3 cases) + `evals/runner.py` (`SUITES`, the per-suite runner and
   strict expected keys) + `tests/test_evals_runner.py` (`MINIMUM_CASES`)
6. `tests/test_registry_sync.py::test_fake_llm_generates_for_every_adk_stage`,
   `docs/reference.md` "Stage message protocol"
7. `trace_service.STAGE_ORDER` **only** if the stage emits a timeline entry —
   `MorningBriefWriter` does not: it writes a `daily_briefs` document the decision page
   renders, not a step of the run

**Adding a merchant sentence two surfaces both state** — put the rule in
`packages/domain_models/` and import it from both. `margvia_domain.latest_change` is the
worked example: the Console's "Since activation Margvia made N changes; latest: …" and the
morning brief's `changes_made` block count executed **decisions** by one shared rule, and
the brief's `budget` block comes from `margvia_domain.marketing_ledger` with the store's
lifetime `marketing_spend_total` stripped out of that stage's context
(`context._brief_snapshot_context`) so a model cannot quote the wrong budget.

## Determinism conventions

- All seed/scenario data is deterministic-seeded; the committed 60-day history is anchored at `2026-08-19T00:00:00Z` (the `ANCHOR` in `tests/conftest.py`, recorded in `scenarios/seed_store/data/seed_meta.json`). At load time the scenario engine shifts the committed history to `utc_day_start(clock.now())` — 00:00 UTC of the reset day — so a demo reset always looks like "today", and anchors the run's `virtual_start` at `business_day_open(clock.now())` — 08:00 UTC, the shop's `OPEN_HOUR` — so every business day runs 08:00 → 08:00: timeline `at_offset_s` values count from opening, and `scenarios/intraday.py` (idempotent; `--check` in tests) spreads each day's events 08:00–02:00 UTC inside that one business day (Lab cards, Console daily sales and the morning brief all cut days at the same boundary); `uv run python scenarios/seed_store/generate.py --anchor <ISO-8601>` only regenerates the committed data itself.
- Eval cases (`evals/<suite>/cases/*.json`) must stay deterministic: derive expectations from case inputs, never wall-clock time or random ids. The fake backend reproduces every output bit-for-bit; workflow-run ids (and Monte-Carlo seeds) derive from `case_id`. See `evals/README.md` for the case schema and per-suite semantics.
- Scenarios (`scenarios/<id>/`) contain raw events only — one per detector, plus `weekly_autopilot`.
- **Simulation seeds are business identity, never minted ids.** `runner.simulation_seed_key` (store, trigger type, signal type, entity ids, goal version, replan count) seeds the Monte-Carlo stockout estimate; the verifier re-reads with the seed persisted on the verification (`simulation_seed`); ranking ties break on the planner's order. Run/signal/incident ids are uuids — hashing one into a seed made policy rule 4 flip on borderline plans between two runs of the same scenario.
- **Business clock**: `margvia_domain.business_clock` derives the single virtual "now" from the active scenario run (identity when no run exists). Every business-facing `occurred_at` (tool effects, commerce events, goal events, replan triggers) and the compiled goal horizon go through `business_now(...)` — stamping them with `clock.now()` snaps the console back to real time mid-simulation. The inverse also holds: deterministic agent math (LoadContext, verifier metric reads) stays on `clock.now()`, because the interpolated virtual clock varies with scheduling jitter × time_scale and outcomes must never depend on machine load.

## Web app

`apps/web` is Next.js 16 / React 19 / Tailwind 4 and has its own `CLAUDE.md` → `AGENTS.md` (auto-regenerated by `next dev`): this Next.js version has breaking changes, so consult `apps/web/node_modules/next/dist/docs/` before writing app code there. Animation stack is Lenis + GSAP. The web app is excluded from pytest and ruff.
