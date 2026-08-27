# Deployment outputs: everything the GCP-day runbook (docs/gcp-connection.md,
# infra/deploy/deploy.md) needs to smoke-test the stack.

output "commerce_api_url" {
  description = "Public commerce_api base URL (also MARGVIA_COMMERCE_API_URL and the web build's NEXT_PUBLIC_API_URL)."
  value       = google_cloud_run_v2_service.commerce_api.uri
}

output "signal_worker_url" {
  description = "signal_worker base URL (private: Pub/Sub push SA only)."
  value       = google_cloud_run_v2_service.signal_worker.uri
}

output "agent_runtime_url" {
  description = "agent_runtime base URL (private: push/scheduler/tasks/commerce SAs)."
  value       = google_cloud_run_v2_service.agent_runtime.uri
}

output "web_url" {
  description = "Public web app URL (storefront + Merchant Console + Scenario Lab)."
  value       = google_cloud_run_v2_service.web.uri
}

output "artifact_registry" {
  description = "Docker registry base for the four images (push here before deploying)."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.margvia.repository_id}"
}

output "pubsub_topics" {
  description = "The three Pub/Sub topics (PRD section 19.3)."
  value = [
    google_pubsub_topic.commerce_events.name,
    google_pubsub_topic.business_signals.name,
    google_pubsub_topic.agent_run_events.name,
  ]
}

output "cloud_tasks_queues" {
  description = "Cloud Tasks queues, including the merchant-intervention design extension."
  value = [
    google_cloud_tasks_queue.verification.name,
    google_cloud_tasks_queue.merchant_instructions.name,
    google_cloud_tasks_queue.retry.name,
  ]
}

output "scheduler_daily_review_job" {
  description = "Cloud Scheduler job that triggers the daily strategic review."
  value       = google_cloud_scheduler_job.daily_review.name
}

output "service_accounts" {
  description = "Per-service least-privilege service accounts (PRD section 26 Security)."
  value = {
    commerce_api  = google_service_account.commerce_api.email
    signal_worker = google_service_account.signal_worker.email
    agent_runtime = google_service_account.agent_runtime.email
    web           = google_service_account.web.email
    pubsub_push   = google_service_account.pubsub_push.email
    scheduler     = google_service_account.scheduler.email
  }
}
