# Google APIs required by Margvia (PRD section 19.2).
#
# BigQuery is intentionally absent: it is not required for the MVP
# (PRD section 19.2 note).

locals {
  required_apis = [
    "aiplatform.googleapis.com",       # Vertex AI — Gemini 3.7 Flash inference
    "artifactregistry.googleapis.com", # container images for the four services
    "billingbudgets.googleapis.com",   # billing budget resource (monitoring.tf)
    "cloudbuild.googleapis.com",       # optional `gcloud builds submit` path
    "cloudscheduler.googleapis.com",   # daily review / horizon completion
    "cloudtasks.googleapis.com",       # verification callbacks and retries
    "cloudtrace.googleapis.com",       # technical distributed traces
    "firestore.googleapis.com",        # business audit ledger + operational state
    "iam.googleapis.com",              # per-service least-privilege SAs
    "iamcredentials.googleapis.com",   # OIDC token minting for push/tasks/scheduler
    "logging.googleapis.com",          # structured logs
    "monitoring.googleapis.com",       # metrics and alert policies
    "pubsub.googleapis.com",           # commerce-events / business-signals / agent-run-events
    "run.googleapis.com",              # the four containers
    "secretmanager.googleapis.com",    # MARGVIA_INTERNAL_TOKEN shared secret
    "telemetry.googleapis.com",        # OTLP ingest path to Cloud Trace (PRD 19.5)
  ]
}

resource "google_project_service" "required" {
  for_each = toset(local.required_apis)

  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}
