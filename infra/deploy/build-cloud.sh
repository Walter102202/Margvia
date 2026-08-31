#!/usr/bin/env bash
# Build and push the four Margvia images with Cloud Build — the no-local-Docker
# equivalent of build.sh (same registry, same tags, same NEXT_PUBLIC_API_URL).
#
# Usage:
#   ./infra/deploy/build-cloud.sh <PROJECT_ID> [REGION] [REPO] [TAG]
#
# Prerequisites: gcloud authenticated, cloudbuild.googleapis.com enabled, and
# the Artifact Registry repository created (terraform phase 1, deploy.md §3).

set -euo pipefail

PROJECT_ID="${1:-${PROJECT_ID:-}}"
REGION="${2:-${REGION:-us-central1}}"
REPO="${3:-${REPO:-margvia}}"
TAG="${4:-${TAG:-latest}}"

if [[ -z "$PROJECT_ID" ]]; then
  echo "usage: $0 <PROJECT_ID> [REGION] [REPO] [TAG]" >&2
  exit 1
fi

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
COMMERCE_API_URL="${COMMERCE_API_URL:-https://margvia-commerce-api-${PROJECT_NUMBER}.${REGION}.run.app}"

echo "Registry:          ${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}"
echo "Tag:               $TAG"
echo "Web API base URL:  $COMMERCE_API_URL"

gcloud builds submit "$ROOT" \
  --project "$PROJECT_ID" \
  --region "$REGION" \
  --config "${ROOT}/infra/deploy/cloudbuild.yaml" \
  --substitutions "_REGION=${REGION},_REPO=${REPO},_TAG=${TAG},_COMMERCE_API_URL=${COMMERCE_API_URL}"

echo "All four images pushed. Next: terraform apply (see infra/deploy/deploy.md §5)."
