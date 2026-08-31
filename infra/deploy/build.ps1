# Build and push the four Margvia images to Artifact Registry.
#
# Usage:
#   .\infra\deploy\build.ps1 -ProjectId <PROJECT_ID> [-Region us-central1] [-Repo margvia] [-Tag latest]
#
# Defaults must match the terraform variables (region / artifact_repository /
# image_tag).
#
# Prerequisites:
#   - gcloud authenticated against the target project
#   - the Artifact Registry repository exists (terraform apply, or at least
#     `terraform apply -target=google_artifact_registry_repository.margvia`)
#   - docker with buildx (images are built for linux/amd64)

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$ProjectId,
    [string]$Region = "us-central1",
    [string]$Repo = "margvia",
    [string]$Tag = "latest",
    # Override only if you are not using the default Cloud Run service names.
    [string]$CommerceApiUrl = ""
)

$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Registry = "$Region-docker.pkg.dev/$ProjectId/$Repo"

# NEXT_PUBLIC_API_URL is inlined into the web client bundle at build time, so
# the commerce_api URL must be known now. Cloud Run URLs are deterministic:
# https://<service>-<project-number>.<region>.run.app
if ($CommerceApiUrl -eq "") {
    $ProjectNumber = (gcloud projects describe $ProjectId --format='value(projectNumber)')
    if ($LASTEXITCODE -ne 0) { throw "gcloud projects describe failed" }
    $CommerceApiUrl = "https://margvia-commerce-api-$ProjectNumber.$Region.run.app"
}

Write-Host "Registry:          $Registry"
Write-Host "Tag:               $Tag"
Write-Host "Web API base URL:  $CommerceApiUrl"

gcloud auth configure-docker "$Region-docker.pkg.dev" --quiet
if ($LASTEXITCODE -ne 0) { throw "gcloud auth configure-docker failed" }

function Build-AndPush {
    param(
        [string]$Image,
        [string]$Dockerfile,
        [string[]]$ExtraArgs = @()
    )
    Write-Host "==> ${Image}:${Tag}"
    $args = @(
        "build",
        "--platform", "linux/amd64",
        "-f", (Join-Path $Root "infra\deploy\$Dockerfile"),
        "-t", "$Registry/${Image}:$Tag"
    ) + $ExtraArgs + @($Root)
    & docker @args
    if ($LASTEXITCODE -ne 0) { throw "docker build failed for $Image" }
    & docker push "$Registry/${Image}:$Tag"
    if ($LASTEXITCODE -ne 0) { throw "docker push failed for $Image" }
}

Build-AndPush -Image "commerce-api" -Dockerfile "Dockerfile.commerce_api"
Build-AndPush -Image "signal-worker" -Dockerfile "Dockerfile.signal_worker"
Build-AndPush -Image "agent-runtime" -Dockerfile "Dockerfile.agent_runtime"
Build-AndPush -Image "web" -Dockerfile "Dockerfile.web" -ExtraArgs @(
    "--build-arg", "NEXT_PUBLIC_API_URL=$CommerceApiUrl",
    "--build-arg", "NEXT_PUBLIC_REQUIRE_OPERATOR_TOKEN=true"
)

Write-Host "All four images pushed to $Registry with tag $Tag."
Write-Host "Next: terraform apply (see infra/deploy/deploy.md)."
