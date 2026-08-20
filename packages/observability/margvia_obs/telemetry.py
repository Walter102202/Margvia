"""Telemetry bootstrap for Margvia services.

Configures the OpenTelemetry tracer provider for one process. Telemetry export
is strictly best-effort (PRD section 26): a failing exporter is surfaced through a
structured error log but can never change or block a business decision, so
every exporter is wrapped in a never-raise guard.

This module deliberately takes primitives (no dependency on
``margvia_platform.Settings``) so any package or service can bootstrap
telemetry without importing the platform layer.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Sequence
from typing import TYPE_CHECKING

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)

if TYPE_CHECKING:
    from opentelemetry.sdk.trace import ReadableSpan

logger = logging.getLogger("margvia_obs.telemetry")

TELEMETRY_MODES = ("off", "console", "otlp", "gcp")

_lock = threading.Lock()
_configured = False


class SafeSpanExporter(SpanExporter):
    """Never-raise wrapper around any :class:`SpanExporter`.

    An observability-export failure cannot change or block the business
    decision (PRD section 26). Failures are logged as structured errors and reported
    as :attr:`SpanExportResult.FAILURE` instead of propagating.
    """

    def __init__(self, wrapped: SpanExporter) -> None:
        self._wrapped = wrapped

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        try:
            return self._wrapped.export(spans)
        except Exception:
            logger.exception(
                "Span export failed in %s; telemetry is best-effort, continuing.",
                type(self._wrapped).__name__,
            )
            return SpanExportResult.FAILURE

    def shutdown(self) -> None:
        try:
            self._wrapped.shutdown()
        except Exception:
            logger.exception(
                "Span exporter shutdown failed in %s; continuing.",
                type(self._wrapped).__name__,
            )

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        try:
            return self._wrapped.force_flush(timeout_millis)
        except Exception:
            logger.exception(
                "Span exporter force_flush failed in %s; continuing.",
                type(self._wrapped).__name__,
            )
            return False


def _build_exporter(mode: str, otlp_endpoint: str | None) -> SpanExporter | None:
    """Build the exporter for ``mode``, never raising.

    The ``gcp`` branch lazily imports ``opentelemetry-exporter-gcp-trace`` so
    that local mode never touches Google Cloud libraries. Any construction
    failure (missing package, missing credentials, bad endpoint) is logged and
    telemetry is disabled for the process.
    """
    try:
        if mode == "console":
            return ConsoleSpanExporter()
        if mode == "otlp":
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
                OTLPSpanExporter,
            )

            if otlp_endpoint is not None:
                return OTLPSpanExporter(endpoint=otlp_endpoint)
            return OTLPSpanExporter()
        if mode == "gcp":
            from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

            return CloudTraceSpanExporter()
        logger.error(
            "Unknown telemetry mode %r (expected one of %s); telemetry disabled.",
            mode,
            ", ".join(TELEMETRY_MODES),
        )
    except Exception:
        logger.exception(
            "Failed to build %r span exporter; telemetry disabled for this process.", mode
        )
    return None


def _ensure_provider(service_name: str) -> TracerProvider:
    """Return the process-wide SDK tracer provider, creating it if needed."""
    current = trace.get_tracer_provider()
    if isinstance(current, TracerProvider):
        return current
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    trace.set_tracer_provider(provider)
    installed = trace.get_tracer_provider()
    if isinstance(installed, TracerProvider):
        return installed
    # A non-SDK provider was already installed globally; fall back to ours so
    # setup still succeeds (spans routed through the global API may be lost,
    # which is acceptable: telemetry is best-effort).
    logger.error("Global tracer provider is not an SDK TracerProvider; using a local one.")
    return provider


def setup_telemetry(
    service_name: str, mode: str = "off", otlp_endpoint: str | None = None
) -> None:
    """Configure OpenTelemetry tracing for this process. Idempotent.

    - ``mode="off"`` (default): no exporter, spans are no-ops or unexported.
    - ``mode="console"``: spans printed to stdout (local debugging).
    - ``mode="otlp"``: OTLP/gRPC exporter, optionally at ``otlp_endpoint``.
    - ``mode="gcp"``: Cloud Trace exporter, lazily imported.

    A second call is a no-op. Exporter construction and export failures are
    logged and never propagate (PRD section 26).
    """
    global _configured
    with _lock:
        if _configured:
            logger.debug("setup_telemetry already configured; ignoring repeat call.")
            return
        _configured = True
        if mode == "off":
            return
        exporter = _build_exporter(mode, otlp_endpoint)
        if exporter is None:
            return
        provider = _ensure_provider(service_name)
        # Console exports synchronously for immediate local feedback; network
        # exporters are batched so export never extends business latency
        # (PRD section 26 Performance).
        if mode == "console":
            provider.add_span_processor(SimpleSpanProcessor(SafeSpanExporter(exporter)))
        else:
            provider.add_span_processor(BatchSpanProcessor(SafeSpanExporter(exporter)))


def _reset_state_for_tests() -> None:
    """Reset the idempotency flag. Test hook only."""
    global _configured
    with _lock:
        _configured = False
