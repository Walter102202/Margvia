"""The three points where a decision leaves the product (design: Telegram channel).

1. a successful ActionExecutor run announces ``ACTION_EXECUTED``;
2. the verifier's rollback announces ``ROLLED_BACK``;
3. a policy block notifies through the existing intervention request.

Every send is best-effort: a raising channel never changes the run outcome,
and the delivery outcome — success or failure — is persisted where the trace
can show it (``incidents.notifications`` / ``channel_delivery``).
"""

from __future__ import annotations

import dataclasses
from typing import Any

import httpx
from fastapi import FastAPI
from margvia_agents.app import _assemble_app
from margvia_agents.channels import ChannelDelivery, ConsoleThreadChannel, TelegramChannel
from margvia_agents.llm.fake import FakeGeminiLlm
from margvia_domain import DecisionNotice, InterventionRequest
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings

from .conftest import AUTH, INCIDENT_ID, STORE_ID, signal_trigger_payload
from .test_no_action_and_policy import _seed_margin_signal, _trigger
from .test_verifier import (
    VER_INCIDENT,
    execute_price_action,
    patch_conversion,
    run_verification,
    seed_monitoring_incident,
    seed_verification,
)


class RecordingChannel:
    channel_name = "telegram"

    def __init__(self, *, fail: bool = False) -> None:
        self.notices: list[DecisionNotice] = []
        self.requests: list[InterventionRequest] = []
        self.fail = fail

    async def notify(self, request: InterventionRequest) -> ChannelDelivery:
        self.requests.append(request)
        if self.fail:
            raise RuntimeError("telegram down")
        return ChannelDelivery(channel="recording", status="SENT", external_ref="n1")

    async def announce(self, notice: DecisionNotice) -> ChannelDelivery:
        self.notices.append(notice)
        if self.fail:
            raise RuntimeError("telegram down")
        return ChannelDelivery(channel="recording", status="SENT", external_ref="a1")


def _install(agent_app: FastAPI, channel: Any) -> None:
    agent_app.state.engine.channel = channel


async def test_successful_run_announces_action_executed(
    client: httpx.AsyncClient, platform: Platform, agent_app: FastAPI
) -> None:
    channel = RecordingChannel()
    _install(agent_app, channel)

    response = await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)
    assert response.json()["status"] == "SUCCESS"

    assert [notice.kind for notice in channel.notices] == ["ACTION_EXECUTED"]
    notice = channel.notices[0]
    assert notice.incident_id == INCIDENT_ID
    assert notice.console_url == f"http://localhost:3000/console/decisions/{INCIDENT_ID}"
    assert notice.correlation_id == "corr_test0000001"
    # The detail is a projection over the executed plan, not prose.
    plan = await platform.store.get("plans", response.json()["selected_plan_id"])
    for step in plan["steps"]:
        assert step["tool"] in notice.detail
    assert notice.detail.count("\n") >= len(plan["steps"]) - 1
    assert "conversion" in notice.headline.lower()

    incident = await platform.store.get("incidents", INCIDENT_ID)
    [verification] = await platform.store.query(
        "verifications", [("plan_id", "==", plan["plan_id"])]
    )
    assert incident["notifications"] == [
        {
            "channel": "recording",
            "status": "SENT",
            "external_ref": "a1",
            "kind": "ACTION_EXECUTED",
            "at": incident["notifications"][0]["at"],
            "verification_id": verification["verification_run_id"],
            "plan_id": plan["plan_id"],
        }
    ]
    assert channel.requests == []


async def test_raising_channel_never_changes_the_run_outcome(
    client: httpx.AsyncClient, platform: Platform, agent_app: FastAPI
) -> None:
    channel = RecordingChannel(fail=True)
    _install(agent_app, channel)

    response = await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)
    assert response.status_code == 200
    summary = response.json()
    assert summary["status"] == "SUCCESS"
    assert summary["errors"] == []
    assert channel.notices and channel.notices[0].kind == "ACTION_EXECUTED"

    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident["status"] == "MONITORING"
    assert len(incident["notifications"]) == 1
    failed = incident["notifications"][0]
    assert failed["status"] == "FAILED"
    assert failed["channel"] == "telegram"
    assert failed["kind"] == "ACTION_EXECUTED"
    assert "telegram down" in failed["error"]


async def test_policy_block_notifies_through_the_intervention_request(
    client: httpx.AsyncClient, platform: Platform, agent_app: FastAPI
) -> None:
    channel = RecordingChannel()
    _install(agent_app, channel)
    signal_id = await _seed_margin_signal(platform, locked_sku=None)
    goal = await platform.store.get("goals", "goal_demo_000001")
    risk = dict(goal["risk_constraints"])
    risk["minimum_plan_confidence"] = 0.80
    await platform.store.patch("goals", "goal_demo_000001", {"risk_constraints": risk})

    response = await client.post(
        "/internal/agent-runs", json=_trigger(signal_id, "inc_margin000001"), headers=AUTH
    )
    assert response.json()["status"] == "NO_ACTION"
    incident = await platform.store.get("incidents", "inc_margin000001")
    assert incident["status"] == "POLICY_BLOCKED"

    assert channel.notices == []
    assert [request.reason for request in channel.requests] == ["POLICY_BLOCKED"]
    requests = await platform.store.query(
        "intervention_requests", [("incident_id", "==", "inc_margin000001")]
    )
    assert requests[0]["channel_delivery"] == {
        "channel": "recording",
        "status": "SENT",
        "external_ref": "n1",
    }


async def test_verifier_rollback_announces_rolled_back(
    client: httpx.AsyncClient, platform: Platform, agent_app: FastAPI, transport
) -> None:
    channel = RecordingChannel()
    _install(agent_app, channel)

    def client_factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport)

    action_id = await execute_price_action(client_factory, platform)
    await seed_monitoring_incident(platform)
    await platform.store.patch(
        "incidents",
        VER_INCIDENT,
        {
            "notifications": [
                {
                    "channel": "recording",
                    "status": "SENT",
                    "external_ref": "prior-action",
                    "kind": "ACTION_EXECUTED",
                    "at": "2026-01-01T00:00:00+00:00",
                }
            ]
        },
    )
    await seed_verification(platform, action_ids=[action_id])
    await patch_conversion(platform, 0.015)

    result = await run_verification(client)
    assert result["outcome"] == "HARMFUL"

    kinds = [notice.kind for notice in channel.notices]
    # The rollback is announced; the replan that follows executed a new plan.
    assert kinds[0] == "ROLLED_BACK"
    assert kinds.count("ROLLED_BACK") == 1
    assert kinds.count("ACTION_EXECUTED") == 1
    rolled_back = channel.notices[0]
    assert rolled_back.incident_id == VER_INCIDENT
    assert "update_product_price" in rolled_back.detail
    assert "HARMFUL" in rolled_back.detail
    incident = await platform.store.get("incidents", VER_INCIDENT)
    persisted_kinds = [entry["kind"] for entry in incident["notifications"]]
    assert persisted_kinds.count("ROLLED_BACK") == 1
    assert persisted_kinds.count("ACTION_EXECUTED") == 2


async def test_flag_off_invokes_the_console_adapter(
    client: httpx.AsyncClient, platform: Platform, agent_app: FastAPI
) -> None:
    assert isinstance(agent_app.state.engine.channel, ConsoleThreadChannel)
    signal_id = await _seed_margin_signal(platform, locked_sku=None)
    goal = await platform.store.get("goals", "goal_demo_000001")
    risk = dict(goal["risk_constraints"])
    risk["minimum_plan_confidence"] = 0.80
    await platform.store.patch("goals", "goal_demo_000001", {"risk_constraints": risk})
    await client.post(
        "/internal/agent-runs", json=_trigger(signal_id, "inc_margin000001"), headers=AUTH
    )
    requests = await platform.store.query(
        "intervention_requests", [("incident_id", "==", "inc_margin000001")]
    )
    assert requests[0]["channel_delivery"] == {
        "channel": "console",
        "status": "AVAILABLE_IN_THREAD",
        "external_ref": None,
    }


async def test_telegram_settings_select_the_telegram_adapter(platform: Platform) -> None:
    settings = Settings(
        _env_file=None,
        store_id=STORE_ID,
        telemetry="off",
        telegram_enabled=True,
        telegram_bot_token="123:abc",
        telegram_chat_id="-100123",
        console_url="https://console.example",
    )
    app = _assemble_app(
        dataclasses.replace(platform, settings=settings),
        FakeGeminiLlm(),
    )
    assert isinstance(app.state.engine.channel, TelegramChannel)
    assert app.state.channel is app.state.engine.channel
