"""Request authentication helpers (PRD sections 21 and 26).

The decision is defined ONCE here; each service wraps it in its own enforcement
mechanism (commerce_api: router dependency; signal_worker: inline check;
agent_runtime: middleware). IAM-gated GCP services may accept an
``Authorization: Bearer`` identity already verified by Cloud Run. The public
Commerce API explicitly disables that shortcut and accepts only the shared
internal token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac

from margvia_platform.settings import Settings

INTERNAL_HEADER = "X-Margvia-Internal"
OPERATOR_HEADER = "X-Margvia-Operator"
SHOPIFY_HMAC_HEADER = "X-Shopify-Hmac-Sha256"


def _token_matches(configured: str | None, presented: str | None) -> bool:
    """Compare two configured secrets exactly and in constant time."""
    if not configured or presented is None:
        return False
    return hmac.compare_digest(configured.encode("utf-8"), presented.encode("utf-8"))


def internal_request_allowed(
    settings: Settings,
    internal_token: str | None,
    authorization: str | None,
    *,
    allow_gcp_bearer: bool = True,
) -> bool:
    """True iff a request carrying these header values may reach an /internal route."""
    if _token_matches(settings.internal_token, internal_token):
        return True
    return (
        allow_gcp_bearer
        and settings.mode == "gcp"
        and (authorization or "").startswith("Bearer ")
    )


def operator_request_allowed(settings: Settings, operator_token: str | None) -> bool:
    """Protect public mutations on GCP while preserving the local demo workflow."""
    if settings.mode != "gcp":
        return True
    return _token_matches(settings.operator_token, operator_token)


def verify_shopify_webhook(raw_body: bytes, secret: str, header_value: str | None) -> bool:
    """True iff ``header_value`` is Shopify's HMAC-SHA256 of ``raw_body`` under ``secret``.

    Shopify signs the raw request body and sends the base64 digest in
    ``X-Shopify-Hmac-Sha256``; verification MUST run on the bytes as received,
    before any JSON parsing (docs/shopify-connection.md).
    """
    if not header_value:
        return False
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(expected, header_value)
