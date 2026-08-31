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

variable "vertex_location" {
  description = <<-EOT
    Vertex AI location for the google-genai/ADK backend (GOOGLE_CLOUD_LOCATION on
    agent_runtime only). This is deliberately NOT var.region: the primary model
    (gemini-3.7-flash) is published on the multi-region endpoints "global", "us"
    and "eu", not on individual regions -- us-central1 answers 404 on the first
    generateContent call. Every other Google location (Cloud Run, Pub/Sub, Cloud
    Tasks, Scheduler, Artifact Registry, MARGVIA_GOOGLE_CLOUD_LOCATION) stays on
    var.region.
  EOT
  type        = string
  default     = "global"

  validation {
    # A regional value here fails only on the first live model call, long after
    # apply reports success. Fail at plan time instead.
    condition     = contains(["global", "us", "eu"], var.vertex_location)
    error_message = "vertex_location must be a Vertex multi-region endpoint: global, us or eu (a region such as us-central1 404s for gemini-3.7-flash)."
  }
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

variable "runtime_secret_versions" {
  description = <<-EOT
    Independently pinned Secret Manager versions for the internal token,
    operator token and Shopify connection. Override only the secret being
    rotated; every omitted field retains "latest" for local/default plans.
    Production deploys should pin every enabled field so each rotation produces
    a reviewable Cloud Run revision without coupling unrelated secrets.
  EOT
  type = object({
    internal_token         = optional(string, "latest")
    operator_token         = optional(string, "latest")
    shopify_shop_domain    = optional(string, "latest")
    shopify_admin_token    = optional(string, "latest")
    shopify_webhook_secret = optional(string, "latest")
    shopify_location_id    = optional(string, "latest")
  })
  default = {}

  validation {
    condition = alltrue([
      for version in [
        var.runtime_secret_versions.internal_token,
        var.runtime_secret_versions.operator_token,
        var.runtime_secret_versions.shopify_shop_domain,
        var.runtime_secret_versions.shopify_admin_token,
        var.runtime_secret_versions.shopify_webhook_secret,
        var.runtime_secret_versions.shopify_location_id,
      ] : length(trimspace(version)) > 0
    ])
    error_message = "Runtime secret versions must be non-empty Secret Manager versions."
  }
}

variable "operator_token_secret_id" {
  description = <<-EOT
    Secret Manager secret id holding the MARGVIA_OPERATOR_TOKEN used by the
    public commerce API. Created OUT OF BAND so its value never enters
    Terraform state; only commerce_api can read it.
  EOT
  type        = string
  default     = "margvia-operator-token"
}

# --- Shopify connection (docs/shopify-connection.md) -----------------------

variable "shopify_enabled" {
  description = <<-EOT
    Enable the real Shopify bridge on commerce_api. Off by default so ordinary
    plans do not resolve or mount store credentials; the judged GCP deploy opts
    in explicitly with -var="shopify_enabled=true".
  EOT
  type        = bool
  default     = false
}

variable "shopify_shop_domain_secret_id" {
  description = "Secret Manager id holding MARGVIA_SHOPIFY_SHOP_DOMAIN."
  type        = string
  default     = "margvia-shopify-shop-domain"
}

variable "shopify_admin_token_secret_id" {
  description = "Secret Manager id holding MARGVIA_SHOPIFY_ADMIN_TOKEN."
  type        = string
  default     = "margvia-shopify-admin-token"
}

variable "shopify_webhook_secret_secret_id" {
  description = "Secret Manager id holding MARGVIA_SHOPIFY_WEBHOOK_SECRET."
  type        = string
  default     = "margvia-shopify-webhook-secret"
}

variable "shopify_location_id_secret_id" {
  description = "Secret Manager id holding MARGVIA_SHOPIFY_LOCATION_ID."
  type        = string
  default     = "margvia-shopify-location-id"
}

# --- Telegram outbound decision channel (docs/telegram-channel.md) -----------

variable "telegram_enabled" {
  description = <<-EOT
    Wire the agent_runtime service to the Telegram Bot API as the outbound
    merchant channel (MARGVIA_TELEGRAM_ENABLED). Off by default: the Console
    incident thread stays the merchant's inbox and no Telegram secret is read.
  EOT
  type        = bool
  default     = false
}

variable "telegram_bot_token_secret_id" {
  description = <<-EOT
    Secret Manager secret id holding the @BotFather bot token
    (MARGVIA_TELEGRAM_BOT_TOKEN). Created OUT OF BAND like the internal token so
    its value never enters Terraform state. Only read when telegram_enabled.
  EOT
  type        = string
  default     = ""
}

variable "telegram_chat_id_secret_id" {
  description = <<-EOT
    Secret Manager secret id holding the merchant chat/group id
    (MARGVIA_TELEGRAM_CHAT_ID). Only read when telegram_enabled.
  EOT
  type        = string
  default     = ""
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
