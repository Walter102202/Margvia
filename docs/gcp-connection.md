# Connecting Google Cloud — the runbook

Margvia was built local-first so that connecting Google Cloud is **a configuration step, not a development step**: credentials + `terraform apply` + an environment flip. Every GCP dependency already has a fully implemented adapter behind a typed port (`packages/platform`, `services/agent_runtime/margvia_agents/llm/`), unit-tested with fakes. No code changes are expected on connection day; anything that does turn out to need code is listed in [§9](#9-validated-locally-vs-first-run-on-gcp) as a first-run validation item.

> The Terraform module under `infra/terraform/` and the Dockerfiles under `infra/deploy/` are being authored in a parallel task. This runbook describes their *intent* (which resources exist and why); consult `infra/terraform/outputs.tf` and `infra/deploy/deploy.md` for the exact resource names and build commands once that task lands.

## 1. Prerequisites

- A Google account with billing enabled and permission to create projects.
- CLI tools: `gcloud` (Google Cloud SDK), `terraform`, `docker` (or Cloud Build), plus the repo's local toolchain (`uv`, `pnpm`).
- The local stack green first: `uv run pytest` (the full pytest battery) and `pnpm --dir apps/web build` both pass. Do not debug two layers at once.

## 2. Project, billing and authentication

```bash
gcloud projects create <PROJECT_ID>            # or reuse an existing project
gcloud billing projects link <PROJECT_ID> --billing-account=<BILLING_ACCOUNT_ID>
gcloud config set project <PROJECT_ID>

# Application Default Credentials for Terraform and any local-machine GCP runs
gcloud auth application-default login
gcloud auth application-default set-quota-project <PROJECT_ID>
```

## 3. `terraform apply`

```bash
cd infra/terraform
terraform init
terraform apply -var "project_id=<PROJECT_ID>"    # see variables.tf for the full var list
```

Intended resource surface (per the build plan; exact names in the Terraform outputs):

- **Enabled APIs:** Cloud Run, Firestore, Pub/Sub, Cloud Tasks, Cloud Scheduler, Vertex AI, Cloud Trace, Cloud Logging, Cloud Monitoring, Telemetry (OTLP), Secret Manager.
- **Firestore:** one native-mode database plus the composite indexes the PRD §20 queries need.
- **Pub/Sub:** the three topics (`commerce-events`, `business-signals`, `agent-run-events`) with **push subscriptions** delivering `commerce-events` → signal_worker `/internal/events/push` and `business-signals` → agent_runtime `/internal/agent-runs/push`, authenticated with OIDC service accounts.
- **Cloud Tasks:** the `verification-tasks` and `retry-tasks` queues (HTTP tasks with OIDC tokens; the adapter sets the audience to the target URL).
- **Cloud Scheduler:** jobs for the daily strategic review and the goal-horizon check (see §7).
- **Cloud Run:** four services — `commerce-api`, `signal-worker`, `agent-runtime`, `margvia-web` — min-instances 0 (scale-to-zero), each with a least-privilege service account (notably: the agent runtime's SA gets **no** Firestore write on commerce collections — commerce mutations only flow through commerce_api's Tool Gateway).
- **Monitoring:** a budget/billing alert (variable-gated).

## 4. Build, push and deploy the images

The parallel infra task ships `infra/deploy/Dockerfile.{commerce_api,signal_worker,agent_runtime,web}` (uv-based multi-stage for Python, node multi-stage for web) plus `build.sh` / `build.ps1`. The shape of the step:

```bash
gcloud auth configure-docker <REGION>-docker.pkg.dev
# for each of the four images:
docker build -f infra/deploy/Dockerfile.commerce_api -t <REGION>-docker.pkg.dev/<PROJECT_ID>/margvia/commerce-api:v1 .
docker push  <REGION>-docker.pkg.dev/<PROJECT_ID>/margvia/commerce-api:v1
```

Deploy each image to its Cloud Run service (Terraform provisions the services; a new revision is a `gcloud run deploy ... --image ...` or a re-apply with the new tag). After deploy, note the four service URLs from the Terraform outputs — they feed the env matrix below.

## 5. The environment flip

All Python configuration flows through `margvia_platform.settings.Settings` (pydantic-settings, env prefix `MARGVIA_`, `.env` supported — see `.env.example`). The `GOOGLE_*` variables are read by the Google client libraries (google-genai/ADK, google-cloud-*), not by `Settings`.

### `MARGVIA_*` variables (from `settings.py`)

| Variable | Local value (default) | GCP value |
| --- | --- | --- |
| `MARGVIA_MODE` | `local` | `gcp` |
| `MARGVIA_STORE` | `memory` | `firestore` |
| `MARGVIA_BUS` | `local` | `pubsub` |
| `MARGVIA_TASKS` | `local` | `cloudtasks` |
| `MARGVIA_MODEL_BACKEND` | `fake` | `vertex` |
| `MARGVIA_TELEMETRY` | `off` (dev often uses `console`) | `gcp` |
| `MARGVIA_TIME_SCALE` | `1.0` | `1.0` (Scenario Lab acceleration comes from each scenario's own `time_scale`) |
| `MARGVIA_STORE_ID` | `demo_store` | `demo_store` (unchanged) |
| `MARGVIA_COMMERCE_API_URL` | `http://localhost:8001` | commerce-api Cloud Run URL |
| `MARGVIA_SIGNAL_WORKER_URL` | `http://localhost:8002` | signal-worker Cloud Run URL |
| `MARGVIA_AGENT_RUNTIME_URL` | `http://localhost:8003` | agent-runtime Cloud Run URL |
| `MARGVIA_GOOGLE_CLOUD_PROJECT` | unset | `<PROJECT_ID>` — **required** by the Pub/Sub and Cloud Tasks adapters (they raise without it); the Firestore adapter falls back to the ADC default project when unset |
| `MARGVIA_GOOGLE_CLOUD_LOCATION` | `us-central1` | your region (queues/Vertex location) |
| `MARGVIA_TOPIC_COMMERCE_EVENTS` | `commerce-events` | same (only change if Terraform names differ) |
| `MARGVIA_TOPIC_BUSINESS_SIGNALS` | `business-signals` | same |
| `MARGVIA_TOPIC_AGENT_RUN_EVENTS` | `agent-run-events` | same |
| `MARGVIA_QUEUE_VERIFICATION` | `verification-tasks` | same |
| `MARGVIA_QUEUE_RETRY` | `retry-tasks` | same |
| `MARGVIA_INTERNAL_TOKEN` | `local-dev-token` | a strong random secret from Secret Manager, identical across the three Python services (they call each other with it) |
| `MARGVIA_FULL_CONTENT_CAPTURE` | `false` | `false` — must stay false; a settings validator **rejects** `true` whenever `MARGVIA_MODE != local` (PRD §24.8) |

### `GOOGLE_*` variables (read by Google client libraries)

| Variable | Local value | GCP value |
| --- | --- | --- |
| `GOOGLE_GENAI_USE_VERTEXAI` | unset | `1` — routes ADK's Gemini calls through Vertex AI (agent-runtime service) |
| `GOOGLE_CLOUD_PROJECT` | unset | `<PROJECT_ID>` (Vertex client + ADC default project) |
| `GOOGLE_CLOUD_LOCATION` | unset | your region, e.g. `us-central1` (Vertex client) |
| `GOOGLE_APPLICATION_CREDENTIALS` | unset | leave unset on Cloud Run (services use their ambient service-account identity); only set to a key path for local-machine runs against GCP when ADC login is not an option |
| `FIRESTORE_EMULATOR_HOST` | unset (optional: point at the Firestore emulator for an intermediate rehearsal — the adapter honors it natively) | unset |

### Web app

| Variable | Local value | GCP value |
| --- | --- | --- |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8001` (default) | commerce-api Cloud Run URL (baked at build time — rebuild the web image after the URL is known) |

An intermediate rehearsal that de-risks the flip without deploying anything: run the local stack with only `MARGVIA_STORE=firestore` + `MARGVIA_GOOGLE_CLOUD_PROJECT` (or the emulator) — the store adapter is exercised while bus/tasks/model stay local.

## 6. Seed Firestore and smoke-test Vertex

```bash
# Optional for a live demo on a later date: re-anchor the deterministic history first
uv run python scenarios/seed_store/generate.py --anchor <ISO-8601-now>

# Write the seed into Firestore (same SeedLoader the Scenario Lab reset uses)
MARGVIA_STORE=firestore MARGVIA_GOOGLE_CLOUD_PROJECT=<PROJECT_ID> uv run python scripts/seed.py
```

**Vertex smoke test** — the first real Gemini 3.7 Flash call. The cheapest end-to-end probe is the Objective Compiler:

```bash
curl -X POST "$COMMERCE_API_URL/v1/goals/compile" \
  -H "Content-Type: application/json" \
  -d '{"source_text": "Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts."}'
```

Expect a `GoalContract` draft. Then check a `model_calls` document exists in Firestore with real `usage_metadata` tokens and an `estimated_cost_usd` computed from the pricing catalog (not a fabricated FakeGeminiLlm count).

Then run the agent eval suites against the real model:

```bash
uv run python evals/runner.py --backend vertex
```

> **Pending-evals note:** `evals/runner.py` and the case files are being authored in the parallel integration/evals phase — `evals/` currently holds the suite directories only. Run this step once that task lands; the suites must first be green on `--backend fake`.

## 7. Cloud Scheduler activation

Intent (provisioned by Terraform): two scheduler jobs drive the proactive loops —

1. **Daily strategic review** — a daily cron that emits the `goal.daily_review_due` root event for the active goal via commerce_api, exactly like the Scenario Lab's `advance_day` timeline entry does locally (the scenario engine is explicitly the scheduler-equivalent).
2. **Horizon check** — verifies whether the active goal's horizon has completed and triggers goal completion.

After `terraform apply`, confirm the jobs exist (`gcloud scheduler jobs list`), then **force one run** (`gcloud scheduler jobs run <job>`) with a goal active and verify: a `goal.daily_review_due` event appears in the `events` collection, and either an agent run follows or a `daily_review_gate` skip record is persisted (the §9.3 conditions decide which — both are valid proof).

## 8. Cloud Trace verification

With `MARGVIA_TELEMETRY=gcp`, all three services export ADK + custom business spans to Cloud Trace (best-effort; export failures are logged and never affect business decisions).

1. Run one scenario end-to-end (e.g. `inventory_risk`) from the Scenario Lab against the deployed stack.
2. Open the resulting incident in the Merchant Console → plan detail. Every persisted run carries a `trace_id`; the UI renders the deep link `https://console.cloud.google.com/traces/list?tid={trace_id}` whenever one exists.
3. In Cloud Trace, verify the bounded-run trace spans **cross service boundaries**: the agent run's spans (LoadContext → agents → policy → executor) and the commerce_api tool-execution spans share one trace via W3C `traceparent` headers; bus hops carry the context in message attributes.
4. Verify **bounded traces**: the deferred verification run is a *new* trace (not a continuation) linked to the planning trace via causal IDs/span links — there must be no single long-running trace.
5. Spot-check span attributes: only `margvia.*` IDs and numbers — no prompt or payload bodies.
6. Cloud Logging: confirm the structured one-line JSON logs carry the bound IDs (`correlation_id`, `workflow_run_id`, …) — this is the video's "runs on Google Cloud" proof.

## 9. Validated locally vs first-run-on-GCP

### Already validated locally (the full pytest battery + Scenario Lab)

| Area | How it was validated |
| --- | --- |
| Complete business pipeline (event → detector → signal → incident → ADK run → tools → verification → replan/rollback) | All 8 scenarios end-to-end through the real ADK graph with FakeGeminiLlm |
| The 7 detectors, materiality gate, cooldown, hysteresis, dedup | Unit + pipeline tests with hand-computed thresholds |
| Policy gate (9 rules), ranking, NO_ACTION | Unit tests per rule, boundary cases |
| The 12 tools: idempotency, version conflicts, compensation, rollback, ledger | Unit + service tests |
| Causal traceability (envelope on every artifact, incident trace endpoint) and cost roll-ups | Traceability tests; deterministic fabricated usage exercises the full cost pipeline |
| GCP adapters (Firestore store, Pub/Sub bus, Cloud Tasks queue) | Unit tests with mocked clients — **no network** |
| Vertex model selection (`get_model` returns `gemini-3.7-flash`) | Unit tests |
| Telemetry: span attributes, W3C propagation, never-raise exporters | Unit tests with in-memory/failing exporters |
| Web app (storefront, Console, Scenario Lab) | Production build + manual smoke against the local stack |

### Needs first-run-on-GCP validation

| Item | Why it can only be proven on GCP |
| --- | --- |
| Real Gemini 3.7 Flash output quality and schema compliance (repair-retry rate) | FakeGeminiLlm is deterministic by design; §6 smoke test + evals on `--backend vertex` |
| Real `usage_metadata` token counts and cost figures | Local counts are fabricated deterministically |
| Firestore behavior at real latency (transactions, composite indexes actually serving the §20 queries) | The in-memory store and mocked clients cannot prove index configuration |
| Pub/Sub push delivery + OIDC to the internal endpoints | Local bus fakes the push envelope over localhost. **Known integration item:** the internal-auth middleware currently implements the shared-token check (local mode); accepting Cloud Run OIDC identity for Pub/Sub push (which cannot attach custom headers) is the designed GCP path and must be wired/verified here |
| Cloud Tasks OIDC callbacks at real (non-scaled) delays | Local queue uses asyncio + `time_scale` |
| Cloud Scheduler → daily review trigger path | Locally only the scenario engine's `advance_day` emits it; the scheduler-facing target is finalized with the Terraform task |
| Cloud Trace/Logging/Monitoring export end-to-end | Local telemetry uses console/OTLP/in-memory exporters |
| Cloud Run cold starts, scale-to-zero, service-to-service auth, per-service SA least privilege | Platform-level behavior |
| Web app on Cloud Run with `NEXT_PUBLIC_API_URL` baked to the public API URL | Built locally against localhost |
