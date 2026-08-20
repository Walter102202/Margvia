"""Internal-route authentication (PRD section 21).

Internal endpoints require the demo-only signed token in local mode
(``X-Margvia-Internal: {settings.internal_token}``). GCP mode will use
Cloud Run OIDC service-to-service identity; the middleware accepts either,
and the shared-token check is the local-mode implementation.
"""

from fastapi import HTTPException, Request

INTERNAL_HEADER = "X-Margvia-Internal"


async def require_internal(request: Request) -> None:
    """FastAPI dependency: reject internal calls without the shared token (401)."""
    settings = request.app.state.platform.settings
    token = request.headers.get(INTERNAL_HEADER)
    if token != settings.internal_token:
        raise HTTPException(status_code=401, detail="invalid or missing internal token")
