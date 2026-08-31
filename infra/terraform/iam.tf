# Per-service least-privilege service accounts (PRD section 26 Security).
#
# Honest caveat on the agent runtime SA, documented per PRD section 26
# ("Agent Runtime has no direct write access to commerce collections"):
# Firestore IAM has NO per-collection granularity for server-side SDK access
# — roles apply to the whole database, and Firestore security rules do not
# apply to IAM-authenticated server clients. "datastore.user read + writes
# limited to agent_runs/model_calls/verifications/plans/incidents" is simply
# not expressible in IAM. We therefore grant roles/datastore.user and rely on
# the structural guarantee the codebase enforces and tests: agent_runtime has
# no code path that writes commerce collections — every commerce mutation
# goes over HTTP through commerce_api's ToolGateway (WF3 write-ownership
# contract). The IAM grant is broader than the behavior; the behavior is the
# enforced boundary.

# --- Service accounts -------------------------------------------------------

resource "google_service_account" "commerce_api" {
  project      = var.project_id
  account_id   = "margvia-commerce-api"
  display_name = "Margvia commerce_api runtime"

  depends_on = [google_project_service.required]
}

resource "google_service_account" "signal_worker" {
  project      = var.project_id
  account_id   = "margvia-signal-worker"
  display_name = "Margvia signal_worker runtime"

  depends_on = [google_project_service.required]
}

resource "google_service_account" "agent_runtime" {
  project      = var.project_id
  account_id   = "margvia-agent-runtime"
  display_name = "Margvia agent_runtime runtime"

  depends_on = [google_project_service.required]
}

resource "google_service_account" "web" {
  project      = var.project_id
  account_id   = "margvia-web"
  display_name = "Margvia web (Next.js) runtime"

  depends_on = [google_project_service.required]
}

# Identity Pub/Sub push subscriptions authenticate as.
resource "google_service_account" "pubsub_push" {
  project      = var.project_id
  account_id   = "margvia-pubsub-push"
  display_name = "Margvia Pub/Sub push delivery"

  depends_on = [google_project_service.required]
}

# Identity Cloud Scheduler jobs authenticate as.
resource "google_service_account" "scheduler" {
  project      = var.project_id
  account_id   = "margvia-scheduler"
  display_name = "Margvia Cloud Scheduler jobs"

  depends_on = [google_project_service.required]
}

# --- Project-level roles -----------------------------------------------------

locals {
  # Best-effort observability writers shared by the three Python services
  # (PRD 19.5: OTLP -> Cloud Trace / Logging / Monitoring).
  observability_roles = [
    "roles/cloudtrace.agent",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/telemetry.tracesWriter",
  ]

  project_role_members = merge(
    {
      for role in local.observability_roles :
      "commerce_${role}" => { role = role, member = "serviceAccount:${google_service_account.commerce_api.email}" }
    },
    {
      for role in local.observability_roles :
      "signal_${role}" => { role = role, member = "serviceAccount:${google_service_account.signal_worker.email}" }
    },
    {
      for role in local.observability_roles :
      "agent_${role}" => { role = role, member = "serviceAccount:${google_service_account.agent_runtime.email}" }
    },
    {
      # commerce_api is the source-of-truth writer (products, inventory,
      # orders, sessions, checkouts, campaigns, bundles, goals, events,
      # actions ledger via ToolGateway).
      "commerce_datastore" = {
        role   = "roles/datastore.user"
        member = "serviceAccount:${google_service_account.commerce_api.email}"
      }
      # signal_worker writes business_snapshots, detector_runs, signals,
      # incidents and processed-event markers.
      "signal_datastore" = {
        role   = "roles/datastore.user"
        member = "serviceAccount:${google_service_account.signal_worker.email}"
      }
      # agent_runtime writes agent_runs, model_calls, verifications, plans and
      # incident status transitions. See the header caveat: Firestore IAM
      # cannot scope this to collections, so the grant is datastore.user and
      # the commerce-collection write ban is structural (ToolGateway-only).
      "agent_datastore" = {
        role   = "roles/datastore.user"
        member = "serviceAccount:${google_service_account.agent_runtime.email}"
      }
      # Vertex AI Gemini inference (MARGVIA_MODEL_BACKEND=vertex).
      "agent_aiplatform" = {
        role   = "roles/aiplatform.user"
        member = "serviceAccount:${google_service_account.agent_runtime.email}"
      }
      # Verification scheduling: agent_runtime creates Cloud Tasks.
      "agent_tasks_enqueuer" = {
        role   = "roles/cloudtasks.enqueuer"
        member = "serviceAccount:${google_service_account.agent_runtime.email}"
      }
      # Merchant instruction and goal-reevaluation scheduling: commerce_api
      # persists the business command, then creates the durable task.
      "commerce_tasks_enqueuer" = {
        role   = "roles/cloudtasks.enqueuer"
        member = "serviceAccount:${google_service_account.commerce_api.email}"
      }
      # After deterministic goal reevaluation, signal_worker resumes the
      # causing instruction through the same durable queue.
      "signal_tasks_enqueuer" = {
        role   = "roles/cloudtasks.enqueuer"
        member = "serviceAccount:${google_service_account.signal_worker.email}"
      }
      # The web container only needs to write its own logs.
      "web_logging" = {
        role   = "roles/logging.logWriter"
        member = "serviceAccount:${google_service_account.web.email}"
      }
    },
  )
}

resource "google_project_iam_member" "service_roles" {
  for_each = local.project_role_members

  project = var.project_id
  role    = each.value.role
  member  = each.value.member
}

# --- Topic-scoped publish rights (not project-wide) -------------------------

# commerce_api (EventService + ToolGateway) publishes raw events only.
resource "google_pubsub_topic_iam_member" "commerce_publishes_commerce_events" {
  project = var.project_id
  topic   = google_pubsub_topic.commerce_events.name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${google_service_account.commerce_api.email}"
}

# signal_worker publishes business signals only.
resource "google_pubsub_topic_iam_member" "signal_publishes_business_signals" {
  project = var.project_id
  topic   = google_pubsub_topic.business_signals.name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${google_service_account.signal_worker.email}"
}

# --- Dead lettering ----------------------------------------------------------

# Forwarding to a dead-letter topic is done BY the Pub/Sub service agent, not
# by the subscriber: it needs publisher on the dead-letter topic and subscriber
# on every subscription that forwards to it. Without both grants Pub/Sub
# silently keeps redelivering instead of dead-lettering.
#
# The agent's address is derivable from the project number, but deriving it is
# not the same as the principal existing: enabling pubsub.googleapis.com does
# not guarantee the service agent has been provisioned by the time the IAM
# bindings below are created, and a binding to a principal that does not exist
# yet fails. google_project_service_identity materialises it explicitly, which
# also gives the bindings a real dependency edge instead of a string.
resource "google_project_service_identity" "pubsub" {
  # Beta-only resource: the GA provider has no google_project_service_identity.
  provider = google-beta

  project = var.project_id
  service = "pubsub.googleapis.com"

  depends_on = [google_project_service.required]
}

locals {
  pubsub_service_agent = "serviceAccount:${google_project_service_identity.pubsub.email}"
}

resource "google_pubsub_topic_iam_member" "pubsub_agent_publishes_dead_letter" {
  project = var.project_id
  topic   = google_pubsub_topic.dead_letter.name
  role    = "roles/pubsub.publisher"
  member  = local.pubsub_service_agent
}

resource "google_pubsub_subscription_iam_member" "pubsub_agent_subscribes" {
  for_each = {
    commerce_events  = google_pubsub_subscription.commerce_events_to_signal_worker.name
    business_signals = google_pubsub_subscription.business_signals_to_agent_runtime.name
  }

  project      = var.project_id
  subscription = each.value
  role         = "roles/pubsub.subscriber"
  member       = local.pubsub_service_agent
}

# --- OIDC minting ------------------------------------------------------------

# The Pub/Sub service agent must be able to mint OIDC tokens for the push SA.
resource "google_service_account_iam_member" "pubsub_agent_token_creator" {
  service_account_id = google_service_account.pubsub_push.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}

# Cloud Tasks itself mints the callback OIDC token at delivery time. Materialize
# its primary service agent and let that agent use the callback identity; the
# enqueuing callers' grants below are necessary but do not replace this one.
resource "google_project_service_identity" "cloud_tasks" {
  provider = google-beta

  project = var.project_id
  service = "cloudtasks.googleapis.com"

  depends_on = [google_project_service.required]
}

resource "google_service_account_iam_member" "cloud_tasks_acts_as_agent_for_tasks" {
  service_account_id = google_service_account.agent_runtime.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_project_service_identity.cloud_tasks.email}"
}

# Cloud Tasks OIDC: the enqueuing caller must be able to act as the SA named
# in the task's oidc_token. agent_runtime enqueues callbacks that authenticate
# as agent_runtime itself, so it needs actAs on its own SA.
resource "google_service_account_iam_member" "agent_acts_as_itself_for_tasks" {
  service_account_id = google_service_account.agent_runtime.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.agent_runtime.email}"
}

# commerce_api creates instruction/reevaluation tasks whose OIDC identity is
# the shared task callback identity (agent_runtime).
resource "google_service_account_iam_member" "commerce_acts_as_agent_for_tasks" {
  service_account_id = google_service_account.agent_runtime.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.commerce_api.email}"
}

resource "google_service_account_iam_member" "signal_acts_as_agent_for_tasks" {
  service_account_id = google_service_account.agent_runtime.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.signal_worker.email}"
}

# --- Cloud Run invoker matrix (see run.tf for the public bindings) -----------

# Pub/Sub push -> signal_worker and agent_runtime.
resource "google_cloud_run_v2_service_iam_member" "push_invokes_signal_worker" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.signal_worker.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.pubsub_push.email}"
}

resource "google_cloud_run_v2_service_iam_member" "push_invokes_agent_runtime" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.agent_runtime.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.pubsub_push.email}"
}

# Cloud Scheduler -> commerce_api (daily review via /internal/reviews/daily-due).
# commerce_api ingress is public for the demo, but the explicit grant keeps the
# cron working if the operator flips commerce_api to private.
resource "google_cloud_run_v2_service_iam_member" "scheduler_invokes_commerce_api" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.commerce_api.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.scheduler.email}"
}

# Cloud Scheduler -> agent_runtime (optional horizon check, a deliberate
# direct trigger — see scheduler.tf).
resource "google_cloud_run_v2_service_iam_member" "scheduler_invokes_agent_runtime" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.agent_runtime.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.scheduler.email}"
}

# Cloud Tasks verification callbacks authenticate as the agent SA and target
# agent_runtime's own /internal/verifications/{id}/run endpoint.
resource "google_cloud_run_v2_service_iam_member" "agent_invokes_itself" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.agent_runtime.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.agent_runtime.email}"
}

# Confirmed goal amendments enqueue deterministic reevaluation on signal_worker.
resource "google_cloud_run_v2_service_iam_member" "agent_invokes_signal_worker" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.signal_worker.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.agent_runtime.email}"
}

# commerce_api proxies POST /v1/goals/compile to agent_runtime
# /internal/compile (WF3 addendum item 5).
resource "google_cloud_run_v2_service_iam_member" "commerce_invokes_agent_runtime" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.agent_runtime.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.commerce_api.email}"
}

# agent_runtime executes tools via commerce_api /internal/actions/{tool}.
# commerce_api ingress is public for the demo, but the explicit grant keeps
# the topology working if the operator flips commerce_api to private.
resource "google_cloud_run_v2_service_iam_member" "agent_invokes_commerce" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.commerce_api.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.agent_runtime.email}"
}

# --- Secret access -----------------------------------------------------------

# Each Python service reads MARGVIA_INTERNAL_TOKEN from Secret Manager.
resource "google_secret_manager_secret_iam_member" "internal_token_accessors" {
  for_each = {
    commerce = google_service_account.commerce_api.email
    signal   = google_service_account.signal_worker.email
    agent    = google_service_account.agent_runtime.email
  }

  project   = var.project_id
  secret_id = data.google_secret_manager_secret.internal_token.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${each.value}"
}

# Only commerce_api serves operator-authenticated routes and receives Shopify
# webhooks/catalog credentials. Secret payloads remain out of Terraform state.
resource "google_secret_manager_secret_iam_member" "operator_token_accessor" {
  project   = var.project_id
  secret_id = data.google_secret_manager_secret.operator_token.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.commerce_api.email}"
}

resource "google_secret_manager_secret_iam_member" "shopify_secret_accessors" {
  for_each = data.google_secret_manager_secret.shopify

  project   = var.project_id
  secret_id = each.value.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.commerce_api.email}"
}

# Only agent_runtime sends outbound merchant messages (docs/telegram-channel.md).
resource "google_secret_manager_secret_iam_member" "telegram_bot_token_accessor" {
  count = var.telegram_enabled ? 1 : 0

  project   = var.project_id
  secret_id = data.google_secret_manager_secret.telegram_bot_token[0].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.agent_runtime.email}"
}

resource "google_secret_manager_secret_iam_member" "telegram_chat_id_accessor" {
  count = var.telegram_enabled ? 1 : 0

  project   = var.project_id
  secret_id = data.google_secret_manager_secret.telegram_chat_id[0].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.agent_runtime.email}"
}
