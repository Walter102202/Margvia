"""W3C trace-context propagation over HTTP headers and bus message attributes.

Trace context propagates through HTTP, Pub/Sub and Cloud Tasks (PRD section 19.6):

- HTTP requests carry ``traceparent`` / ``tracestate`` headers.
- Pub/Sub messages carry the same keys as message attributes.

Both directions use the W3C :class:`TraceContextTextMapPropagator`, so a
message published locally and one published through Pub/Sub carry identical
context keys.
"""

from __future__ import annotations

from opentelemetry.context import Context
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

_PROPAGATOR = TraceContextTextMapPropagator()


def inject_headers(headers: dict) -> dict:
    """Inject the active trace context into ``headers`` (mutated and returned).

    With no active recording span, ``headers`` is returned unchanged.
    """
    _PROPAGATOR.inject(carrier=headers)
    return headers


def extract_context(headers: dict) -> Context:
    """Extract a trace :class:`Context` from W3C ``traceparent`` headers.

    Header names are matched case-insensitively (HTTP header semantics).
    Missing or malformed headers yield the current context unchanged, so the
    caller simply starts a new root trace.
    """
    lowered = {str(key).lower(): value for key, value in headers.items()}
    return _PROPAGATOR.extract(carrier=lowered)


def attrs_inject(attributes: dict) -> dict:
    """Inject the active trace context into bus message attributes.

    The dict is mutated in place and returned so it can be merged with the
    causal attributes (``correlation_id``, ``root_trigger_id``, event type)
    before publishing.
    """
    _PROPAGATOR.inject(carrier=attributes)
    return attributes


def attrs_extract(attributes: dict) -> Context:
    """Extract a trace :class:`Context` from bus message attributes.

    Attribute keys are exact (Pub/Sub attributes are case-sensitive); the
    injector always writes lowercase W3C keys.
    """
    return _PROPAGATOR.extract(carrier=attributes)
