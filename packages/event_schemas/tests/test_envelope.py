"""Tests for the RawEvent causal envelope (PRD §12.1)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from margvia_events import EVENT_TYPES, RawEvent
from pydantic import ValidationError

PRD_12_1_EXAMPLE = {
    "event_id": "evt_001",
    "event_type": "order.created",
    "store_id": "demo_store",
    "entity_ids": ["order_001", "sku_A"],
    "occurred_at": "2026-08-25T14:32:00Z",
    "source": "storefront",
    "source_context": {"session_id": "session_122"},
    "correlation_id": "corr_003",
    "root_trigger_id": "evt_001",
    "causation_ref": None,
    "trace_context": {"trace_id": "otel_trace_id", "span_id": "otel_span_id"},
    "producer": {"service": "commerce-api", "version": "git_sha"},
    "schema_version": 1,
    "payload": {},
}


def test_prd_12_1_example_round_trips_without_loss() -> None:
    event = RawEvent.model_validate(PRD_12_1_EXAMPLE)
    dumped = event.model_dump(mode="json")
    assert dumped == PRD_12_1_EXAMPLE


def test_all_20_plus_event_types_accepted() -> None:
    for event_type in sorted(EVENT_TYPES):
        event = RawEvent.model_validate({**PRD_12_1_EXAMPLE, "event_type": event_type})
        assert event.event_type == event_type


def test_event_type_registry_matches_prd_12_2_verbatim() -> None:
    assert EVENT_TYPES == {
        "goal.activated",
        "goal.amended",
        "goal.daily_review_due",
        "goal.horizon_ended",
        "order.created",
        "order.cancelled",
        "inventory.adjusted",
        "inventory.inbound_confirmed",
        "product.cost_changed",
        "product.price_changed",
        "storefront.layout_changed",
        "session.completed",
        "product.viewed",
        "cart.updated",
        "checkout.started",
        "checkout.completed",
        "checkout.abandoned",
        "campaign.started",
        "campaign.metrics_updated",
        "campaign.paused",
        "action.executed",
        "action.verification_due",
    }


def test_unknown_event_type_rejected() -> None:
    with pytest.raises(ValidationError, match="event_type"):
        RawEvent.model_validate({**PRD_12_1_EXAMPLE, "event_type": "order.deleted"})


def test_extra_field_rejected() -> None:
    with pytest.raises(ValidationError, match="surprise"):
        RawEvent.model_validate({**PRD_12_1_EXAMPLE, "surprise": True})


def test_extra_field_in_nested_producer_rejected() -> None:
    bad = {**PRD_12_1_EXAMPLE, "producer": {"service": "x", "version": "y", "region": "eu"}}
    with pytest.raises(ValidationError, match="region"):
        RawEvent.model_validate(bad)


def test_naive_occurred_at_rejected() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        RawEvent.model_validate({**PRD_12_1_EXAMPLE, "occurred_at": "2026-08-25T14:32:00"})


def test_non_utc_occurred_at_normalized_to_utc() -> None:
    offset = timezone(timedelta(hours=-3))
    event = RawEvent.model_validate(
        {**PRD_12_1_EXAMPLE, "occurred_at": datetime(2026, 8, 25, 11, 32, tzinfo=offset)}
    )
    assert event.occurred_at == datetime(2026, 8, 25, 14, 32, tzinfo=UTC)
    assert event.occurred_at.tzinfo == UTC


def test_defaults_schema_version_source_context_and_payload() -> None:
    minimal = {
        k: v
        for k, v in PRD_12_1_EXAMPLE.items()
        if k not in {"schema_version", "source_context", "payload", "trace_context", "causation_ref"}
    }
    event = RawEvent.model_validate(minimal)
    assert event.schema_version == 1
    assert event.source_context == {}
    assert event.payload == {}
    assert event.trace_context is None
    assert event.causation_ref is None
