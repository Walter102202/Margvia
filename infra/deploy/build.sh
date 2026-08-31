#!/usr/bin/env bash
# Build and push the four Margvia images to Artifact Registry.
#
# Usage:
#   ./infra/deploy/build.sh <PROJECT_ID> [REGION] [REPO] [TAG]
#
# Defaults: REGION=us-central1, REPO=margvia, TAG=latest — these must match
# the terraform variables (region / artifact_repository / image_tag).
#
# Prerequisites:
#   - gcloud authenticated against the target project
#   - the Artifact Registry repository exists (terraform apply, or at least
#     `terraform apply -target=google_artifact_registry_repository.margvia`)
#   - docker with buildx (images are built for linux/amd64)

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
REGISTRY="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}"

# NEXT_PUBLIC_API_URL is inlined into the web client bundle at build time, so
# the commerce_api URL must be known now. Cloud Run URLs are deterministic:
# https://<service>-<project-number>.<region>.run.app
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
COMMERCE_API_URL="${COMMERCE_API_URL:-https://margvia-commerce-api-${PROJECT_NUMBER}.${REGION}.run.app}"

echo "Registry:          $REGISTRY"
echo "Tag:               $TAG"
echo "Web API base URL:  $COMMERCE_API_URL"

gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet

build_and_push() {
  local image="$1" dockerfile="$2"; shift 2
  echo "==> ${image}:${TAG}"
  docker build \
    --platform linux/amd64 \
    -f "${ROOT}/infra/deploy/${dockerfile}" \
    -t "${REGISTRY}/${image}:${TAG}" \
    "$@" \
    "${ROOT}"
  docker push "${REGISTRY}/${image}:${TAG}"
}

build_and_push commerce-api Dockerfile.commerce_api
build_and_push signal-worker Dockerfile.signal_worker
build_and_push agent-runtime Dockerfile.agent_runtime
build_and_push web Dockerfile.web \
  --build-arg "NEXT_PUBLIC_API_URL=${COMMERCE_API_URL}" \
  --build-arg "NEXT_PUBLIC_REQUIRE_OPERATOR_TOKEN=true"

echo "All four images pushed to ${REGISTRY} with tag ${TAG}."
echo "Next: terraform apply (see infra/deploy/deploy.md)."
