"""Internal-route auth: X-Margvia-Internal token required, 401 otherwise (PRD 21).

The decision predicate is shared across the three services
(``margvia_platform.security``); the gcp-mode tests here pin the OIDC bearer
branch that Cloud Run service-to-service calls rely on.
"""

import httpx
import pytest
from httpx import ASGITransport
from margvia_commerce import security as commerce_security
from margvia_commerce.app import create_app
from margvia_platform.local.clock import SystemClock
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings

from .conftest import INTERNAL_TOKEN, STORE_ID, RecordingBus, RecordingTaskQueue

SCHEDULER_EMAIL = "margvia-scheduler@margvia-demo.iam.gserviceaccount.com"
COMMERCE_AUDIENCE = "https://commerce.example.run.app"


@pytest.fixture
async def gcp_client(tmp_path):
    """Client over an app whose settings claim gcp mode (auth-branch tests only)."""
    settings = Settings(
        _env_file=None,
        mode="gcp",
        store="memory",
        bus="local",
        tasks="local",
        model_backend="litellm",
        telemetry="off",
        store_id=STORE_ID,
        internal_token=INTERNAL_TOKEN,
    )
    platform = Platform(
        settings=settings,
        store=InMemoryDocumentStore(),
        bus=RecordingBus(),
        tasks=RecordingTaskQueue(),
        clock=SystemClock(),
    )
    app = create_app(platform, scenarios_dir=tmp_path / "scenarios")
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://commerce") as c:
        yield c


@pytest.fixture
async def gcp_scheduler_client(tmp_path):
    settings = Settings(
        _env_file=None,
        mode="gcp",
        store="memory",
        bus="local",
        tasks="local",
        model_backend="litellm",
        telemetry="off",
        store_id=STORE_ID,
        internal_token=INTERNAL_TOKEN,
        commerce_api_url=COMMERCE_AUDIENCE,
        scheduler_service_account_email=SCHEDULER_EMAIL,
    )
    platform = Platform(
        settings=settings,
        store=InMemoryDocumentStore(),
        bus=RecordingBus(),
        tasks=RecordingTaskQueue(),
        clock=SystemClock(),
    )
    app = create_app(platform, scenarios_dir=tmp_path / "scenarios")
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url=COMMERCE_AUDIENCE) as client:
        yield client


async def test_internal_route_rejects_missing_token(client):
    response = await client.post(
        "/internal/actions/rollback",
        json={"action_id": "act_x", "requested_by": "test"},
    )
    assert response.status_code == 401


async def test_internal_route_rejects_wrong_token(client):
    response = await client.post(
        "/internal/actions/rollback",
        json={"action_id": "act_x", "requested_by": "test"},
        headers={"X-Margvia-Internal": "wrong-token"},
    )
    assert response.status_code == 401


async def test_internal_route_accepts_valid_token(client, internal_headers):
    response = await client.post(
        "/internal/actions/rollback",
        json={"action_id": "act_missing", "requested_by": "test"},
        headers=internal_headers,
    )
    # Authenticated: the gateway answers (FAILED for a missing action), not 401.
    assert response.status_code == 200
    assert response.json()["status"] == "FAILED"


async def test_gcp_commerce_api_rejects_oidc_bearer(gcp_client):
    """Commerce is public, so only its exact internal token is a trust boundary."""
    response = await gcp_client.post(
        "/internal/actions/rollback",
        json={"action_id": "act_missing", "requested_by": "test"},
        headers={"Authorization": "Bearer fake-oidc-token"},
    )
    assert response.status_code == 401


async def test_gcp_commerce_accepts_verified_scheduler_identity_on_daily_review(
    gcp_scheduler_client, monkeypatch
):
    seen: list[tuple[str, str]] = []

    def verify(token: str, audience: str) -> dict:
        seen.append((token, audience))
        return {
            "iss": "https://accounts.google.com",
            "aud": COMMERCE_AUDIENCE,
            "email": SCHEDULER_EMAIL,
            "email_verified": True,
        }

    monkeypatch.setattr(commerce_security, "_verify_google_id_token", verify, raising=False)
    response = await gcp_scheduler_client.post(
        "/internal/reviews/daily-due",
        headers={"Authorization": "Bearer signed-google-token"},
    )

    assert response.status_code == 200
    assert seen == [("signed-google-token", COMMERCE_AUDIENCE)]


async def test_gcp_commerce_rejects_scheduler_identity_on_other_internal_routes(
    gcp_scheduler_client, monkeypatch
):
    seen: list[tuple[str, str]] = []

    def verify(token: str, audience: str) -> dict:
        seen.append((token, audience))
        return {
            "iss": "https://accounts.google.com",
            "aud": COMMERCE_AUDIENCE,
            "email": SCHEDULER_EMAIL,
            "email_verified": True,
        }

    monkeypatch.setattr(commerce_security, "_verify_google_id_token", verify, raising=False)
    response = await gcp_scheduler_client.post(
        "/internal/actions/rollback",
        json={"action_id": "act_missing", "requested_by": "scheduler"},
        headers={"Authorization": "Bearer signed-google-token"},
    )

    assert response.status_code == 401
    assert seen == []


@pytest.mark.parametrize(
    "claims",
    [
        {
            "iss": "https://attacker.example",
            "aud": COMMERCE_AUDIENCE,
            "email": SCHEDULER_EMAIL,
            "email_verified": True,
        },
        {
            "iss": "https://accounts.google.com",
            "aud": "https://other-service.example",
            "email": SCHEDULER_EMAIL,
            "email_verified": True,
        },
        {
            "iss": "https://accounts.google.com",
            "aud": COMMERCE_AUDIENCE,
            "email": "attacker@margvia-demo.iam.gserviceaccount.com",
            "email_verified": True,
        },
    ],
)
async def test_gcp_commerce_rejects_scheduler_claim_mismatch(
    gcp_scheduler_client, monkeypatch, claims: dict
):
    monkeypatch.setattr(
        commerce_security,
        "_verify_google_id_token",
        lambda _token, _audience: claims,
        raising=False,
    )
    response = await gcp_scheduler_client.post(
        "/internal/reviews/daily-due",
        headers={"Authorization": "Bearer signed-google-token"},
    )
    assert response.status_code == 401


async def test_gcp_commerce_rejects_invalid_scheduler_token(
    gcp_scheduler_client, monkeypatch
):
    def invalid(_token: str, _audience: str) -> dict:
        raise ValueError("signature verification failed")

    monkeypatch.setattr(
        commerce_security,
        "_verify_google_id_token",
        invalid,
        raising=False,
    )
    response = await gcp_scheduler_client.post(
        "/internal/reviews/daily-due",
        headers={"Authorization": "Bearer forged"},
    )
    assert response.status_code == 401


async def test_local_mode_rejects_oidc_bearer(client):
    """The bearer branch exists ONLY in gcp mode; locally the token is the sole key."""
    response = await client.post(
        "/internal/actions/rollback",
        json={"action_id": "act_x", "requested_by": "test"},
        headers={"Authorization": "Bearer fake-oidc-token"},
    )
    assert response.status_code == 401


async def test_healthz_requires_no_token(client):
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["service"] == "commerce-api"


async def test_merchant_routes_require_no_token(client):
    response = await client.get("/v1/incidents")
    assert response.status_code == 200
