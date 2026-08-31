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
- Terraform >= 1.11 (the contract tests use `override_during`), Docker
  (buildx), and this repository.
- Roles for the deployer: Owner on the demo project is simplest. The billing
  budget additionally needs Billing Account Costs Manager (or set
  `enable_billing_budget = false`, its default).

## 2. Out-of-band prerequisites (once per project)

Terraform deliberately does not own the secret payloads, the state bucket, or
the Cloud Build bootstrap grants. Each is here for a reason, and
`terraform destroy` will not remove any of them — see §12.

### 2.1 Runtime secrets

Secret values are created **out of band** so they
never enter Terraform state. `run.tf` resolves only their Secret Manager ids
and mounts the values into `commerce_api`; the internal token is also mounted
into the two private Python services. The Shopify connection needs a custom app
on a development store with the inbound read scopes plus the outbound scopes in
[`docs/shopify-tools.md`](../../docs/shopify-tools.md): `read_products`,
`read_orders`, `read_inventory`, `write_products`, `write_inventory`,
`write_inventory_transfers`, `write_discounts`, and `write_marketing_events`.

```bash
gcloud services enable secretmanager.googleapis.com

# Create a secret if absent, then add the value read from stdin as a new version.
put_secret() {
  local name="$1"
  gcloud secrets describe "$name" >/dev/null 2>&1 || \
    gcloud secrets create "$name" --replication-policy=automatic
  gcloud secrets versions add "$name" --data-file=-
}

python -c "import secrets; print(secrets.token_urlsafe(32), end='')" | \
  put_secret margvia-internal-token

# Keep this code: the hosted UI asks for it before any state-changing action.
OPERATOR_TOKEN="$(python -c "import secrets; print(secrets.token_urlsafe(32), end='')")"
printf %s "$OPERATOR_TOKEN" | put_secret margvia-operator-token
echo "Margvia demo access code: $OPERATOR_TOKEN"
unset OPERATOR_TOKEN

# Enter each Shopify value without putting it in shell history.
read -r -p "Shop domain (example.myshopify.com): " VALUE
printf %s "$VALUE" | put_secret margvia-shopify-shop-domain; unset VALUE
read -r -s -p "Shopify Admin API token: " VALUE; echo
printf %s "$VALUE" | put_secret margvia-shopify-admin-token; unset VALUE
read -r -s -p "Shopify webhook signing secret: " VALUE; echo
printf %s "$VALUE" | put_secret margvia-shopify-webhook-secret; unset VALUE
read -r -p "Shopify location GID: " VALUE
printf %s "$VALUE" | put_secret margvia-shopify-location-id; unset VALUE
```

If any id differs, set the corresponding `*_secret_id` Terraform variable.
Retain the operator code in the submission team's password manager and share it
privately with judges; it is deliberately not baked into the web image.

### 2.2 Terraform state bucket

State must not live next to the checkout:
a local `terraform.tfstate` is one `git worktree remove` away from orphaning
every deployed resource, with no way to destroy or amend it except by hand.
A state bucket cannot be created by the configuration it stores, so it is
bootstrapped here. Versioning is what makes a corrupted or half-written state
recoverable:

```bash
gcloud storage buckets create gs://<PROJECT_ID>-tfstate-<PROJECT_NUMBER> \
  --location=<REGION> --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update gs://<PROJECT_ID>-tfstate-<PROJECT_NUMBER> --versioning
```

`versions.tf` declares a **partial** `backend "gcs"` (prefix only), so the
bucket name is supplied at init time and the repository stays project-agnostic.

### 2.3 Cloud Build identity

Only needed if you build with
`build-cloud.sh` (§4) instead of local Docker. On projects created after the
2024 service-account change, `gcloud builds submit` runs as the **Compute
Engine default** service account, which starts with no relevant permissions:
the submit fails with `403 … does not have storage.objects.get` before a build
is even registered. It needs read on the staging bucket, write to Artifact
Registry, and a log sink:

```bash
SA=<PROJECT_NUMBER>-compute@developer.gserviceaccount.com
gcloud projects add-iam-policy-binding <PROJECT_ID> \
  --member="serviceAccount:$SA" --role=roles/artifactregistry.writer
gcloud projects add-iam-policy-binding <PROJECT_ID> \
  --member="serviceAccount:$SA" --role=roles/logging.logWriter
gcloud storage buckets add-iam-policy-binding gs://<PROJECT_ID>_cloudbuild \
  --member="serviceAccount:$SA" --role=roles/storage.objectViewer
```

`objectViewer`, not `objectAdmin`: the source tarball is uploaded by *your*
credentials, so the build identity only ever reads it, and
`logging: CLOUD_LOGGING_ONLY` in `cloudbuild.yaml` means it never writes logs
to that bucket either. Google's own recommendation is a dedicated build service
account rather than the Compute default; that is the right hardening if this
stops being a demo deployment.

## 3. Terraform — phase 1 (APIs + image repository)

Cloud Run services cannot deploy before their images exist, and images cannot
be pushed before the Artifact Registry repository exists. Bootstrap the
repository (and the APIs it depends on) first:

```bash
cd infra/terraform
terraform init -backend-config="bucket=<PROJECT_ID>-tfstate-<PROJECT_NUMBER>"
terraform apply -target=google_artifact_registry_repository.margvia \
  -var "project_id=<PROJECT_ID>"
```

`init` pulls two providers: `hashicorp/google` and `hashicorp/google-beta`. The
beta provider carries exactly one resource here —
`google_project_service_identity` for Pub/Sub (`iam.tf`), which has no GA
equivalent — and it exists because enabling `pubsub.googleapis.com` does not
guarantee the service agent is provisioned by the time the dead-letter IAM
bindings reference it.

## 4. Build and push the four images

Build from the exact reviewed commit and use that commit as an immutable image
tag. Do not deploy `latest`: it cannot prove which source the video exercised.
From the repo root (either script; they are equivalent):

```bash
TAG="$(git rev-parse --short=12 HEAD)"
./infra/deploy/build.sh <PROJECT_ID> us-central1 margvia "$TAG"
```

```powershell
$Tag = (git rev-parse --short=12 HEAD)
.\infra\deploy\build.ps1 -ProjectId <PROJECT_ID> -Tag $Tag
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

### Without a local Docker daemon

`infra/deploy/build-cloud.sh` is the exact equivalent run on Cloud Build —
same registry, same four tags, same `NEXT_PUBLIC_API_URL` resolution:

```bash
TAG="$(git rev-parse --short=12 HEAD)"
./infra/deploy/build-cloud.sh <PROJECT_ID> us-central1 margvia "$TAG"
```

It uploads the repo root once (filtered by `.gcloudignore`, which unlike
`.dockerignore` must *keep* `infra/` — Cloud Build reads the Dockerfiles from
the uploaded source) and runs `infra/deploy/cloudbuild.yaml`, which builds all
four images concurrently on an `E2_HIGHCPU_8` worker and pushes them via the
config's `images:` list. Needs `cloudbuild.googleapis.com` enabled and the
three grants in §2.3 — without them the submit fails with a `403` on the
staging bucket before a build is even registered.

## 5. Terraform — phase 2 (everything)

Save the plan and apply exactly that, rather than letting apply re-plan: this
is the step that creates 90-odd resources at once, and a saved plan is what
makes the apply reviewable and repeatable.

```bash
cd infra/terraform
terraform plan -var "project_id=<PROJECT_ID>" \
  -var "image_tag=<REVIEWED_SHA_TAG>" \
  -var "shopify_enabled=true" \
  -var 'runtime_secret_versions={internal_token="<VERSION>",operator_token="<VERSION>",shopify_shop_domain="<VERSION>",shopify_admin_token="<VERSION>",shopify_webhook_secret="<VERSION>",shopify_location_id="<VERSION>"}' \
  -var "alert_notification_email=you@example.com" \
  -out=margvia.tfplan                              # email optional
terraform apply margvia.tfplan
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
| `MARGVIA_AGENT_ORCHESTRATOR` | `legacy` | `workflow` | agent_runtime — rollback coordinator vs native ADK 2 Graph-based Workflow roots |
| `MARGVIA_LITELLM_MODEL` / `OPENAI_API_KEY` | `openai/gpt-5.6-luna` / required | unset | agent_runtime — local real-model transport |
| `MARGVIA_TELEMETRY` | `off` | `gcp` | all — OTLP/Cloud Trace export |
| `MARGVIA_TIME_SCALE` | `4000.0` | `4000.0` | both task queues divide delays by it; keeps verification callbacks inside the demo. Set `1.0` for real-time delays |
| `MARGVIA_STORE_ID` | `demo_store` | `demo_store` | all |
| `MARGVIA_COMMERCE_API_URL` | `http://localhost:8001` | Cloud Run URL | agent_runtime tool execution |
| `MARGVIA_SIGNAL_WORKER_URL` | `http://localhost:8002` | Cloud Run URL | local bus only; harmless in GCP |
| `MARGVIA_AGENT_RUNTIME_URL` | `http://localhost:8003` | Cloud Run URL | commerce_api compile proxy, task targets |
| `MARGVIA_GOOGLE_CLOUD_PROJECT` | unset | project id | GCP adapters (Firestore/PubSub/Tasks) |
| `MARGVIA_GOOGLE_CLOUD_LOCATION` | `us-central1` | region | Cloud Tasks queue path (**not** the Vertex location — see `GOOGLE_CLOUD_LOCATION` below) |
| `MARGVIA_VERTEX_MODEL_LOCATION` | `global` | `global` | agent_runtime — Gemini publisher-model inference endpoint |
| `MARGVIA_TOPIC_COMMERCE_EVENTS` | `commerce-events` | same | commerce_api publisher |
| `MARGVIA_TOPIC_BUSINESS_SIGNALS` | `business-signals` | same | signal_worker publisher |
| `MARGVIA_TOPIC_AGENT_RUN_EVENTS` | `agent-run-events` | same | reserved (no publisher yet) |
| `MARGVIA_QUEUE_VERIFICATION` | `verification-tasks` | same | agent_runtime |
| `MARGVIA_QUEUE_RETRY` | `retry-tasks` | same | agent_runtime |
| `MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL` | unset | `margvia-agent-runtime@<PROJECT_ID>.iam.gserviceaccount.com` (set by `run.tf`) | agent_runtime — service account named in the task OIDC token |
| `MARGVIA_INTERNAL_TOKEN` | `local-dev-token` | Secret Manager ref | all internal routes |
| `MARGVIA_OPERATOR_TOKEN` | unset | Secret Manager ref | commerce_api only — exact token required for public mutations |
| `MARGVIA_SCHEDULER_SERVICE_ACCOUNT_EMAIL` | unset | `margvia-scheduler@<PROJECT_ID>.iam.gserviceaccount.com` | commerce_api only — allowlist for the verified Scheduler ID token |
| `MARGVIA_SHOPIFY_AUTHORITATIVE` | `false` | `true` when `shopify_enabled=true` | all — inventory/source-of-truth behavior without distributing credentials |
| `MARGVIA_SHOPIFY_ENABLED` + four connection values | `false` / unset | `true` + Secret Manager refs | commerce_api only — webhook, Admin API and catalog bridge |
| `MARGVIA_FULL_CONTENT_CAPTURE` | `false` | `false` (must stay false; settings validator rejects `true` outside local mode) | agent_runtime |
| `MARGVIA_PRODUCER_VERSION` | `local-dev` | image tag | commerce_api event envelopes |
| `MARGVIA_CORS_ORIGINS` | `http://localhost:3000` | web URL | commerce_api CORS |
| `MARGVIA_SCENARIOS_DIR` | `<repo>/scenarios` | `/app/scenarios` (baked into the image) | commerce_api Scenario Lab |
| `GOOGLE_GENAI_USE_VERTEXAI` | unset | `1` | ADK/genai Vertex backend |
| `GOOGLE_CLOUD_PROJECT` | unset | project id | ADK/genai Vertex backend |
| `GOOGLE_CLOUD_LOCATION` | unset | `global` (Terraform `var.vertex_location`) | ADK/genai Vertex backend. **Deliberately not the region**: `gemini-3.7-flash` is served only from the Vertex multi-region `global` endpoint, and a regional location answers `404 NOT_FOUND` on the first `generateContent` call. `google-genai` special-cases `global` onto `https://aiplatform.googleapis.com/`. Every other location stays on `var.region` |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8001` | commerce_api URL (**build arg**, not runtime) | web |
| `NEXT_PUBLIC_REQUIRE_OPERATOR_TOKEN` | `false` | `true` (**build arg**) | web — prompts once and keeps the code in session storage only |

## 7. Service-to-service auth matrix

| Caller -> Callee | Transport identity | App-level check |
| --- | --- | --- |
| Browser -> web / commerce_api reads | none (public ingress) | read-only judged demo surface |
| Browser -> commerce_api mutation | none (public ingress) | exact `X-Margvia-Operator`; Shopify webhook uses its independent HMAC instead |
| Pub/Sub -> signal_worker `/internal/events/push` | OIDC as `margvia-pubsub-push` (run.invoker) | bearer accepted in `MARGVIA_MODE=gcp` (gap 1, closed in code) |
| Pub/Sub -> agent_runtime `/internal/agent-runs/push` | OIDC as `margvia-pubsub-push` (run.invoker) | bearer accepted in `MARGVIA_MODE=gcp` |
| Scheduler -> commerce_api `/internal/reviews/daily-due` (daily review) | OIDC as `margvia-scheduler` (run.invoker) | Google signature, issuer, commerce audience and exact Scheduler email verified in-app |
| Scheduler -> agent_runtime `/internal/agent-runs` (optional horizon check) | OIDC as `margvia-scheduler` (run.invoker) | bearer accepted in gcp mode |
| Cloud Tasks -> agent_runtime `/internal/verifications/{id}/run` | OIDC as `margvia-agent-runtime` (run.invoker) | also carries `X-Margvia-Internal` (the enqueuer attaches it in every mode) |
| agent_runtime -> commerce_api `/internal/*` | `X-Margvia-Internal` shared secret (commerce ingress is public; run.invoker granted anyway) | exact token match |
| commerce_api -> agent_runtime `/internal/compile` | Google-signed ID token in gcp mode (gap 3, closed in code) | `X-Margvia-Internal` also sent |

## 8. Known gaps to close on GCP day (small, deliberate, code-side)

Four GCP-only auth/config seams were tracked here while the local-first build
froze `services/`; a fifth surfaced on GCP day when the runtime path — not the
Terraform — was audited. All five are now closed in code; nothing on this list
needs GCP-day action:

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

5. **Scenario Lab reset on Firestore — closed, but it was not on this list.**
   Found by auditing the runtime path on GCP day itself, not tracked ahead of
   time, and worth recording as the kind of gap the other four were not: the
   apply would have succeeded and the stack would have come up *healthy and
   empty*. `scenario_engine.reset` probed the store with
   `getattr(self._store, "clear", None)` and answered `409 scenario reset
   requires the in-memory store (local mode)` when it was absent — and
   `clear()` existed only on `InMemoryDocumentStore`. Since the reset is the
   only path that seeds the store, `POST /v1/scenarios/<id>/reset` would have
   409'd on Cloud Run and left no products, no 60-day history, nothing for a
   detector to fire on: a blank storefront and a blank Console, with every
   service reporting healthy.

   `clear()` is now a **port** method rather than a capability a service probes
   for, so an adapter that cannot clear is a wiring-time type error instead of
   a runtime 409. `FirestoreDocumentStore.clear()` deletes in 500-document
   write batches, enumerating collections from the database rather than a list
   in code (a hardcoded list drifts and half-resets in silence), and scoping
   each delete to `store_id == <this store>` — the reset route is public, and a
   public route must not be able to empty a whole Firestore database. That
   scope is also complete because every Margvia document carries `store_id`;
   `tests/test_store_id_invariant.py` pins that, since a document written
   without one would quietly survive a reset.

   That reset support is for a future Shopify-off Firestore deployment. The
   judged Shopify-authoritative deployment still rejects Scenario Lab writes
   by design and follows the real-store smoke sequence in §10.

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

This deployment is intentionally **Shopify-authoritative**. Do not use Scenario
Lab `reset`, `run`, `step`, or sandbox perturbations as its smoke test: those
simulated-write routes correctly return `409 SHOPIFY_AUTHORITATIVE_MODE` while
the real store owns commerce state. Seed only Margvia-owned configuration, then
pull the real catalog and history before accepting webhooks.

```bash
COMMERCE=$(terraform -chdir=infra/terraform output -raw commerce_api_url)
WEB=$(terraform -chdir=infra/terraform output -raw web_url)
INTERNAL_TOKEN=$(gcloud secrets versions access latest --secret=margvia-internal-token)
OPERATOR_TOKEN=$(gcloud secrets versions access latest --secret=margvia-operator-token)

# 1. Liveness
curl -fsS "$COMMERCE/healthz"

# 2. Margvia-owned configuration only: no synthetic products or orders.
curl -fsS -X POST "$COMMERCE/internal/history/bootstrap-configuration" \
  -H "X-Margvia-Internal: $INTERNAL_TOKEN"

# 3. Pull the connected location's catalog/inventory, then the last 60 days of
#    paid Shopify orders. Preserve both JSON count responses as deploy evidence.
curl -fsS -X POST "$COMMERCE/internal/shopify/sync-catalog" \
  -H "X-Margvia-Internal: $INTERNAL_TOKEN"
curl -fsS -X POST "$COMMERCE/internal/history/import-shopify-orders?days=60" \
  -H "X-Margvia-Internal: $INTERNAL_TOKEN"

# 4. First real Vertex call, then persist and activate the returned contract.
DRAFT=$(curl -fsS -X POST "$COMMERCE/v1/goals/compile" \
  -H "X-Margvia-Operator: $OPERATOR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"source_text": "Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts."}')
echo "$DRAFT"
CREATED=$(curl -fsS -X POST "$COMMERCE/v1/goals" \
  -H "X-Margvia-Operator: $OPERATOR_TOKEN" \
  -H "Content-Type: application/json" -d "$DRAFT")
GOAL_ID=$(echo "$CREATED" | python -c "import json,sys; print(json.load(sys.stdin)['goal_id'])")
curl -fsS -X POST "$COMMERCE/v1/goals/$GOAL_ID/activate" \
  -H "X-Margvia-Operator: $OPERATOR_TOKEN"

# 5. In Shopify Admin, create a paid test order or change inventory at the
#    configured location. The subscription target must be exactly:
echo "$COMMERCE/v1/shopify/webhooks"

# After Shopify reports a 2xx delivery, this read must show provenance
# SHOPIFY_REAL and detector evaluations for the same root event.
curl -fsS "$COMMERCE/v1/shopify/activity?limit=20"

# 6. Exercise the verified Scheduler identity after a goal exists.
gcloud scheduler jobs run margvia-daily-review --location us-central1

# 7. Open the hosted UI. On its first mutation enter OPERATOR_TOKEN; reads are
#    public and the code is kept only for that browser session.
echo "$WEB"
```

The successful webhook is the end-to-end GCP proof: Commerce writes Firestore
and publishes Pub/Sub; Signal Worker records detector evaluations; a material
signal invokes Agent Runtime on Cloud Run and Vertex; any deferred verification
uses Cloud Tasks. Preserve the matching Cloud Run logs, Firestore documents and
Cloud Trace for the demo video. Also run the eval suite against the real model
once: `uv run python evals/runner.py --backend vertex`.

The reproducible seven-day Scenario Lab remains the **local, Shopify-off** demo:

```bash
MARGVIA_SHOPIFY_ENABLED=false MARGVIA_SHOPIFY_AUTHORITATIVE=false \
  uv run python scripts/dev_all.py
pnpm --dir apps/web dev
# Open http://localhost:3000/lab and reset/run weekly_autopilot.
```

## 11. Cost guardrails

- Every Cloud Run service has `min_instance_count = 0` (PRD section 26).
- Gemini is called only from bounded agent runs (goal compilation, decisions,
  audits, replans) — never per order/session; the signal_worker has no model
  dependency at all.
- Set `enable_billing_budget = true` + `billing_account_id` +
  `alert_notification_email` to activate the budget with 50/90/100% alerts.
- Tear down with `terraform destroy` (the Firestore database is created with
  delete protection disabled on purpose — demo data only).

## 12. Teardown — what `terraform destroy` does not undo

`terraform destroy` is not the whole rollback. Several things survive it
because they were deliberately never in the state (§2):

| Survives destroy | Why | How to remove |
| --- | --- | --- |
| The 16 enabled APIs | `google_project_service` sets `disable_on_destroy = false` — disabling an API a sibling resource still uses breaks it loudly and slowly | `gcloud services disable <api>` |
| The six `margvia-*` runtime secrets (internal, operator, four Shopify values) | created out of band so their values never enter state (§2.1) | `gcloud secrets delete <secret-id>` after recording anything needed for redeploy |
| The state bucket and its objects | cannot be created by the configuration it stores (§2.2) | delete last, after `destroy` — it *is* the record of what to destroy |
| The Cloud Build grants and `<PROJECT_ID>_cloudbuild` staging bucket | granted out of band (§2.3) | `gcloud projects remove-iam-policy-binding` ×2, then the bucket-level binding |

Order matters: `terraform destroy` first, then the out-of-band items, then the
state bucket. Deleting the state bucket first strands every resource it tracked.
