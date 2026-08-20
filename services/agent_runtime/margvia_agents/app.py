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

The push handler honors the Pub/Sub status-code contract — only 2xx
acknowledges, so permanently undecodable envelopes get 204 rather than 400 —
and is idempotent on the delivery's ``messageId`` (PRD section 26 Reliability:
retries must not duplicate business actions).
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os
from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from margvia_obs import attrs_extract, setup_json_logging, setup_telemetry
from margvia_platform import Platform, Settings, build_platform
from margvia_platform.ports import VersionConflictError
from opentelemetry import context as otel_context

from .context import MissingContextError
from .llm.factory import get_model
from .runner import BoundedRunEngine, TriggerPayload
from .verifier import VerificationEngine

logger = logging.getLogger(__name__)

SERVICE_NAME = "agent_runtime"

SIGNALS = "signals"

#: One document per Pub/Sub ``messageId`` claimed by this handler (PRD 26
#: Reliability: "Cloud Tasks and Pub/Sub retries cannot duplicate business
#: actions or state transitions"). Mirrors signal_worker's processed-event
#: marker on ``events/{event_id}``.
DELIVERY_MARKERS = "agent_run_deliveries"

#: How long a claim stays exclusive. Must exceed the Cloud Run request timeout
#: (infra/terraform/run.tf: 300s) so a slow-but-live run is never re-executed,
#: while an instance evicted mid-run does not suppress its retry forever.
DELIVERY_LEASE_SECONDS = 900.0


def _parse_claimed_at(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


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

    def _reclaimable(marker: dict) -> bool:
        """True when a prior claim on this message id may be taken over."""
        claim_status = marker.get("claim_status")
        if claim_status == "COMPLETED":
            return False
        if claim_status == "FAILED":
            # The previous delivery raised; this redelivery IS its retry.
            return True
        claimed_at = _parse_claimed_at(marker.get("claimed_at"))
        if claimed_at is None:
            return True
        age = (platform.clock.now() - claimed_at).total_seconds()
        return age >= DELIVERY_LEASE_SECONDS

    async def _claim_delivery(message_id: str, trigger: TriggerPayload) -> dict | None:
        """Claim ``message_id``; returns ``None`` on success, else the winner.

        The claim is a create-only ``put`` (``expected_version=0``), so two
        Cloud Run instances handling the same redelivery concurrently cannot
        both win — a read-then-write check would let both through.
        """
        claim = {
            "message_id": message_id,
            "store_id": settings.store_id,
            "claim_status": "IN_PROGRESS",
            "claimed_at": platform.clock.now().isoformat(),
            "trigger_type": trigger.trigger_type,
            "signal_id": trigger.signal_id,
            "incident_id": trigger.incident_id,
            "correlation_id": trigger.correlation_id,
        }
        try:
            await platform.store.put(
                DELIVERY_MARKERS, message_id, claim, expected_version=0
            )
            return None
        except VersionConflictError:
            existing = await platform.store.get(DELIVERY_MARKERS, message_id) or {}
        if not _reclaimable(existing):
            return existing
        try:
            await platform.store.put(
                DELIVERY_MARKERS,
                message_id,
                claim,
                expected_version=int(existing.get("_version") or 0),
            )
            return None
        except VersionConflictError:
            return await platform.store.get(DELIVERY_MARKERS, message_id) or existing

    async def _close_delivery(message_id: str, summary: dict | None) -> None:
        """Finalize the marker so replays can echo it (best-effort)."""
        fields: dict[str, Any] = {
            "claim_status": "COMPLETED" if summary is not None else "FAILED",
            "closed_at": platform.clock.now().isoformat(),
        }
        if summary is not None:
            fields["workflow_run_id"] = summary["workflow_run_id"]
            fields["run_status"] = summary["status"]
            fields["selected_plan_id"] = summary.get("selected_plan_id")
        try:
            await platform.store.patch(DELIVERY_MARKERS, message_id, fields)
        except Exception:  # pragma: no cover - defensive: never fail the run
            logger.exception("delivery marker finalization failed")

    @app.post("/internal/agent-runs/push")
    async def agent_runs_push(body: dict[str, Any]) -> Response:
        """Pub/Sub push envelope: decode, extract trace context, run bounded workflow."""
        message = body.get("message") or {}
        # 204 (an ack), not 400: Pub/Sub push acknowledges only 2xx, so a 400
        # would redeliver a message that can never decode — and every
        # redelivery here starts a whole bounded agent run (PRD section 26).
        try:
            data = json.loads(base64.b64decode(message.get("data", "")).decode("utf-8"))
        except (ValueError, binascii.Error):
            logger.error("push envelope dropped: invalid push envelope")
            return Response(status_code=204)
        if not isinstance(data, dict):
            logger.error("push envelope dropped: invalid push payload")
            return Response(status_code=204)
        attributes = message.get("attributes") or {}
        trigger = TriggerPayload.from_payload(data, default_store_id=settings.store_id)

        # Pub/Sub is at-least-once: a redelivery must not re-run the bounded
        # workflow, because the ToolGateway idempotency key embeds a freshly
        # minted workflow_run_id and would therefore never match (PRD 26
        # Reliability). ``messageId`` is absent on the local bus envelope, so
        # this guard is inert in local mode.
        message_id = str(message.get("messageId") or "")
        if message_id:
            winner = await _claim_delivery(message_id, trigger)
            if winner is not None:
                logger.warning("duplicate push delivery suppressed")
                return JSONResponse(
                    status_code=200,
                    content={
                        "workflow_run_id": winner.get("workflow_run_id") or "",
                        "status": winner.get("run_status") or "IN_PROGRESS",
                        "selected_plan_id": winner.get("selected_plan_id"),
                        "duplicate": True,
                    },
                )

        # Continue the delivery's trace (PRD 19.6); deferred work starts new traces.
        token = otel_context.attach(attrs_extract(dict(attributes)))
        try:
            summary = await engine.run(trigger)
        except Exception:
            # Release the claim: this delivery will be redelivered (non-2xx)
            # and the retry must be allowed to run.
            if message_id:
                await _close_delivery(message_id, None)
            raise
        finally:
            otel_context.detach(token)
        if message_id:
            await _close_delivery(message_id, summary)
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
