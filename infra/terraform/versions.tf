# Margvia infrastructure — Terraform and provider pins (build plan Task 6.1).
#
# Nothing here is applied during the local-first build: this configuration is
# the GCP-day contract. `terraform init && terraform validate` must pass.

terraform {
  required_version = ">= 1.9.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.30.0, < 8.0.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

# Project number is needed for the deterministic Cloud Run URLs
# (https://<service>-<project-number>.<region>.run.app) and for the
# Pub/Sub service agent identity.
data "google_project" "current" {
  project_id = var.project_id
}
