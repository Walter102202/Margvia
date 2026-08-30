"""FastAPI application factory for the Margvia commerce API (build plan Task 3.1).

``create_app(platform)`` lets tests inject an in-memory platform and an
ASGI-transport HTTP client factory (for the goal-compile proxy); the
module-level ``app`` for uvicorn is built from ``build_platform(Settings())``.

Observability is wired at startup (telemetry + structured JSON logging) and is
strictly best-effort: a failure there can never affect business behavior
(PRD section 26).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from margvia_obs import bind_log_context, setup_json_logging, setup_telemetry
from margvia_platform import Platform, Settings, build_platform
from margvia_tools.executor import ToolGateway

from .domain.event_service import EventService
from .domain.goal_amendment_service import GoalAmendmentService
from .domain.goal_service import GoalService
from .domain.intervention_service import InterventionService
from .domain.sandbox_service import SandboxService
from .domain.scenario_engine import ScenarioEngine
from .domain.storefront_purchase_service import StorefrontPurchaseService
from .idtoken import GoogleIdTokenProvider
from .routes import (
    actions,
    commerce,
    dashboard,
    decisions,
    detector_runs,
    goals,
    history,
    incidents,
    internal_actions,
    internal_reviews,
    interventions,
    sandbox,
    scenario,
    shopify_activity,
    storefront,
)

logger = logging.getLogger(__name__)

SERVICE_NAME = "commerce-api"
PRODUCER_VERSION = os.environ.get("MARGVIA_PRODUCER_VERSION", "local-dev")

# A real-model compile (MARGVIA_MODEL_BACKEND=litellm/vertex) takes ~10s of LLM
# latency; httpx's 5s default read timeout turned every such compile into
# AGENT_RUNTIME_UNAVAILABLE. Connect stays short so a down runtime fails fast.
COMPILE_CLIENT_TIMEOUT = httpx.Timeout(60.0, connect=5.0)


def default_compile_client() -> httpx.AsyncClient:
    """HTTP client for the goal-compile proxy (see ``COMPILE_CLIENT_TIMEOUT``)."""
    return httpx.AsyncClient(timeout=COMPILE_CLIENT_TIMEOUT)


def create_app(
    platform: Platform | None = None,
    *,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
    scenarios_dir: Path | None = None,
    id_token_provider: GoogleIdTokenProvider | None = None,
) -> FastAPI:
    """Build the commerce API around ``platform`` (default: from the environment).

    ``http_client_factory`` is used by the goal-compile proxy so tests can
    inject an ``httpx.ASGITransport`` client bound to a stub agent runtime.
    ``scenarios_dir`` overrides the Scenario Lab directory (tests use tmp
    fixtures; production resolves ``MARGVIA_SCENARIOS_DIR``).
    ``id_token_provider`` overrides the Google ID token source used by the
    compile proxy in gcp mode (tests inject a fake fetcher; production mints
    tokens from Application Default Credentials).
    """
    if platform is None:
        platform = build_platform(Settings())
    settings = platform.settings
    client_factory = http_client_factory or default_compile_client

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Observability bootstrap is best-effort by contract (PRD 26): any
        # failure is logged and must never block the service.
        try:
            setup_telemetry(SERVICE_NAME, mode=settings.telemetry)
            setup_json_logging(SERVICE_NAME)
            bind_log_context(store_id=settings.store_id)
        except Exception:
            logger.exception("observability bootstrap failed; continuing without it")
        owns_shopify_client = False
        if settings.shopify_enabled and getattr(app.state, "shopify_client", None) is None:
            assert settings.shopify_shop_domain is not None
            assert settings.shopify_admin_token is not None
            from margvia_platform.shopify.client import ShopifyClient

            app.state.shopify_client = ShopifyClient(
                settings.shopify_shop_domain,
                settings.shopify_admin_token,
            )
            owns_shopify_client = True
        if settings.shopify_enabled and getattr(app.state, "shopify_client", None) is not None:
            # The gateway is built at import time and the connection opens
            # here, so the agent's write path is completed now: from this
            # point a tool call changes the real store, not only Margvia's
            # model of it.
            app.state.gateway.attach_shopify(app.state.shopify_client)
        try:
            yield
        finally:
            if owns_shopify_client:
                await app.state.shopify_client.aclose()

    app = FastAPI(title="Margvia Commerce API", version=PRODUCER_VERSION, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=os.environ.get("MARGVIA_CORS_ORIGINS", "http://localhost:3000").split(","),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    event_service = EventService(platform, PRODUCER_VERSION)
    app.state.platform = platform
    app.state.gateway = ToolGateway(platform, PRODUCER_VERSION)
    app.state.event_service = event_service
    app.state.storefront_purchase_service = StorefrontPurchaseService(
        platform,
        event_service,
    )
    app.state.goal_service = GoalService(
        platform, PRODUCER_VERSION, client_factory, id_token_provider=id_token_provider
    )
    app.state.goal_amendment_service = GoalAmendmentService(platform, PRODUCER_VERSION)
    app.state.intervention_service = InterventionService(platform)
    app.state.scenario_engine = ScenarioEngine(
        platform, event_service, PRODUCER_VERSION, base_dir=scenarios_dir
    )
    app.state.sandbox_service = SandboxService(platform, event_service)

    app.include_router(goals.router)
    app.include_router(dashboard.router)
    app.include_router(decisions.router)
    app.include_router(incidents.router)
    app.include_router(interventions.router)
    app.include_router(interventions.goal_router)
    app.include_router(interventions.internal_router)
    app.include_router(detector_runs.router)
    app.include_router(actions.router)
    app.include_router(commerce.router)
    app.include_router(history.router)
    app.include_router(scenario.router)
    app.include_router(sandbox.router)
    app.include_router(storefront.router)
    app.include_router(internal_actions.router)
    app.include_router(internal_reviews.router)
    app.include_router(shopify_activity.router)
    if settings.shopify_enabled:
        # Flag-gated real-store mode (docs/shopify-connection.md): with the flag
        # off the module is never imported and these routes do not exist.
        from .routes import shopify_webhooks

        app.include_router(shopify_webhooks.router)
        app.include_router(shopify_webhooks.internal_router)

    @app.get("/healthz", tags=["health"])
    async def healthz() -> dict:
        return {"status": "ok", "service": SERVICE_NAME, "mode": settings.mode}

    return app


app = create_app()
