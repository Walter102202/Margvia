"""Tests for business_span attribute filtering and current_trace_ids."""

from __future__ import annotations

from decimal import Decimal

import pytest
from margvia_obs.spans import business_span, current_trace_ids
from opentelemetry.trace import StatusCode, format_span_id, format_trace_id


def test_business_span_sets_prefixed_scalar_attributes(span_exporter):
    with business_span(
        "tool.execute",
        {
            "action_id": "act_1a2b3c4d5e6f",
            "latency_ms": 42,
            "confidence": 0.85,
            "dry_run": False,
        },
    ):
        pass

    spans = span_exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].name == "tool.execute"
    attrs = dict(spans[0].attributes)
    assert attrs["margvia.action_id"] == "act_1a2b3c4d5e6f"
    assert attrs["margvia.latency_ms"] == 42
    assert attrs["margvia.confidence"] == 0.85
    assert attrs["margvia.dry_run"] is False
    # Every attribute key carries the margvia. prefix.
    assert all(key.startswith("margvia.") for key in attrs)


def test_business_span_drops_non_scalar_values(span_exporter):
    with business_span(
        "detector.evaluate",
        {
            "incident_id": "inc_000000000001",
            "payload": {"secret": "never-in-trace"},  # dict → dropped (PRD section 26)
            "steps": ["set_price", "create_campaign"],  # list → dropped
            "pair": ("a", "b"),  # tuple → dropped
            "maybe": None,  # None → dropped
            "estimated_cost_usd": Decimal("1.25"),  # Decimal number → kept as float
        },
    ):
        pass

    attrs = dict(span_exporter.get_finished_spans()[0].attributes)
    assert attrs == {
        "margvia.incident_id": "inc_000000000001",
        "margvia.estimated_cost_usd": 1.25,
    }


def test_current_trace_ids_inside_and_outside_span(span_exporter):
    assert current_trace_ids() == (None, None)

    with business_span("detector.evaluate", {"detector": "inventory_risk"}) as span:
        trace_hex, span_hex = current_trace_ids()
        span_context = span.get_span_context()
        assert trace_hex == format_trace_id(span_context.trace_id)
        assert span_hex == format_span_id(span_context.span_id)
        assert len(trace_hex) == 32
        assert len(span_hex) == 16
        int(trace_hex, 16)  # valid hex
        int(span_hex, 16)

    assert current_trace_ids() == (None, None)


def test_business_span_nesting_shares_trace_and_parents_child(span_exporter):
    with business_span("run.outer", {}) as outer:
        outer_context = outer.get_span_context()
        with business_span("run.inner", {}) as inner:
            assert inner.get_span_context().trace_id == outer_context.trace_id

    spans = {span.name: span for span in span_exporter.get_finished_spans()}
    inner_span = spans["run.inner"]
    assert inner_span.parent is not None
    assert inner_span.parent.span_id == outer_context.span_id


def test_business_span_propagates_exception_and_marks_error(span_exporter):
    with pytest.raises(ValueError, match="boom"):
        with business_span("tool.execute", {"action_id": "act_9"}):
            raise ValueError("boom")

    spans = span_exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].status.status_code is StatusCode.ERROR
    assert dict(spans[0].attributes)["margvia.action_id"] == "act_9"
