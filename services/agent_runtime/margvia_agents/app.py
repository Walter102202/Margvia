"""agent_runtime service: FastAPI app factory (build plan Task 3.3).

Endpoints:

- ``POST /internal/agent-runs/push``            — Pub/Sub push envelope (WF3 item 1)
- ``POST /internal/agent-runs``                 — direct JSON trigger
- ``POST /internal/compile``                    — Objective Compiler proxy (WF3 item 5)
- ``POST /internal/verifications/{id}/run``     — deferred verification callback
- ``GET  /healthz``                             — liveness (no auth)

All ``/internal`` routes require ``X-Margvia-Internal == settings.internal_token``
(401 otherwise); in GCP mode a bearer token from Cloud Run service-to-service
OIDC is also accepted (PRD section 21). Telemetry setup is best-effort and can
never affect business behavior (PRD section 26).
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
from collections.abc import Callable
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from margvia_obs import attrs_extract, setup_json_logging, setup_telemetry
from margvia_platform import Platform, Settings, build_platform
from opentelemetry import context as otel_context

from .context import MissingContextError
from .llm.factory import get_model
from .runner import BoundedRunEngine, TriggerPayload
from .verifier import VerificationEngine

logger = logging.getLogger(__name__)

SERVICE_NAME = "agent_runtime"

SIGNALS = "signals"


def create_app(
    platform: Platform | None = None,
    *,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> FastAPI:
    """Build the agent_runtime FastAPI app; tests inject an in-memory platform."""
    if platform is None:
        platform = build_platform(Settings(), http_client_factory=http_client_factory)
    settings = platform.settings

    # PRD 24.8: prompt/response bodies must never reach trace span attributes
    # unless the local-only full-content capture flag is on. The ADK's legacy
    # telemetry knob (ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS) defaults ON, so the
    # runtime pins it to the settings contract (read lazily per invocation).
    os.environ["ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS"] = (
        "1" if settings.full_content_capture else "0"
    )

    # Observability bootstrap is strictly best-effort (PRD section 26).
    try:
        setup_telemetry(SERVICE_NAME, mode=settings.telemetry)
        setup_json_logging(SERVICE_NAME)
    except Exception:  # pragma: no cover - defensive by contract
        logger.exception("telemetry setup failed; continuing without it")

    model = get_model(settings)
    engine = BoundedRunEngine(platform, model, http_client_factory=http_client_factory)
    verifier = VerificationEngine(platform, engine)

    app = FastAPI(title="Margvia agent_runtime", version="0.1.0")
    app.state.platform = platform
    app.state.model = model
    app.state.engine = engine
    app.state.verifier = verifier

    @app.middleware("http")
    async def internal_auth(request: Request, call_next):  # type: ignore[no-untyped-def]
        if request.url.path.startswith("/internal"):
            token = request.headers.get("X-Margvia-Internal")
            bearer = request.headers.get("Authorization", "")
            oidc_ok = settings.mode == "gcp" and bearer.startswith("Bearer ")
            if token != settings.internal_token and not oidc_ok:
                return JSONResponse(status_code=401, content={"error": "unauthorized"})
        return await call_next(request)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE_NAME}

    @app.post("/internal/agent-runs/push")
    async def agent_runs_push(body: dict[str, Any]) -> JSONResponse:
        """Pub/Sub push envelope: decode, extract trace context, run bounded workflow."""
        message = body.get("message") or {}
        try:
            data = json.loads(base64.b64decode(message.get("data", "")).decode("utf-8"))
        except (ValueError, binascii.Error):
            return JSONResponse(status_code=400, content={"error": "invalid push envelope"})
        if not isinstance(data, dict):
            return JSONResponse(status_code=400, content={"error": "invalid push payload"})
        attributes = message.get("attributes") or {}
        trigger = TriggerPayload.from_payload(data, default_store_id=settings.store_id)
        # Continue the delivery's trace (PRD 19.6); deferred work starts new traces.
        token = otel_context.attach(attrs_extract(dict(attributes)))
        try:
            summary = await engine.run(trigger)
        finally:
            otel_context.detach(token)
        return JSONResponse(
            status_code=200,
            content={
                "workflow_run_id": summary["workflow_run_id"],
                "status": summary["status"],
                "selected_plan_id": summary.get("selected_plan_id"),
            },
        )

    @app.post("/internal/agent-runs")
    async def agent_runs_direct(body: dict[str, Any]) -> JSONResponse:
        """Direct trigger: full WF3 payload, or ``{trigger_type, ref_id}`` to resolve."""
        trigger = TriggerPayload.from_payload(body, default_store_id=settings.store_id)
        if trigger.trigger_type == "signal" and trigger.signal_id is None and trigger.ref_id:
            signal_doc = await platform.store.get(SIGNALS, trigger.ref_id)
            if signal_doc is None:
                return JSONResponse(
                    status_code=404, content={"error": f"signal {trigger.ref_id} not found"}
                )
            trigger.signal_id = signal_doc.get("signal_id")
            trigger.goal_id = trigger.goal_id or signal_doc.get("goal_id")
            trigger.incident_id = trigger.incident_id or signal_doc.get("incident_id")
            trigger.correlation_id = trigger.correlation_id or signal_doc.get("correlation_id")
            trigger.root_trigger_id = (
                trigger.root_trigger_id or signal_doc.get("root_trigger_id")
            )
        elif trigger.trigger_type in ("daily_review", "goal_activated") and trigger.ref_id:
            trigger.goal_id = trigger.goal_id or trigger.ref_id
        summary = await engine.run(trigger)
        return JSONResponse(status_code=200, content=summary)

    @app.post("/internal/compile")
    async def compile_goal(body: dict[str, Any]) -> JSONResponse:
        """Objective Compiler proxy target (WF3 addendum item 5)."""
        source_text = body.get("source_text")
        if not isinstance(source_text, str) or not source_text.strip():
            return JSONResponse(
                status_code=422, content={"error": "source_text is required"}
            )
        store_id = str(body.get("store_id") or settings.store_id)
        result = await engine.compile_goal(source_text, store_id)
        return JSONResponse(status_code=200, content=result)

    @app.post("/internal/verifications/{verification_id}/run")
    async def run_verification(verification_id: str) -> JSONResponse:
        """Deferred verification callback (Cloud Tasks / local queue target).

        Deliberately does NOT join the caller's trace: each verification is a
        new bounded trace linked by ids (PRD 24.3). The empty context attach
        severs any ambient in-process context (the local task queue delivers
        in-process, so the enqueuer's span context would otherwise leak in —
        real Cloud Tasks delivery arrives with no ambient context).
        """
        token = otel_context.attach(otel_context.Context())
        try:
            result = await verifier.run(verification_id)
        except MissingContextError as exc:
            return JSONResponse(status_code=404, content={"error": str(exc)})
        finally:
            otel_context.detach(token)
        return JSONResponse(status_code=200, content=result)

    return app


#: Module-level app for uvicorn (`uvicorn margvia_agents.app:app`).
app = create_app()
