"""Incident state-machine tests (PRD section 18 edges, replan cap, priority)."""

from datetime import UTC, datetime

import pytest
from margvia_domain.enums import IncidentPriority, IncidentStatus, Severity
from margvia_domain.incident import (
    LEGAL_TRANSITIONS,
    MAX_REPLANS,
    IllegalTransitionError,
    Incident,
    ReplanLimitExceededError,
)
from pydantic import ValidationError

# PRD section 18 edges, transcribed literally, plus the documented extensions:
# ROLLED_BACK -> REPLANNING for the PRD 9.5 HARMFUL outcome,
# PLANNING -> FAILED for the PRD 15.3 FAILED_SCHEMA outcome (zero tools executed,
# the incident must close terminally instead of staying live in PLANNING), and
# PLANNING | REPLANNING -> NO_ACTION for the explicit NO_ACTION outcome the PRD
# mandates (9.2 step 9, 16.4) without giving it a section 18 status.
EXPECTED_EDGES: dict[IncidentStatus, set[IncidentStatus]] = {
    IncidentStatus.OPEN: {IncidentStatus.PLANNING},
    IncidentStatus.PLANNING: {
        IncidentStatus.POLICY_BLOCKED,
        IncidentStatus.NO_ACTION,
        IncidentStatus.EXECUTING,
        IncidentStatus.FAILED,
    },
    IncidentStatus.POLICY_BLOCKED: set(),
    IncidentStatus.NO_ACTION: set(),
    IncidentStatus.CLOSED_BY_MERCHANT: set(),
    IncidentStatus.EXECUTING: {IncidentStatus.MONITORING},
    IncidentStatus.MONITORING: {
        IncidentStatus.RESOLVED,
        IncidentStatus.REPLANNING,
        IncidentStatus.ROLLING_BACK,
        IncidentStatus.FAILED,
    },
    IncidentStatus.RESOLVED: set(),
    IncidentStatus.REPLANNING: {
        IncidentStatus.EXECUTING,
        IncidentStatus.POLICY_BLOCKED,
        IncidentStatus.NO_ACTION,
        IncidentStatus.FAILED,
    },
    IncidentStatus.ROLLING_BACK: {IncidentStatus.ROLLED_BACK, IncidentStatus.FAILED},
    IncidentStatus.ROLLED_BACK: {IncidentStatus.REPLANNING},
    IncidentStatus.FAILED: set(),
}


def make_incident(status: IncidentStatus = IncidentStatus.OPEN, replan_count: int = 0) -> Incident:
    return Incident(
        incident_id="inc_001",
        store_id="demo_store",
        goal_id="goal_001",
        signal_id="sig_123",
        signal_type="inventory_plan_at_risk",
        severity=Severity.HIGH,
        status=status,
        priority=IncidentPriority.IMMINENT_STOCKOUT_OR_HARMFUL_ACTION,
        deduplication_key="inventory_plan_at_risk:sku_shampoo_500",
        correlation_id="corr_003",
        root_trigger_id="evt_180",
        replan_count=replan_count,
        opened_at=datetime(2026, 8, 25, 14, 33, tzinfo=UTC),
    )


def test_edge_table_matches_prd_18():
    assert {status: set(targets) for status, targets in LEGAL_TRANSITIONS.items()} == EXPECTED_EDGES
    assert set(LEGAL_TRANSITIONS) == set(IncidentStatus)


@pytest.mark.parametrize("source", list(IncidentStatus))
@pytest.mark.parametrize("target", list(IncidentStatus))
def test_full_transition_matrix(source: IncidentStatus, target: IncidentStatus):
    incident = make_incident(status=source)
    if target in EXPECTED_EDGES[source]:
        assert incident.transition(target) == target
        assert incident.status == target
    else:
        with pytest.raises(IllegalTransitionError):
            incident.transition(target)
        assert incident.status == source


def test_happy_path_resolution():
    incident = make_incident()
    for target in ("PLANNING", "EXECUTING", "MONITORING", "RESOLVED"):
        incident.transition(target)
    assert incident.status == IncidentStatus.RESOLVED
    assert incident.is_terminal


def test_terminal_outcome_can_only_be_reopened_or_closed_by_a_merchant() -> None:
    incident = make_incident(status=IncidentStatus.NO_ACTION)
    assert incident.is_terminal

    assert incident.transition_merchant(IncidentStatus.PLANNING) is IncidentStatus.PLANNING
    incident.status = IncidentStatus.POLICY_BLOCKED
    assert (
        incident.transition_merchant(IncidentStatus.CLOSED_BY_MERCHANT)
        is IncidentStatus.CLOSED_BY_MERCHANT
    )
    assert incident.is_terminal


def test_transition_accepts_status_strings():
    incident = make_incident()
    assert incident.transition("PLANNING") == IncidentStatus.PLANNING


def test_unknown_status_string_rejected():
    incident = make_incident()
    with pytest.raises(IllegalTransitionError, match="Unknown incident status"):
        incident.transition("EXPLODED")


def test_replan_counter_increments_and_caps():
    incident = make_incident(status=IncidentStatus.MONITORING)
    incident.transition(IncidentStatus.REPLANNING)
    assert incident.replan_count == 1
    incident.transition(IncidentStatus.EXECUTING)
    incident.transition(IncidentStatus.MONITORING)
    incident.transition(IncidentStatus.REPLANNING)
    assert incident.replan_count == MAX_REPLANS
    incident.transition(IncidentStatus.EXECUTING)
    incident.transition(IncidentStatus.MONITORING)
    with pytest.raises(ReplanLimitExceededError):
        incident.transition(IncidentStatus.REPLANNING)
    assert incident.status == IncidentStatus.MONITORING
    assert incident.replan_count == MAX_REPLANS


def test_replan_count_bounds_at_construction():
    with pytest.raises(ValidationError):
        make_incident(replan_count=MAX_REPLANS + 1)


def test_harmful_path_rollback_then_replan():
    incident = make_incident(status=IncidentStatus.MONITORING)
    incident.transition(IncidentStatus.ROLLING_BACK)
    incident.transition(IncidentStatus.ROLLED_BACK)
    incident.transition(IncidentStatus.REPLANNING)
    assert incident.replan_count == 1
    assert incident.status == IncidentStatus.REPLANNING


def test_priority_serializes_as_int():
    incident = make_incident()
    dumped = incident.model_dump(mode="json")
    assert dumped["priority"] == 2
    assert dumped["status"] == "OPEN"
    assert dumped["locked_entity_ids"] == []


def test_priority_accepts_integer_rank():
    data = make_incident().model_dump()
    data["priority"] = 7
    assert Incident.model_validate(data).priority is IncidentPriority.PROACTIVE_OPPORTUNITY


def test_priority_out_of_range_rejected():
    incident = make_incident().model_dump()
    incident["priority"] = 8
    with pytest.raises(ValidationError):
        Incident.model_validate(incident)


def test_locked_entities_field():
    incident = make_incident()
    locked = incident.model_copy(update={"locked_entity_ids": ["sku_shampoo_500", "cmp_1"]})
    assert locked.model_dump(mode="json")["locked_entity_ids"] == ["sku_shampoo_500", "cmp_1"]
