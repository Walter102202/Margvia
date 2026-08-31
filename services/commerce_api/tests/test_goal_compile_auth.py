"""Outbound auth on the goal-compile proxy (build plan Phase 6.5 item c).

On GCP the agent runtime's Cloud Run ingress is IAM-gated, so commerce_api
must attach ``Authorization: Bearer <Google ID token>`` with the agent
runtime's base URL as audience. Local mode must keep sending only the shared
``X-Margvia-Internal`` token, and a token that cannot be minted must surface
as a clean 503 rather than a crash.

``google.auth`` is never really called here: the blocking fetch is replaced
either through the provider's ``fetcher`` seam or, for the lazy-import path,
by fake modules injected into ``sys.modules``. No credentials are required.
"""

from __future__ import annotations

import base64
import json
import sys
import time
import types
from typing import Any, Literal

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from httpx import ASGITransport
from margvia_commerce.app import create_app
from margvia_commerce.idtoken import GoogleIdTokenProvider, internal_call_headers
from margvia_platform.local.clock import SystemClock
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings

from .conftest import (
    INTERNAL_TOKEN,
    STORE_ID,
    RecordingBus,
    RecordingTaskQueue,
    make_contract,
)

AGENT_RUNTIME_URL = "http://agent-runtime"
OPERATOR_TOKEN = "test-operator-token"


# --- helpers ------------------------------------------------------------------------------------


def jwt_with_exp(exp: float, *, marker: str = "tok") -> str:
    """A syntactically valid, unsigned JWT carrying only an ``exp`` claim."""

    def segment(payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    return f"{segment({'alg': 'none'})}.{segment({'exp': exp, 'marker': marker})}.sig"


class FakeFetcher:
    """Stands in for ``google.oauth2.id_token.fetch_id_token``."""

    def __init__(self, *results: str | Exception) -> None:
        self.results = list(results)
        self.audiences: list[str] = []

    def __call__(self, audience: str) -> str:
        self.audiences.append(audience)
        result = self.results[min(len(self.audiences), len(self.results)) - 1]
        if isinstance(result, Exception):
            raise result
        return result


def build_platform(mode: Literal["local", "gcp"]) -> Platform:
    settings = Settings(
        _env_file=None,
        mode=mode,
        store="memory",
        bus="local",
        tasks="local",
        model_backend="litellm",
        telemetry="off",
        store_id=STORE_ID,
        internal_token=INTERNAL_TOKEN,
        operator_token=OPERATOR_TOKEN,
        agent_runtime_url=AGENT_RUNTIME_URL,
    )
    return Platform(
        settings=settings,
        store=InMemoryDocumentStore(),
        bus=RecordingBus(),
        tasks=RecordingTaskQueue(),
        clock=SystemClock(),
    )


@pytest.fixture
def seen_headers() -> list[dict[str, str]]:
    return []


@pytest.fixture
def header_recording_stub(seen_headers: list[dict[str, str]]) -> FastAPI:
    """Agent-runtime stub that records the headers of every compile call."""
    stub = FastAPI()

    @stub.post("/internal/compile")
    async def compile_endpoint(request: Request) -> JSONResponse:
        seen_headers.append({key.lower(): value for key, value in request.headers.items()})
        body = await request.json()
        return JSONResponse(
            status_code=200,
            content=make_contract(source_text=str(body.get("source_text", ""))),
        )

    return stub


@pytest.fixture
def compile_client(header_recording_stub: FastAPI, tmp_path):
    """Factory: (mode, provider) -> httpx client for a freshly built app."""

    def factory(
        mode: Literal["local", "gcp"], provider: GoogleIdTokenProvider | None
    ) -> httpx.AsyncClient:
        app = create_app(
            build_platform(mode),
            http_client_factory=lambda: httpx.AsyncClient(
                transport=ASGITransport(app=header_recording_stub),
                base_url=AGENT_RUNTIME_URL,
            ),
            scenarios_dir=tmp_path / "scenarios",
            id_token_provider=provider,
        )
        return httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://commerce")

    return factory


async def compile_once(client: httpx.AsyncClient, text: str = "Maximize revenue this week"):
    return await client.post(
        "/v1/goals/compile",
        json={"source_text": text},
        headers={"X-Margvia-Operator": OPERATOR_TOKEN},
    )


# --- gcp mode attaches the bearer -----------------------------------------------------------------


async def test_gcp_mode_attaches_google_id_token(compile_client, seen_headers):
    token = jwt_with_exp(time.time() + 3600)
    fetcher = FakeFetcher(token)
    async with compile_client("gcp", GoogleIdTokenProvider(fetcher=fetcher)) as client:
        response = await compile_once(client)

    assert response.status_code == 200
    assert response.json()["objective"]["metric"] == "net_revenue"
    assert seen_headers[0]["authorization"] == f"Bearer {token}"
    # The shared internal token is still sent alongside the bearer.
    assert seen_headers[0]["x-margvia-internal"] == INTERNAL_TOKEN
    # Audience is the agent runtime's base URL, not the /internal/compile path.
    assert fetcher.audiences == [AGENT_RUNTIME_URL]


async def test_gcp_mode_caches_the_token_across_calls(compile_client, seen_headers):
    token = jwt_with_exp(time.time() + 3600)
    fetcher = FakeFetcher(token)
    async with compile_client("gcp", GoogleIdTokenProvider(fetcher=fetcher)) as client:
        assert (await compile_once(client)).status_code == 200
        assert (await compile_once(client, "Grow margin this week")).status_code == 200

    assert fetcher.audiences == [AGENT_RUNTIME_URL]  # minted once, reused
    assert [headers["authorization"] for headers in seen_headers] == [f"Bearer {token}"] * 2


async def test_token_inside_the_expiry_slack_is_refetched(compile_client, seen_headers):
    """A token expiring within the slack window must not be handed out again."""
    now = time.time()
    first = jwt_with_exp(now + 60, marker="first")  # inside the 300s slack
    second = jwt_with_exp(now + 3600, marker="second")
    fetcher = FakeFetcher(first, second)
    provider = GoogleIdTokenProvider(fetcher=fetcher, now=lambda: now)
    async with compile_client("gcp", provider) as client:
        await compile_once(client)
        await compile_once(client)

    assert fetcher.audiences == [AGENT_RUNTIME_URL, AGENT_RUNTIME_URL]
    assert [headers["authorization"] for headers in seen_headers] == [
        f"Bearer {first}",
        f"Bearer {second}",
    ]


async def test_gcp_mode_uses_google_auth_lazily(compile_client, seen_headers, monkeypatch):
    """The default provider imports google.auth inside the fetch, gcp branch only."""
    calls: list[tuple[Any, str]] = []

    def fake_request(*args: Any, **kwargs: Any) -> str:
        return "google-auth-request"

    request_module = types.ModuleType("google.auth.transport.requests")
    request_module.Request = fake_request  # type: ignore[attr-defined]
    token = jwt_with_exp(time.time() + 3600)

    def fetch_id_token(request: Any, audience: str) -> str:
        calls.append((request, audience))
        return token

    id_token_module = types.ModuleType("google.oauth2.id_token")
    id_token_module.fetch_id_token = fetch_id_token  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "google.auth.transport.requests", request_module)
    monkeypatch.setitem(sys.modules, "google.oauth2.id_token", id_token_module)

    async with compile_client("gcp", None) as client:  # default provider
        response = await compile_once(client)

    assert response.status_code == 200
    assert calls == [("google-auth-request", AGENT_RUNTIME_URL)]
    assert seen_headers[0]["authorization"] == f"Bearer {token}"


# --- local mode is unchanged -----------------------------------------------------------------------


async def test_local_mode_sends_no_authorization_header(compile_client, seen_headers):
    fetcher = FakeFetcher(jwt_with_exp(time.time() + 3600))
    async with compile_client("local", GoogleIdTokenProvider(fetcher=fetcher)) as client:
        response = await compile_once(client)

    assert response.status_code == 200
    assert "authorization" not in seen_headers[0]
    assert seen_headers[0]["x-margvia-internal"] == INTERNAL_TOKEN
    assert fetcher.audiences == []  # no token is ever minted outside gcp mode


async def test_local_mode_headers_are_the_internal_token_only():
    settings = Settings(_env_file=None, mode="local", internal_token=INTERNAL_TOKEN)
    fetcher = FakeFetcher(RuntimeError("must not be called"))
    headers = await internal_call_headers(
        settings,
        audience=AGENT_RUNTIME_URL,
        provider=GoogleIdTokenProvider(fetcher=fetcher),
    )
    assert headers == {"X-Margvia-Internal": INTERNAL_TOKEN}


# --- failure surfaces cleanly ------------------------------------------------------------------------


async def test_token_fetch_failure_returns_503_without_calling_the_runtime(
    compile_client, seen_headers
):
    fetcher = FakeFetcher(RuntimeError("metadata server unreachable"))
    async with compile_client("gcp", GoogleIdTokenProvider(fetcher=fetcher)) as client:
        response = await compile_once(client)

    assert response.status_code == 503
    body = response.json()
    assert body["error"] == "AGENT_RUNTIME_AUTH_UNAVAILABLE"
    assert AGENT_RUNTIME_URL in body["explanation"]
    assert seen_headers == []  # the proxy never fired the un-authenticated request


async def test_empty_token_is_treated_as_a_failure(compile_client, seen_headers):
    fetcher = FakeFetcher("")
    async with compile_client("gcp", GoogleIdTokenProvider(fetcher=fetcher)) as client:
        response = await compile_once(client)

    assert response.status_code == 503
    assert response.json()["error"] == "AGENT_RUNTIME_AUTH_UNAVAILABLE"
    assert seen_headers == []


async def test_missing_google_auth_surfaces_503(compile_client, seen_headers):
    """An ImportError from the lazy google.auth import is a 503, not a crash."""
    fetcher = FakeFetcher(ImportError("No module named 'google.auth'"))
    async with compile_client("gcp", GoogleIdTokenProvider(fetcher=fetcher)) as client:
        response = await compile_once(client)

    assert response.status_code == 503
    assert response.json()["error"] == "AGENT_RUNTIME_AUTH_UNAVAILABLE"
    assert seen_headers == []


# --- token expiry parsing ---------------------------------------------------------------------------


async def test_unparseable_token_still_caches_with_a_default_lifetime():
    """An opaque token is usable; only the refresh decision falls back."""
    fetcher = FakeFetcher("not-a-jwt", "second-token")
    provider = GoogleIdTokenProvider(fetcher=fetcher)
    assert await provider.token_for(AGENT_RUNTIME_URL) == "not-a-jwt"
    assert await provider.token_for(AGENT_RUNTIME_URL) == "not-a-jwt"
    assert fetcher.audiences == [AGENT_RUNTIME_URL]


async def test_tokens_are_cached_per_audience():
    fetcher = FakeFetcher(
        jwt_with_exp(time.time() + 3600, marker="a"),
        jwt_with_exp(time.time() + 3600, marker="b"),
    )
    provider = GoogleIdTokenProvider(fetcher=fetcher)
    first = await provider.token_for("http://agent-runtime")
    second = await provider.token_for("http://signal-worker")
    assert first != second
    assert fetcher.audiences == ["http://agent-runtime", "http://signal-worker"]
    assert await provider.token_for("http://agent-runtime") == first
    assert len(fetcher.audiences) == 2
