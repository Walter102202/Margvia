"""Outbound merchant channel port and its two adapters (Console thread, Telegram).

The port carries two messages, both fired by code on incident state
transitions and never by the model:

- :meth:`MerchantInterventionChannel.notify` — "I need the merchant": an
  :class:`~margvia_domain.InterventionRequest` (policy block) whose reply path
  is the incident's intervention thread in the Console;
- :meth:`MerchantInterventionChannel.announce` — "I acted on my own": a
  :class:`~margvia_domain.DecisionNotice` (action executed, rolled back).

Both are OUTBOUND ONLY and best-effort: the decision is already persisted when
either is called, so a failed send can never alter it (PRD principle 12) —
callers persist the delivery outcome and swallow the error. The Telegram
adapter makes exactly one ``sendMessage`` call per message, plain text (no
``parse_mode``, so no Markdown escaping bugs), with no retries: a failed send
stays accounted for as ``FAILED`` rather than silently duplicated.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Protocol

import httpx
from margvia_domain import DecisionNotice, DomainModel, InterventionRequest

from .notices import render_notice, render_request

TELEGRAM_API_BASE = "https://api.telegram.org"
TELEGRAM_TIMEOUT_SECONDS = 5.0
_REDACTED_TOKEN = "<bot-token>"


class TelegramSendError(RuntimeError):
    """A ``sendMessage`` attempt failed. Its text never contains the bot token.

    The Bot API puts the token in the URL PATH (``/bot<token>/sendMessage``),
    and httpx embeds the full URL in ``HTTPStatusError`` / transport errors.
    Callers persist ``str(exc)`` on the incident and the intervention request,
    which the public trace API and the Console then render — so every
    failure is rewrapped here with the status code and Telegram's own
    ``description`` only.
    """


def _silence_httpx_request_log() -> None:
    """httpx logs every request URL at INFO — with the token in it."""
    for name in ("httpx", "httpcore"):
        logger = logging.getLogger(name)
        if logger.level < logging.WARNING:
            logger.setLevel(logging.WARNING)


class ChannelDelivery(DomainModel):
    channel: str
    status: str
    external_ref: str | None = None


class MerchantInterventionChannel(Protocol):
    channel_name: str

    async def notify(self, request: InterventionRequest) -> ChannelDelivery: ...

    async def announce(self, notice: DecisionNotice) -> ChannelDelivery: ...


class ConsoleThreadChannel:
    """Default adapter: the Console incident thread is the merchant's inbox."""

    channel_name = "console"

    async def notify(self, request: InterventionRequest) -> ChannelDelivery:
        return ChannelDelivery(
            channel="console", status="AVAILABLE_IN_THREAD", external_ref=None
        )

    async def announce(self, notice: DecisionNotice) -> ChannelDelivery:
        return ChannelDelivery(
            channel="console", status="AVAILABLE_IN_THREAD", external_ref=None
        )


class TelegramChannel:
    """Telegram Bot API adapter: one plain-text ``sendMessage`` per message."""

    channel_name = "telegram"

    def __init__(
        self,
        *,
        bot_token: str,
        chat_id: str,
        console_url: str,
        http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        api_base: str = TELEGRAM_API_BASE,
    ) -> None:
        self._bot_token = bot_token
        self._chat_id = chat_id
        self._console_url = console_url.rstrip("/")
        self._client_factory = http_client_factory or (lambda: httpx.AsyncClient())
        self._api_base = api_base.rstrip("/")
        _silence_httpx_request_log()

    @property
    def console_url(self) -> str:
        return self._console_url

    async def notify(self, request: InterventionRequest) -> ChannelDelivery:
        return await self._send(render_request(request, console_url=self._console_url))

    async def announce(self, notice: DecisionNotice) -> ChannelDelivery:
        return await self._send(render_notice(notice))

    def _redact(self, text: str) -> str:
        return text.replace(self._bot_token, _REDACTED_TOKEN) if self._bot_token else text

    async def _send(self, text: str) -> ChannelDelivery:
        """POST ``sendMessage``; any transport or API failure propagates as a
        :class:`TelegramSendError` whose text never carries the token."""
        url = f"{self._api_base}/bot{self._bot_token}/sendMessage"
        payload: dict[str, Any] = {
            "chat_id": self._chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        try:
            async with self._client_factory() as client:
                response = await client.post(
                    url, json=payload, timeout=TELEGRAM_TIMEOUT_SECONDS
                )
        except httpx.HTTPError as exc:
            # Transport errors (timeouts, DNS, TLS) carry the request URL:
            # keep the class name only.
            raise TelegramSendError(
                f"telegram sendMessage transport error: {type(exc).__name__}"
            ) from None
        try:
            body = response.json()
        except ValueError:
            body = None
        description = ""
        if isinstance(body, dict) and isinstance(body.get("description"), str):
            description = self._redact(body["description"])[:200]
        if response.status_code != 200:
            raise TelegramSendError(
                f"telegram sendMessage HTTP {response.status_code}"
                + (f": {description}" if description else "")
            )
        if not isinstance(body, dict) or body.get("ok") is not True:
            raise TelegramSendError(
                "telegram sendMessage rejected" + (f": {description}" if description else "")
            )
        message_id = (body.get("result") or {}).get("message_id")
        return ChannelDelivery(
            channel="telegram",
            status="SENT",
            external_ref=str(message_id) if message_id is not None else None,
        )
