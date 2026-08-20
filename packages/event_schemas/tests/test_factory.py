"""Tests for the event factories (PRD §12.3, §12.5)."""

import re
from datetime import UTC, datetime

import pytest
from margvia_events import (
    RawEvent,
    TraceContext,
    action_caused_event,
    envelope_attributes,
    new_child_event,
    new_root_event,
)
from pydantic import ValidationError

OCCURRED_AT = datetime(2026, 8, 25, 14, 32, tzinfo=UTC)
ID_PATTERN = re.compile(r"^(evt|corr)_[0-9a-f]{12}$")


def _root() -> RawEvent:
    return new_root_event(
        "order.created",
        "demo_store",
        ["order_001", "sku_A"],
        {"total": 42.5},
        source="storefront",
        producer_service="commerce-api",
        producer_version="git_sha",
        occurred_at=OCCURRED_AT,
    )


class TestNewRootEvent:
    def test_root_event_self_references_root_trigger_id(self) -> None:
        event = _root()
        assert event.root_trigger_id == event.event_id
        assert event.causation_ref is None

    def test_root_event_ids_follow_convention(self) -> None:
        event = _root()
        assert ID_PATTERN.fullmatch(event.event_id)
        assert event.event_id.startswith("evt_")
        assert ID_PATTERN.fullmatch(event.correlation_id)
        assert event.correlation_id.startswith("corr_")

    def test_root_event_carries_business_fields(self) -> None:
        event = _root()
        assert event.event_type == "order.created"
        assert event.store_id == "demo_store"
        assert event.entity_ids == ["order_001", "sku_A"]
        assert event.payload == {"total": 42.5}
        assert event.source == "storefront"
        assert event.producer.service == "commerce-api"
        assert event.producer.version == "git_sha"
        assert event.occurred_at == OCCURRED_AT
        assert event.schema_version == 1

    def test_each_root_event_gets_fresh_ids(self) -> None:
        first, second = _root(), _root()
        assert first.event_id != second.event_id
        assert first.correlation_id != second.correlation_id

    def test_unknown_event_type_rejected(self) -> None:
        with pytest.raises(ValidationError, match="event_type"):
            new_root_event(
                "order.deleted",  # type: ignore[arg-type]
                "demo_store",
                [],
                {},
                source="storefront",
                producer_service="commerce-api",
                producer_version="git_sha",
                occurred_at=OCCURRED_AT,
            )


class TestNewChildEvent:
    def test_child_inherits_correlation_and_root_from_event_parent(self) -> None:
        parent = _root()
        child = new_child_event(
            parent,
            "checkout.started",
            "demo_store",
            ["chk_001"],
            {"cart_value": 42.5},
            source="storefront",
            producer_service="commerce-api",
            producer_version="git_sha",
            occurred_at=OCCURRED_AT,
            causation=("event", parent.event_id),
        )
        assert child.correlation_id == parent.correlation_id
        assert child.root_trigger_id == parent.root_trigger_id
        assert child.event_id != parent.event_id
        assert child.causation_ref is not None
        assert child.causation_ref.artifact_type == "event"
        assert child.causation_ref.artifact_id == parent.event_id

    def test_child_accepts_mapping_carrier(self) -> None:
        carrier = {"correlation_id": "corr_003", "root_trigger_id": "evt_180", "other": 1}
        child = new_child_event(
            carrier,
            "session.completed",
            "demo_store",
            ["ses_001"],
            {},
            source="storefront",
            producer_service="commerce-api",
            producer_version="git_sha",
            occurred_at=OCCURRED_AT,
            causation=("signal", "sig_123"),
        )
        assert child.correlation_id == "corr_003"
        assert child.root_trigger_id == "evt_180"

    def test_carrier_without_causal_ids_rejected(self) -> None:
        with pytest.raises(ValueError, match="correlation_id"):
            new_child_event(
                object(),
                "session.completed",
                "demo_store",
                [],
                {},
                source="storefront",
                producer_service="commerce-api",
                producer_version="git_sha",
                occurred_at=OCCURRED_AT,
                causation=("signal", "sig_123"),
            )

    def test_mapping_carrier_missing_key_rejected(self) -> None:
        with pytest.raises(ValueError, match="root_trigger_id"):
            new_child_event(
                {"correlation_id": "corr_003"},
                "session.completed",
                "demo_store",
                [],
                {},
                source="storefront",
                producer_service="commerce-api",
                producer_version="git_sha",
                occurred_at=OCCURRED_AT,
                causation=("signal", "sig_123"),
            )


class TestActionCausedEvent:
    def test_matches_prd_12_5_shape_verbatim(self) -> None:
        event = action_caused_event(
            "act_018",
            "corr_003",
            "evt_180",
            "product.price_changed",
            "demo_store",
            ["sku_shampoo_500"],
            {"old_price": 12.0, "new_price": 13.5},
            source="tool_gateway",
            producer_service="commerce-api",
            producer_version="git_sha",
            occurred_at=OCCURRED_AT,
        )
        dumped = event.model_dump(mode="json")
        prd_12_5 = {
            "causation_ref": {"artifact_type": "action", "artifact_id": "act_018"},
            "root_trigger_id": "evt_180",
            "correlation_id": "corr_003",
        }
        assert {key: dumped[key] for key in prd_12_5} == prd_12_5

    def test_generates_fresh_event_id_and_keeps_payload(self) -> None:
        event = action_caused_event(
            "act_018",
            "corr_003",
            "evt_180",
            "storefront.layout_changed",
            "demo_store",
            ["storefront"],
            {"featured": ["sku_A"]},
            source="tool_gateway",
            producer_service="commerce-api",
            producer_version="git_sha",
            occurred_at=OCCURRED_AT,
        )
        assert ID_PATTERN.fullmatch(event.event_id)
        assert event.payload == {"featured": ["sku_A"]}
        assert event.entity_ids == ["storefront"]


class TestEnvelopeAttributes:
    def test_returns_exactly_the_five_flat_keys(self) -> None:
        event = _root()
        attributes = envelope_attributes(event)
        assert attributes == {
            "event_id": event.event_id,
            "event_type": "order.created",
            "store_id": "demo_store",
            "correlation_id": event.correlation_id,
            "root_trigger_id": event.root_trigger_id,
        }

    def test_values_are_all_strings_and_no_trace_context_included(self) -> None:
        event = _root().model_copy(
            update={"trace_context": TraceContext(trace_id="t" * 32, span_id="s" * 16)}
        )
        attributes = envelope_attributes(RawEvent.model_validate(event.model_dump(mode="json")))
        assert all(isinstance(v, str) for v in attributes.values())
        assert "traceparent" not in attributes
        assert "trace_id" not in attributes
