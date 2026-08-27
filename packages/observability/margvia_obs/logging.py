"""Structured one-line JSON logging with contextvar-bound dimensions.

Implements the operations layer of PRD section 28: every log record is a single JSON
line carrying ``ts``, ``level``, ``service``, ``logger`` and ``message`` plus
every dimension currently bound via :func:`bind_log_context` (``store_id``,
``goal_id``, ``incident_id``, ``correlation_id``, ``workflow_run_id``,
``trace_id``/``span_id``, model/latency/token/cost/status dimensions, ...).

The context is a :class:`contextvars.ContextVar`, so bindings are isolated per
asyncio task and per request-handling context.
"""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

#: Dimension names required by PRD section 28. Callers bind whichever apply via
#: ``bind_log_context``; the formatter emits every bound key as-is.
PRD_LOG_DIMENSIONS: frozenset[str] = frozenset(
    {
        "store_id",
        "goal_id",
        "signal_id",
        "incident_id",
        "plan_id",
        "action_id",
        "correlation_id",
        "root_trigger_id",
        "workflow_run_id",
        "trace_id",
        "span_id",
        "model",
        "model_config",
        "latency_ms",
        "prompt_tokens",
        "candidate_tokens",
        "thought_tokens",
        "total_tokens",
        "estimated_cost_usd",
        "status",
        "error_code",
    }
)

#: Core record keys the bound context may never overwrite.
_RESERVED_KEYS = frozenset({"ts", "level", "service", "logger", "message", "exception"})

_HANDLER_MARKER = "_margvia_json_handler"

_log_context: ContextVar[dict[str, Any] | None] = ContextVar("margvia_log_context", default=None)


def bind_log_context(**ids: Any) -> None:
    """Merge ``ids`` into the log context of the current (task) context."""
    merged = dict(_log_context.get() or {})
    merged.update(ids)
    _log_context.set(merged)


def clear_log_context() -> None:
    """Drop every bound dimension in the current context."""
    _log_context.set({})


def get_log_context() -> dict[str, Any]:
    """Return a copy of the currently bound dimensions."""
    return dict(_log_context.get() or {})


class JsonLogFormatter(logging.Formatter):
    """Formatter emitting exactly one JSON object per line."""

    def __init__(self, service_name: str) -> None:
        super().__init__()
        self._service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "service": self._service_name,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in (_log_context.get() or {}).items():
            if key not in _RESERVED_KEYS:
                payload[key] = value
        if record.exc_info and record.exc_info[1] is not None:
            payload["exception"] = repr(record.exc_info[1])
        return json.dumps(payload, default=str, separators=(",", ":"))


_NOISY_HTTP_LOGGERS = ("httpx", "httpcore")


def setup_json_logging(service_name: str) -> None:
    """Install a one-line JSON handler on the root logger. Idempotent.

    A repeated call replaces the previous Margvia handler (never duplicates
    output). The root level is lowered to ``INFO`` if it was stricter, so the
    PRD section 28 structured events are actually emitted.
    """
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_MARKER, False):
            root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter(service_name))
    setattr(handler, _HANDLER_MARKER, True)
    root.addHandler(handler)
    if root.level > logging.INFO:
        root.setLevel(logging.INFO)
    # HTTP client libraries log every request URL at INFO. Margvia's own
    # events already record each call, and some upstream URLs embed a
    # credential in the path (the Telegram Bot API: ``/bot<token>/``), so
    # those lines are noise at best and a secret leak at worst.
    for name in _NOISY_HTTP_LOGGERS:
        client_logger = logging.getLogger(name)
        if client_logger.level < logging.WARNING:
            client_logger.setLevel(logging.WARNING)
