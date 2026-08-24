"""Internal service-to-service authentication (PRD section 21).

The decision is defined ONCE here; each service wraps it in its own enforcement
mechanism (commerce_api: router dependency; signal_worker: inline check;
agent_runtime: middleware). Local mode accepts only the shared demo token in
``X-Margvia-Internal``. GCP mode additionally accepts an ``Authorization:
Bearer`` OIDC identity, because Cloud Run ingress + IAM validated it upstream
and Pub/Sub push / Cloud Tasks cannot attach custom headers.
"""

from __future__ import annotations

import base64
import hashlib
import hmac

from margvia_platform.settings import Settings

INTERNAL_HEADER = "X-Margvia-Internal"
SHOPIFY_HMAC_HEADER = "X-Shopify-Hmac-Sha256"


def internal_request_allowed(
    settings: Settings, internal_token: str | None, authorization: str | None
) -> bool:
    """True iff a request carrying these header values may reach an /internal route."""
    if internal_token == settings.internal_token:
        return True
    return settings.mode == "gcp" and (authorization or "").startswith("Bearer ")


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
