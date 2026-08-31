# Connecting Google Cloud — the runbook

Margvia was built local-first so that connecting Google Cloud is **a configuration step, not a development step**: credentials + `terraform apply` + an environment flip. Every GCP dependency already has a fully implemented adapter behind a typed port (`packages/platform`, `services/agent_runtime/margvia_agents/llm/`), unit-tested with fakes. No code changes are expected on connection day; anything that does turn out to need code is listed in [§9](#9-validated-locally-vs-first-run-on-gcp) as a first-run validation item.

> The infrastructure lives in `infra/terraform/` and the four image definitions
> live in `infra/deploy/`. Never infer deployed state from this document: inspect
> the remote Terraform state and GCP first. This is the operator path;
> [`infra/deploy/deploy.md`](../infra/deploy/deploy.md) is the command-level
> ground truth for secrets, authentication, smoke tests and teardown.

## 1. Prerequisites

- A Google account with billing enabled and permission to create projects.
- CLI tools: `gcloud` (Google Cloud SDK), Terraform >= 1.11, `docker` (or Cloud
  Build), plus the repo's local toolchain (`uv`, `pnpm`).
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

### 3.1 Create the six runtime secrets first (out of band, once)

`run.tf` reads secret metadata through data sources, deliberately, so payloads
never enter Terraform state. A Shopify-enabled plan requires all six ids below
to exist before planning:

- `margvia-internal-token` — random service-to-service secret;
- `margvia-operator-token` — random code entered by a judge before mutations;
- `margvia-shopify-shop-domain`;
- `margvia-shopify-admin-token`;
- `margvia-shopify-webhook-secret`;
- `margvia-shopify-location-id`.

```bash
gcloud services enable secretmanager.googleapis.com
```

Create or rotate them with the no-shell-history procedure in
[`infra/deploy/deploy.md` §2.1](../infra/deploy/deploy.md#21-runtime-secrets).
The Shopify custom app must include the inbound read scopes and every outbound
write scope listed there. A different id requires its matching
`*_secret_id` Terraform variable.

### 3.2 Two-phase apply (images must exist before Cloud Run services do)

```bash
cd infra/terraform
terraform init -backend-config="bucket=<PROJECT_ID>-tfstate-<PROJECT_NUMBER>"

# Phase 1 — Artifact Registry (+ the APIs it depends on) only:
terraform apply -target=google_artifact_registry_repository.margvia \
  -var "project_id=<PROJECT_ID>"

# ... build and push the four images (§4) ...

# Phase 2 — save, review and apply one immutable plan:
terraform plan -out=margvia.tfplan \
  -var "project_id=<PROJECT_ID>" \
  -var "image_tag=<REVIEWED_SHA_TAG>" \
  -var "shopify_enabled=true" \
  -var 'runtime_secret_versions={internal_token="<VERSION>",operator_token="<VERSION>",shopify_shop_domain="<VERSION>",shopify_admin_token="<VERSION>",shopify_webhook_secret="<VERSION>",shopify_location_id="<VERSION>"}' \
  -var "alert_notification_email=you@example.com"   # optional
terraform apply margvia.tfplan
```

`variables.tf` holds the full list. For the judged deployment the important
inputs are `project_id`, `region` (default `us-central1`), `vertex_location`
(default `global`), an immutable `image_tag`, `shopify_enabled=true`, a pinned
independently pinned `runtime_secret_versions` for the internal/operator/Shopify
secret set, and the six `*_secret_id` values when non-default ids are used. Scheduler, scaling,
monitoring and billing inputs retain their documented defaults.

### 3.3 What actually gets created (file by file)

| File | Resources |
| --- | --- |
| `versions.tf` | Terraform/provider pins, the `google` provider, `data.google_project.current` (project number → deterministic Cloud Run URLs) |
| `apis.tf` | `google_project_service.required` over 16 APIs: `run`, `firestore`, `pubsub`, `cloudtasks`, `cloudscheduler`, `aiplatform`, `cloudtrace`, `logging`, `monitoring`, `telemetry` (OTLP ingest), `secretmanager`, `artifactregistry`, `cloudbuild`, `iam`, `iamcredentials`, `billingbudgets`. BigQuery is intentionally absent (PRD §19.2) |
| `firestore.tf` | `google_firestore_database.margvia` — the `(default)` native-mode DB (delete protection off: demo data) — plus 24 `google_firestore_index.composite` entries: the PRD §20 required list, shipped query shapes (including the goal summary's `business_snapshots` store_id+as_of, `events` store_id+occurred_at and the business clock's `scenario_runs` store_id+virtual_start), and two merchant-intervention design-extension indexes |
| `pubsub.tf` | Topics `commerce-events`, `business-signals`, `agent-run-events`, `margvia-dead-letter`; push subscription `commerce-events-to-signal-worker` → `{signal_worker_url}/internal/events/push` (ack 60s) and `business-signals-to-agent-runtime` → `{agent_runtime_url}/internal/agent-runs/push` (ack 300s, ≥ the Cloud Run request timeout so a slow run is not redelivered mid-flight), both with `oidc_token` minted for `margvia-pubsub-push`, audience = the target service URL, and a `dead_letter_policy` (5 attempts → `margvia-dead-letter`, drained by the `margvia-dead-letter-audit` pull subscription) so one poison message cannot loop for the whole retention window; `agent-run-events-audit` is a pull subscription (no service subscriber — inspection only) |
| `tasks.tf` | Queues `verification-tasks` (max 5 attempts), `merchant-instruction-tasks` (max 5), and `retry-tasks` (max 3) in `var.region`. The `CloudTasksQueue` adapter attaches the OIDC token (audience = target URL, service account from `MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL`) **and** the `X-Margvia-Internal` header |
| `scheduler.tf` | `margvia-daily-review` (cron `var.daily_review_schedule`, default `0 9 * * *`) POSTs commerce_api `/internal/reviews/daily-due` — the gated PRD §9.3 path — and `margvia-horizon-check` (`count = var.horizon_check_enabled ? 1 : 0`, **off by default**) deliberately stays a direct agent_runtime trigger — see §7 |
| `run.tf` | Artifact Registry plus four Cloud Run services, all scale-to-zero. Commerce and web are public; all public mutations require the operator code. Internal, operator and Shopify values are Secret Manager references. Shopify authority is shared as a non-secret boolean, while connection credentials exist only on commerce-api |
| `iam.tf` | Six service accounts — `margvia-commerce-api`, `margvia-signal-worker`, `margvia-agent-runtime`, `margvia-web`, `margvia-pubsub-push`, `margvia-scheduler` — their project roles, topic-scoped publisher grants, OIDC token-creator/actAs bindings, the Cloud Run invoker matrix and Secret Manager accessor grants |
| `monitoring.tf` | Alert policies `run_5xx`, `commerce_latency` (p95 > 2s) and `pubsub_backlog` (oldest unacked > 10 min), an optional email notification channel, and the variable-gated `google_billing_budget.margvia` (50/90/100% thresholds) |
| `outputs.tf` | `commerce_api_url`, `signal_worker_url`, `agent_runtime_url`, `web_url`, `artifact_registry`, `pubsub_topics`, `cloud_tasks_queues`, `scheduler_daily_review_job`, `service_accounts` |

> **Honest note on the agent service account.** The PRD §26 line "Agent Runtime has no direct write access to commerce collections" is *not* expressible in IAM: Firestore roles apply to the whole database for server-side clients and security rules do not apply to them. `iam.tf` therefore grants the agent SA `roles/datastore.user` (plus `aiplatform.user` and `cloudtasks.enqueuer`), and the commerce-collection write ban stays a **structural** guarantee — agent_runtime has no code path that writes commerce collections; every commerce mutation goes over HTTP through commerce_api's ToolGateway. The caveat is repeated at the top of `iam.tf`; do not present the IAM setup as collection-scoped.

## 4. Build, push and deploy the images

Build the exact reviewed commit with its short SHA as an immutable tag. Run one
path from the repository root:

```bash
TAG="$(git rev-parse --short=12 HEAD)"
./infra/deploy/build-cloud.sh <PROJECT_ID> us-central1 margvia "$TAG"
```

```powershell
$Tag = (git rev-parse --short=12 HEAD)
.\infra\deploy\build.ps1 -ProjectId <PROJECT_ID> -Tag $Tag
```

`build-cloud.sh` uses Cloud Build and requires no local Docker daemon. The tag
must match Terraform's `image_tag`. Images land at
`<REGION>-docker.pkg.dev/<PROJECT_ID>/margvia/{commerce-api,signal-worker,agent-runtime,web}:<TAG>`.

The four Dockerfiles, all built with the **repo root as context** (the root `.dockerignore` strips `.git`, `.venv`, `__pycache__`, `**/tests`, `docs`, `evals`, `infra`, `*.md`, `apps/web/node_modules` and `apps/web/.next`):

| Dockerfile | Shape |
| --- | --- |
| `infra/deploy/Dockerfile.commerce_api` | `uv` multi-stage: `uv sync --frozen --no-dev --package margvia-commerce` in the builder, `python:3.13-slim-bookworm` runtime, non-root `margvia` user, `scenarios/` baked in at `/app/scenarios` (`MARGVIA_SCENARIOS_DIR`), uvicorn on `${PORT:-8080}` |
| `infra/deploy/Dockerfile.signal_worker` | same pattern, `--package margvia-signals` |
| `infra/deploy/Dockerfile.agent_runtime` | same pattern, `--package margvia-agents` |
| `infra/deploy/Dockerfile.web` | node multi-stage (`deps` → `builder` → `runner`). `apps/web/next.config.ts` sets `output: "standalone"`, so the runner copies `.next/standalone` (server.js + only the traced `node_modules` files), then `.next/static` and `public/` next to it, and runs `node server.js` as the non-root `node` user with `HOSTNAME=0.0.0.0` and `PORT=8080` |

`NEXT_PUBLIC_API_URL` is inlined into the client bundle at **build** time, so the web image is built with `--build-arg NEXT_PUBLIC_API_URL=<commerce_api_url>` (both scripts do this, defaulting to the deterministic `https://margvia-commerce-api-<project-number>.<region>.run.app`). A runtime env var cannot change it — **rebuild the web image if that URL ever changes.**

The committed `infra/deploy/cloudbuild.yaml` builds all four images concurrently;
do not improvise separate builds or substitute `latest` during the judged deploy.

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
| `MARGVIA_AGENT_ORCHESTRATOR` | `legacy` | `workflow` — native ADK 2 Graph-based Workflow; Terraform pins this on agent-runtime |
| `MARGVIA_LITELLM_MODEL` | `openai/gpt-5.6-luna` | unset |
| `OPENAI_API_KEY` | required for local agent execution | unset |
| `MARGVIA_TELEMETRY` | `off` (dev often uses `console`) | `gcp` |
| `MARGVIA_TIME_SCALE` | `4000.0` | `4000.0` (`var.time_scale`) — both task-queue adapters divide the delay by it, so a 4-day verification window fires ~86s after execution instead of 4 real days. Set `1.0` for real-time delays |
| `MARGVIA_STORE_ID` | `demo_store` | `demo_store` (unchanged) |
| `MARGVIA_COMMERCE_API_URL` | `http://localhost:8001` | commerce-api Cloud Run URL |
| `MARGVIA_SIGNAL_WORKER_URL` | `http://localhost:8002` | signal-worker Cloud Run URL |
| `MARGVIA_AGENT_RUNTIME_URL` | `http://localhost:8003` | agent-runtime Cloud Run URL |
| `MARGVIA_GOOGLE_CLOUD_PROJECT` | unset | `<PROJECT_ID>` — **required** by the Pub/Sub and Cloud Tasks adapters (they raise without it); the Firestore adapter falls back to the ADC default project when unset |
| `MARGVIA_GOOGLE_CLOUD_LOCATION` | `us-central1` | your region (Cloud Tasks queue path; **not** the Vertex location) |
| `MARGVIA_VERTEX_MODEL_LOCATION` | `global` | `global` — Gemini 3.7 Flash inference endpoint |
| `MARGVIA_TOPIC_COMMERCE_EVENTS` | `commerce-events` | same (only change if Terraform names differ) |
| `MARGVIA_TOPIC_BUSINESS_SIGNALS` | `business-signals` | same |
| `MARGVIA_TOPIC_AGENT_RUN_EVENTS` | `agent-run-events` | same |
| `MARGVIA_QUEUE_VERIFICATION` | `verification-tasks` | same |
| `MARGVIA_QUEUE_MERCHANT_INSTRUCTIONS` | `merchant-instruction-tasks` | same |
| `MARGVIA_QUEUE_RETRY` | `retry-tasks` | same |
| `MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL` | unset (the local queue ignores it) | `margvia-agent-runtime@<PROJECT_ID>.iam.gserviceaccount.com` — **required** with `MARGVIA_TASKS=cloudtasks`: the Cloud Tasks API only mints an OIDC token for an HTTP target when the task names a service account. `run.tf` sets it from the SA `iam.tf` provisions; all three Python service identities can act as it and enqueue their owned step, and it can invoke agent_runtime plus signal_worker |
| `MARGVIA_INTERNAL_TOKEN` | `local-dev-token` | a strong random secret from Secret Manager, identical across the three Python services (they call each other with it) |
| `MARGVIA_OPERATOR_TOKEN` | unset | Secret Manager ref on commerce-api only; exact match required for state-changing public routes |
| `MARGVIA_SCHEDULER_SERVICE_ACCOUNT_EMAIL` | unset | exact Scheduler service-account email on commerce-api only; its signed ID token is verified by issuer, audience and email |
| `MARGVIA_SHOPIFY_AUTHORITATIVE` | `false` | `true` on all three Python services when Terraform `shopify_enabled=true`; changes inventory/source-of-truth behavior without distributing credentials |
| `MARGVIA_SHOPIFY_ENABLED` | `false` | `true` on commerce-api only; mounts webhook/sync routes and the Admin API bridge |
| `MARGVIA_SHOPIFY_SHOP_DOMAIN`, `MARGVIA_SHOPIFY_ADMIN_TOKEN`, `MARGVIA_SHOPIFY_WEBHOOK_SECRET`, `MARGVIA_SHOPIFY_LOCATION_ID` | unset | Secret Manager refs on commerce-api only |
| `MARGVIA_FULL_CONTENT_CAPTURE` | `false` | `false` — must stay false; a settings validator **rejects** `true` whenever `MARGVIA_MODE != local` (PRD §24.8) |

Three more `MARGVIA_*` vars are read straight from `os.environ` by commerce_api rather than through `Settings`, and `run.tf` sets all three on the commerce-api service: `MARGVIA_PRODUCER_VERSION` (`local-dev` → the deployed image tag; stamped into event envelopes), `MARGVIA_CORS_ORIGINS` (`http://localhost:3000` → the web Cloud Run URL) and `MARGVIA_SCENARIOS_DIR` (`<repo>/scenarios` → `/app/scenarios`, baked into the image by `Dockerfile.commerce_api`).

### `GOOGLE_*` variables (read by Google client libraries)

| Variable | Local value | GCP value |
| --- | --- | --- |
| `GOOGLE_GENAI_USE_VERTEXAI` | unset | `1` — routes ADK's Gemini calls through Vertex AI (agent-runtime service) |
| `GOOGLE_CLOUD_PROJECT` | unset | `<PROJECT_ID>` (Vertex client + ADC default project) |
| `GOOGLE_CLOUD_LOCATION` | unset | `global` — the Vertex client location. Not your region: `gemini-3.7-flash` is served from the multi-region endpoint only, so `us-central1` 404s. Terraform sets it from `var.vertex_location` |
| `GOOGLE_APPLICATION_CREDENTIALS` | unset | leave unset on Cloud Run (services use their ambient service-account identity); only set to a key path for local-machine runs against GCP when ADC login is not an option |
| `FIRESTORE_EMULATOR_HOST` | unset (optional: point at the Firestore emulator for an intermediate rehearsal — the adapter honors it natively) | unset |

### Web app

| Variable | Local value | GCP value |
| --- | --- | --- |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8001` (default) | commerce-api Cloud Run URL (baked at build time — rebuild the web image after the URL is known) |
| `NEXT_PUBLIC_REQUIRE_OPERATOR_TOKEN` | `false` | `true` (baked at build time); the browser prompts on the first mutation and keeps the code only in session storage |

An intermediate rehearsal that de-risks the flip without deploying anything: run the local stack with only `MARGVIA_STORE=firestore` + `MARGVIA_GOOGLE_CLOUD_PROJECT` (or the emulator) — the store adapter is exercised while bus/tasks stay local and the agent continues through the configured real LiteLLM provider.

## 6. Initialize the Shopify-backed store and smoke-test Vertex

Shopify is authoritative in the judged GCP deployment. Synthetic Scenario Lab
reset/playback and sandbox mutations intentionally answer `409`; do not seed
the real-store deployment with `scripts/seed.py`. Initialize it in this order:

1. `POST /internal/history/bootstrap-configuration` for Margvia-owned detector,
   policy, segment and storefront configuration only.
2. `POST /internal/shopify/sync-catalog` to pull real products and inventory.
3. `POST /internal/history/import-shopify-orders?days=60` for the real baseline.
4. Compile and activate a goal through Vertex.
5. Generate a paid order or inventory change in the Shopify development store
   and prove its signed webhook traversed the deployed pipeline.

The exact curl sequence, including internal/operator headers and commands that
read service URLs from `terraform output`, is
[`infra/deploy/deploy.md` §10](../infra/deploy/deploy.md#10-smoke-tests-first-time-on-gcp).
Retain each returned count and the `/v1/shopify/activity` projection as evidence.
The Objective Compiler response must be a `GoalContract` draft, and Firestore
must contain a `model_calls` document with real Vertex `usage_metadata` and the
catalog-priced `estimated_cost_usd`.

Then run the agent eval suites against the real model. `evals/runner.py` drives the same production ADK stage contracts and deterministic policy/simulation code over a fresh in-memory `Platform` per case. It is a white-box evaluation harness, not a replay of the outer workflow's event topology. Its fake option is a direct eval-only injection, not a runtime backend:

```bash
uv run python evals/runner.py                    # all suites on the fake backend — must be green first
uv run python evals/runner.py --suite incident_directives  # merchant text → typed contract
uv run python evals/runner.py --backend vertex   # the GCP-day switch: first real-model run
```

Output is a PASS/FAIL table on stdout plus a JSON report at `evals/out/report.json` (expected vs observed per check). Exit code `0` only when every executed case passed, `1` on any failure, `2` when no cases were found or the backend is misconfigured.

`--backend vertex` needs ADC (`gcloud auth application-default login`) and `GOOGLE_CLOUD_PROJECT`; `MARGVIA_VERTEX_MODEL_LOCATION` defaults to `global` and the runner sets `GOOGLE_GENAI_USE_VERTEXAI=1` itself. Reading the results: `policy_compliance` is model-free (the deterministic PRD §16.3 gate is pure code) and must stay identical on both backends, while `diagnosis`, `planning`, `tool_trajectories`, and `incident_directives` call the live model — their expected values were pinned against the deterministic backend, so score them against the PRD §27 target ("at least 90% correct tool trajectory across curated eval cases"), not against a perfect first vertex run. `evals/README.md` has the case schema and the per-suite check semantics.

## 7. Cloud Scheduler activation

`scheduler.tf` provisions the proactive loop that the Scenario Lab's `advance_day` timeline entry stands in for locally (the scenario engine is explicitly the scheduler-equivalent):

1. **`margvia-daily-review`** — cron `var.daily_review_schedule` (default `0 9 * * *`, `var.scheduler_time_zone` = `Etc/UTC`), always created. It `POST`s `{commerce_api_url}/internal/reviews/daily-due` with an OIDC token for the `margvia-scheduler` SA and the commerce URL as audience. Commerce verifies the Google signature, issuer, exact audience and exact configured Scheduler email before emitting `goal.daily_review_due`; an arbitrary Bearer token cannot enter the public service's internal routes. The event then flows through Pub/Sub and the deterministic `daily_review_gate`. With no active goal the route answers 200 and emits nothing.
2. **`margvia-horizon-check`** — cron `var.horizon_check_schedule` (default `0 21 * * *`), **created only when `horizon_check_enabled = true`**. It stays a **direct** agent_runtime trigger (`POST {agent_runtime_url}/internal/agent-runs` with `{"trigger_type": "daily_review", "store_id": <store_id>}`), deliberately: horizon evaluation happens inside the daily-review bounded run, and near end of day the §9.3 gate may rightly suppress an on-track review — this optional job exists precisely to force that evaluation run. Off by default.

After the apply, confirm the jobs exist and force one run rather than waiting for the cron:

```bash
gcloud scheduler jobs list --location <REGION>
gcloud scheduler jobs run margvia-daily-review --location <REGION>
```

With a goal active, verify the `goal.daily_review_due` document appears in the `events` collection (`source = "scheduler"`) together with a `daily_review_gate` detector run tied to it — `TRIGGERED` with a following `agent_runs` document, or `SUPPRESSED` with the recorded reason. The §9.3 conditions decide which, and both are valid proof. With no active goal the job still succeeds (HTTP 200) and nothing is emitted.

## 8. Cloud Trace verification

With `MARGVIA_TELEMETRY=gcp`, all three services export ADK + custom business spans to Cloud Trace (best-effort; export failures are logged and never affect business decisions).

1. Create a paid test order or inventory change in the connected Shopify development store and confirm `/v1/shopify/activity` shows the webhook plus detector evaluations. A material event continues through the same Pub/Sub → Signal Worker → Agent Runtime path.
2. Open the resulting incident in the Merchant Console → plan detail. Every persisted run carries a `trace_id`; the UI renders the deep link `https://console.cloud.google.com/traces/list?tid={trace_id}` whenever one exists.
3. In Cloud Trace, verify the bounded-run trace spans **cross service boundaries**: the agent run's spans (LoadContext → agents → policy → executor) and the commerce_api tool-execution spans share one trace via W3C `traceparent` headers; bus hops carry the context in message attributes.
4. Verify **bounded traces**: the deferred verification run is a *new* trace (not a continuation) linked to the planning trace via causal IDs/span links — there must be no single long-running trace.
5. Spot-check span attributes: only `margvia.*` IDs and numbers — no prompt or payload bodies.
6. Cloud Logging: confirm the structured one-line JSON logs carry the bound IDs (`correlation_id`, `workflow_run_id`, …) — this is the video's "runs on Google Cloud" proof.

Run the full seven-day Scenario Lab locally with
`MARGVIA_SHOPIFY_ENABLED=false` and `MARGVIA_SHOPIFY_AUTHORITATIVE=false`. The
video may use that local sequence for the compressed story, then show the real
Shopify event, Cloud Run URL/dashboard, Firestore and Vertex/Trace evidence for
the GCP backend.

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
| Vertex model selection (`get_model` returns the `gemini-3.7-flash` adapter at `global`) | Unit tests |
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
