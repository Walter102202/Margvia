"""Margvia event schemas: causal envelope, event types and factories (PRD §12)."""

from margvia_events.envelope import CausationRef, Producer, RawEvent, TraceContext
from margvia_events.factory import (
    CausalCarrier,
    HasCausalIds,
    action_caused_event,
    envelope_attributes,
    new_child_event,
    new_root_event,
)
from margvia_events.types import EVENT_TYPES, EventType

__all__ = [
    "EVENT_TYPES",
    "CausalCarrier",
    "CausationRef",
    "EventType",
    "HasCausalIds",
    "Producer",
    "RawEvent",
    "TraceContext",
    "action_caused_event",
    "envelope_attributes",
    "new_child_event",
    "new_root_event",
]
