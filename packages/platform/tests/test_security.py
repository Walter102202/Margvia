"""Truth table for the shared internal-auth predicate (PRD section 21).

All three services delegate their /internal check here, so this table IS the
authentication behavior of the whole system.
"""

import pytest
from margvia_platform.security import internal_request_allowed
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
