"""Causal event envelope (PRD §12.1).

`RawEvent` is the single wire/persistence shape for every raw event in the
system. It carries the causal envelope (`correlation_id`, `root_trigger_id`,
`causation_ref`, `producer`, `schema_version`) in addition to the business
payload, exactly as specified in PRD §12.1.
"""

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from margvia_events.types import EventType


class CausationRef(BaseModel):
    """Direct parent artifact of an event: ``{artifact_type, artifact_id}`` (PRD §12.3)."""

    model_config = ConfigDict(extra="forbid")

    artifact_type: str
    artifact_id: str


class TraceContext(BaseModel):
    """OpenTelemetry identifiers of the execution that produced the event (PRD §12.1)."""

    model_config = ConfigDict(extra="forbid")

    trace_id: str
    span_id: str


class Producer(BaseModel):
    """Service and code revision that produced the event (PRD §12.1, §12.3)."""

    model_config = ConfigDict(extra="forbid")

    service: str
    version: str


class RawEvent(BaseModel):
    """Raw event with its causal envelope, exactly per PRD §12.1."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    event_type: EventType
    store_id: str
    entity_ids: list[str]
    occurred_at: datetime
    source: str
    source_context: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str
    root_trigger_id: str
    causation_ref: CausationRef | None = None
    trace_context: TraceContext | None = None
    producer: Producer
    schema_version: int = 1
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("occurred_at")
    @classmethod
    def _require_utc(cls, value: datetime) -> datetime:
        """Require a timezone-aware timestamp and normalize it to UTC."""
        if value.tzinfo is None:
            msg = "occurred_at must be timezone-aware (ISO-8601 UTC per PRD §12.1)"
            raise ValueError(msg)
        return value.astimezone(UTC)
