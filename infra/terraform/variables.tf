# Input variables for the Margvia GCP deployment.

variable "project_id" {
  description = "GCP project id that hosts every Margvia resource."
  type        = string
}

variable "region" {
  description = "Region for Cloud Run, Pub/Sub push targets, Cloud Tasks, Scheduler and Artifact Registry. Must match MARGVIA_GOOGLE_CLOUD_LOCATION."
  type        = string
  default     = "us-central1"
}

variable "firestore_location_id" {
  description = "Firestore database location (regional keeps latency and cost low for the demo)."
  type        = string
  default     = "us-central1"
}

variable "artifact_repository" {
  description = "Artifact Registry repository name for the four service images."
  type        = string
  default     = "margvia"
}

variable "image_tag" {
  description = "Image tag deployed to Cloud Run (also exported as MARGVIA_PRODUCER_VERSION)."
  type        = string
  default     = "latest"
}

variable "store_id" {
  description = "Single demo store id (PRD section 4)."
  type        = string
  default     = "demo_store"
}

variable "time_scale" {
  description = <<-EOT
    MARGVIA_TIME_SCALE for the deployed services. Both task-queue adapters
    divide the requested delay by it, so the demo default compresses a
    verification window into demo time: 4000 turns the 4-day stockout window
    into ~86s and the 1-day windows into ~22s. Set 1.0 for real-time delays.
  EOT
  type        = string
  default     = "4000.0"
}

variable "internal_token_secret_id" {
  description = <<-EOT
    Secret Manager secret id holding the MARGVIA_INTERNAL_TOKEN shared secret.
    The secret is created OUT OF BAND (see infra/deploy/deploy.md) so its value
    never enters Terraform state; this configuration only references it.
  EOT
  type        = string
  default     = "margvia-internal-token"
}

variable "max_instance_count" {
  description = "Cloud Run max instances per service (min is always 0 per PRD section 26 Cost)."
  type        = number
  default     = 3
}

# --- Cloud Scheduler -------------------------------------------------------

variable "daily_review_schedule" {
  description = "Cron for the goal daily strategic review (PRD section 9.3)."
  type        = string
  default     = "0 9 * * *"
}

variable "horizon_check_schedule" {
  description = "Cron for the end-of-day horizon-completion check."
  type        = string
  default     = "0 21 * * *"
}

variable "horizon_check_enabled" {
  description = <<-EOT
    Create the horizon-completion Scheduler job. Disabled by default because
    no dedicated horizon endpoint exists yet: horizon evaluation happens
    inside the daily-review bounded run (goal contract dates are part of the
    loaded context), so a second daily trigger is optional.
  EOT
  type        = bool
  default     = false
}

variable "scheduler_time_zone" {
  description = "Time zone for Cloud Scheduler jobs."
  type        = string
  default     = "Etc/UTC"
}

# --- Monitoring and billing ------------------------------------------------

variable "alert_notification_email" {
  description = "Email address for Cloud Monitoring alert notifications. Empty string disables the notification channel (policies are still created)."
  type        = string
  default     = ""
}

variable "enable_billing_budget" {
  description = "Create the monthly billing budget (requires billing_account_id and roles/billing.budgetsEditor on the billing account)."
  type        = bool
  default     = false
}

variable "billing_account_id" {
  description = "Billing account id (XXXXXX-XXXXXX-XXXXXX) for the budget resource. Only used when enable_billing_budget is true."
  type        = string
  default     = ""
}

variable "monthly_budget_usd" {
  description = "Monthly budget amount in whole USD for the billing alert (PRD section 26 Cost)."
  type        = number
  default     = 50
}
