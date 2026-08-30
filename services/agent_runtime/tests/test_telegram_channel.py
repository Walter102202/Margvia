"""TelegramChannel: one outbound sendMessage per decision, never a decision input.

The adapter is exercised against ``httpx.MockTransport`` so the exact request
Telegram would receive is asserted (payload fields, plain text, deep link, no
Markdown) and the failure path is proven to propagate — the caller
(``create_intervention_request``) accounts for it as ``FAILED`` without ever
raising into the run.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

import httpx
import pytest
from margvia_agents.channels import ConsoleThreadChannel, TelegramChannel, TelegramSendError
from margvia_agents.interventions import create_intervention_request
from margvia_domain import DecisionNotice, Incident, InterventionRequest
from margvia_platform.ports import Platform

from .conftest import GOAL_ID, INCIDENT_ID, STORE_ID

BOT_TOKEN = "123456:TEST-TOKEN"
CHAT_ID = "-1001234567890"
CONSOLE_URL = "https://console.example"


class TelegramStub:
    """Records every sendMessage request and answers like the Bot API."""

    def __init__(self, status_code: int = 200) -> None:
        self.requests: list[httpx.Request] = []
        self.status_code = status_code

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status_code != 200:
            return httpx.Response(
                self.status_code, json={"ok": False, "description": "Bad Gateway"}
            )
        return httpx.Response(
            200, json={"ok": True, "result": {"message_id": 4242, "chat": {"id": CHAT_ID}}}
        )

    @property
    def last_payload(self) -> dict:
        return json.loads(self.requests[-1].content)


def _channel(stub: TelegramStub) -> TelegramChannel:
    return TelegramChannel(
        bot_token=BOT_TOKEN,
        chat_id=CHAT_ID,
        console_url=CONSOLE_URL,
        http_client_factory=lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(stub.handler)
        ),
    )


def _notice(kind: str = "ACTION_EXECUTED") -> DecisionNotice:
    return DecisionNotice(
        incident_id=INCIDENT_ID,
        goal_id=GOAL_ID,
        kind=kind,
        headline="Margvia acted on a conversion drop",
        detail="update_product_price · sku SKU-SHAMPOO · new_price 16.0",
        console_url=f"{CONSOLE_URL}/console/decisions/{INCIDENT_ID}",
        correlation_id="corr_test0000001",
        occurred_at=datetime(2026, 8, 19, 10, 0, tzinfo=UTC),
    )


def _request() -> InterventionRequest:
    return InterventionRequest(
        intervention_request_id="ireq_test0000001",
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        goal_version=1,
        incident_id=INCIDENT_ID,
        workflow_run_id="run_test00000001",
        reason="POLICY_BLOCKED",
        reason_codes=["CONFIDENCE_BELOW_MINIMUM"],
        evaluated_values={
            "CONFIDENCE_BELOW_MINIMUM": {"rule": "confidence", "limit": 0.8, "observed": 0.75}
        },
        allowed_directives=["EXECUTE_ACTION", "REQUEST_REPLAN"],
        correlation_id="corr_test0000001",
        root_trigger_id="evt_root00000001",
        causation_ref={"artifact_type": "agent_run", "artifact_id": "run_test00000001"},
        created_at=datetime(2026, 8, 19, 10, 0, tzinfo=UTC),
        expires_at=datetime(2026, 8, 26, 10, 0, tzinfo=UTC),
    )


async def test_announce_posts_one_plain_text_message_with_the_deep_link() -> None:
    stub = TelegramStub()
    delivery = await _channel(stub).announce(_notice())

    assert delivery.channel == "telegram"
    assert delivery.status == "SENT"
    assert delivery.external_ref == "4242"

    assert len(stub.requests) == 1
    request = stub.requests[0]
    assert request.method == "POST"
    assert str(request.url) == f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = stub.last_payload
    assert payload["chat_id"] == CHAT_ID
    assert payload["disable_web_page_preview"] is True
    assert "parse_mode" not in payload
    text = payload["text"]
    assert "Margvia acted on a conversion drop" in text
    assert "update_product_price · sku SKU-SHAMPOO · new_price 16.0" in text
    assert text.rstrip().endswith(f"{CONSOLE_URL}/console/decisions/{INCIDENT_ID}")


async def test_notify_deep_links_to_the_incident_thread_and_names_the_block() -> None:
    stub = TelegramStub()
    delivery = await _channel(stub).notify(_request())

    assert delivery.channel == "telegram"
    assert delivery.external_ref == "4242"
    text = stub.last_payload["text"]
    assert "POLICY_BLOCKED" in text
    assert "CONFIDENCE_BELOW_MINIMUM" in text
    assert text.rstrip().endswith(f"{CONSOLE_URL}/console/decisions/{INCIDENT_ID}")


async def test_bot_api_failure_propagates_as_an_exception() -> None:
    stub = TelegramStub(status_code=502)
    with pytest.raises(TelegramSendError) as info:
        await _channel(stub).announce(_notice())
    # Exactly one attempt: no retries (a failed send stays accounted for).
    assert len(stub.requests) == 1
    assert "502" in str(info.value)


@pytest.mark.parametrize("status_code", [401, 400, 500])
async def test_bot_token_never_leaves_the_adapter_on_failure(
    status_code: int, caplog: pytest.LogCaptureFixture
) -> None:
    """A wrong token (401) or chat id (400) — the runbook's misconfiguration
    cases — must not write the token into the persisted error or the logs:
    httpx embeds the ``/bot<token>/`` URL in its exceptions and its INFO
    request line, and the caller persists ``str(exc)`` on the incident."""
    stub = TelegramStub(status_code=status_code)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(TelegramSendError) as info:
        await _channel(stub).announce(_notice())
    assert BOT_TOKEN not in str(info.value)
    assert BOT_TOKEN not in repr(info.value)
    assert str(status_code) in str(info.value)
    assert BOT_TOKEN not in caplog.text


async def test_transport_errors_are_sanitized_too() -> None:
    def explode(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"boom {request.url}", request=request)

    channel = TelegramChannel(
        bot_token=BOT_TOKEN,
        chat_id=CHAT_ID,
        console_url=CONSOLE_URL,
        http_client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(explode)),
    )
    with pytest.raises(TelegramSendError) as info:
        await channel.announce(_notice())
    assert BOT_TOKEN not in str(info.value)
    assert "ConnectError" in str(info.value)


async def test_successful_send_never_logs_the_token(caplog: pytest.LogCaptureFixture) -> None:
    stub = TelegramStub()
    caplog.set_level(logging.DEBUG)
    await _channel(stub).announce(_notice())
    assert BOT_TOKEN not in caplog.text


async def test_failed_send_is_persisted_on_the_intervention_request(
    platform: Platform,
) -> None:
    """The business artifact is written first; the channel failure is recorded,
    never raised into the run (PRD principle 12)."""
    stub = TelegramStub(status_code=500)
    doc = await platform.store.get("incidents", INCIDENT_ID)
    incident = Incident.model_validate(
        {key: value for key, value in doc.items() if not key.startswith("_")}
    )
    stored = await create_intervention_request(
        platform,
        incident=incident,
        workflow_run_id="run_test00000001",
        reason="POLICY_BLOCKED",
        reason_codes=["CONFIDENCE_BELOW_MINIMUM"],
        channel=_channel(stub),
    )
    assert stored["status"] == "OPEN"
    persisted = await platform.store.get(
        "intervention_requests", stored["intervention_request_id"]
    )
    assert persisted["channel_delivery"]["status"] == "FAILED"
    assert persisted["channel_delivery"]["channel"] == "telegram"
    assert "500" in persisted["channel_delivery"]["error"]
    assert BOT_TOKEN not in json.dumps(persisted)


async def test_console_adapter_answers_both_methods_in_thread() -> None:
    channel = ConsoleThreadChannel()
    assert (await channel.notify(_request())).status == "AVAILABLE_IN_THREAD"
    announced = await channel.announce(_notice("ROLLED_BACK"))
    assert announced.channel == "console"
    assert announced.status == "AVAILABLE_IN_THREAD"
    assert announced.external_ref is None
