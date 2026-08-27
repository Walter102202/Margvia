"""Tests for one-line JSON logging and the contextvar-bound PRD section 28 dimensions."""

from __future__ import annotations

import asyncio
import io
import json
import logging
from datetime import datetime
from decimal import Decimal

from margvia_obs.logging import (
    PRD_LOG_DIMENSIONS,
    bind_log_context,
    clear_log_context,
    get_log_context,
    setup_json_logging,
)


def _install(service_name: str = "commerce_api") -> io.StringIO:
    """Install the JSON handler and redirect it to an in-memory stream."""
    setup_json_logging(service_name)
    root = logging.getLogger()
    handler = next(h for h in root.handlers if getattr(h, "_margvia_json_handler", False))
    stream = io.StringIO()
    handler.setStream(stream)
    return stream


def _lines(stream: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_json_log_line_has_core_fields_and_bound_prd_dimensions():
    stream = _install("agent_runtime")
    dimensions = {
        "store_id": "demo_store",
        "goal_id": "goal_001",
        "signal_id": "sig_001",
        "incident_id": "inc_003",
        "plan_id": "plan_001",
        "action_id": "act_001",
        "correlation_id": "corr_abc123",
        "root_trigger_id": "evt_root00001",
        "workflow_run_id": "run_007",
        "trace_id": "a" * 32,
        "span_id": "b" * 16,
        "model": "gemini-3.7-flash",
        "latency_ms": 812,
        "total_tokens": 1543,
        "estimated_cost_usd": "0.00131",
        "status": "SUCCESS",
    }
    assert set(dimensions) <= PRD_LOG_DIMENSIONS  # names match PRD section 28
    bind_log_context(**dimensions)

    logging.getLogger("margvia_agents.runner").info("plan.selected")

    raw = stream.getvalue()
    assert raw.count("\n") == 1  # exactly one line
    document = json.loads(raw)
    assert document["service"] == "agent_runtime"
    assert document["level"] == "INFO"
    assert document["message"] == "plan.selected"
    assert document["logger"] == "margvia_agents.runner"
    for key, value in dimensions.items():
        assert document[key] == value
    timestamp = datetime.fromisoformat(document["ts"])
    assert timestamp.tzinfo is not None  # UTC, timezone-aware


def test_clear_log_context_removes_bound_dimensions():
    stream = _install()
    bind_log_context(store_id="demo_store", incident_id="inc_003")
    assert get_log_context() == {"store_id": "demo_store", "incident_id": "inc_003"}

    clear_log_context()
    assert get_log_context() == {}
    logging.getLogger("t").info("agent_run.completed")

    (document,) = _lines(stream)
    assert "store_id" not in document
    assert "incident_id" not in document
    assert document["message"] == "agent_run.completed"


def test_bind_log_context_merges_and_overrides():
    _install()
    bind_log_context(store_id="demo_store", goal_id="goal_001")
    bind_log_context(goal_id="goal_002", incident_id="inc_001")
    assert get_log_context() == {
        "store_id": "demo_store",
        "goal_id": "goal_002",
        "incident_id": "inc_001",
    }


def test_setup_json_logging_is_idempotent_no_duplicate_lines():
    _install()
    stream = _install()  # second install replaces, never duplicates
    root = logging.getLogger()
    marked = [h for h in root.handlers if getattr(h, "_margvia_json_handler", False)]
    assert len(marked) == 1

    logging.getLogger("t").info("tool.completed")
    assert len(_lines(stream)) == 1


def test_bound_context_cannot_spoof_core_fields():
    stream = _install("signal_worker")
    bind_log_context(message="spoofed", service="fake_service", level="CRITICAL")
    logging.getLogger("t").warning("detector_run.recorded")

    (document,) = _lines(stream)
    assert document["message"] == "detector_run.recorded"
    assert document["service"] == "signal_worker"
    assert document["level"] == "WARNING"


def test_non_json_serializable_values_never_break_logging():
    stream = _install()
    bind_log_context(estimated_cost_usd=Decimal("0.00131"), started_at=object())
    logging.getLogger("t").info("agent_run.started")

    (document,) = _lines(stream)
    assert document["estimated_cost_usd"] == "0.00131"  # stringified, not raised
    assert document["message"] == "agent_run.started"


def test_exception_info_is_captured_on_one_line():
    stream = _install()
    try:
        raise RuntimeError("verification failed\nwith details")
    except RuntimeError:
        logging.getLogger("t").exception("tool.failed")

    raw = stream.getvalue()
    assert raw.count("\n") == 1  # newlines in the exception are escaped
    (document,) = _lines(stream)
    assert document["message"] == "tool.failed"
    assert document["level"] == "ERROR"
    assert "verification failed" in document["exception"]


async def test_log_context_is_isolated_per_asyncio_task():
    stream = _install()

    async def work(incident_id: str) -> None:
        bind_log_context(incident_id=incident_id)
        await asyncio.sleep(0)  # yield so tasks interleave
        logging.getLogger("t").info("tool.completed")

    await asyncio.gather(work("inc_1"), work("inc_2"))

    lines = _lines(stream)
    assert sorted(line["incident_id"] for line in lines) == ["inc_1", "inc_2"]
    # The parent task context stayed clean.
    assert get_log_context() == {}


def test_setup_json_logging_silences_http_client_request_lines():
    """httpx/httpcore log every request URL at INFO; upstream URLs may embed a
    credential in the path (Telegram Bot API), so those loggers stay at
    WARNING and Margvia's own structured events remain the record."""
    setup_json_logging("agent_runtime")
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
    assert not logging.getLogger("httpcore").isEnabledFor(logging.INFO)
    assert logging.getLogger("httpx").isEnabledFor(logging.WARNING)
