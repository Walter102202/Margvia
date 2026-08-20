"""Shared fixtures and fakes for margvia_platform tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from margvia_platform import Settings


class FixedClock:
    """Clock port returning a fixed, timezone-aware UTC instant."""

    def __init__(self, at: datetime | None = None) -> None:
        self.at = at or datetime(2026, 8, 19, 12, 0, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self.at


class ASGIRecorder:
    """Minimal raw-ASGI app recording every request it receives."""

    def __init__(self, status_code: int = 200, fail: bool = False) -> None:
        self.status_code = status_code
        self.fail = fail
        self.requests: list[dict[str, Any]] = []

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        assert scope["type"] == "http"
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        headers = {key.decode("latin-1"): value.decode("latin-1") for key, value in scope["headers"]}
        self.requests.append(
            {
                "method": scope["method"],
                "path": scope["path"],
                "host": headers.get("host", ""),
                "headers": headers,
                "json": json.loads(body) if body else None,
            }
        )
        if self.fail:
            raise RuntimeError("simulated subscriber crash")
        await send(
            {
                "type": "http.response.start",
                "status": self.status_code,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": b"{}"})


def asgi_client_factory(app: ASGIRecorder):
    """Build an http client factory that routes every request into ``app``."""

    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://asgi.local"
        )

    return factory


@pytest.fixture
def settings() -> Settings:
    """Deterministic local settings, immune to the environment and .env files."""
    return Settings(
        _env_file=None,
        mode="local",
        store="memory",
        bus="local",
        tasks="local",
        time_scale=1.0,
        internal_token="test-token",
        signal_worker_url="http://signal-worker",
        agent_runtime_url="http://agent-runtime",
    )


@pytest.fixture
def fixed_clock() -> FixedClock:
    return FixedClock()
