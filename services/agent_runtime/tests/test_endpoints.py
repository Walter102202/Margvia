"""Endpoint-level behavior: auth, health, push envelope decoding, ref resolution."""

import base64
import json
from inspect import signature

import httpx
import margvia_agents.app as app_module
import pytest
from margvia_agents.llm.fake import FakeGeminiLlm
from margvia_platform.ports import Platform

from .conftest import AUTH, GOAL_ID, INCIDENT_ID, SIGNAL_ID, signal_trigger_payload


async def test_model_override_exists_only_on_private_app_assembly(platform: Platform) -> None:
    """A test double can enter the full app only through the private test seam."""
    assert "model" not in signature(app_module.create_app).parameters
    assert "model" in signature(app_module._assemble_app).parameters

    application = app_module._assemble_app(platform, FakeGeminiLlm())

    assert application.state.model.model == "fake-gemini"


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
        (
            "/internal/merchant-instructions/minst_x/compile",
            {"expected_instruction_version": 1, "attempt": 0},
        ),
        (
            "/internal/merchant-instructions/minst_x/dispatch",
            {"expected_instruction_version": 1, "attempt": 0},
        ),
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


async def test_push_endpoint_acks_malformed_envelope(client: httpx.AsyncClient) -> None:
    """Pub/Sub acks only 2xx: a 400 here would redeliver an undecodable message
    forever, and every redelivery starts a whole bounded agent run."""
    response = await client.post(
        "/internal/agent-runs/push",
        json={"message": {"data": "!!!not-base64!!!"}},
        headers=AUTH,
    )
    assert response.status_code == 204
    assert response.content == b""


async def test_push_endpoint_acks_non_object_payload(client: httpx.AsyncClient) -> None:
    data = base64.b64encode(json.dumps([1, 2, 3]).encode("utf-8")).decode("ascii")
    response = await client.post(
        "/internal/agent-runs/push",
        json={"message": {"data": data}},
        headers=AUTH,
    )
    assert response.status_code == 204


async def test_redelivered_message_does_not_rerun_the_workflow(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """Pub/Sub at-least-once: the SAME messageId must execute exactly once.

    The ToolGateway idempotency key embeds a freshly minted workflow_run_id, so
    without a delivery marker a redelivery re-applies every commerce mutation
    (PRD section 26 Reliability).
    """
    envelope = push_envelope(signal_trigger_payload())
    envelope["message"]["messageId"] = "1234567890123456"

    first = await client.post("/internal/agent-runs/push", json=envelope, headers=AUTH)
    second = await client.post("/internal/agent-runs/push", json=envelope, headers=AUTH)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["status"] == "SUCCESS"
    # The replay echoes the first run instead of starting a new one.
    assert second.json()["duplicate"] is True
    assert second.json()["workflow_run_id"] == first.json()["workflow_run_id"]

    runs = await platform.store.query("agent_runs")
    assert len(runs) == 1
    actions = await platform.store.query("actions")
    assert len({action["workflow_run_id"] for action in actions}) == 1
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident["workflow_run_ids"] == [first.json()["workflow_run_id"]]


async def test_distinct_signals_each_run(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """Genuinely different business triggers still run, whatever the messageId."""
    for index, message_id in enumerate(("1111111111111111", "2222222222222222")):
        payload = signal_trigger_payload()
        payload["signal_id"] = f"sig_distinct{index:07d}"
        envelope = push_envelope(payload)
        envelope["message"]["messageId"] = message_id
        response = await client.post("/internal/agent-runs/push", json=envelope, headers=AUTH)
        assert response.status_code == 200
        assert "duplicate" not in response.json()
    assert len(await platform.store.query("agent_runs")) == 2


async def test_publisher_retry_same_signal_new_message_id_is_suppressed(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """A publisher retry after a lost ack re-publishes the SAME signal under a
    NEW messageId; a messageId-keyed guard cannot see it, the business-id key
    can (PRD 26 Reliability)."""
    first_envelope = push_envelope(signal_trigger_payload())
    first_envelope["message"]["messageId"] = "aaaaaaaaaaaaaaaa"
    second_envelope = push_envelope(signal_trigger_payload())
    second_envelope["message"]["messageId"] = "bbbbbbbbbbbbbbbb"

    first = await client.post("/internal/agent-runs/push", json=first_envelope, headers=AUTH)
    second = await client.post("/internal/agent-runs/push", json=second_envelope, headers=AUTH)

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["workflow_run_id"] == first.json()["workflow_run_id"]
    assert len(await platform.store.query("agent_runs")) == 1


async def test_redelivery_of_a_live_in_progress_claim_is_not_acked(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """A 2xx to a redelivery while the winner is still IN_PROGRESS would ACK
    the message away; if the winning instance then dies, the trigger is lost
    forever. The redelivery must get 503 so the transport keeps retrying."""
    payload = signal_trigger_payload()
    claim_key = f"signal:{payload['signal_id']}"
    await platform.store.put(
        "agent_run_deliveries",
        claim_key,
        {
            "claim_key": claim_key,
            "claim_status": "IN_PROGRESS",
            "claimed_at": platform.clock.now().isoformat(),
        },
    )
    envelope = push_envelope(payload)
    envelope["message"]["messageId"] = "cccccccccccccccc"
    response = await client.post("/internal/agent-runs/push", json=envelope, headers=AUTH)
    assert response.status_code == 503
    assert response.json()["duplicate"] is True
    assert await platform.store.query("agent_runs") == []


async def test_envelope_without_message_id_is_deduplicated_by_the_engine(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """The local bus envelope carries no messageId, so the delivery marker is
    inert — the trigger-derived workflow_run_id still makes the redelivery a
    no-op (the same trigger must never execute its tools twice)."""
    envelope = push_envelope(signal_trigger_payload())
    assert "messageId" not in envelope["message"]
    first = await client.post("/internal/agent-runs/push", json=envelope, headers=AUTH)
    second = await client.post("/internal/agent-runs/push", json=envelope, headers=AUTH)
    assert second.json()["workflow_run_id"] == first.json()["workflow_run_id"]
    assert len(await platform.store.query("agent_runs")) == 1
    assert await platform.store.query("agent_run_deliveries") == []


async def test_failed_delivery_releases_the_claim_for_the_retry(
    client: httpx.AsyncClient, platform: Platform, agent_app
) -> None:
    """A delivery that dies mid-run must not suppress its own redelivery."""
    engine = agent_app.state.engine
    original_run = engine.run
    calls: list[int] = []

    async def flaky_run(trigger):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("vertex timed out")
        return await original_run(trigger)

    engine.run = flaky_run  # type: ignore[method-assign]

    envelope = push_envelope(signal_trigger_payload())
    envelope["message"]["messageId"] = "3333333333333333"

    with pytest.raises(RuntimeError):
        await client.post("/internal/agent-runs/push", json=envelope, headers=AUTH)
    claim_key = f"signal:{signal_trigger_payload()['signal_id']}"
    marker = await platform.store.get("agent_run_deliveries", claim_key)
    assert marker["claim_status"] == "FAILED"

    retry = await client.post("/internal/agent-runs/push", json=envelope, headers=AUTH)
    assert retry.status_code == 200
    assert "duplicate" not in retry.json()
    assert len(calls) == 2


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
