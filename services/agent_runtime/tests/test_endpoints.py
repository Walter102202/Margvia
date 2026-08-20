"""Endpoint-level behavior: auth, health, push envelope decoding, ref resolution."""

import base64
import json

import httpx
from margvia_platform.ports import Platform

from .conftest import AUTH, GOAL_ID, INCIDENT_ID, SIGNAL_ID, signal_trigger_payload


def push_envelope(payload: dict, attributes: dict[str, str] | None = None) -> dict:
    data = base64.b64encode(json.dumps(payload).encode("utf-8")).decode("ascii")
    return {
        "message": {"data": data, "attributes": attributes or {}},
        "subscription": "local",
    }


async def test_healthz_requires_no_auth(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "agent_runtime"}


async def test_internal_routes_reject_missing_token(client: httpx.AsyncClient) -> None:
    for path, body in (
        ("/internal/agent-runs", signal_trigger_payload()),
        ("/internal/agent-runs/push", push_envelope(signal_trigger_payload())),
        ("/internal/compile", {"source_text": "Maximize revenue this week", "store_id": "s"}),
        ("/internal/verifications/ver_x/run", {}),
    ):
        response = await client.post(path, json=body)
        assert response.status_code == 401, path


async def test_internal_routes_reject_wrong_token(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/internal/agent-runs",
        json=signal_trigger_payload(),
        headers={"X-Margvia-Internal": "wrong"},
    )
    assert response.status_code == 401


async def test_push_endpoint_runs_workflow_from_envelope(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    envelope = push_envelope(
        signal_trigger_payload(),
        attributes={
            "signal_id": SIGNAL_ID,
            "correlation_id": "corr_test0000001",
            "root_trigger_id": "evt_root00000001",
        },
    )
    response = await client.post("/internal/agent-runs/push", json=envelope, headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "SUCCESS"
    run_doc = await platform.store.get("agent_runs", body["workflow_run_id"])
    assert run_doc is not None
    assert run_doc["trigger_type"] == "signal"
    assert run_doc["correlation_id"] == "corr_test0000001"
    assert run_doc["root_trigger_id"] == "evt_root00000001"


async def test_push_endpoint_rejects_malformed_envelope(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/internal/agent-runs/push",
        json={"message": {"data": "!!!not-base64!!!"}},
        headers=AUTH,
    )
    assert response.status_code == 400


async def test_direct_trigger_resolves_signal_by_ref_id(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    response = await client.post(
        "/internal/agent-runs",
        json={"trigger_type": "signal", "ref_id": SIGNAL_ID},
        headers=AUTH,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "SUCCESS"
    assert body["goal_id"] == GOAL_ID
    assert body["incident_id"] == INCIDENT_ID
    # Causal ids were resolved from the signal document.
    assert body["correlation_id"] == "corr_test0000001"
    assert body["root_trigger_id"] == "evt_root00000001"


async def test_direct_trigger_unknown_signal_ref_is_404(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/internal/agent-runs",
        json={"trigger_type": "signal", "ref_id": "sig_missing00001"},
        headers=AUTH,
    )
    assert response.status_code == 404


async def test_verification_endpoint_unknown_id_is_404(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/internal/verifications/ver_missing0001/run", headers=AUTH
    )
    assert response.status_code == 404
