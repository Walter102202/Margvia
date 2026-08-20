# Cloud Monitoring alert policies + billing budget (PRD section 26 Cost:
# "Cloud billing alerts must be configured").
#
# The budget is variable-gated (enable_billing_budget + billing_account_id)
# because creating budgets needs billing-account-level permissions that the
# project deployer may not hold.

locals {
  notification_channels = var.alert_notification_email != "" ? [google_monitoring_notification_channel.email[0].id] : []
}

resource "google_monitoring_notification_channel" "email" {
  count = var.alert_notification_email != "" ? 1 : 0

  project      = var.project_id
  display_name = "Margvia alerts"
  type         = "email"

  labels = {
    email_address = var.alert_notification_email
  }

  depends_on = [google_project_service.required]
}

# Any Margvia Cloud Run service returning 5xx responses.
resource "google_monitoring_alert_policy" "run_5xx" {
  project      = var.project_id
  display_name = "Margvia: Cloud Run 5xx responses"
  combiner     = "OR"

  notification_channels = local.notification_channels

  conditions {
    display_name = "5xx response rate above 0.05/s over 5 minutes"

    condition_threshold {
      filter          = "resource.type = \"cloud_run_revision\" AND metric.type = \"run.googleapis.com/request_count\" AND metric.labels.response_code_class = \"5xx\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0.05
      duration        = "300s"

      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_RATE"
        cross_series_reducer = "REDUCE_SUM"
        group_by_fields      = ["resource.label.service_name"]
      }

      trigger {
        count = 1
      }
    }
  }

  documentation {
    content   = "A Margvia Cloud Run service is returning server errors. Check Cloud Logging for the failing service (structured one-line JSON logs carry correlation_id / workflow_run_id)."
    mime_type = "text/markdown"
  }

  depends_on = [google_project_service.required]
}

# Non-agent API latency target: p95 under 500 ms (PRD section 26 Performance).
# Alert well above target so cold starts do not page constantly.
resource "google_monitoring_alert_policy" "commerce_latency" {
  project      = var.project_id
  display_name = "Margvia: commerce_api p95 latency"
  combiner     = "OR"

  notification_channels = local.notification_channels

  conditions {
    display_name = "commerce_api p95 request latency above 2s over 10 minutes"

    condition_threshold {
      filter          = "resource.type = \"cloud_run_revision\" AND resource.labels.service_name = \"${local.commerce_api_name}\" AND metric.type = \"run.googleapis.com/request_latencies\""
      comparison      = "COMPARISON_GT"
      threshold_value = 2000 # ms
      duration        = "600s"

      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_PERCENTILE_95"
        cross_series_reducer = "REDUCE_MAX"
        group_by_fields      = ["resource.label.service_name"]
      }

      trigger {
        count = 1
      }
    }
  }

  depends_on = [google_project_service.required]
}

# Push pipeline backlog: events or signals not being delivered/acked means the
# detector -> agent loop is stalled.
resource "google_monitoring_alert_policy" "pubsub_backlog" {
  project      = var.project_id
  display_name = "Margvia: Pub/Sub push backlog"
  combiner     = "OR"

  notification_channels = local.notification_channels

  conditions {
    display_name = "Oldest unacked message older than 10 minutes"

    condition_threshold {
      filter          = "resource.type = \"pubsub_subscription\" AND metric.type = \"pubsub.googleapis.com/subscription/oldest_unacked_message_age\""
      comparison      = "COMPARISON_GT"
      threshold_value = 600 # seconds
      duration        = "300s"

      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_MAX"
        cross_series_reducer = "REDUCE_MAX"
        group_by_fields      = ["resource.label.subscription_id"]
      }

      trigger {
        count = 1
      }
    }
  }

  depends_on = [google_project_service.required]
}

# Monthly billing budget (PRD section 26 Cost). Variable-gated.
resource "google_billing_budget" "margvia" {
  count = var.enable_billing_budget && var.billing_account_id != "" ? 1 : 0

  billing_account = var.billing_account_id
  display_name    = "margvia-monthly-budget"

  budget_filter {
    projects = ["projects/${data.google_project.current.number}"]
  }

  amount {
    specified_amount {
      currency_code = "USD"
      units         = tostring(var.monthly_budget_usd)
    }
  }

  threshold_rules {
    threshold_percent = 0.5
  }

  threshold_rules {
    threshold_percent = 0.9
  }

  threshold_rules {
    threshold_percent = 1.0
  }

  dynamic "all_updates_rule" {
    for_each = length(local.notification_channels) > 0 ? [1] : []
    content {
      monitoring_notification_channels = local.notification_channels
      disable_default_iam_recipients   = false
    }
  }

  depends_on = [google_project_service.required]
}
