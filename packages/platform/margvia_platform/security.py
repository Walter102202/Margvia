"""Internal service-to-service authentication (PRD section 21).

The decision is defined ONCE here; each service wraps it in its own enforcement
mechanism (commerce_api: router dependency; signal_worker: inline check;
agent_runtime: middleware). Local mode accepts only the shared demo token in
``X-Margvia-Internal``. GCP mode additionally accepts an ``Authorization:
Bearer`` OIDC identity, because Cloud Run ingress + IAM validated it upstream
and Pub/Sub push / Cloud Tasks cannot attach custom headers.
"""

from __future__ import annotations

from margvia_platform.settings import Settings

INTERNAL_HEADER = "X-Margvia-Internal"


def internal_request_allowed(
    settings: Settings, internal_token: str | None, authorization: str | None
) -> bool:
    """True iff a request carrying these header values may reach an /internal route."""
    if internal_token == settings.internal_token:
        return True
    return settings.mode == "gcp" and (authorization or "").startswith("Bearer ")
