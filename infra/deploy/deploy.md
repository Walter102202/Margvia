# Margvia — GCP deployment runbook

Everything in this repo runs end-to-end locally without GCP credentials, using
local infrastructure adapters and a real model through LiteLLM. A provider API
key is still required for executable agent runs.
This runbook is the "just connect GCP" path: create a project, apply the
Terraform in `infra/terraform`, build and push four images, and the same code
runs on Cloud Run with Firestore, Pub/Sub, Cloud Tasks, Cloud Scheduler and
Vertex AI selected purely by `MARGVIA_*` environment variables (already wired
into the Cloud Run env blocks by `run.tf`).

Nothing here has been applied yet; `terraform validate` passes against
provider `hashicorp/google` v7.x.

## 1. Prerequisites

- A GCP project with billing enabled; `PROJECT_ID` below refers to it.
- `gcloud` authenticated: `gcloud auth login` and
  `gcloud auth application-default login`, then
  `gcloud config set project <PROJECT_ID>`.
- Terraform >= 1.9, Docker (buildx), and this repository.
- Roles for the deployer: Owner on the demo project is simplest. The billing
  budget additionally needs Billing Account Costs Manager (or set
  `enable_billing_budget = false`, its default).

## 2. Create the internal token secret (out of band, once)

The shared `MARGVIA_INTERNAL_TOKEN` secret is deliberately **not** created by
Terraform so its value never enters Terraform state; `run.tf` only references
it via a data source and mounts it as an env var.

```bash
gcloud services enable secretmanager.googleapis.com
python -c "import secrets; print(secrets.token_urlsafe(32))" | \
  gcloud secrets create margvia-internal-token --data-file=-
```

(If you pick a different secret id, set `internal_token_secret_id` in your
tfvars.)

## 3. Terraform — phase 1 (APIs + image repository)

Cloud Run services cannot deploy before their images exist, and images cannot
be pushed before the Artifact Registry repository exists. Bootstrap the
repository (and the APIs it depends on) first:

```bash
cd infra/terraform
terraform init
terraform apply -target=google_artifact_registry_repository.margvia \
  -var "project_id=<PROJECT_ID>"
```

## 4. Build and push the four images

From the repo root (either script; they are equivalent):

```bash
./infra/deploy/build.sh <PROJECT_ID>            # bash
```

```powershell
.\infra\deploy\build.ps1 -ProjectId <PROJECT_ID>  # PowerShell
```

Both scripts:

- resolve the project number and compute the deterministic commerce_api URL
  (`https://margvia-commerce-api-<project-number>.<region>.run.app`),
- pass it as `--build-arg NEXT_PUBLIC_API_URL=...` to the web build
  (`NEXT_PUBLIC_*` is inlined into the client bundle at **build** time — a
  runtime env var cannot change it, so rebuild the web image if the URL
  changes),
- build all images for `linux/amd64` and push to
  `<region>-docker.pkg.dev/<PROJECT_ID>/margvia/{commerce-api,signal-worker,agent-runtime,web}:latest`.

Alternative without local Docker: `gcloud builds submit` with a small Cloud
Build config per image (each Dockerfile is under `infra/deploy/`, build
context is the repo root).

## 5. Terraform — phase 2 (everything)

```bash
cd infra/terraform
terraform apply -var "project_id=<PROJECT_ID>" \
  -var "alert_notification_email=you@example.com"   # optional
```

This creates: Firestore native `(default)` database plus every composite index
(PRD section 20 — index builds can take a few minutes to reach READY), the
three Pub/Sub topics with OIDC push subscriptions, the two Cloud Tasks queues,
the Cloud Scheduler daily-review job, four Cloud Run services (min instances
0) with per-service least-privilege service accounts, monitoring alert
policies, and (optionally) the billing budget.

`terraform output` prints the four service URLs.

## 6. The env matrix (what actually flips local -> GCP)

`run.tf` sets all of this already; listed here so the switch is auditable.
Source of truth for the names: `packages/platform/margvia_platform/settings.py`
(env prefix `MARGVIA_`).

| Variable | Local default | GCP value | Consumed by |
| --- | --- | --- | --- |
| `MARGVIA_MODE` | `local` | `gcp` | all — mode marker; enables OIDC acceptance in agent_runtime auth, forbids full content capture |
| `MARGVIA_STORE` | `memory` | `firestore` | all — DocumentStore adapter selection |
| `MARGVIA_BUS` | `local` | `pubsub` | commerce_api, signal_worker — EventBus adapter |
| `MARGVIA_TASKS` | `local` | `cloudtasks` | agent_runtime — TaskQueue adapter |
| `MARGVIA_MODEL_BACKEND` | `litellm` | `vertex` | agent_runtime — real local provider vs `gemini-3.7-flash` |
| `MARGVIA_LITELLM_MODEL` / `OPENAI_API_KEY` | `openai/gpt-5.6-luna` / required | unset | agent_runtime — local real-model transport |
| `MARGVIA_TELEMETRY` | `off` | `gcp` | all — OTLP/Cloud Trace export |
| `MARGVIA_TIME_SCALE` | `4000.0` | `4000.0` | both task queues divide delays by it; keeps verification callbacks inside the demo. Set `1.0` for real-time delays |
| `MARGVIA_STORE_ID` | `demo_store` | `demo_store` | all |
| `MARGVIA_COMMERCE_API_URL` | `http://localhost:8001` | Cloud Run URL | agent_runtime tool execution |
| `MARGVIA_SIGNAL_WORKER_URL` | `http://localhost:8002` | Cloud Run URL | local bus only; harmless in GCP |
| `MARGVIA_AGENT_RUNTIME_URL` | `http://localhost:8003` | Cloud Run URL | commerce_api compile proxy, task targets |
| `MARGVIA_GOOGLE_CLOUD_PROJECT` | unset | project id | GCP adapters (Firestore/PubSub/Tasks) |
| `MARGVIA_GOOGLE_CLOUD_LOCATION` | `us-central1` | region | Cloud Tasks queue path |
| `MARGVIA_TOPIC_COMMERCE_EVENTS` | `commerce-events` | same | commerce_api publisher |
| `MARGVIA_TOPIC_BUSINESS_SIGNALS` | `business-signals` | same | signal_worker publisher |
| `MARGVIA_TOPIC_AGENT_RUN_EVENTS` | `agent-run-events` | same | reserved (no publisher yet) |
| `MARGVIA_QUEUE_VERIFICATION` | `verification-tasks` | same | agent_runtime |
| `MARGVIA_QUEUE_RETRY` | `retry-tasks` | same | agent_runtime |
| `MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL` | unset | `margvia-agent-runtime@<PROJECT_ID>.iam.gserviceaccount.com` (set by `run.tf`) | agent_runtime — service account named in the task OIDC token |
| `MARGVIA_INTERNAL_TOKEN` | `local-dev-token` | Secret Manager ref | all internal routes |
| `MARGVIA_FULL_CONTENT_CAPTURE` | `false` | `false` (must stay false; settings validator rejects `true` outside local mode) | agent_runtime |
| `MARGVIA_PRODUCER_VERSION` | `local-dev` | image tag | commerce_api event envelopes |
| `MARGVIA_CORS_ORIGINS` | `http://localhost:3000` | web URL | commerce_api CORS |
| `MARGVIA_SCENARIOS_DIR` | `<repo>/scenarios` | `/app/scenarios` (baked into the image) | commerce_api Scenario Lab |
| `GOOGLE_GENAI_USE_VERTEXAI` | unset | `1` | ADK/genai Vertex backend |
| `GOOGLE_CLOUD_PROJECT` / `GOOGLE_CLOUD_LOCATION` | unset | project / region | ADK/genai Vertex backend |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8001` | commerce_api URL (**build arg**, not runtime) | web |

## 7. Service-to-service auth matrix

| Caller -> Callee | Transport identity | App-level check |
| --- | --- | --- |
| Browser -> web / commerce_api | none (public ingress) | merchant routes are public demo surface |
| Pub/Sub -> signal_worker `/internal/events/push` | OIDC as `margvia-pubsub-push` (run.invoker) | bearer accepted in `MARGVIA_MODE=gcp` (gap 1, closed in code) |
| Pub/Sub -> agent_runtime `/internal/agent-runs/push` | OIDC as `margvia-pubsub-push` (run.invoker) | bearer accepted in `MARGVIA_MODE=gcp` |
| Scheduler -> commerce_api `/internal/reviews/daily-due` (daily review) | OIDC as `margvia-scheduler` (run.invoker; commerce ingress is public, grant kept for private flips) | bearer accepted in gcp mode |
| Scheduler -> agent_runtime `/internal/agent-runs` (optional horizon check) | OIDC as `margvia-scheduler` (run.invoker) | bearer accepted in gcp mode |
| Cloud Tasks -> agent_runtime `/internal/verifications/{id}/run` | OIDC as `margvia-agent-runtime` (run.invoker) | also carries `X-Margvia-Internal` (the enqueuer attaches it in every mode) |
| agent_runtime -> commerce_api `/internal/*` | `X-Margvia-Internal` shared secret (commerce ingress is public; run.invoker granted anyway) | exact token match |
| commerce_api -> agent_runtime `/internal/compile` | Google-signed ID token in gcp mode (gap 3, closed in code) | `X-Margvia-Internal` also sent |

## 8. Known gaps to close on GCP day (small, deliberate, code-side)

Four GCP-only auth/config seams were tracked here while the local-first build
froze `services/`. All four are now closed in code; nothing on this list needs
GCP-day action:

1. **signal_worker push auth — closed (no GCP-day action).**
   `margvia_signals.app.require_internal` now mirrors agent_runtime's
   conditional: when `settings.mode == "gcp"` a push carrying only the OIDC
   `Authorization` bearer (already IAM-verified by Cloud Run ingress) is
   accepted, because Pub/Sub push cannot send custom headers. Outside gcp mode
   the exact `X-Margvia-Internal` token is still required.
2. **Cloud Tasks OIDC service account — closed (no GCP-day action).** The task
   OIDC token now names a service account, which the Cloud Tasks API requires
   for HTTP targets. The chain is pure configuration:
   `MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL` → `Settings.tasks_service_account_email`
   → `build_platform` → `CloudTasksQueue(service_account_email=...)`. `run.tf`
   sets it to `margvia-agent-runtime@<PROJECT_ID>.iam.gserviceaccount.com`
   (`local.margvia_gcp_env`), and `iam.tf` already grants that SA actAs on
   itself plus run.invoker on agent_runtime. Left unset the adapter emits the
   previous audience-only token, so local mode is unaffected.
3. **commerce_api -> agent_runtime compile proxy — closed (no GCP-day action).**
   agent_runtime is private (IAM-gated ingress) and the goal-compile proxy used
   to send only the shared token. It now also attaches a Google-signed ID token
   in gcp mode via `margvia_commerce.idtoken.GoogleIdTokenProvider` (lazy
   `google.auth` import, audience = `settings.agent_runtime_url` — the base
   service URL Cloud Run IAM expects — cached per audience with 300s refresh
   slack). A credential failure returns 503 `AGENT_RUNTIME_AUTH_UNAVAILABLE`
   rather than firing an unauthenticated request. `iam.tf` already grants the
   commerce SA run.invoker on agent_runtime.
4. **Scheduler path — closed (no GCP-day action).** commerce_api now exposes
   `POST /internal/reviews/daily-due`, which emits the `goal.daily_review_due`
   root event through the same emission helper the Scenario Lab's
   `advance_day` entries use (`EventService.emit_daily_review_due`), and
   `scheduler.tf` points the daily-review job at it (OIDC audience = the
   commerce_api URL; `iam.tf` grants the scheduler SA run.invoker on
   commerce_api for private-ingress flips). The PRD 9.3 path — scheduler ->
   commerce_api -> Pub/Sub -> signal_worker daily-review gate -> agent run —
   now runs on GCP exactly as locally, ledger event included; with no active
   goal the route is a documented 200 no-op. The optional horizon-check job
   deliberately keeps the direct agent_runtime trigger so the end-of-day
   horizon evaluation cannot be gated away (see `scheduler.tf`).

None of these change business logic; all are exercised paths locally (the
full pytest battery covers the local equivalents).

## 9. Security note: the agent service account (PRD section 26)

The PRD requires "Agent Runtime has no direct write access to commerce
collections". Firestore IAM has no per-collection granularity for
server-side (IAM-authenticated) clients and security rules do not apply to
them, so this is **not expressible in IAM**. `iam.tf` grants
`roles/datastore.user` to the agent SA and the commerce-collection write ban
remains a structural guarantee: agent_runtime has no code path that writes
commerce collections — every commerce mutation goes through commerce_api's
ToolGateway over HTTP (WF3 write-ownership contract, covered by tests). The
caveat is stated in `iam.tf` as well; do not present the IAM setup as
collection-scoped.

## 10. Smoke tests (first time on GCP)

Everything below was validated locally with the local adapters; the items
marked (new) run against real GCP services for the first time.

```bash
COMMERCE=$(terraform -chdir=infra/terraform output -raw commerce_api_url)
WEB=$(terraform -chdir=infra/terraform output -raw web_url)

# 1. Liveness
curl "$COMMERCE/healthz"

# 2. Seed + scenario reset (Firestore writes — new)
curl -X POST "$COMMERCE/v1/scenarios/inventory_risk/reset"

# 3. Vertex smoke test (first real Gemini 3.7 Flash call — new):
#    compile a goal; the response must be a GoalContract draft.
DRAFT=$(curl -X POST "$COMMERCE/v1/goals/compile" -H "Content-Type: application/json" \
  -d '{"source_text": "Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts."}')
echo "$DRAFT"

# 4. Create + activate the goal. Scenario playback refuses to start without an
#    active goal (409 NO_ACTIVE_GOAL) — without it every detector suppresses
#    with GOAL_NOT_AFFECTED and step 5 would show an empty incident list.
curl -X POST "$COMMERCE/v1/goals" -H "Content-Type: application/json" -d "$DRAFT"
GOAL_ID=$(echo "$DRAFT" | python -c "import json,sys; print(json.load(sys.stdin)['goal_id'])")
curl -X POST "$COMMERCE/v1/goals/$GOAL_ID/activate"

# 5. Full pipeline (Pub/Sub push + detectors + agent run + Cloud Tasks — new)
curl -X POST "$COMMERCE/v1/scenarios/inventory_risk/run"
curl "$COMMERCE/v1/incidents"

# 6. Scheduler (fire the daily review immediately instead of waiting for cron)
gcloud scheduler jobs run margvia-daily-review --location <region>

# 7. Cloud Trace: console -> Trace explorer; a bounded run appears as one
#    trace (agent_run root span with margvia.* id attributes). The Console's
#    plan detail page deep-links to
#    https://console.cloud.google.com/traces/list?tid=<trace_id>.
```

Also run the eval suite against the real model once:
`uv run python evals/runner.py --backend vertex`.

## 11. Cost guardrails

- Every Cloud Run service has `min_instance_count = 0` (PRD section 26).
- Gemini is called only from bounded agent runs (goal compilation, decisions,
  audits, replans) — never per order/session; the signal_worker has no model
  dependency at all.
- Set `enable_billing_budget = true` + `billing_account_id` +
  `alert_notification_email` to activate the budget with 50/90/100% alerts.
- Tear down with `terraform destroy` (the Firestore database is created with
  delete protection disabled on purpose — demo data only).
