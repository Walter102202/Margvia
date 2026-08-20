# Cloud Scheduler jobs (PRD sections 9.3, 19.2).
#
# PRD intent: Scheduler emits `goal.daily_review_due` once per real day.
# The commerce_api currently exposes NO merchant/internal route that emits
# that event outside the Scenario Lab engine (scenario timelines emit it via
# `advance_day` entries), so the cron targets the scenario-independent direct
# trigger endpoint on agent_runtime instead:
#
#   POST {agent_runtime_url}/internal/agent-runs
#   {"trigger_type": "daily_review", "store_id": "<store>"}
#
# agent_runtime resolves the active goal itself when no goal_id is given
# (LoadContext queries goals by store_id + status == "active"). Trade-off,
# documented deliberately: this path skips the signal_worker
# `daily_review_gate` (PRD 9.3 conditions) and the goal.daily_review_due raw
# event in the ledger; the bounded run itself still records everything it
# does. Closing the gap needs a small commerce_api route on GCP day (see
# infra/deploy/deploy.md).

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

# Horizon-completion check (PRD 19.2 "Initial/daily reviews and horizon
# completion"). No dedicated endpoint exists: horizon evaluation happens
# inside the daily-review bounded run, since the goal contract dates are part
# of the loaded context. The job is therefore an optional second daily-review
# trigger near end of day, disabled by default (variables.tf).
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
