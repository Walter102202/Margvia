# Pub/Sub topics and push subscriptions (PRD sections 19.3, 19.6).
#
# The push endpoints mirror the local bus delivery map exactly:
#   commerce-events  -> POST {signal_worker_url}/internal/events/push
#   business-signals -> POST {agent_runtime_url}/internal/agent-runs/push
#   agent-run-events -> no service subscriber (audit pull subscription only)
#
# Push authentication is Cloud Run OIDC: each subscription mints an identity
# token for the dedicated push service account, whose audience is the target
# service URL; Cloud Run validates it at ingress (run.invoker granted in
# iam.tf). Trace context and causal ids travel as message attributes.

resource "google_pubsub_topic" "commerce_events" {
  project = var.project_id
  name    = "commerce-events"

  depends_on = [google_project_service.required]
}

resource "google_pubsub_topic" "business_signals" {
  project = var.project_id
  name    = "business-signals"

  depends_on = [google_project_service.required]
}

resource "google_pubsub_topic" "agent_run_events" {
  project = var.project_id
  name    = "agent-run-events"

  depends_on = [google_project_service.required]
}

resource "google_pubsub_subscription" "commerce_events_to_signal_worker" {
  project = var.project_id
  name    = "commerce-events-to-signal-worker"
  topic   = google_pubsub_topic.commerce_events.id

  # Signal evaluation target is < 5s per event (PRD section 26 Performance);
  # 60s leaves room for cold starts without stalling redelivery.
  ack_deadline_seconds = 60

  push_config {
    push_endpoint = "${local.signal_worker_url}/internal/events/push"

    oidc_token {
      service_account_email = google_service_account.pubsub_push.email
      audience              = local.signal_worker_url
    }
  }

  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "300s"
  }

  expiration_policy {
    ttl = "" # never expire
  }
}

resource "google_pubsub_subscription" "business_signals_to_agent_runtime" {
  project = var.project_id
  name    = "business-signals-to-agent-runtime"
  topic   = google_pubsub_topic.business_signals.id

  # A bounded agent run targets < 30s (PRD section 26); 120s covers cold
  # starts plus the run without triggering duplicate deliveries mid-run.
  ack_deadline_seconds = 120

  push_config {
    push_endpoint = "${local.agent_runtime_url}/internal/agent-runs/push"

    oidc_token {
      service_account_email = google_service_account.pubsub_push.email
      audience              = local.agent_runtime_url
    }
  }

  retry_policy {
    minimum_backoff = "30s"
    maximum_backoff = "600s"
  }

  expiration_policy {
    ttl = "" # never expire
  }
}

# agent-run-events has no service subscriber (the local bus logs it at DEBUG);
# a pull subscription keeps the messages inspectable for ops/debugging.
resource "google_pubsub_subscription" "agent_run_events_audit" {
  project = var.project_id
  name    = "agent-run-events-audit"
  topic   = google_pubsub_topic.agent_run_events.id

  ack_deadline_seconds       = 30
  message_retention_duration = "86400s" # 1 day is plenty for demo debugging

  expiration_policy {
    ttl = "" # never expire
  }
}
