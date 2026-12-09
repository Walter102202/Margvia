<p align="center">
  <img src="docs/media/logo.png" alt="Margvia — the autonomous commerce OS" width="440">
</p>

<p align="center">
  <strong>An autonomous operator for small online stores.</strong><br>
  The merchant sets one goal and its limits. Margvia runs the store toward it, and reverses its own mistakes.
</p>

<p align="center">
  <a href="https://github.com/Walter102202/Margvia/actions/workflows/ci.yml"><img src="https://github.com/Walter102202/Margvia/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.13-3776AB" alt="Python 3.13">
  <img src="https://img.shields.io/badge/agents-Google%20ADK-4285F4" alt="Google ADK">
  <img src="https://img.shields.io/badge/model-Gemini%20on%20Vertex%20AI-1A73E8" alt="Gemini on Vertex AI">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-PolyForm%20Noncommercial-lightgrey" alt="License: PolyForm Noncommercial 1.0.0"></a>
</p>

<p align="center">
  Built for Google's <a href="https://allthingsagentichackathon.devpost.com/">All Things Agentic Hackathon</a> (Taskmaster track).
  Frozen at its submission, September 2026.
</p>

---

## The problem

Small online stores rarely lose sales for lack of demand. They lose them because the owner
has no capacity left.

Every change in the store starts the same loop: notice that something moved, work out why,
decide what to change, change it, and come back days later to check whether it worked.
Dashboards add more things to notice. Automations handle one task each. The loop still runs
through one person, who is not talking to customers while doing it.

Handing that loop to an AI model is the obvious fix and the dangerous one. A model with write
access to a store can price below cost, burn the marketing budget or oversell stock, and
nobody finds out until the damage is done.

## What Margvia does

The merchant writes one goal in plain language:

> Maximize revenue this week while maintaining gross margin above 30%, spending no more than
> $300 on marketing, and avoiding stockouts.

Margvia compiles it into an operating contract (horizon, permitted actions, margin floor,
marketing budget, inventory limits) and the merchant confirms it once. From then on Margvia
owns the goal and runs the loop without asking for approval at every step:

**observe → diagnose → plan → simulate → validate → act → measure → adapt**

- **Watches** orders, inventory, conversion, margin, campaigns and checkout through seven
  deterministic detectors.
- **Acts** through fourteen bounded tools: prices, discounts, bundles, storefront order,
  featured products, campaigns, free-shipping threshold, checkout copy, restocks, product
  availability and rollback.
- **Measures** every change after an observation window, then keeps it, replans, or rolls it
  back on its own.
- **Explains** every decision as a business story (what happened, why it matters, what
  Margvia decided, what changed, whether it worked) with the full technical proof one click
  away.

| Overview: the goal and its numbers | Decisions: every situation as a business story |
| --- | --- |
| ![Console overview](docs/media/console-overview.png) | ![Console decisions](docs/media/console-decisions.png) |

## How it stays safe: the model proposes, code controls

Margvia separates intelligence from authority. The model works where language and judgment
help. Everything that can move money or stock is deterministic code the model cannot override.

| Step | Who decides |
| --- | --- |
| Turn raw events into state, forecasts and signals | **Code.** No raw event ever reaches the model. |
| Diagnose why a situation matters for this goal | Gemini (`CommerceDirector`) |
| Propose 2–4 candidate plans | Gemini (`ActionPlanner`). Code guarantees "do nothing" is always among them. |
| Estimate each plan's effect, including stockout risk | **Code.** A Monte Carlo seeded by business identity, so the same situation always gets the same estimate. |
| Reject plans that break the merchant's limits | **Code.** A policy gate of nine hard rules. |
| Remove plans that rest on unsupported assumptions | Gemini (`RiskAuditor`). It can remove a candidate, never bring one back. |
| Choose and execute the plan (at most 3 steps) | **Code.** Typed, idempotent, version-checked tools that record before/after state and a reversal path. |
| Judge the outcome and roll back | **Code.** A deterministic metric read after the observation window. |

- **Fails closed.** Every model output must match a strict Pydantic schema and gets exactly one
  repair retry. A second failure ends the run and no tool executes.
- **Learns from its own rollbacks.** The action ledger is the agent's memory: a plan that
  repeats a change the goal already verified as harmful on the same product or campaign is
  removed before it can run.
- **Traceable end to end.** Every artifact carries causal ids, so any decision traces back to
  its root event, including each model call, its tokens and its estimated cost.

## Architecture

![Margvia architecture](docs/architecture-diagram.png)

Four services, built as ports and adapters:

| Service | Role |
| --- | --- |
| `apps/web` | Next.js 16 / React 19: storefront, merchant Console and Scenario Lab |
| `commerce_api` | FastAPI: source of truth and the Tool Gateway |
| `signal_worker` | FastAPI: state aggregates and the seven detectors |
| `agent_runtime` | FastAPI: the Google ADK decision graph, policy gate and verifier |

The same application code runs on a laptop (in-memory store, HTTP push bus, asyncio task
queue) and on Google Cloud (Firestore, Pub/Sub, Cloud Tasks, Cloud Scheduler, Cloud Trace);
environment variables pick the adapters. On Cloud Run each decision executes as a native
ADK 2 graph workflow on Gemini 3.7 Flash through Vertex AI, and the whole topology is
Terraform. Telemetry is strictly downstream: a tracing failure can never alter a decision.
Full detail in [docs/architecture.md](docs/architecture.md).

## It runs a real store

Behind `MARGVIA_SHOPIFY_ENABLED`, Margvia operates a live Shopify store. Orders, checkouts
and inventory arrive by webhook, and the catalog syncs from the shop. Every change, and every
rollback, is applied through the Admin API *before* Margvia records it, so the Console never
claims an undo the store did not get. One registry maps Margvia's vocabulary to Shopify's in
both directions ([docs/shopify-tools.md](docs/shopify-tools.md)).

[`gauntlet/`](gauntlet/) certifies the loop against a real development store with ten live
scenarios, including one that reads a price back from Shopify and one that squeezes real
stock to see whether the agent acts on its own.

## Run it locally

You need Python 3.13+, [uv](https://docs.astral.sh/uv/), Node.js with
[pnpm](https://pnpm.io/), and an OpenAI API key: local runs call a real model through
LiteLLM, and switching to Vertex is configuration
([docs/gcp-connection.md](docs/gcp-connection.md)).

```bash
cp .env.example .env               # then set OPENAI_API_KEY
uv sync --all-packages
pnpm --dir apps/web install

uv run python scripts/dev_all.py   # commerce_api :8001 · signal_worker :8002 · agent_runtime :8003
pnpm --dir apps/web dev            # second terminal → http://localhost:3000
```

Open **http://localhost:3000/lab**, pick a scenario, press **Prepare scenario** (it seeds the
store, which starts empty) and then **Run automatically**. Decisions appear in the Console at
http://localhost:3000/console/decisions, and the storefront at http://localhost:3000 shows
what changed. Headless seeding: `curl -X POST localhost:8001/v1/scenarios/weekly_autopilot/reset`.

| Scenario | Story |
| --- | --- |
| `inventory_risk` | Viral demand spike plus a damaged shipment → projected stockout |
| `conversion_drop` | A low-intent referral burst drags conversion below baseline |
| `margin_risk` | Supplier cost increases and a stale promo threaten the margin floor |
| `campaign_failure` | An active campaign's incremental profit turns negative |
| `bundle_opportunity` | A co-purchase burst pushes shampoo + conditioner affinity past thresholds |
| `overstock` | A warehouse recount surfaces aged excess stock (days of supply > 45) |
| `checkout_friction` | A carrier rate hike drives shipping-cost abandonment |
| `weekly_autopilot` | The full seven-day goal: daily reviews, at least three material changes, a forced replan, a forced rollback and a final report |

All data is synthetic and deterministic-seeded: one store, 12 personal-care products,
3 categories and 60 days of history, in USD. The scenario targets describe that reproducible
store, not real-world performance.

Optional: with `MARGVIA_TELEGRAM_ENABLED=true`, a bot token and a chat id, every executed action,
rollback or block that needs review also arrives as a Telegram message linking back to the
Console
([docs/telegram-channel.md](docs/telegram-channel.md)).

## Quality gates

```bash
uv run python scripts/check.py     # what CI runs: ruff, pytest (incl. evals), web lint, tests and build
uv run python evals/runner.py      # agent evals: 57 deterministic cases in 6 suites, all green
```

`evals/runner.py --backend litellm` (or `--backend vertex`) runs the same suites against a
real model. CI runs `check.py` plus Terraform format, validation and tests on every pull
request.

## Deploy to Google Cloud

The topology is Terraform plus one build script. Exact commands, authentication, verification
and rollback are in [infra/deploy/deploy.md](infra/deploy/deploy.md); the environment matrix
is in [docs/gcp-connection.md](docs/gcp-connection.md).

## Repository map

```
packages/
  platform/         settings and ports (DocumentStore, EventBus, TaskQueue, Clock),
                    local adapters and GCP adapters (Firestore, Pub/Sub, Cloud Tasks)
  domain_models/    goal contract, incident state machine, plans, actions, summaries
  event_schemas/    raw-event envelope and causal identity
  forecasting/      demand, stockout Monte Carlo, conversion, affinity
  detectors/        the seven detectors, materiality gate, cooldown, hysteresis
  simulator/        deterministic per-tool effect models
  policy_engine/    the nine-rule policy gate and risk-adjusted ranking
  tool_gateway/     the 14 tools, idempotency, action ledger, compensation, Shopify mapping
  pricing_catalog/  versioned model pricing and cost estimation
  observability/    OpenTelemetry, business spans, structured logs
services/           commerce_api, signal_worker, agent_runtime
apps/web/           storefront (/), merchant Console (/console), Scenario Lab (/lab)
scenarios/          seed-store generator and the 8 scenarios (raw events only)
evals/              agent eval suites and runner
gauntlet/           live certification against a Shopify development store
infra/              Terraform, Dockerfiles, deploy runbook
docs/               architecture, reference card, runbooks, build log
```

## Documentation

- [Margvia_PRD_v4.0.md](Margvia_PRD_v4.0.md): the full specification, navigable through [docs/prd-index.md](docs/prd-index.md)
- [docs/architecture.md](docs/architecture.md): topology, event flow, ADK graph, observability
- [docs/reference.md](docs/reference.md): one-page reference for tools, policy rules, detectors and HTTP routes
- [docs/shopify-connection.md](docs/shopify-connection.md) and [docs/shopify-tools.md](docs/shopify-tools.md): the real-store integration, inbound and outbound
- [docs/build-log.md](docs/build-log.md): how it was built, including what went wrong
- [docs/devpost-story.md](docs/devpost-story.md): the hackathon submission text
- [CONSTITUTION.md](CONSTITUTION.md) and [CONTRIBUTING.md](CONTRIBUTING.md): the engineering principles and the workflow behind them

## Authors

Built by [Walter](https://github.com/Walter102202) and [David](https://github.com/satisfymath).

## License

Licensed under the [PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0); see [LICENSE](LICENSE). Commercial use is not permitted.
