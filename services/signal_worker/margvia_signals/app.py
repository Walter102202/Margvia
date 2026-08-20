"""Signal worker FastAPI app (PRD sections 9.4, 19.1, 21).

``create_app(platform)`` builds the service around an injected platform so
tests run against an in-memory store/bus; the module-level ``app`` is the
uvicorn entry point built from environment settings.

``POST /internal/events/push`` accepts the Pub/Sub push envelope
(``{"message": {"data": <b64 json>, "attributes": {...}}, "subscription": ...}``),
requires the ``X-Margvia-Internal`` token in local mode (in gcp mode a
``Authorization: Bearer <OIDC>`` header validated upstream by Cloud Run
ingress + IAM is accepted instead), extracts the W3C
trace context from the message attributes (PRD 19.6) and continues that trace
around the deterministic ingestion pipeline. Observability failures never
affect business behavior (PRD section 26).

Status-code contract with Pub/Sub push: only 102/200/201/202/204 acknowledge a
message; everything else is a nack that redelivers it. Permanently undecodable
envelopes are therefore logged and answered with 204, and non-2xx is reserved
for genuinely retryable failures.
"""

from __future__ import annotations

import base64
import binascii
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from margvia_events import RawEvent
from margvia_obs import (
    attrs_extract,
    bind_log_context,
    business_span,
    setup_json_logging,
    setup_telemetry,
)
from margvia_platform import Platform, Settings, build_platform
from opentelemetry import context as otel_context
from pydantic import ValidationError

from margvia_signals.ingest import handle

SERVICE_NAME = "signal-worker"
INTERNAL_HEADER = "X-Margvia-Internal"

logger = logging.getLogger("margvia_signals.app")


class UndecodableEnvelopeError(Exception):
    """A push envelope no retry can ever make decodable (permanent failure)."""


def decode_push_envelope(envelope: Any) -> tuple[RawEvent, dict[str, str]]:
    """Decode a Pub/Sub push envelope into the raw event and its attributes.

    Raises :class:`UndecodableEnvelopeError` for permanently malformed
    envelopes. The caller turns that into ``204 No Content`` — Pub/Sub push
    acknowledges only 102/200/201/202/204 and treats every other status as a
    negative acknowledgement, so returning 400 here would redeliver the bad
    message for the whole retention window instead of dropping it.
    """
    if not isinstance(envelope, dict) or not isinstance(envelope.get("message"), dict):
        raise UndecodableEnvelopeError("not a Pub/Sub push envelope")
    message = envelope["message"]
    data = message.get("data")
    if not isinstance(data, str):
        raise UndecodableEnvelopeError("push envelope has no message.data")
    try:
        decoded = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UndecodableEnvelopeError("message.data is not valid base64") from exc
    try:
        event = RawEvent.model_validate_json(decoded)
    except ValidationError as exc:
        raise UndecodableEnvelopeError(
            f"message.data is not a valid RawEvent: {exc.error_count()} error(s)"
        ) from exc
    attributes = message.get("attributes")
    if not isinstance(attributes, dict):
        attributes = {}
    return event, {str(key): str(value) for key, value in attributes.items()}


def create_app(platform: Platform | None = None) -> FastAPI:
    """Build the signal worker app around ``platform`` (default: from env settings)."""
    if platform is None:
        platform = build_platform(Settings())
    settings = platform.settings

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            setup_json_logging(SERVICE_NAME)
            setup_telemetry(SERVICE_NAME, mode=settings.telemetry)
        except Exception:  # observability must never block the service (PRD 26)
            logger.exception("telemetry bootstrap failed; continuing without it")
        yield

    app = FastAPI(title="Margvia Signal Worker", lifespan=lifespan)
    app.state.platform = platform

    def require_internal(request: Request) -> None:
        token = request.headers.get(INTERNAL_HEADER)
        bearer = request.headers.get("Authorization", "")
        # Pub/Sub push cannot send custom headers; on GCP it sends an OIDC bearer
        # token that Cloud Run ingress + IAM already validated (PRD section 21).
        oidc_ok = settings.mode == "gcp" and bearer.startswith("Bearer ")
        if token != settings.internal_token and not oidc_ok:
            raise HTTPException(status_code=401, detail="missing or invalid internal token")

    @app.post("/internal/events/push")
    async def events_push(request: Request) -> Response:
        require_internal(request)
        # Permanently undecodable deliveries are ACKNOWLEDGED (204) after being
        # logged: Pub/Sub acks only 2xx, so any other status redelivers a
        # message that can never succeed (PRD section 12.4, section 26
        # Reliability). Non-2xx stays reserved for retryable failures.
        try:
            envelope = await request.json()
        except ValueError:
            logger.error("push envelope dropped: request body is not JSON")
            return Response(status_code=204)
        try:
            event, attributes = decode_push_envelope(envelope)
        except UndecodableEnvelopeError as exc:
            logger.error("push envelope dropped: %s", exc)
            return Response(status_code=204)

        # Continue the publisher's trace from the message attributes (PRD 19.6).
        token = otel_context.attach(attrs_extract(attributes))
        try:
            try:
                bind_log_context(
                    store_id=event.store_id,
                    correlation_id=event.correlation_id,
                    root_trigger_id=event.root_trigger_id,
                    event_id=event.event_id,
                    event_type=event.event_type,
                )
            except Exception:  # pragma: no cover - defensive (PRD 26)
                logger.exception("log-context binding failed; continuing")
            with business_span(
                "signal_worker.ingest",
                {
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "store_id": event.store_id,
                    "correlation_id": event.correlation_id,
                    "root_trigger_id": event.root_trigger_id,
                },
            ):
                result = await handle(platform, event)
        finally:
            otel_context.detach(token)
        logger.info("event.ingested")
        return JSONResponse(status_code=200, content=result.as_dict())

    @app.get("/healthz")
    @app.post("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE_NAME}

    return app


#: Uvicorn entry point (``uvicorn margvia_signals.app:app --port 8002``).
app = create_app()
