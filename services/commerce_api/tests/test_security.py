"""Internal-route auth: X-Margvia-Internal token required, 401 otherwise (PRD 21)."""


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


async def test_healthz_requires_no_token(client):
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["service"] == "commerce-api"


async def test_merchant_routes_require_no_token(client):
    response = await client.get("/v1/incidents")
    assert response.status_code == 200
