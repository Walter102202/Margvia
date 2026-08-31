# Cloud Run services (PRD sections 19.1, 26) + the image repository.
#
# All four services run with min instances 0 (PRD section 26 Cost). Service
# URLs are computed with the deterministic Cloud Run URL format
# (https://<service>-<project-number>.<region>.run.app) so the services can
# reference each other without a dependency cycle.
#
# Ingress model:
#   web            public  (demo UI)
#   commerce_api   public  (browser calls the merchant/storefront/lab APIs
#                           directly; /internal routes are gated app-side by
#                           the MARGVIA_INTERNAL_TOKEN shared secret)
#   signal_worker  private (only the Pub/Sub push SA may invoke)
#   agent_runtime  private (Pub/Sub push, Scheduler, Cloud Tasks callbacks and
#                           commerce_api compile proxy — see iam.tf)

locals {
  commerce_api_name  = "margvia-commerce-api"
  signal_worker_name = "margvia-signal-worker"
  agent_runtime_name = "margvia-agent-runtime"
  web_name           = "margvia-web"

  commerce_api_url  = "https://${local.commerce_api_name}-${data.google_project.current.number}.${var.region}.run.app"
  signal_worker_url = "https://${local.signal_worker_name}-${data.google_project.current.number}.${var.region}.run.app"
  agent_runtime_url = "https://${local.agent_runtime_name}-${data.google_project.current.number}.${var.region}.run.app"
  web_url           = "https://${local.web_name}-${data.google_project.current.number}.${var.region}.run.app"

  registry_base = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.margvia.repository_id}"

  shopify_secret_versions = {
    MARGVIA_SHOPIFY_SHOP_DOMAIN    = var.runtime_secret_versions.shopify_shop_domain
    MARGVIA_SHOPIFY_ADMIN_TOKEN    = var.runtime_secret_versions.shopify_admin_token
    MARGVIA_SHOPIFY_WEBHOOK_SECRET = var.runtime_secret_versions.shopify_webhook_secret
    MARGVIA_SHOPIFY_LOCATION_ID    = var.runtime_secret_versions.shopify_location_id
  }

  # The full MARGVIA_* GCP matrix shared by the three Python services
  # (packages/platform/margvia_platform/settings.py). Flipping local -> GCP is
  # exactly this environment, no code changes (PRD section 8).
  margvia_gcp_env = {
    MARGVIA_MODE               = "gcp"
    MARGVIA_STORE              = "firestore"
    MARGVIA_BUS                = "pubsub"
    MARGVIA_TASKS              = "cloudtasks"
    MARGVIA_MODEL_BACKEND      = "vertex"
    MARGVIA_AGENT_ORCHESTRATOR = "workflow"
    MARGVIA_TELEMETRY          = "gcp"
    MARGVIA_TIME_SCALE         = var.time_scale
    MARGVIA_STORE_ID           = var.store_id
    # Shopify is the source of truth for store facts/writes across the whole
    # pipeline when the real-store bridge is enabled. Connection credentials
    # and the inbound enable flag still belong only to commerce_api below.
    MARGVIA_SHOPIFY_AUTHORITATIVE       = var.shopify_enabled ? "true" : "false"
    MARGVIA_COMMERCE_API_URL            = local.commerce_api_url
    MARGVIA_SIGNAL_WORKER_URL           = local.signal_worker_url
    MARGVIA_AGENT_RUNTIME_URL           = local.agent_runtime_url
    MARGVIA_GOOGLE_CLOUD_PROJECT        = var.project_id
    MARGVIA_GOOGLE_CLOUD_LOCATION       = var.region
    MARGVIA_VERTEX_MODEL_LOCATION       = var.vertex_location
    MARGVIA_TOPIC_COMMERCE_EVENTS       = google_pubsub_topic.commerce_events.name
    MARGVIA_TOPIC_BUSINESS_SIGNALS      = google_pubsub_topic.business_signals.name
    MARGVIA_TOPIC_AGENT_RUN_EVENTS      = google_pubsub_topic.agent_run_events.name
    MARGVIA_QUEUE_VERIFICATION          = google_cloud_tasks_queue.verification.name
    MARGVIA_QUEUE_MERCHANT_INSTRUCTIONS = google_cloud_tasks_queue.merchant_instructions.name
    MARGVIA_QUEUE_RETRY                 = google_cloud_tasks_queue.retry.name
    # Service account named in the OIDC token of every HTTP task the enqueuer
    # creates (the Cloud Tasks API requires one). commerce_api, signal_worker,
    # and agent_runtime enqueue; callbacks authenticate as agent_runtime and
    # target agent_runtime or signal_worker. iam.tf grants the actAs/invoker matrix.
    MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL = google_service_account.agent_runtime.email
    # Full prompt/response capture is forbidden outside local mode
    # (PRD section 24.8; enforced by a settings validator too).
    MARGVIA_FULL_CONTENT_CAPTURE = "false"
    # Base of the deep links every outbound merchant message ends with
    # (docs/telegram-channel.md). The Telegram enable flag is deliberately
    # NOT here: Settings() refuses it without the bot token and chat id,
    # which only agent_runtime mounts — see that service's env below.
    MARGVIA_CONSOLE_URL = local.web_url
  }
}

resource "google_artifact_registry_repository" "margvia" {
  project       = var.project_id
  location      = var.region
  repository_id = var.artifact_repository
  format        = "DOCKER"
  description   = "Margvia service images (commerce-api, signal-worker, agent-runtime, web)"

  depends_on = [google_project_service.required]
}

# --- commerce_api ------------------------------------------------------------

resource "google_cloud_run_v2_service" "commerce_api" {
  project             = var.project_id
  location            = var.region
  name                = local.commerce_api_name
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = google_service_account.commerce_api.email

    scaling {
      min_instance_count = 0
      max_instance_count = var.max_instance_count
    }

    # Scenario reset clears and reseeds the Firestore demo store in-region.
    # Leave enough request headroom for the complete deterministic seed.
    timeout = "900s"

    containers {
      image = "${local.registry_base}/commerce-api:${var.image_tag}"

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
      }

      dynamic "env" {
        for_each = local.margvia_gcp_env
        content {
          name  = env.key
          value = env.value
        }
      }

      env {
        name = "MARGVIA_INTERNAL_TOKEN"
        value_source {
          secret_key_ref {
            secret  = data.google_secret_manager_secret.internal_token.secret_id
            version = var.runtime_secret_versions.internal_token
          }
        }
      }

      env {
        name = "MARGVIA_OPERATOR_TOKEN"
        value_source {
          secret_key_ref {
            secret  = data.google_secret_manager_secret.operator_token.secret_id
            version = var.runtime_secret_versions.operator_token
          }
        }
      }

      env {
        name  = "MARGVIA_SCHEDULER_SERVICE_ACCOUNT_EMAIL"
        value = google_service_account.scheduler.email
      }

      # The Shopify connection is owned by commerce_api: it receives webhooks,
      # syncs the catalog and performs the guarded Admin API writes. The other
      # services never receive these credentials.
      env {
        name  = "MARGVIA_SHOPIFY_ENABLED"
        value = var.shopify_enabled ? "true" : "false"
      }

      dynamic "env" {
        for_each = data.google_secret_manager_secret.shopify
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = env.value.secret_id
              version = local.shopify_secret_versions[env.key]
            }
          }
        }
      }

      env {
        name = "MARGVIA_CORS_ORIGINS"
        # Cloud Run exposes both the canonical project-number URL and a
        # provider-returned hash alias. Judges may arrive through either one,
        # so both public web origins must be able to read the API.
        value = join(",", distinct([local.web_url, google_cloud_run_v2_service.web.uri]))
      }

      env {
        name  = "MARGVIA_PRODUCER_VERSION"
        value = var.image_tag
      }

      env {
        name  = "MARGVIA_SCENARIOS_DIR"
        value = "/app/scenarios" # baked into the image (Dockerfile.commerce_api)
      }

      startup_probe {
        http_get {
          path = "/healthz"
        }
        initial_delay_seconds = 2
        period_seconds        = 3
        failure_threshold     = 10
      }
    }
  }

  # Cloud Run pre-checks secret access when it creates the revision, and the
  # graph is otherwise free to create this service before its accessor grant.
  # A missing edge here fails non-deterministically: it passes on one apply and
  # fails on the next with "Permission denied on secret ... for Revision
  # service account".
  depends_on = [
    google_project_service.required,
    google_secret_manager_secret_iam_member.internal_token_accessors,
    google_secret_manager_secret_iam_member.operator_token_accessor,
    google_secret_manager_secret_iam_member.shopify_secret_accessors,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "commerce_api_public" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.commerce_api.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# --- signal_worker -----------------------------------------------------------

resource "google_cloud_run_v2_service" "signal_worker" {
  project             = var.project_id
  location            = var.region
  name                = local.signal_worker_name
  ingress             = "INGRESS_TRAFFIC_ALL" # IAM-gated: no public invoker binding
  deletion_protection = false

  template {
    service_account = google_service_account.signal_worker.email

    scaling {
      min_instance_count = 0
      max_instance_count = var.max_instance_count
    }

    containers {
      image = "${local.registry_base}/signal-worker:${var.image_tag}"

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
      }

      dynamic "env" {
        for_each = local.margvia_gcp_env
        content {
          name  = env.key
          value = env.value
        }
      }

      env {
        name = "MARGVIA_INTERNAL_TOKEN"
        value_source {
          secret_key_ref {
            secret  = data.google_secret_manager_secret.internal_token.secret_id
            version = var.runtime_secret_versions.internal_token
          }
        }
      }

      startup_probe {
        http_get {
          path = "/healthz"
        }
        initial_delay_seconds = 2
        period_seconds        = 3
        failure_threshold     = 10
      }
    }
  }

  # Cloud Run pre-checks secret access when it creates the revision, and the
  # graph is otherwise free to create this service before its accessor grant.
  # A missing edge here fails non-deterministically: it passes on one apply and
  # fails on the next with "Permission denied on secret ... for Revision
  # service account".
  depends_on = [
    google_project_service.required,
    google_secret_manager_secret_iam_member.internal_token_accessors,
  ]
}

# --- agent_runtime -----------------------------------------------------------

resource "google_cloud_run_v2_service" "agent_runtime" {
  project             = var.project_id
  location            = var.region
  name                = local.agent_runtime_name
  ingress             = "INGRESS_TRAFFIC_ALL" # IAM-gated: no public invoker binding
  deletion_protection = false

  template {
    service_account = google_service_account.agent_runtime.email

    scaling {
      min_instance_count = 0
      max_instance_count = var.max_instance_count
    }

    # A bounded agent run targets < 30s (PRD section 26); leave headroom for
    # cold starts and Vertex latency spikes.
    timeout = "300s"

    containers {
      image = "${local.registry_base}/agent-runtime:${var.image_tag}"

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi" # ADK + Vertex SDK are heavier than the other services
        }
      }

      dynamic "env" {
        for_each = local.margvia_gcp_env
        content {
          name  = env.key
          value = env.value
        }
      }

      env {
        name = "MARGVIA_INTERNAL_TOKEN"
        value_source {
          secret_key_ref {
            secret  = data.google_secret_manager_secret.internal_token.secret_id
            version = var.runtime_secret_versions.internal_token
          }
        }
      }

      # Telegram outbound channel (docs/telegram-channel.md): the flag and its
      # two secrets live ONLY on this service — Settings() fails fast when the
      # flag is on without the secrets, and the other services never mount
      # them. Same secret_key_ref pattern as MARGVIA_INTERNAL_TOKEN, mounted
      # only when telegram_enabled so a default deploy reads no Telegram secret.
      env {
        name  = "MARGVIA_TELEGRAM_ENABLED"
        value = var.telegram_enabled ? "true" : "false"
      }

      dynamic "env" {
        for_each = var.telegram_enabled ? { MARGVIA_TELEGRAM_BOT_TOKEN = 0 } : {}
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = data.google_secret_manager_secret.telegram_bot_token[0].secret_id
              version = "latest"
            }
          }
        }
      }

      dynamic "env" {
        for_each = var.telegram_enabled ? { MARGVIA_TELEGRAM_CHAT_ID = 0 } : {}
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = data.google_secret_manager_secret.telegram_chat_id[0].secret_id
              version = "latest"
            }
          }
        }
      }

      # ADK/google-genai Vertex backend selection (build plan locked contract:
      # MARGVIA_MODEL_BACKEND=vertex -> model string gemini-3.7-flash +
      # GOOGLE_GENAI_USE_VERTEXAI=1 + project/location).
      env {
        name  = "GOOGLE_GENAI_USE_VERTEXAI"
        value = "1"
      }

      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }

      # var.vertex_location, not var.region: gemini-3.7-flash is served from the
      # "global" endpoint only. MARGVIA_GOOGLE_CLOUD_LOCATION (Cloud Tasks et al.)
      # keeps var.region -- see variables.tf.
      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = var.vertex_location
      }

      startup_probe {
        http_get {
          path = "/healthz"
        }
        initial_delay_seconds = 2
        period_seconds        = 3
        failure_threshold     = 10
      }
    }
  }

  # Cloud Run pre-checks secret access when it creates the revision, and the
  # graph is otherwise free to create this service before its accessor grant.
  # A missing edge here fails non-deterministically: it passes on one apply and
  # fails on the next with "Permission denied on secret ... for Revision
  # service account".
  depends_on = [
    google_project_service.required,
    google_secret_manager_secret_iam_member.internal_token_accessors,
    google_secret_manager_secret_iam_member.telegram_bot_token_accessor,
    google_secret_manager_secret_iam_member.telegram_chat_id_accessor,
  ]
}

# --- web ----------------------------------------------------------------------

resource "google_cloud_run_v2_service" "web" {
  project             = var.project_id
  location            = var.region
  name                = local.web_name
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = google_service_account.web.email

    scaling {
      min_instance_count = 0
      max_instance_count = var.max_instance_count
    }

    containers {
      image = "${local.registry_base}/web:${var.image_tag}"

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
      }

      # NEXT_PUBLIC_* values are inlined into the client bundle at BUILD time;
      # the web image must be built with
      #   --build-arg NEXT_PUBLIC_API_URL=<commerce_api_url>
      # (infra/deploy/build.ps1 / build.sh do this). The runtime env below
      # only covers server-side reads.
      env {
        name  = "NEXT_PUBLIC_API_URL"
        value = local.commerce_api_url
      }
    }
  }

  depends_on = [google_project_service.required]
}

resource "google_cloud_run_v2_service_iam_member" "web_public" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.web.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# --- Secret reference ----------------------------------------------------------

# Created out of band (see infra/deploy/deploy.md) so the token value never
# enters Terraform state; referenced here for env wiring and IAM grants.
data "google_secret_manager_secret" "internal_token" {
  project   = var.project_id
  secret_id = var.internal_token_secret_id
}

data "google_secret_manager_secret" "operator_token" {
  project   = var.project_id
  secret_id = var.operator_token_secret_id
}

# The map keys are the exact Settings environment names. Keeping the data
# sources count-gated means a default (Shopify-off) plan does not require the
# four out-of-band secrets to exist.
data "google_secret_manager_secret" "shopify" {
  for_each = var.shopify_enabled ? {
    MARGVIA_SHOPIFY_SHOP_DOMAIN    = var.shopify_shop_domain_secret_id
    MARGVIA_SHOPIFY_ADMIN_TOKEN    = var.shopify_admin_token_secret_id
    MARGVIA_SHOPIFY_WEBHOOK_SECRET = var.shopify_webhook_secret_secret_id
    MARGVIA_SHOPIFY_LOCATION_ID    = var.shopify_location_id_secret_id
  } : {}

  project   = var.project_id
  secret_id = each.value
}

# Telegram outbound channel (docs/telegram-channel.md): read-only references,
# count-gated so a default deploy never resolves a secret that does not exist.
data "google_secret_manager_secret" "telegram_bot_token" {
  count     = var.telegram_enabled ? 1 : 0
  project   = var.project_id
  secret_id = var.telegram_bot_token_secret_id
}

data "google_secret_manager_secret" "telegram_chat_id" {
  count     = var.telegram_enabled ? 1 : 0
  project   = var.project_id
  secret_id = var.telegram_chat_id_secret_id
}
