"""Business spans and trace-id helpers.

``business_span`` wraps a deterministic business stage in an OpenTelemetry
span with ``margvia.``-prefixed attributes. Trace attributes contain IDs and
numbers only — never payload bodies, secrets or unrestricted structures
(PRD section 26 Security): dict/list/other non-scalar values are silently dropped.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import Span, format_span_id, format_trace_id

ATTRIBUTE_PREFIX = "margvia."
_TRACER_NAME = "margvia_obs"

_DROP = object()


def _as_scalar(value: Any) -> Any:
    """Return an OTel-safe scalar, or the ``_DROP`` sentinel for anything else."""
    if isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    return _DROP


@contextmanager
def business_span(name: str, ids: dict) -> Iterator[Span]:
    """Open a span named ``name`` with ``margvia.*`` attributes from ``ids``.

    Only scalar id/number values (str, bool, int, float, Decimal) are set as
    attributes; dicts, lists and any other payload-shaped values are dropped
    so no business payload ever reaches trace storage (PRD section 26).
    Exceptions propagate; the span records them and is marked as an error.
    """
    tracer = trace.get_tracer(_TRACER_NAME)
    with tracer.start_as_current_span(name) as span:
        for key, value in ids.items():
            scalar = _as_scalar(value)
            if scalar is not _DROP:
                span.set_attribute(f"{ATTRIBUTE_PREFIX}{key}", scalar)
        yield span


def current_trace_ids() -> tuple[str | None, str | None]:
    """Return ``(trace_id_hex, span_id_hex)`` of the active span, or ``(None, None)``.

    The hex forms (32 and 16 lowercase hex chars) are what audit artifacts
    persist as ``trace_id`` / ``span_id`` references (PRD sections 24.4-24.5).
    """
    span_context = trace.get_current_span().get_span_context()
    if not span_context.is_valid:
        return (None, None)
    return (format_trace_id(span_context.trace_id), format_span_id(span_context.span_id))
