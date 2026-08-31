"""Commerce API request authentication (PRD sections 21 and 26).

The decision itself lives in :mod:`margvia_platform.security` — one predicate
shared by all three services. This module only adapts it to a FastAPI router
dependency. Unlike the IAM-gated worker and runtime, Commerce is public and
therefore disables the GCP bearer shortcut on its internal surface. The sole
exception is the dedicated daily-review dependency used by Cloud Scheduler.
"""

import asyncio
import hmac
from typing import Any

from fastapi import HTTPException, Request
from margvia_platform.security import (
    INTERNAL_HEADER,
    OPERATOR_HEADER,
    internal_request_allowed,
    operator_request_allowed,
)

__all__ = [
    "INTERNAL_HEADER",
    "OPERATOR_HEADER",
    "require_daily_review",
    "require_internal",
    "require_operator",
]

_GOOGLE_ISSUERS = frozenset({"accounts.google.com", "https://accounts.google.com"})


def _verify_google_id_token(token: str, audience: str) -> dict[str, Any]:
    """Verify a Google OIDC token lazily; the call may fetch signing certificates."""
    from google.auth.transport.requests import Request as GoogleAuthRequest
    from google.oauth2 import id_token

    return dict(
        id_token.verify_oauth2_token(
            token,
            GoogleAuthRequest(),
            audience=audience,
        )
    )


def _scheduler_claims_allowed(
    claims: dict[str, Any], *, audience: str, expected_email: str
) -> bool:
    """Pin the verified token to Google's issuer, this service and Scheduler SA."""
    if claims.get("iss") not in _GOOGLE_ISSUERS:
        return False
    if claims.get("aud") != audience or claims.get("email_verified") is not True:
        return False
    email = claims.get("email")
    if not isinstance(email, str):
        return False
    return hmac.compare_digest(email.encode("utf-8"), expected_email.encode("utf-8"))


async def _verified_scheduler_request(request: Request) -> bool:
    settings = request.app.state.platform.settings
    expected_email = settings.scheduler_service_account_email
    authorization = request.headers.get("Authorization")
    if settings.mode != "gcp" or not expected_email or not authorization:
        return False
    scheme, separator, token = authorization.partition(" ")
    if scheme != "Bearer" or not separator or not token or " " in token:
        return False
    audience = settings.commerce_api_url
    try:
        claims = await asyncio.to_thread(_verify_google_id_token, token, audience)
    except Exception:  # invalid signature/issuer/audience/expiry or verifier unavailable
        return False
    return _scheduler_claims_allowed(
        claims,
        audience=audience,
        expected_email=expected_email,
    )


def _internal_token_allowed(request: Request) -> bool:
    settings = request.app.state.platform.settings
    return internal_request_allowed(
        settings,
        request.headers.get(INTERNAL_HEADER),
        request.headers.get("Authorization"),
        allow_gcp_bearer=False,
    )


async def require_internal(request: Request) -> None:
    """Require the exact shared token on Commerce's public internal surface."""
    if _internal_token_allowed(request):
        return
    raise HTTPException(status_code=401, detail="invalid or missing internal token")


async def require_daily_review(request: Request) -> None:
    """Allow the shared token or the exact Scheduler identity on this one route."""
    if _internal_token_allowed(request):
        return
    if await _verified_scheduler_request(request):
        return
    raise HTTPException(status_code=401, detail="invalid or missing internal token")


async def require_operator(request: Request) -> None:
    """Reject public mutations without the deployed demo's exact operator token."""
    settings = request.app.state.platform.settings
    if not operator_request_allowed(settings, request.headers.get(OPERATOR_HEADER)):
        raise HTTPException(status_code=401, detail="invalid or missing operator token")
