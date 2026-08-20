"""Shared fixtures: a process-wide in-memory span exporter and clean log context."""

from __future__ import annotations

import pytest
from margvia_obs.logging import clear_log_context
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

_EXPORTER = InMemorySpanExporter()


def _install_in_memory_provider() -> None:
    """Attach the in-memory exporter to the process tracer provider.

    The OTel global provider can only be set once per process, so this runs at
    conftest import time and reuses any SDK provider another suite installed.
    """
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider()
        trace.set_tracer_provider(provider)
        provider = trace.get_tracer_provider()
    assert isinstance(provider, TracerProvider)
    provider.add_span_processor(SimpleSpanProcessor(_EXPORTER))


_install_in_memory_provider()


@pytest.fixture
def span_exporter() -> InMemorySpanExporter:
    """The shared in-memory exporter, cleared before the test starts."""
    _EXPORTER.clear()
    return _EXPORTER


@pytest.fixture(autouse=True)
def _clean_log_context():
    clear_log_context()
    yield
    clear_log_context()
