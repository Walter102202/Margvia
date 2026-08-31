# Margvia infrastructure — Terraform and provider pins (build plan Task 6.1).
#
# Nothing here is applied during the local-first build: this configuration is
# the GCP-day contract. `terraform init && terraform validate` must pass.

terraform {
  # Terraform tests use override_during, released in Terraform 1.11.
  required_version = ">= 1.11.0, < 2.0.0"

  # State lives in GCS, never next to the checkout. A local terraform.tfstate is
  # one `git worktree remove` (or one clean clone) away from orphaning every
  # deployed resource: no way to destroy or amend it except by hand, resource by
  # resource. The bucket is project-specific, so this is a PARTIAL backend
  # configuration -- the repo stays project-agnostic and the bucket is supplied
  # at init time (see infra/deploy/deploy.md §2):
  #   terraform init -backend-config="bucket=<STATE_BUCKET>"
  backend "gcs" {
    prefix = "margvia"
  }

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.30.0, < 8.0.0"
    }

    # google-beta carries exactly one resource here:
    # google_project_service_identity (iam.tf), which has no GA equivalent.
    google-beta = {
      source  = "hashicorp/google-beta"
      version = ">= 6.30.0, < 8.0.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

provider "google-beta" {
  project = var.project_id
  region  = var.region
}

# Project number is needed for the deterministic Cloud Run URLs
# (https://<service>-<project-number>.<region>.run.app) and for the
# Pub/Sub service agent identity.
data "google_project" "current" {
  project_id = var.project_id
}
