"""Internal-route authentication (PRD section 21).

The decision itself lives in :mod:`margvia_platform.security` — one predicate
shared by all three services. This module only adapts it to a FastAPI router
dependency. The OIDC bearer branch (gcp mode) is accepted here exactly as in
the other services; the shared token works in every mode.
"""

from fastapi import HTTPException, Request
from margvia_platform.security import INTERNAL_HEADER, internal_request_allowed

__all__ = ["INTERNAL_HEADER", "require_internal"]


async def require_internal(request: Request) -> None:
    """FastAPI dependency: reject unauthorized internal calls (401)."""
    settings = request.app.state.platform.settings
    if not internal_request_allowed(
        settings,
        request.headers.get(INTERNAL_HEADER),
        request.headers.get("Authorization"),
    ):
        raise HTTPException(status_code=401, detail="invalid or missing internal token")
