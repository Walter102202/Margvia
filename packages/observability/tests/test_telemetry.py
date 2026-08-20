"""Tests for setup_telemetry: idempotency, mode routing and the never-raise guard."""

from __future__ import annotations

import logging
import subprocess
import sys
import types
from collections.abc import Sequence

import pytest
from margvia_obs import telemetry
from margvia_obs.spans import business_span
from margvia_obs.telemetry import SafeSpanExporter, setup_telemetry
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter


class RaisingExporter(SpanExporter):
    """Deliberately failing exporter; can be disarmed to stop failing."""

    def __init__(self) -> None:
        self.armed = True
        self.export_calls = 0

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        self.export_calls += 1
        if self.armed:
            raise RuntimeError("exporter down")
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        if self.armed:
            raise RuntimeError("shutdown down")

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        if self.armed:
            raise RuntimeError("flush down")
        return True


@pytest.fixture
def fresh_telemetry_state():
    telemetry._reset_state_for_tests()
    yield
    telemetry._reset_state_for_tests()


def test_setup_telemetry_is_idempotent(monkeypatch, fresh_telemetry_state):
    build_calls: list[tuple[str, str | None]] = []
    memory_exporter = InMemorySpanExporter()

    def fake_build(mode: str, otlp_endpoint: str | None) -> SpanExporter:
        build_calls.append((mode, otlp_endpoint))
        return memory_exporter

    monkeypatch.setattr(telemetry, "_build_exporter", fake_build)

    setup_telemetry("commerce_api", mode="console")
    setup_telemetry("commerce_api", mode="console")
    setup_telemetry("commerce_api", mode="otlp", otlp_endpoint="http://localhost:4317")

    # Only the first call configures anything.
    assert build_calls == [("console", None)]

    # And the exporter really is wired into the active provider.
    with business_span("wired.check", {"goal_id": "goal_1"}):
        pass
    exported = [s for s in memory_exporter.get_finished_spans() if s.name == "wired.check"]
    assert len(exported) == 1
    assert dict(exported[0].attributes)["margvia.goal_id"] == "goal_1"


def test_setup_telemetry_off_builds_no_exporter(monkeypatch, fresh_telemetry_state):
    def explode(mode: str, otlp_endpoint: str | None) -> SpanExporter:
        raise AssertionError("_build_exporter must not be called for mode='off'")

    monkeypatch.setattr(telemetry, "_build_exporter", explode)
    setup_telemetry("commerce_api")  # default mode is "off"


def test_unknown_mode_logs_error_and_never_raises(fresh_telemetry_state, caplog):
    with caplog.at_level(logging.ERROR, logger="margvia_obs.telemetry"):
        setup_telemetry("commerce_api", mode="bogus")
    assert any("Unknown telemetry mode" in record.getMessage() for record in caplog.records)


def test_safe_span_exporter_never_raises_and_logs(caplog):
    raising = RaisingExporter()
    safe = SafeSpanExporter(raising)

    with caplog.at_level(logging.ERROR, logger="margvia_obs.telemetry"):
        result = safe.export([])
        safe.shutdown()
        flushed = safe.force_flush()

    assert result is SpanExportResult.FAILURE
    assert flushed is False
    assert raising.export_calls == 1
    messages = [record.getMessage() for record in caplog.records]
    assert any("Span export failed" in message for message in messages)
    assert any("shutdown failed" in message for message in messages)
    assert any("force_flush failed" in message for message in messages)


def test_failing_exporter_does_not_break_span_lifecycle(caplog):
    # End-to-end guard test on a dedicated provider: the span ends, export
    # raises inside the wrapped exporter, nothing propagates to the caller.
    raising = RaisingExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(SafeSpanExporter(raising)))
    tracer = provider.get_tracer("test")

    with caplog.at_level(logging.ERROR, logger="margvia_obs.telemetry"):
        with tracer.start_as_current_span("guarded.business.step"):
            pass

    assert raising.export_calls == 1
    assert any("Span export failed" in record.getMessage() for record in caplog.records)

    raising.armed = False
    provider.shutdown()


def test_setup_with_raising_exporter_never_raises(monkeypatch, fresh_telemetry_state, caplog):
    raising = RaisingExporter()
    monkeypatch.setattr(telemetry, "_build_exporter", lambda mode, endpoint: raising)

    setup_telemetry("signal_worker", mode="console")
    with caplog.at_level(logging.ERROR, logger="margvia_obs.telemetry"):
        with business_span("guarded.via.setup", {"incident_id": "inc_1"}):
            pass

    assert raising.export_calls >= 1
    assert any("Span export failed" in record.getMessage() for record in caplog.records)
    raising.armed = False  # keep later suite spans quiet


def test_gcp_mode_exporter_failure_never_raises(monkeypatch, fresh_telemetry_state, caplog):
    stub = types.ModuleType("opentelemetry.exporter.cloud_trace")

    class ExplodingCloudTraceExporter:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("no GCP credentials available")

    stub.CloudTraceSpanExporter = ExplodingCloudTraceExporter
    monkeypatch.setitem(sys.modules, "opentelemetry.exporter.cloud_trace", stub)

    with caplog.at_level(logging.ERROR, logger="margvia_obs.telemetry"):
        setup_telemetry("agent_runtime", mode="gcp")

    assert any(
        "Failed to build 'gcp' span exporter" in record.getMessage()
        for record in caplog.records
    )


def test_gcp_exporter_import_is_lazy():
    # Importing the package must not import the GCP trace exporter; only
    # setup_telemetry(mode="gcp") does, lazily.
    code = (
        "import sys, margvia_obs, margvia_obs.telemetry; "
        "assert 'opentelemetry.exporter.cloud_trace' not in sys.modules, "
        "'gcp trace exporter imported eagerly'"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stderr
