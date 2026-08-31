"""Operator authorization for every public mutation in the deployed demo."""

import httpx
import pytest
from httpx import ASGITransport
from margvia_commerce.app import create_app
from margvia_platform.local.clock import SystemClock
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings

from .conftest import INTERNAL_TOKEN, STORE_ID, RecordingBus, RecordingTaskQueue

OPERATOR_TOKEN = "test-operator-token"

# Every public POST mutates state or consumes model budget. Shopify's webhook is
# deliberately absent: its raw-body HMAC is its independent trust boundary.
PUBLIC_MUTATIONS = (
    "/v1/actions/action-id/rollback",
    "/v1/campaigns/campaign-id/metrics",
    "/v1/checkouts",
    "/v1/goals",
    "/v1/goals/compile",
    "/v1/goals/goal-id/activate",
    "/v1/goals/goal-id/amendments/amendment-id/confirm",
    "/v1/goals/goal-id/amendments/amendment-id/decline",
    "/v1/goals/goal-id/cancel",
    "/v1/goals/goal-id/pause",
    "/v1/goals/goal-id/resume",
    "/v1/incidents/incident-id/messages",
    "/v1/inventory/adjustments",
    "/v1/inventory/inbound",
    "/v1/orders",
    "/v1/products/product-id/cost",
    "/v1/sandbox/perturbations/recipe-id",
    "/v1/scenarios/scenario-id/continue",
    "/v1/scenarios/scenario-id/pause",
    "/v1/scenarios/scenario-id/reset",
    "/v1/scenarios/scenario-id/run",
    "/v1/scenarios/scenario-id/step",
    "/v1/sessions",
    "/v1/storefront/purchases",
)


@pytest.fixture
def gcp_app(tmp_path):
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
        operator_token=OPERATOR_TOKEN,
    )
    platform = Platform(
        settings=settings,
        store=InMemoryDocumentStore(),
        bus=RecordingBus(),
        tasks=RecordingTaskQueue(),
        clock=SystemClock(),
    )
    return create_app(platform, scenarios_dir=tmp_path / "scenarios")


@pytest.fixture
async def gcp_client(gcp_app):
    transport = ASGITransport(app=gcp_app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://commerce") as client:
        yield client


def test_public_mutation_inventory_is_exhaustive(gcp_app) -> None:
    served = {
        path
        for path, operations in gcp_app.openapi()["paths"].items()
        if "post" in operations
        and path.startswith("/v1/")
        and path != "/v1/shopify/webhooks"
    }
    declared = {
        path.replace("action-id", "{action_id}")
        .replace("campaign-id", "{campaign_id}")
        .replace("goal-id", "{goal_id}")
        .replace("amendment-id", "{amendment_id}")
        .replace("incident-id", "{incident_id}")
        .replace("product-id", "{product_id}")
        .replace("recipe-id", "{recipe_id}")
        .replace("scenario-id", "{scenario_id}")
        for path in PUBLIC_MUTATIONS
    }
    assert served == declared


@pytest.mark.parametrize("path", PUBLIC_MUTATIONS)
async def test_gcp_public_mutation_rejects_missing_operator_token(gcp_client, path: str) -> None:
    response = await gcp_client.post(path, json={})
    assert response.status_code == 401, path
    assert response.json()["detail"] == "invalid or missing operator token"


async def test_gcp_public_mutation_requires_an_exact_operator_token(gcp_client) -> None:
    wrong = await gcp_client.post(
        "/v1/goals/compile",
        json={},
        headers={"X-Margvia-Operator": f"{OPERATOR_TOKEN}-wrong"},
    )
    assert wrong.status_code == 401

    accepted = await gcp_client.post(
        "/v1/goals/compile",
        json={},
        headers={"X-Margvia-Operator": OPERATOR_TOKEN},
    )
    assert accepted.status_code == 422


async def test_gcp_public_mutation_fails_closed_when_operator_token_is_not_configured(
    tmp_path,
) -> None:
    settings = Settings(
        _env_file=None,
        mode="gcp",
        store="memory",
        bus="local",
        tasks="local",
        operator_token=None,
    )
    platform = Platform(
        settings=settings,
        store=InMemoryDocumentStore(),
        bus=RecordingBus(),
        tasks=RecordingTaskQueue(),
        clock=SystemClock(),
    )
    app = create_app(platform, scenarios_dir=tmp_path / "scenarios")
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://commerce") as client:
        response = await client.post(
            "/v1/goals/compile",
            json={},
            headers={"X-Margvia-Operator": "attacker-token"},
        )
    assert response.status_code == 401


async def test_gcp_public_reads_remain_unauthenticated(gcp_client) -> None:
    health = await gcp_client.get("/healthz")
    incidents = await gcp_client.get("/v1/incidents")
    assert health.status_code == 200
    assert incidents.status_code == 200
