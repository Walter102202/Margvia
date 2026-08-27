# Cloud Tasks queues (PRD section 19.4).
#
# agent_runtime enqueues verification callbacks; commerce_api enqueues merchant
# instruction compilation/dispatch and goal reevaluation. The CloudTasksQueue adapter
# attaches an OIDC token (audience = target URL) plus the X-Margvia-Internal
# header, so callbacks pass both Cloud Run ingress IAM and the app-level
# token check. Retries are bounded: handlers are idempotent by contract
# (PRD section 26 Reliability) but verification is time-sensitive, so we cap
# attempts instead of retrying forever.

resource "google_cloud_tasks_queue" "verification" {
  project  = var.project_id
  location = var.region
  name     = "verification-tasks"

  rate_limits {
    max_dispatches_per_second = 10
    max_concurrent_dispatches = 5
  }

  retry_config {
    max_attempts  = 5
    min_backoff   = "10s"
    max_backoff   = "300s"
    max_doublings = 4
  }

  depends_on = [google_project_service.required]
}

resource "google_cloud_tasks_queue" "merchant_instructions" {
  project  = var.project_id
  location = var.region
  name     = "merchant-instruction-tasks"

  rate_limits {
    max_dispatches_per_second = 10
    max_concurrent_dispatches = 5
  }

  retry_config {
    max_attempts  = 5
    min_backoff   = "10s"
    max_backoff   = "300s"
    max_doublings = 4
  }

  depends_on = [google_project_service.required]
}

resource "google_cloud_tasks_queue" "retry" {
  project  = var.project_id
  location = var.region
  name     = "retry-tasks"

  rate_limits {
    max_dispatches_per_second = 10
    max_concurrent_dispatches = 5
  }

  retry_config {
    max_attempts  = 3
    min_backoff   = "30s"
    max_backoff   = "600s"
    max_doublings = 3
  }

  depends_on = [google_project_service.required]
}
