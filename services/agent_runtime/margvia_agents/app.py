"""agent_runtime service: FastAPI app factory (build plan Task 3.3).

Endpoints:

- ``POST /internal/agent-runs/push``            — Pub/Sub push envelope (WF3 item 1)
- ``POST /internal/agent-runs``                 — direct JSON trigger
- ``POST /internal/compile``                    — Objective Compiler proxy (WF3 item 5)
- ``POST /internal/merchant-instructions/{id}/compile`` — typed incident directive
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
from google.adk.models.base_llm import BaseLlm
from margvia_obs import attrs_extract, setup_json_logging, setup_telemetry
from margvia_platform import Platform, Settings, build_platform
from margvia_platform.ports import VersionConflictError
from margvia_platform.security import INTERNAL_HEADER, internal_request_allowed
from opentelemetry import context as otel_context
from pydantic import BaseModel, Field

from .channels import ConsoleThreadChannel, MerchantInterventionChannel, TelegramChannel
from .context import MissingContextError
from .interventions import (
    InstructionInProgressError,
    InstructionNotFoundError,
    InstructionProcessor,
    InstructionStaleError,
)
from .llm.factory import get_model
from .notices import announce_stock_exhausted
from .runner import BoundedRunEngine, TriggerPayload
from .verifier import VerificationEngine

logger = logging.getLogger(__name__)

SERVICE_NAME = "agent_runtime"

SIGNALS = "signals"

#: ``business-signals`` trigger type the signal worker publishes when a
#: storefront purchase takes a SKU to 0 available. Handled here as an owner
#: notice (``notices.announce_stock_exhausted``), never as a bounded run.
STOCK_EXHAUSTED_TRIGGER = "stock_exhausted"

#: One document per DELIVERY IDENTITY claimed by this handler (PRD 26
#: Reliability: "Cloud Tasks and Pub/Sub retries cannot duplicate business
#: actions or state transitions"). The claim key prefers the trigger's
#: business identity (``signal_id``/``ref_id``/``root_trigger_id``) over the
#: transport ``messageId``: a publisher retry after a lost ack re-publishes
#: the SAME signal under a NEW messageId, which a messageId-keyed guard
#: cannot see. Verification callbacks claim ``verification:{id}:{attempt}``
#: (the attempt distinguishes the single allowed INCONCLUSIVE extension from
#: a Cloud Tasks duplicate of the first delivery). Mirrors signal_worker's
#: processed-event marker on ``events/{event_id}``.
DELIVERY_MARKERS = "agent_run_deliveries"

#: How long a claim stays exclusive. Must exceed the Cloud Run request timeout
#: (infra/terraform/run.tf: 300s) so a slow-but-live run is never re-executed.
#: A redelivery that meets a live IN_PROGRESS claim is answered 503 — never a
#: 2xx, which would ACK the message and make the loss of an evicted winner
#: permanent — so the transport keeps retrying until the claim completes,
#: fails (reclaimable), or this lease expires (reclaimable).
DELIVERY_LEASE_SECONDS = 900.0


class CompileInstructionTask(BaseModel):
    expected_instruction_version: int = Field(ge=1)
    attempt: int = Field(default=0, ge=0)


def build_channel(
    settings: Settings,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> MerchantInterventionChannel:
    """Select the outbound merchant channel adapter from settings.

    Not a platform port: the channel is an agent_runtime concern (it fires on
    incident state transitions this service owns), so the selection lives
    here rather than in ``margvia_platform.factory``. With the flag off the
    Console thread is the merchant's inbox and the run is byte-identical apart
    from the persisted ``AVAILABLE_IN_THREAD`` delivery.
    """
    if not settings.telegram_enabled:
        return ConsoleThreadChannel()
    assert settings.telegram_bot_token and settings.telegram_chat_id  # settings validator
    return TelegramChannel(
        bot_token=settings.telegram_bot_token,
        chat_id=settings.telegram_chat_id,
        console_url=settings.console_url,
        http_client_factory=http_client_factory,
    )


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
    """Build the executable runtime with its configured real model."""
    if platform is None:
        platform = build_platform(Settings(), http_client_factory=http_client_factory)
    return _assemble_app(
        platform,
        get_model(platform.settings),
        http_client_factory=http_client_factory,
    )


def _assemble_app(
    platform: Platform,
    model: BaseLlm | str,
    *,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> FastAPI:
    """Assemble the service around an explicit model; deterministic tests use this seam."""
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

    channel = build_channel(settings, http_client_factory)
    engine = BoundedRunEngine(
        platform, model, http_client_factory=http_client_factory, channel=channel
    )
    verifier = VerificationEngine(platform, engine)
    instruction_processor = InstructionProcessor(platform, engine)

    app = FastAPI(title="Margvia agent_runtime", version="0.1.0")
    app.state.platform = platform
    app.state.model = model
    app.state.engine = engine
    app.state.channel = channel
    app.state.verifier = verifier
    app.state.instruction_processor = instruction_processor

    @app.middleware("http")
    async def internal_auth(request: Request, call_next):  # type: ignore[no-untyped-def]
        if request.url.path.startswith("/internal"):
            if not internal_request_allowed(
                settings,
                request.headers.get(INTERNAL_HEADER),
                request.headers.get("Authorization"),
            ):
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

    def _push_claim_key(message_id: str, trigger: TriggerPayload) -> str:
        """Delivery identity for the push guard.

        The business id survives a publisher retry (same signal, new
        messageId); the transport messageId is only a last resort for
        payloads with no business identity at all.
        """
        business_id = trigger.signal_id or trigger.ref_id or trigger.root_trigger_id
        return f"{trigger.trigger_type}:{business_id or message_id}"

    async def _claim_delivery(
        claim_key: str, fields: dict[str, Any]
    ) -> dict | None:
        """Claim ``claim_key``; returns ``None`` on success, else the winner.

        The claim is a create-only ``put`` (``expected_version=0``), so two
        Cloud Run instances handling the same redelivery concurrently cannot
        both win — a read-then-write check would let both through.
        """
        claim = {
            "claim_key": claim_key,
            "store_id": settings.store_id,
            "claim_status": "IN_PROGRESS",
            "claimed_at": platform.clock.now().isoformat(),
            **fields,
        }
        try:
            await platform.store.put(
                DELIVERY_MARKERS, claim_key, claim, expected_version=0
            )
            return None
        except VersionConflictError:
            existing = await platform.store.get(DELIVERY_MARKERS, claim_key) or {}
        if not _reclaimable(existing):
            return existing
        try:
            await platform.store.put(
                DELIVERY_MARKERS,
                claim_key,
                claim,
                expected_version=int(existing.get("_version") or 0),
            )
            return None
        except VersionConflictError:
            return await platform.store.get(DELIVERY_MARKERS, claim_key) or existing

    async def _close_delivery(claim_key: str, echo: dict[str, Any] | None) -> None:
        """Finalize the marker so replays can echo it (best-effort)."""
        fields: dict[str, Any] = {
            "claim_status": "COMPLETED" if echo is not None else "FAILED",
            "closed_at": platform.clock.now().isoformat(),
        }
        if echo is not None:
            fields.update(echo)
        try:
            await platform.store.patch(DELIVERY_MARKERS, claim_key, fields)
        except Exception:  # pragma: no cover - defensive: never fail the run
            logger.exception("delivery marker finalization failed")

    def _suppressed_response(winner: dict) -> JSONResponse:
        """Answer a duplicate delivery WITHOUT acking work that may be lost.

        Only a COMPLETED claim earns a 2xx echo. A live IN_PROGRESS claim gets
        503: if the winning instance dies mid-run, this redelivery is the only
        surviving copy of the trigger — a 2xx here would ACK it away and the
        business signal would be silently lost forever (the lease expiry and
        the FAILED-reclaim paths both need a future delivery to act on).
        """
        if winner.get("claim_status") == "COMPLETED":
            logger.warning("duplicate delivery suppressed; echoing completed run")
            return JSONResponse(
                status_code=200,
                content={
                    "workflow_run_id": winner.get("workflow_run_id") or "",
                    "status": winner.get("run_status") or "",
                    "selected_plan_id": winner.get("selected_plan_id"),
                    "duplicate": True,
                },
            )
        logger.warning("duplicate delivery deferred; winner still in progress")
        return JSONResponse(
            status_code=503,
            content={"status": "IN_PROGRESS", "duplicate": True},
        )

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
        # workflow (PRD 26 Reliability). This marker is the CONCURRENCY guard
        # (a live IN_PROGRESS claim answers 503, never a 2xx); the engine's
        # trigger-derived workflow_run_id is the second, transport-independent
        # guard — a completed run with that id is echoed instead of re-run,
        # which also covers the direct route and the local bus envelope
        # (which carries no ``messageId``, so the marker is inert there).
        message_id = str(message.get("messageId") or "")
        claim_key = _push_claim_key(message_id, trigger) if message_id else ""
        if claim_key:
            winner = await _claim_delivery(
                claim_key,
                {
                    "message_id": message_id,
                    "trigger_type": trigger.trigger_type,
                    "signal_id": trigger.signal_id,
                    "incident_id": trigger.incident_id,
                    "correlation_id": trigger.correlation_id,
                },
            )
            if winner is not None:
                return _suppressed_response(winner)

        if trigger.trigger_type == STOCK_EXHAUSTED_TRIGGER:
            # Owner notice, not a decision: no ADK run, no model call. The
            # claim above still dedupes a redelivery of the same purchase.
            entry = await announce_stock_exhausted(
                platform, engine.channel, trigger, settings.console_url
            )
            status = "NOTICE_SENT" if entry is not None else "NOTICE_SKIPPED"
            if claim_key:
                await _close_delivery(
                    claim_key,
                    {"workflow_run_id": "", "run_status": status, "selected_plan_id": None},
                )
            return JSONResponse(
                status_code=200,
                content={"workflow_run_id": "", "status": status, "selected_plan_id": None},
            )

        # Continue the delivery's trace (PRD 19.6); deferred work starts new traces.
        token = otel_context.attach(attrs_extract(dict(attributes)))
        try:
            summary = await engine.run(trigger)
        except Exception:
            # Release the claim: this delivery will be redelivered (non-2xx)
            # and the retry must be allowed to run.
            if claim_key:
                await _close_delivery(claim_key, None)
            raise
        finally:
            otel_context.detach(token)
        if claim_key:
            await _close_delivery(
                claim_key,
                {
                    "workflow_run_id": summary["workflow_run_id"],
                    "run_status": summary["status"],
                    "selected_plan_id": summary.get("selected_plan_id"),
                },
            )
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
        result = await engine.compile_goal(
            source_text,
            store_id,
            guided=body.get("guided") is True,
            messages=body.get("messages") if isinstance(body.get("messages"), list) else [],
            draft=body.get("draft") if isinstance(body.get("draft"), dict) else None,
            edited_fields=(
                [field for field in body.get("edited_fields", []) if isinstance(field, str)]
                if isinstance(body.get("edited_fields"), list)
                else []
            ),
        )
        return JSONResponse(status_code=200, content=result)

    @app.post("/internal/merchant-instructions/{instruction_id}/compile")
    async def compile_merchant_instruction(
        instruction_id: str, body: CompileInstructionTask
    ) -> JSONResponse:
        try:
            result = await instruction_processor.compile(
                instruction_id,
                body.expected_instruction_version,
                body.attempt,
            )
        except InstructionNotFoundError:
            return JSONResponse(
                status_code=404,
                content={"detail": {"code": "INSTRUCTION_NOT_FOUND"}},
            )
        except InstructionStaleError:
            return JSONResponse(
                status_code=409,
                content={"detail": {"code": "STALE_INSTRUCTION_VERSION"}},
            )
        except InstructionInProgressError:
            return JSONResponse(
                status_code=503,
                content={"status": "IN_PROGRESS", "duplicate": True},
            )
        content = dict(result.instruction)
        if result.duplicate:
            content["duplicate"] = True
        return JSONResponse(status_code=200, content=content)

    @app.post("/internal/merchant-instructions/{instruction_id}/dispatch")
    async def dispatch_merchant_instruction(
        instruction_id: str, body: CompileInstructionTask
    ) -> JSONResponse:
        try:
            result = await instruction_processor.dispatch(
                instruction_id,
                body.expected_instruction_version,
                body.attempt,
            )
        except InstructionNotFoundError:
            return JSONResponse(
                status_code=404,
                content={"detail": {"code": "INSTRUCTION_NOT_FOUND"}},
            )
        except InstructionStaleError:
            return JSONResponse(
                status_code=409,
                content={"detail": {"code": "STALE_INSTRUCTION_VERSION"}},
            )
        except InstructionInProgressError:
            return JSONResponse(
                status_code=503,
                content={"status": "IN_PROGRESS", "duplicate": True},
            )
        content = dict(result.instruction)
        if result.duplicate:
            content["duplicate"] = True
        return JSONResponse(status_code=200, content=content)

    @app.post("/internal/verifications/{verification_id}/run")
    async def run_verification(
        verification_id: str, body: dict[str, Any] | None = None
    ) -> JSONResponse:
        """Deferred verification callback (Cloud Tasks / local queue target).

        Deliberately does NOT join the caller's trace: each verification is a
        new bounded trace linked by ids (PRD 24.3). The empty context attach
        severs any ambient in-process context (the local task queue delivers
        in-process, so the enqueuer's span context would otherwise leak in —
        real Cloud Tasks delivery arrives with no ambient context).
        """
        # Cloud Tasks is at-least-once: a duplicate delivery would re-measure
        # the outcome and re-apply the next decision (a second rollback or
        # replan). The attempt number separates the single allowed
        # INCONCLUSIVE window extension — a legitimate second delivery for
        # the SAME verification_id — from a duplicate of the first delivery.
        attempt = int((body or {}).get("attempt") or 0)
        claim_key = f"verification:{verification_id}:{attempt}"
        winner = await _claim_delivery(
            claim_key, {"verification_id": verification_id, "attempt": attempt}
        )
        if winner is not None:
            if winner.get("claim_status") == "COMPLETED":
                logger.warning("duplicate verification delivery suppressed")
                return JSONResponse(
                    status_code=200,
                    content={
                        "verification_id": verification_id,
                        "outcome": winner.get("outcome"),
                        "workflow_run_id": winner.get("workflow_run_id") or "",
                        "status": winner.get("run_status") or "",
                        "duplicate": True,
                    },
                )
            logger.warning("duplicate verification delivery deferred; winner in progress")
            return JSONResponse(
                status_code=503, content={"status": "IN_PROGRESS", "duplicate": True}
            )
        token = otel_context.attach(otel_context.Context())
        try:
            result = await verifier.run(verification_id, attempt=attempt)
        except MissingContextError as exc:
            # The claim must not outlive a 404: a later legitimate delivery
            # (e.g. after the document appears) has to be able to run.
            await _close_delivery(claim_key, None)
            return JSONResponse(status_code=404, content={"error": str(exc)})
        except Exception:
            await _close_delivery(claim_key, None)
            raise
        finally:
            otel_context.detach(token)
        await _close_delivery(
            claim_key,
            {
                "workflow_run_id": result.get("workflow_run_id"),
                "run_status": result.get("status"),
                "outcome": result.get("outcome"),
            },
        )
        return JSONResponse(status_code=200, content=result)

    return app
