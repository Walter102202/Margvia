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

# Terminal parking spot for messages the push handlers keep nacking. Without
# it a single poison message is redelivered for the whole retention window
# (7 days), and every business-signals redelivery starts a fresh bounded agent
# run — unbounded model spend and repeated mutations (PRD section 26
# Reliability). The subscriptions below bound that at 5 delivery attempts.
resource "google_pubsub_topic" "dead_letter" {
  project = var.project_id
  name    = "margvia-dead-letter"

  depends_on = [google_project_service.required]
}

# Operator visibility: the dead-lettered messages have to land somewhere
# inspectable, otherwise forwarding them is a silent drop.
resource "google_pubsub_subscription" "dead_letter_audit" {
  project = var.project_id
  name    = "margvia-dead-letter-audit"
  topic   = google_pubsub_topic.dead_letter.id

  ack_deadline_seconds       = 30
  message_retention_duration = "604800s" # 7 days to triage a poison message

  expiration_policy {
    ttl = "" # never expire
  }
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

  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.dead_letter.id
    max_delivery_attempts = 5
  }

  expiration_policy {
    ttl = "" # never expire
  }
}

resource "google_pubsub_subscription" "business_signals_to_agent_runtime" {
  project = var.project_id
  name    = "business-signals-to-agent-runtime"
  topic   = google_pubsub_topic.business_signals.id

  # A bounded agent run targets < 30s (PRD section 26), but the handler is
  # allowed to take the full Cloud Run request timeout (run.tf: 300s). The ack
  # deadline must be >= that, otherwise a slow-but-healthy run is redelivered
  # WHILE the first delivery is still executing. 600s is the push maximum.
  ack_deadline_seconds = 300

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

  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.dead_letter.id
    max_delivery_attempts = 5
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
