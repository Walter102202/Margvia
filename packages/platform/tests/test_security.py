"""Truth table for the shared internal-auth predicate (PRD section 21).

All three services delegate their /internal check here, so this table IS the
authentication behavior of the whole system.
"""

import pytest
from margvia_platform.security import (
    internal_request_allowed,
    operator_request_allowed,
    verify_shopify_webhook,
)
from margvia_platform.settings import Settings

TOKEN = "shared-secret"


def make_settings(mode: str) -> Settings:
    return Settings(_env_file=None, mode=mode, internal_token=TOKEN)


@pytest.mark.parametrize(
    ("mode", "internal_token", "authorization", "allowed"),
    [
        # The shared token works in every mode.
        ("local", TOKEN, None, True),
        ("gcp", TOKEN, None, True),
        # Local mode accepts NOTHING else.
        ("local", None, None, False),
        ("local", "wrong", None, False),
        ("local", None, "Bearer some-oidc-token", False),
        # GCP mode additionally accepts a Bearer identity (validated upstream
        # by Cloud Run ingress + IAM; Pub/Sub push cannot send custom headers).
        ("gcp", None, "Bearer some-oidc-token", True),
        ("gcp", "wrong", "Bearer some-oidc-token", True),
        ("gcp", None, None, False),
        ("gcp", "wrong", None, False),
        ("gcp", None, "Basic dXNlcjpwYXNz", False),
        ("gcp", None, "bearer lowercase-scheme", False),
    ],
)
def test_internal_request_allowed(
    mode: str, internal_token: str | None, authorization: str | None, allowed: bool
) -> None:
    assert internal_request_allowed(make_settings(mode), internal_token, authorization) is allowed


def test_internal_request_allowed_can_disable_the_gcp_bearer_branch() -> None:
    """A public Commerce API must not trust the IAM-only bearer shortcut."""
    assert (
        internal_request_allowed(
            make_settings("gcp"),
            None,
            "Bearer some-oidc-token",
            allow_gcp_bearer=False,
        )
        is False
    )


def test_internal_request_allowed_never_authorizes_two_missing_tokens() -> None:
    settings = Settings.model_construct(mode="local", internal_token=None)
    assert internal_request_allowed(settings, None, None) is False


def test_operator_request_allowed_fails_closed_when_gcp_token_is_not_configured() -> None:
    settings = Settings(_env_file=None, mode="gcp", operator_token=None)
    assert operator_request_allowed(settings, None) is False
    assert operator_request_allowed(settings, "attacker-token") is False


class TestVerifyShopifyWebhook:
    """HMAC-SHA256 over the raw body, base64, constant-time compare."""

    SECRET = "shpss_webhook_secret"
    BODY = b'{"id": 820982911946154508, "topic": "orders/create"}'

    @staticmethod
    def sign(body: bytes, secret: str) -> str:
        import base64
        import hashlib
        import hmac

        return base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()

    def test_valid_signature_accepted(self):
        header = self.sign(self.BODY, self.SECRET)
        assert verify_shopify_webhook(self.BODY, self.SECRET, header) is True

    def test_tampered_body_rejected(self):
        header = self.sign(self.BODY, self.SECRET)
        assert verify_shopify_webhook(self.BODY + b" ", self.SECRET, header) is False

    def test_wrong_secret_rejected(self):
        header = self.sign(self.BODY, "other-secret")
        assert verify_shopify_webhook(self.BODY, self.SECRET, header) is False

    def test_missing_or_garbage_header_rejected(self):
        assert verify_shopify_webhook(self.BODY, self.SECRET, None) is False
        assert verify_shopify_webhook(self.BODY, self.SECRET, "") is False
        assert verify_shopify_webhook(self.BODY, self.SECRET, "not-base64!!") is False
