"""Round-trip tests for W3C trace propagation via headers and bus attributes."""

from __future__ import annotations

from margvia_obs.propagation import (
    attrs_extract,
    attrs_inject,
    extract_context,
    inject_headers,
)
from margvia_obs.spans import business_span
from opentelemetry import trace


def test_traceparent_round_trip_via_headers(span_exporter):
    with business_span("client.request", {"correlation_id": "corr_1"}) as client_span:
        headers = inject_headers({"content-type": "application/json"})
        client_context = client_span.get_span_context()

    assert "traceparent" in headers
    assert headers["content-type"] == "application/json"  # existing headers preserved

    # Server side: extract in a detached context and continue the trace.
    context = extract_context(headers)
    tracer = trace.get_tracer("test")
    with tracer.start_as_current_span("server.handle", context=context) as server_span:
        server_context = server_span.get_span_context()

    assert server_context.trace_id == client_context.trace_id
    server = next(s for s in span_exporter.get_finished_spans() if s.name == "server.handle")
    assert server.parent is not None
    assert server.parent.span_id == client_context.span_id
    assert server.parent.is_remote


def test_extract_context_is_case_insensitive_for_headers(span_exporter):
    with business_span("client.request", {}) as client_span:
        headers = inject_headers({})
        client_context = client_span.get_span_context()

    upper_headers = {"Traceparent": headers["traceparent"]}
    remote = trace.get_current_span(extract_context(upper_headers)).get_span_context()
    assert remote.is_valid
    assert remote.trace_id == client_context.trace_id
    assert remote.span_id == client_context.span_id


def test_attrs_round_trip_for_bus_messages(span_exporter):
    with business_span("bus.publish", {}) as publisher_span:
        attributes = attrs_inject(
            {"event_type": "order.created", "correlation_id": "corr_9"}
        )
        publisher_context = publisher_span.get_span_context()

    # Business attributes survive; trace context is added alongside them.
    assert attributes["event_type"] == "order.created"
    assert attributes["correlation_id"] == "corr_9"
    assert attributes["traceparent"].startswith("00-")

    remote = trace.get_current_span(attrs_extract(attributes)).get_span_context()
    assert remote.is_valid
    assert remote.is_remote
    assert remote.trace_id == publisher_context.trace_id
    assert remote.span_id == publisher_context.span_id


def test_inject_without_active_span_leaves_carrier_unchanged(span_exporter):
    headers = inject_headers({})
    attributes = attrs_inject({"event_type": "order.created"})
    assert headers == {}
    assert attributes == {"event_type": "order.created"}


def test_extract_from_empty_or_malformed_carrier_yields_invalid_context():
    for carrier in ({}, {"traceparent": "garbage"}, {"traceparent": "00-bad-bad-00"}):
        context = extract_context(carrier)
        assert not trace.get_current_span(context).get_span_context().is_valid
        context = attrs_extract(carrier)
        assert not trace.get_current_span(context).get_span_context().is_valid
