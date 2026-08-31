# Margvia — The Autonomous Commerce OS

**Track:** Taskmaster — All Things Agentic Hackathon · **Model:** Gemini 3.7 Flash via Vertex AI · **Agent framework:** Google ADK

Margvia is a 24/7 agentic commerce operator for small and medium online stores. The merchant defines **one** commercial objective with hard boundaries — for example:

> "Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts."

After the merchant confirms that operating contract, Margvia autonomously monitors raw commerce events, detects material risks and opportunities with seven deterministic detectors, plans with a Google ADK agent graph, simulates and policy-gates every candidate plan, executes the best feasible plan through fourteen bounded tools, verifies the outcome after an observation window, and maintains, replans or rolls back — recording a complete causal history from root trigger to terminal outcome, including model calls, tokens and estimated model cost.

The product presents that machinery as a business story: **what happened, why it
matters for the goal, what Margvia decided, what changed, and whether it worked**.
Overview, Decisions and Scenario Lab share the same deterministic narrative; the
complete raw proof remains one click away under **Technical details**.

**The LLM proposes; code controls.** Forecasts, detector decisions, policy checks, tool execution, idempotency and rollback are deterministic. No raw event ever invokes Gemini.

The entire product runs **end-to-end on a laptop without GCP credentials**: infrastructure uses local adapters while the agent calls a real model through LiteLLM. Local execution therefore requires a provider credential (`OPENAI_API_KEY` by default); connecting Google Cloud and switching the model to Vertex is otherwise a configuration change — see [docs/gcp-connection.md](docs/gcp-connection.md).

**It operates a real store, not a simulation of one.** Behind `MARGVIA_SHOPIFY_ENABLED`,
Margvia connects to a live Shopify shop: its orders, checkouts and inventory levels arrive
by webhook, its catalog and its own past seed the baselines, and every merchandising
decision the agent makes is applied to the shop through the Admin API before it is
committed locally — a price, a markdown, a free-shipping threshold, checkout copy, a
campaign, a bundle, the storefront order, a restock transfer, or taking a product off sale. A
rollback reverses the shop first, then the local record — for every one of those changes,
from the record the rollback restores. The translation between Margvia's
vocabulary and Shopify's lives in one registry read by both directions
([docs/shopify-tools.md](docs/shopify-tools.md)), and `gauntlet/` certifies the whole loop
against the live store: ten critical scenarios, including one that reads a price back out
of Shopify to prove a decision landed there, and one that squeezes real stock and waits to
see whether the agent acts on its own.

---

## Try it on Google Cloud (hosted, no setup)

The system is deployed on Cloud Run in `us-central1`. Nothing to install:

**[Scenario Lab — margvia-web-308392207203.us-central1.run.app/lab](https://margvia-web-308392207203.us-central1.run.app/lab)**

1. Scroll to **Weekly autopilot** and click **Prepare scenario**. This seeds the
   60-day store history and creates *and activates* the seven-day goal — the only
   human input in the whole run:

   > Maximize revenue this week while maintaining gross margin above 30%,
   > spending no more than $300 on marketing, and avoiding stockouts.

2. Click **Run automatically**. Seven business days replay against the deployed
   pipeline. **Expect roughly 15-20 minutes for the full week**: the deployed
   `MARGVIA_TIME_SCALE` is 4000x, but the run paces itself to real Gemini
   latency whenever the agent is actually deciding, so wall-clock time is
   dominated by model calls, not by the compression factor. Use **Step through**
   to advance one day at a time, or **Pause** to stop mid-run.

3. You do not have to wait for the run to finish to see the point. Within the
   first minutes the days advance on their own and decisions start appearing —
   nobody is driving. Open **Console** to inspect them:

   - **Decisions** lists every run, including the strategic ones (goal
     activation, daily review) that no event triggered.
   - Opening a decision shows the full chain: signal -> incident -> deterministic
     simulation -> policy gate -> risk audit -> tool execution -> scheduled
     verification.
   - A completed week is expected to contain at least one **replan** and one
     **rollback** — verification found a change did not work and the agent
     reversed it without being asked.

No approval is ever requested. The goal is the only thing a human supplies.

The backend behind that URL runs `MARGVIA_MODE=gcp`: Firestore as the document
store, Pub/Sub as the event bus, Cloud Tasks for scheduled verification, and
Gemini 3.7 Flash through Vertex AI, across four Cloud Run services
(web, `commerce_api`, `signal_worker`, `agent_runtime`).

> **Shopify is off in the hosted demo.** The real-store integration is real and
> documented ([docs/shopify-connection.md](docs/shopify-connection.md) inbound,
> [docs/shopify-tools.md](docs/shopify-tools.md) outbound), but it sits behind
> `MARGVIA_SHOPIFY_ENABLED`, disabled there so the seven-day run stays
> deterministic and reproducible for anyone who opens the link.

---

## Local quickstart (no GCP required)

Prerequisites: Python 3.13+, [uv](https://docs.astral.sh/uv/), Node.js + [pnpm](https://pnpm.io/), and a real-model provider credential. Copy `.env.example` to `.env` and set `OPENAI_API_KEY`; runtime startup fails closed if the configured provider cannot be created.

```bash
# 1. Install the Python workspace and the web app
uv sync --all-packages
pnpm --dir apps/web install

# 2. Start the three backend services in one process (shared in-memory store)
uv run python scripts/dev_all.py
#    commerce_api :8001 | signal_worker :8002 | agent_runtime :8003

# 3. In another terminal, start the web app
pnpm --dir apps/web dev
```

Then open **http://localhost:3000/lab**, choose a business situation such as
*Unexpected inventory reduction*, press **Prepare scenario**, then **Run automatically**.
Follow the five-stage story from business activity to measured result. Open
**Technical details** to prove the same run through detector evaluations, signals,
plans, model calls, tools and verification. Review all simultaneous stories in
**Decisions** at http://localhost:3000/console/decisions and verify successful visible
changes on the storefront at http://localhost:3000.

> **The running store starts empty.** Seeding happens through the Scenario Lab's
> **Reset** button — or, headless:
> `curl -X POST localhost:8001/v1/scenarios/weekly_autopilot/reset`.
> `scripts/seed.py` does **not** seed the running stack: in local mode it only
> validates the committed seed files into a throwaway in-memory store.

Optional: set `MARGVIA_TELEGRAM_ENABLED=true` with a bot token and chat id
([docs/telegram-channel.md](docs/telegram-channel.md)) and every incident decision that
leaves the product — an action executed on an incident, a rollback, or a block that needs
your review — also arrives as one plain-text Telegram message ending with a deep link into
the Console (outbound only; you answer in the Console thread; incident-less daily-review
runs send nothing).

Optional sanity check of the committed seed data:

```bash
uv run python scripts/seed.py     # validates the seed files (does not touch the running stack)
```

> **Anchor-date note:** the committed 60-day history is anchored at `2026-08-19T00:00:00Z`. Scenario preparation automatically shifts that history to the current runtime date, so same-weekday velocity, conversion and checkout baselines stay populated without regenerating seed files.

### Scenarios

Seven individual scenarios (each proves one detector end-to-end) plus the integrated week:

| Scenario id | Story |
| --- | --- |
| `inventory_risk` | Viral demand spike + damaged shipment → projected stockout |
| `conversion_drop` | Low-intent referral burst drags conversion below baseline |
| `margin_risk` | Supplier cost increases + stale promo threaten the margin floor |
| `campaign_failure` | Active campaign's incremental profit turns negative |
| `bundle_opportunity` | Co-purchase burst pushes shampoo+conditioner affinity past thresholds |
| `overstock` | Warehouse recount surfaces aged excess stock (days-of-supply > 45) |
| `checkout_friction` | Carrier rate hike drives shipping-cost abandonment |
| `weekly_autopilot` | Full seven-day goal: daily reviews, ≥3 material changes, a forced replan, a forced rollback, final report |

## Test, lint and eval commands

The whole gate battery is one command — the same list CI runs on every pull
request (`.github/workflows/ci.yml`):

```bash
uv run python scripts/check.py         # ruff + pytest (incl. evals) + web lint/test/build, ~1.5 min
```

The individual pieces, for narrow loops:

```bash
uv run pytest                          # the full pytest battery (unit + service + scenario tests)
uv run pytest -n 8                     # the same battery on 8 workers (what check.py runs on 8+ cores)
uv run pytest packages/platform/tests  # one package's tests (same pattern per package/service)
uv run ruff check .                    # lint
pnpm --dir apps/web lint               # web lint
pnpm --dir apps/web test               # web unit tests (vitest)
pnpm --dir apps/web build              # web production build
uv run python evals/runner.py --backend fake   # deterministic eval double (57 cases, 100% green)
```

Evals also accept `--backend vertex` — that is the GCP-connection-day switch (see the runbook).

## Repository map

```
margvia/
├── packages/
│   ├── platform/        # Settings + ports (DocumentStore, EventBus, TaskQueue, Clock)
│   │                    #   local adapters (memory/HTTP-push/asyncio) + GCP adapters
│   │                    #   (Firestore, Pub/Sub, Cloud Tasks), selected purely by env
│   ├── domain_models/   # GoalContract, Incident state machine, plans, actions, summaries
│   ├── event_schemas/   # RawEvent envelope + causal identity (correlation/root-trigger IDs)
│   ├── pricing_catalog/ # Versioned model pricing + deterministic cost estimation
│   ├── observability/   # OpenTelemetry setup, business spans, W3C propagation, JSON logs
│   ├── forecasting/     # Pure formulas: demand, stockout Monte Carlo, conversion, affinity
│   ├── detectors/       # The seven detectors + materiality gate, cooldown, hysteresis
│   ├── simulator/       # Deterministic per-tool effect models for candidate plans
│   ├── policy_engine/   # Hard-constraint gate (nine rules) + risk-adjusted ranking
│   └── tool_gateway/    # The 14 bounded tools, idempotency, action ledger, compensation
├── services/
│   ├── commerce_api/    # :8001 — source of truth, §21 API, Scenario Lab engine, tool routes
│   ├── signal_worker/   # :8002 — event ingestion, state aggregates, detector pipeline
│   └── agent_runtime/   # :8003 — Google ADK graph, LiteLLM/Vertex runtime, verifier
├── apps/web/            # Next.js app: storefront (/), Merchant Console (/console), Scenario Lab (/lab)
├── scenarios/           # seed_store generator + 8 scenario definitions (raw events only)
├── evals/               # Agent eval suites (6 suites, 57 cases) + runner
├── tests/               # Cross-service integration and scenario E2E tests
├── scripts/             # dev_all.py, check.py (the gate battery), new_worktree.py, seed.py
├── infra/               # Terraform + Dockerfiles + deploy runbook
└── docs/                # Architecture, GCP runbook, demo script, build log, Devpost story
```

## Architecture

Hexagonal (ports & adapters). Local mode and GCP mode run the **same business path** — the same detectors, policy gate and tool gateway — with infrastructure adapters selected by environment. The submission deployment additionally selects `MARGVIA_AGENT_ORCHESTRATOR=workflow`, so each bounded decision executes as a native ADK 2 **Graph-based Workflow**; `legacy` remains a rollback switch during migration. Diagrams (service topology, event flow, ADK graph, three-layer observability) live in **[docs/architecture.md](docs/architecture.md)**.

```
Raw events → state update → DetectorRun → Signal → Incident
  → ADK Graph-based Workflow (diagnose → plan → simulate → policy gate → audit → select)
  → Tool Gateway (bounded, idempotent, reversible) → generated events
  → Scheduled verification → maintain / replan / rollback → cost summary
```

The model is stateless (one ADK session per bounded run); the action ledger is the memory. Every run reads the goal's prior action outcomes per entity — verdict, observed delta, rollback — and a deterministic guard removes any plan that would repeat a call the goal already verified as harmful on the same entity (`docs/architecture.md`, "State & memory"). Every rollback is also a natural experiment: one post-rollback read of the same metric tells whether the harm was the change's (`attribution: action`, still barred) or the environment's (`environment`, repeatable).

## Connecting Google Cloud

The reproducible cloud path is:

1. Authenticate with `gcloud auth application-default login`, select the billed
   project, and create the versioned remote-state bucket.
2. Create the internal, operator and four Shopify Secret Manager entries using
   [the no-history commands](infra/deploy/deploy.md#21-runtime-secrets).
3. Initialize Terraform with that bucket and bootstrap Artifact Registry:
   `terraform apply -target=google_artifact_registry_repository.margvia`.
4. Tag the reviewed commit (`git rev-parse --short=12 HEAD`) and run
   `infra/deploy/build-cloud.sh <PROJECT_ID> us-central1 margvia <TAG>`.
5. Save a fresh plan with that same `image_tag`, `shopify_enabled=true` and
   independently pinned `runtime_secret_versions`; review it, then
   `terraform apply margvia.tfplan`.
6. Read the URLs with `terraform output`; bootstrap configuration, sync the
   Shopify catalog, import real order history, activate a Vertex-compiled goal,
   and send one signed Shopify event through the deployed pipeline.

Exact commands, authentication headers, verification and rollback are in
**[infra/deploy/deploy.md](infra/deploy/deploy.md)**; the complete environment
matrix is in **[docs/gcp-connection.md](docs/gcp-connection.md)**. The system
architecture diagram is committed as rendered Mermaid in
**[docs/architecture.md](docs/architecture.md)**.

## Hackathon submission checklist (PRD §32)

| Item | Status |
| --- | --- |
| New repository created during the submission period | ✅ Done |
| Gemini 3.7 Flash used through Vertex AI | ✅ Done (goal compilation, daily review and incident planning verified on the deployed ADK path) |
| Google ADK used in the agent runtime | ✅ Done (google-adk graph is the real execution path locally too) |
| Cloud Run deployment works | ✅ Done (four ready, scale-to-zero services; [hosted app](https://margvia-web-308392207203.us-central1.run.app/)) |
| Firestore / Pub/Sub / Cloud Tasks / Scheduler demonstrated | ✅ Done (Shopify event pipeline, merchant instruction and scheduled daily review exercised on GCP) |
| App supports English | ✅ Done (English-only UI, docs and data) |
| Hosted URL provided | ✅ Done ([Cloud Run web app](https://margvia-web-308392207203.us-central1.run.app/)) |
| Public repository provided, or judge access granted | ⏳ Pending (submission-time step) |
| README contains local and cloud spin-up instructions | ✅ Done (this file + docs/gcp-connection.md) |
| Architecture diagram committed, including observability layers | ✅ Done ([docs/architecture-diagram.png](docs/architecture-diagram.png) — the one-page submission diagram. Regenerating it is two steps on purpose: `docs/diagram/build_architecture_diagram.py` rewrites the SVG and HTML, then the PNG is re-exported as a 2x screenshot of that HTML, so the repository needs no headless-browser dependency ([docs/architecture.md](docs/architecture.md) has the procedure, plus the detailed Mermaid topology, event flow, ADK graph and observability layers) |
| Data sources and synthetic data generation documented | ✅ Done (scenarios/seed_store/generate.py, deterministic seed 20260819) |
| Four-minute maximum public YouTube/Vimeo video | ⏳ Pending (script ready: docs/demo-script.md) |
| Video shows problem, value proposition, live execution and Google Cloud proof | ⏳ Pending recording (deployed proof is ready) |
| Video or demo shows Cloud Trace, action ledger and cost summary evidence | ⏳ Pending recording (all three are live on GCP) |
| Devpost description reflects actual implemented behavior | ✅ Done ([docs/devpost-story.md](docs/devpost-story.md) — finished text, every figure checked against the code and the running deployment; repo/video links still need submission-time values) |
| Submission remains unchanged during judging | ⏳ Pending (submission-time step) |

## Working on this repository

`main` is never written to directly: every change is developed on its own branch in its own
worktree under `.worktrees/` and merged through a pull request.

```bash
git config core.hooksPath .githooks                        # one-time, per clone — enables the pre-push guard
uv run python scripts/new_worktree.py feat/<short-name>    # branch + worktree from origin/main, provisioned
```

- [CONTRIBUTING.md](CONTRIBUTING.md) — the full workflow: clone → hooks → worktree → commit → PR
- [CONSTITUTION.md](CONSTITUTION.md) — the principles this project holds itself to

## Documentation

- [Margvia_PRD_v4.0.md](Margvia_PRD_v4.0.md) — the authoritative spec; navigate it via [docs/prd-index.md](docs/prd-index.md)
- [docs/architecture.md](docs/architecture.md) — topology, event flow, ADK graph, observability layers
- [docs/reference.md](docs/reference.md) — one-page reference card: tools, policy rules, detectors, HTTP routes, name mappings
- [docs/gcp-connection.md](docs/gcp-connection.md) — **the** "just connect GCP" runbook
- [docs/demo-script.md](docs/demo-script.md) — four-minute video script
- [docs/build-log.md](docs/build-log.md) — honest build log
- [docs/devpost-story.md](docs/devpost-story.md) — the Devpost submission text (facts-only rule)
- [docs/architecture-diagram.png](docs/architecture-diagram.png) — the one-page architecture diagram submitted to Devpost (source: `docs/diagram/build_architecture_diagram.py`)

All data is synthetic, deterministic-seeded, USD, one store (`demo_store`, 12 personal-care products, 3 categories, 60 days of history). The demo targets apply only to the reproducible synthetic scenario and are not claims about real-world performance.
