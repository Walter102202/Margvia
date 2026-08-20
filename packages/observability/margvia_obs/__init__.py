"""Margvia observability package.

Best-effort telemetry (PRD sections 24, 26), W3C trace propagation (PRD section 19.6) and
structured JSON logging with bound dimensions (PRD section 28).
"""

from margvia_obs.logging import (
    PRD_LOG_DIMENSIONS,
    bind_log_context,
    clear_log_context,
    get_log_context,
    setup_json_logging,
)
from margvia_obs.propagation import (
    attrs_extract,
    attrs_inject,
    extract_context,
    inject_headers,
)
from margvia_obs.spans import business_span, current_trace_ids
from margvia_obs.telemetry import SafeSpanExporter, setup_telemetry

__all__ = [
    "PRD_LOG_DIMENSIONS",
    "SafeSpanExporter",
    "attrs_extract",
    "attrs_inject",
    "bind_log_context",
    "business_span",
    "clear_log_context",
    "current_trace_ids",
    "extract_context",
    "get_log_context",
    "inject_headers",
    "setup_json_logging",
    "setup_telemetry",
]
