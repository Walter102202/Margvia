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
from margvia_platform.security import INTERNAL_HEADER, internal_request_allowed
from opentelemetry import context as otel_context
from pydantic import BaseModel, Field, ValidationError

from margvia_signals.ingest import handle

SERVICE_NAME = "signal-worker"

logger = logging.getLogger("margvia_signals.app")


class UndecodableEnvelopeError(Exception):
    """A push envelope no retry can ever make decodable (permanent failure)."""


class GoalAmendmentReevaluationTask(BaseModel):
    event_id: str = Field(min_length=1)
    attempt: int = Field(default=0, ge=0)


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
        # Pub/Sub push cannot send custom headers; on GCP it sends an OIDC bearer
        # token that Cloud Run ingress + IAM already validated (PRD section 21).
        if not internal_request_allowed(
            settings,
            request.headers.get(INTERNAL_HEADER),
            request.headers.get("Authorization"),
        ):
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
                if event.event_type == "goal.amended":
                    # The dedicated Cloud Task owns amendment reevaluation so it can
                    # reuse the originating terminal incident and resume its instruction.
                    # The Pub/Sub copy remains an immutable/auditable event only.
                    return JSONResponse(
                        status_code=200,
                        content={"status": "DEFERRED_TO_AMENDMENT_TASK"},
                    )
                result = await handle(platform, event)
        finally:
            otel_context.detach(token)
        logger.info("event.ingested")
        return JSONResponse(status_code=200, content=result.as_dict())

    @app.post("/internal/goals/amendments/{amendment_id}/reevaluate")
    async def reevaluate_goal_amendment(
        amendment_id: str,
        body: GoalAmendmentReevaluationTask,
        request: Request,
    ) -> JSONResponse:
        require_internal(request)
        amendment = await platform.store.get("goal_amendments", amendment_id)
        if amendment is None or amendment.get("store_id") != settings.store_id:
            return JSONResponse(status_code=404, content={"error": "amendment not found"})
        if amendment.get("amendment_event_id") != body.event_id:
            return JSONResponse(
                status_code=409, content={"error": "AMENDMENT_EVENT_MISMATCH"}
            )
        if amendment.get("status") == "CONFIRMED":
            return JSONResponse(
                status_code=200,
                content={**dict(amendment.get("reevaluation_result") or {}), "duplicate": True},
            )
        if amendment.get("status") != "CONFIRMED_PENDING_REEVALUATION":
            return JSONResponse(
                status_code=409, content={"error": "AMENDMENT_NOT_PENDING_REEVALUATION"}
            )
        event_doc = await platform.store.get("events", body.event_id)
        if event_doc is None:
            return JSONResponse(status_code=404, content={"error": "event not found"})
        event = RawEvent.model_validate(
            {key: value for key, value in event_doc.items() if not key.startswith("_")}
        )
        result = await handle(
            platform,
            event,
            include_incident_id=str(amendment.get("incident_id") or ""),
        )
        goal_version = int(amendment.get("proposed_goal_version", 1))
        incident_id = str(amendment.get("incident_id") or "")
        incident = await platform.store.get("incidents", incident_id) if incident_id else None
        if incident is not None:
            await platform.store.patch(
                "incidents",
                incident_id,
                {"goal_version": goal_version},
                expected_version=int(incident["_version"]),
            )
        resume_instruction_id = amendment.get("resume_instruction_id")
        if resume_instruction_id:
            instruction = await platform.store.get(
                "merchant_instructions", str(resume_instruction_id)
            )
            goal = await platform.store.get("goals", str(amendment["goal_id"]))
            incident = await platform.store.get("incidents", incident_id)
            if instruction is None or goal is None or incident is None:
                return JSONResponse(
                    status_code=409,
                    content={"error": "AMENDMENT_RESUME_CONTEXT_MISSING"},
                )
            if instruction is not None and goal is not None and incident is not None:
                if (
                    instruction.get("status") == "VALIDATED"
                    and int(instruction.get("compiled_goal_version") or 0) == goal_version
                ):
                    new_version = int(instruction["_version"])
                else:
                    history = list(instruction.get("status_history") or [])
                    history.append(
                        {
                            "status": "VALIDATED",
                            "at": platform.clock.now().isoformat(),
                            "code": "REQUEUED_AFTER_AMENDMENT",
                            "artifact_ref": {
                                "artifact_type": "goal_amendment",
                                "artifact_id": amendment_id,
                            },
                        }
                    )
                    new_version = await platform.store.patch(
                        "merchant_instructions",
                        str(resume_instruction_id),
                        {
                            "status": "VALIDATED",
                            "compiled_goal_version": goal_version,
                            "expected_goal_store_version": int(goal["_version"]),
                            "expected_incident_version": int(incident["_version"]),
                            "status_history": history,
                        },
                        expected_version=int(instruction["_version"]),
                    )
                await platform.tasks.enqueue(
                    settings.queue_merchant_instructions,
                    settings.agent_runtime_url.rstrip("/")
                    + f"/internal/merchant-instructions/{resume_instruction_id}/dispatch",
                    {"expected_instruction_version": new_version, "attempt": body.attempt + 1},
                    0,
                    {"X-Margvia-Internal": settings.internal_token},
                )
        result_doc = result.as_dict()
        latest_amendment = await platform.store.get("goal_amendments", amendment_id)
        if latest_amendment is None:
            return JSONResponse(status_code=404, content={"error": "amendment not found"})
        await platform.store.patch(
            "goal_amendments",
            amendment_id,
            {
                "status": "CONFIRMED",
                "reevaluation_result": result_doc,
                "reevaluated_at": platform.clock.now().isoformat(),
            },
            expected_version=int(latest_amendment["_version"]),
        )
        return JSONResponse(status_code=200, content=result_doc)

    @app.get("/healthz")
    @app.post("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE_NAME}

    return app


#: Uvicorn entry point (``uvicorn margvia_signals.app:app --port 8002``).
app = create_app()
