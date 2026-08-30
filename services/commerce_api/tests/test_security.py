"""Internal-route auth: X-Margvia-Internal token required, 401 otherwise (PRD 21).

The decision predicate is shared across the three services
(``margvia_platform.security``); the gcp-mode tests here pin the OIDC bearer
branch that Cloud Run service-to-service calls rely on.
"""

import httpx
import pytest
from httpx import ASGITransport
from margvia_commerce.app import create_app
from margvia_platform.local.clock import SystemClock
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings

from .conftest import INTERNAL_TOKEN, STORE_ID, RecordingBus, RecordingTaskQueue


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


async def test_gcp_mode_accepts_oidc_bearer(gcp_client):
    """Cloud Run peers authenticate via OIDC; ingress + IAM validated it upstream."""
    response = await gcp_client.post(
        "/internal/actions/rollback",
        json={"action_id": "act_missing", "requested_by": "test"},
        headers={"Authorization": "Bearer fake-oidc-token"},
    )
    # Authenticated: the gateway answers (FAILED for a missing action), not 401.
    assert response.status_code == 200
    assert response.json()["status"] == "FAILED"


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
