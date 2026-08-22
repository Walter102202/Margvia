# Cloud Scheduler jobs (PRD sections 9.3, 19.2).
#
# `margvia-daily-review` runs the PRD 9.3 proactive loop end to end: once per
# real day it POSTs
#
#   POST {commerce_api_url}/internal/reviews/daily-due
#
# and commerce_api emits the `goal.daily_review_due` root event through the
# SAME emission path the Scenario Lab's `advance_day` entries use
# (EventService.emit_daily_review_due). The event lands in the immutable
# ledger, flows over Pub/Sub to the signal_worker, and the deterministic
# `daily_review_gate` (PRD 9.3 conditions) decides whether the agent runs —
# identical to local playback. With no active goal the route answers 200 and
# emits nothing (documented no-op), so the cron never errors on idle stores.

resource "google_cloud_scheduler_job" "daily_review" {
  project   = var.project_id
  region    = var.region
  name      = "margvia-daily-review"
  schedule  = var.daily_review_schedule
  time_zone = var.scheduler_time_zone

  description = "Daily strategic review for the active goal (PRD 9.3)."

  attempt_deadline = "180s"

  retry_config {
    retry_count = 1
  }

  http_target {
    http_method = "POST"
    uri         = "${local.commerce_api_url}/internal/reviews/daily-due"

    oidc_token {
      service_account_email = google_service_account.scheduler.email
      audience              = local.commerce_api_url
    }
  }

  depends_on = [google_project_service.required]
}

# Horizon-completion check (PRD 19.2 "Initial/daily reviews and horizon
# completion"). Deliberately a DIRECT agent_runtime trigger, not the gated
# commerce route above: horizon evaluation happens inside the daily-review
# bounded run (the goal contract dates are part of the loaded context), and
# near end of day the PRD 9.3 gate may rightly suppress an on-track review —
# this optional job exists precisely to force that evaluation run anyway.
# Disabled by default (variables.tf).
resource "google_cloud_scheduler_job" "horizon_check" {
  count = var.horizon_check_enabled ? 1 : 0

  project   = var.project_id
  region    = var.region
  name      = "margvia-horizon-check"
  schedule  = var.horizon_check_schedule
  time_zone = var.scheduler_time_zone

  description = "End-of-day review so horizon completion is evaluated the day it happens."

  attempt_deadline = "180s"

  retry_config {
    retry_count = 1
  }

  http_target {
    http_method = "POST"
    uri         = "${local.agent_runtime_url}/internal/agent-runs"

    headers = {
      "Content-Type" = "application/json"
    }

    body = base64encode(jsonencode({
      trigger_type = "daily_review"
      store_id     = var.store_id
    }))

    oidc_token {
      service_account_email = google_service_account.scheduler.email
      audience              = local.agent_runtime_url
    }
  }

  depends_on = [google_project_service.required]
}
