# Connecting Google Cloud — the runbook

Margvia was built local-first so that connecting Google Cloud is **a configuration step, not a development step**: credentials + `terraform apply` + an environment flip. Every GCP dependency already has a fully implemented adapter behind a typed port (`packages/platform`, `services/agent_runtime/margvia_agents/llm/`), unit-tested with fakes. No code changes are expected on connection day; anything that does turn out to need code is listed in [§9](#9-validated-locally-vs-first-run-on-gcp) as a first-run validation item.

> The infrastructure is written and committed: `infra/terraform/` (11 `.tf` files, `terraform validate` green against provider `hashicorp/google` `>= 6.30.0, < 8.0.0`, Terraform `>= 1.9.0`) and `infra/deploy/` (four Dockerfiles + `build.sh` / `build.ps1`). Nothing has been applied. This runbook is the operator's path; `infra/deploy/deploy.md` is the same ground truth from the infra side (auth matrix, known code gaps, cost guardrails) — read both once before running anything.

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

### 3.1 Create the shared internal-token secret first (out of band, once)

`run.tf` reads the secret through `data "google_secret_manager_secret" "internal_token"` — a *data source*, deliberately, so the token value never enters Terraform state. It must exist before the full apply or the plan fails:

```bash
gcloud services enable secretmanager.googleapis.com
python -c "import secrets; print(secrets.token_urlsafe(32))" | \
  gcloud secrets create margvia-internal-token --data-file=-
```

A different secret id means setting `internal_token_secret_id` in your tfvars (`variables.tf`).

### 3.2 Two-phase apply (images must exist before Cloud Run services do)

```bash
cd infra/terraform
terraform init

# Phase 1 — Artifact Registry (+ the APIs it depends on) only:
terraform apply -target=google_artifact_registry_repository.margvia \
  -var "project_id=<PROJECT_ID>"

# ... build and push the four images (§4) ...

# Phase 2 — everything else:
terraform apply -var "project_id=<PROJECT_ID>" \
  -var "alert_notification_email=you@example.com"   # optional
```

`variables.tf` holds the full variable list: `project_id` (required), `region` (default `us-central1`), `firestore_location_id`, `artifact_repository` (default `margvia`), `image_tag` (default `latest`), `store_id`, `time_scale`, `internal_token_secret_id`, `max_instance_count`, the two Scheduler crons + `horizon_check_enabled` + `scheduler_time_zone`, and the monitoring/billing knobs (`alert_notification_email`, `enable_billing_budget`, `billing_account_id`, `monthly_budget_usd`).

### 3.3 What actually gets created (file by file)

| File | Resources |
| --- | --- |
| `versions.tf` | Terraform/provider pins, the `google` provider, `data.google_project.current` (project number → deterministic Cloud Run URLs) |
| `apis.tf` | `google_project_service.required` over 16 APIs: `run`, `firestore`, `pubsub`, `cloudtasks`, `cloudscheduler`, `aiplatform`, `cloudtrace`, `logging`, `monitoring`, `telemetry` (OTLP ingest), `secretmanager`, `artifactregistry`, `cloudbuild`, `iam`, `iamcredentials`, `billingbudgets`. BigQuery is intentionally absent (PRD §19.2) |
| `firestore.tf` | `google_firestore_database.margvia` — the `(default)` native-mode DB (delete protection off: demo data) — plus 24 `google_firestore_index.composite` entries: the PRD §20 required list, shipped query shapes (including the goal summary's `business_snapshots` store_id+as_of, `events` store_id+occurred_at and the business clock's `scenario_runs` store_id+virtual_start), and two merchant-intervention design-extension indexes |
| `pubsub.tf` | Topics `commerce-events`, `business-signals`, `agent-run-events`, `margvia-dead-letter`; push subscription `commerce-events-to-signal-worker` → `{signal_worker_url}/internal/events/push` (ack 60s) and `business-signals-to-agent-runtime` → `{agent_runtime_url}/internal/agent-runs/push` (ack 300s, ≥ the Cloud Run request timeout so a slow run is not redelivered mid-flight), both with `oidc_token` minted for `margvia-pubsub-push`, audience = the target service URL, and a `dead_letter_policy` (5 attempts → `margvia-dead-letter`, drained by the `margvia-dead-letter-audit` pull subscription) so one poison message cannot loop for the whole retention window; `agent-run-events-audit` is a pull subscription (no service subscriber — inspection only) |
| `tasks.tf` | Queues `verification-tasks` (max 5 attempts), `merchant-instruction-tasks` (max 5), and `retry-tasks` (max 3) in `var.region`. The `CloudTasksQueue` adapter attaches the OIDC token (audience = target URL, service account from `MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL`) **and** the `X-Margvia-Internal` header |
| `scheduler.tf` | `margvia-daily-review` (cron `var.daily_review_schedule`, default `0 9 * * *`) POSTs commerce_api `/internal/reviews/daily-due` — the gated PRD §9.3 path — and `margvia-horizon-check` (`count = var.horizon_check_enabled ? 1 : 0`, **off by default**) deliberately stays a direct agent_runtime trigger — see §7 |
| `run.tf` | `google_artifact_registry_repository.margvia`, the four `google_cloud_run_v2_service` resources — `margvia-commerce-api`, `margvia-signal-worker`, `margvia-agent-runtime`, `margvia-web` — all `min_instance_count = 0`, container port 8080, `/healthz` startup probe on the three Python services, the whole `MARGVIA_*` GCP env matrix inlined (`local.margvia_gcp_env`), the internal token mounted from Secret Manager, and public `run.invoker` for `allUsers` on commerce-api and web only |
| `iam.tf` | Six service accounts — `margvia-commerce-api`, `margvia-signal-worker`, `margvia-agent-runtime`, `margvia-web`, `margvia-pubsub-push`, `margvia-scheduler` — their project roles, topic-scoped publisher grants, OIDC token-creator/actAs bindings, the Cloud Run invoker matrix and Secret Manager accessor grants |
| `monitoring.tf` | Alert policies `run_5xx`, `commerce_latency` (p95 > 2s) and `pubsub_backlog` (oldest unacked > 10 min), an optional email notification channel, and the variable-gated `google_billing_budget.margvia` (50/90/100% thresholds) |
| `outputs.tf` | `commerce_api_url`, `signal_worker_url`, `agent_runtime_url`, `web_url`, `artifact_registry`, `pubsub_topics`, `cloud_tasks_queues`, `scheduler_daily_review_job`, `service_accounts` |

> **Honest note on the agent service account.** The PRD §26 line "Agent Runtime has no direct write access to commerce collections" is *not* expressible in IAM: Firestore roles apply to the whole database for server-side clients and security rules do not apply to them. `iam.tf` therefore grants the agent SA `roles/datastore.user` (plus `aiplatform.user` and `cloudtasks.enqueuer`), and the commerce-collection write ban stays a **structural** guarantee — agent_runtime has no code path that writes commerce collections; every commerce mutation goes over HTTP through commerce_api's ToolGateway. The caveat is repeated at the top of `iam.tf`; do not present the IAM setup as collection-scoped.

## 4. Build, push and deploy the images

Run either script from the repo root — they are equivalent, and both do the whole job (resolve the project number, compute the deterministic commerce_api URL, `gcloud auth configure-docker`, build all four images for `linux/amd64`, push):

```bash
./infra/deploy/build.sh <PROJECT_ID> [REGION] [REPO] [TAG]      # defaults: us-central1 margvia latest
```

```powershell
.\infra\deploy\build.ps1 -ProjectId <PROJECT_ID> [-Region us-central1] [-Repo margvia] [-Tag latest] [-CommerceApiUrl <URL>]
```

The defaults must match the Terraform variables `region` / `artifact_repository` / `image_tag`. Images land at `<REGION>-docker.pkg.dev/<PROJECT_ID>/margvia/{commerce-api,signal-worker,agent-runtime,web}:<TAG>` — the same string `outputs.tf` prints as `artifact_registry`.

The four Dockerfiles, all built with the **repo root as context** (the root `.dockerignore` strips `.git`, `.venv`, `__pycache__`, `**/tests`, `docs`, `evals`, `infra`, `*.md`, `apps/web/node_modules` and `apps/web/.next`):

| Dockerfile | Shape |
| --- | --- |
| `infra/deploy/Dockerfile.commerce_api` | `uv` multi-stage: `uv sync --frozen --no-dev --package margvia-commerce` in the builder, `python:3.13-slim-bookworm` runtime, non-root `margvia` user, `scenarios/` baked in at `/app/scenarios` (`MARGVIA_SCENARIOS_DIR`), uvicorn on `${PORT:-8080}` |
| `infra/deploy/Dockerfile.signal_worker` | same pattern, `--package margvia-signals` |
| `infra/deploy/Dockerfile.agent_runtime` | same pattern, `--package margvia-agents` |
| `infra/deploy/Dockerfile.web` | node multi-stage (`deps` → `builder` → `runner`). `apps/web/next.config.ts` sets `output: "standalone"`, so the runner copies `.next/standalone` (server.js + only the traced `node_modules` files), then `.next/static` and `public/` next to it, and runs `node server.js` as the non-root `node` user with `HOSTNAME=0.0.0.0` and `PORT=8080` |

`NEXT_PUBLIC_API_URL` is inlined into the client bundle at **build** time, so the web image is built with `--build-arg NEXT_PUBLIC_API_URL=<commerce_api_url>` (both scripts do this, defaulting to the deterministic `https://margvia-commerce-api-<project-number>.<region>.run.app`). A runtime env var cannot change it — **rebuild the web image if that URL ever changes.**

No local Docker? Use `gcloud builds submit` with a small Cloud Build config per image (same Dockerfile paths, same repo-root context).

Deployment itself is Terraform's phase 2 (§3.2): `run.tf` points each service at `<registry>/<image>:<var.image_tag>`. A later revision is either `terraform apply -var "image_tag=<new tag>"` or a direct `gcloud run deploy <service> --image ...`. Then read the URLs that feed the env matrix below:

```bash
terraform -chdir=infra/terraform output    # commerce_api_url, signal_worker_url, agent_runtime_url, web_url, ...
```

## 5. The environment flip

All Python configuration flows through `margvia_platform.settings.Settings` (pydantic-settings, env prefix `MARGVIA_`, `.env` supported — see `.env.example`). The `GOOGLE_*` variables are read by the Google client libraries (google-genai/ADK, google-cloud-*), not by `Settings`.

### `MARGVIA_*` variables (from `settings.py`)

| Variable | Local value (default) | GCP value |
| --- | --- | --- |
| `MARGVIA_MODE` | `local` | `gcp` |
| `MARGVIA_STORE` | `memory` | `firestore` |
| `MARGVIA_BUS` | `local` | `pubsub` |
| `MARGVIA_TASKS` | `local` | `cloudtasks` |
| `MARGVIA_MODEL_BACKEND` | `litellm` | `vertex` |
| `MARGVIA_LITELLM_MODEL` | `openai/gpt-5.6-luna` | unset |
| `OPENAI_API_KEY` | required for local agent execution | unset |
| `MARGVIA_TELEMETRY` | `off` (dev often uses `console`) | `gcp` |
| `MARGVIA_TIME_SCALE` | `4000.0` | `4000.0` (`var.time_scale`) — both task-queue adapters divide the delay by it, so a 4-day verification window fires ~86s after execution instead of 4 real days. Set `1.0` for real-time delays |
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
| `MARGVIA_QUEUE_MERCHANT_INSTRUCTIONS` | `merchant-instruction-tasks` | same |
| `MARGVIA_QUEUE_RETRY` | `retry-tasks` | same |
| `MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL` | unset (the local queue ignores it) | `margvia-agent-runtime@<PROJECT_ID>.iam.gserviceaccount.com` — **required** with `MARGVIA_TASKS=cloudtasks`: the Cloud Tasks API only mints an OIDC token for an HTTP target when the task names a service account. `run.tf` sets it from the SA `iam.tf` provisions; all three Python service identities can act as it and enqueue their owned step, and it can invoke agent_runtime plus signal_worker |
| `MARGVIA_INTERNAL_TOKEN` | `local-dev-token` | a strong random secret from Secret Manager, identical across the three Python services (they call each other with it) |
| `MARGVIA_FULL_CONTENT_CAPTURE` | `false` | `false` — must stay false; a settings validator **rejects** `true` whenever `MARGVIA_MODE != local` (PRD §24.8) |

Three more `MARGVIA_*` vars are read straight from `os.environ` by commerce_api rather than through `Settings`, and `run.tf` sets all three on the commerce-api service: `MARGVIA_PRODUCER_VERSION` (`local-dev` → the deployed image tag; stamped into event envelopes), `MARGVIA_CORS_ORIGINS` (`http://localhost:3000` → the web Cloud Run URL) and `MARGVIA_SCENARIOS_DIR` (`<repo>/scenarios` → `/app/scenarios`, baked into the image by `Dockerfile.commerce_api`).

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

An intermediate rehearsal that de-risks the flip without deploying anything: run the local stack with only `MARGVIA_STORE=firestore` + `MARGVIA_GOOGLE_CLOUD_PROJECT` (or the emulator) — the store adapter is exercised while bus/tasks stay local and the agent continues through the configured real LiteLLM provider.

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

Expect a `GoalContract` draft. Then check a `model_calls` document exists in Firestore with real `usage_metadata` tokens and an `estimated_cost_usd` computed from the pricing catalog.

Then run the agent eval suites against the real model. `evals/runner.py` drives the **production** ADK stages (`margvia_agents.graph` / `margvia_agents.runner`) over a fresh in-memory `Platform` per case. Its fake option is a direct eval-only injection, not a runtime backend:

```bash
uv run python evals/runner.py                    # all suites on the fake backend — must be green first
uv run python evals/runner.py --suite incident_directives  # merchant text → typed contract
uv run python evals/runner.py --backend vertex   # the GCP-day switch: first real-model run
```

Output is a PASS/FAIL table on stdout plus a JSON report at `evals/out/report.json` (expected vs observed per check). Exit code `0` only when every executed case passed, `1` on any failure, `2` when no cases were found or the backend is misconfigured.

`--backend vertex` needs ADC (`gcloud auth application-default login`) and `GOOGLE_CLOUD_PROJECT`; `GOOGLE_CLOUD_LOCATION` defaults to `us-central1` and the runner sets `GOOGLE_GENAI_USE_VERTEXAI=1` itself. Reading the results: `policy_compliance` is model-free (the deterministic PRD §16.3 gate is pure code) and must stay identical on both backends, while `diagnosis`, `planning`, `tool_trajectories`, and `incident_directives` call the live model — their expected values were pinned against the deterministic backend, so score them against the PRD §27 target ("at least 90% correct tool trajectory across curated eval cases"), not against a perfect first vertex run. `evals/README.md` has the case schema and the per-suite check semantics.

## 7. Cloud Scheduler activation

`scheduler.tf` provisions the proactive loop that the Scenario Lab's `advance_day` timeline entry stands in for locally (the scenario engine is explicitly the scheduler-equivalent):

1. **`margvia-daily-review`** — cron `var.daily_review_schedule` (default `0 9 * * *`, `var.scheduler_time_zone` = `Etc/UTC`), always created. It `POST`s `{commerce_api_url}/internal/reviews/daily-due` (OIDC token for the `margvia-scheduler` SA, audience = the commerce_api URL): commerce_api emits the `goal.daily_review_due` root event through the same emission helper the Scenario Lab's `advance_day` entries use (`EventService.emit_daily_review_due`), the event lands in the immutable `events` ledger and flows over Pub/Sub to the signal_worker, whose deterministic `daily_review_gate` (PRD §9.3 conditions) decides whether the agent runs — the exact local pipeline. With no active goal the route answers 200 and emits nothing, so the cron never errors on an idle store.
2. **`margvia-horizon-check`** — cron `var.horizon_check_schedule` (default `0 21 * * *`), **created only when `horizon_check_enabled = true`**. It stays a **direct** agent_runtime trigger (`POST {agent_runtime_url}/internal/agent-runs` with `{"trigger_type": "daily_review", "store_id": <store_id>}`), deliberately: horizon evaluation happens inside the daily-review bounded run, and near end of day the §9.3 gate may rightly suppress an on-track review — this optional job exists precisely to force that evaluation run. Off by default.

After the apply, confirm the jobs exist and force one run rather than waiting for the cron:

```bash
gcloud scheduler jobs list --location <REGION>
gcloud scheduler jobs run margvia-daily-review --location <REGION>
```

With a goal active, verify the `goal.daily_review_due` document appears in the `events` collection (`source = "scheduler"`) together with a `daily_review_gate` detector run tied to it — `TRIGGERED` with a following `agent_runs` document, or `SUPPRESSED` with the recorded reason. The §9.3 conditions decide which, and both are valid proof. With no active goal the job still succeeds (HTTP 200) and nothing is emitted.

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
| Complete business pipeline (event → detector → signal → incident → ADK run → tools → verification → replan/rollback) | All 8 scenarios end-to-end through the real ADK graph with a deterministic test-only model injection |
| The 7 detectors, materiality gate, cooldown, hysteresis, dedup | Unit + pipeline tests with hand-computed thresholds |
| Policy gate (9 rules), ranking, NO_ACTION | Unit tests per rule, boundary cases |
| The 13 tools: idempotency, version conflicts, compensation, rollback, ledger | Unit + service tests |
| Causal traceability (envelope on every artifact, incident trace endpoint) and cost roll-ups | Traceability tests; deterministic fabricated usage exercises the full cost pipeline |
| GCP adapters (Firestore store, Pub/Sub bus, Cloud Tasks queue) | Unit tests with mocked clients — **no network** |
| Vertex model selection (`get_model` returns `gemini-3.7-flash`) | Unit tests |
| Telemetry: span attributes, W3C propagation, never-raise exporters | Unit tests with in-memory/failing exporters |
| Web app (storefront, Console, Scenario Lab) | Production build + manual smoke against the local stack |
| Merchant intervention (message → typed directive → policy/tool → verification; confirmed goal v2 keeps horizon/baseline) | Deterministic evals plus a full-path E2E for broad guidance and projected decision outcome |

### Needs first-run-on-GCP validation

| Item | Why it can only be proven on GCP |
| --- | --- |
| Real Gemini 3.7 Flash output quality and schema compliance (repair-retry rate) | Deterministic CI cannot establish provider quality; §6 smoke test + evals on `--backend vertex` |
| Real `usage_metadata` token counts and cost figures | Local counts are fabricated deterministically |
| Firestore behavior at real latency (transactions, composite indexes actually serving the §20 queries) | The in-memory store and mocked clients cannot prove index configuration |
| Pub/Sub push delivery + OIDC to the internal endpoints | Local bus fakes the push envelope over localhost. Both internal-auth checks — signal_worker's `require_internal` and agent_runtime's `internal_auth` middleware — accept a Cloud Run OIDC bearer when `mode == "gcp"` — Pub/Sub push cannot attach custom headers — and that branch is unit-tested, but only a real push delivery proves the end-to-end IAM + audience wiring |
| Cloud Tasks OIDC callbacks | Local queue uses asyncio; both adapters apply the same `time_scale` compression, but only a real delivery proves the OIDC audience + queue wiring |
| Merchant task callbacks across commerce_api → agent_runtime/signal_worker | Static Terraform sync tests cover queue/env/IAM names; only deployed OIDC delivery proves the full identity chain |
| Cloud Scheduler → daily review trigger path | The emission path itself is exercised locally (the scenario engine's `advance_day` and the `POST /internal/reviews/daily-due` route share `EventService.emit_daily_review_due`, and an integration test drives route → bus → `daily_review_gate`); only the real Scheduler → Cloud Run OIDC hop needs on-GCP proof — see §7 |
| Cloud Trace/Logging/Monitoring export end-to-end | Local telemetry uses console/OTLP/in-memory exporters |
| Cloud Run cold starts, scale-to-zero, service-to-service auth, per-service SA least privilege | Platform-level behavior |
| Web app on Cloud Run with `NEXT_PUBLIC_API_URL` baked to the public API URL | Built locally against localhost. The `output: "standalone"` build is verified here (`pnpm --dir apps/web build` emits `.next/standalone/server.js`), but `node server.js` inside the image — with `public/` and `.next/static` copied next to it — has only ever run through `next start` locally |
