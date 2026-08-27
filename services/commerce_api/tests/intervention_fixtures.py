"""Production-shaped fixtures shared by merchant-intervention API tests."""

from datetime import UTC, datetime

from margvia_domain import Incident
from margvia_platform.ports import Platform

from .conftest import STORE_ID, make_contract


async def seed_goal_and_incident(
    platform: Platform, *, status: str = "NO_ACTION", store_id: str = STORE_ID
) -> dict:
    goal_id = "goal_intervention"
    goal = make_contract(
        goal_id=goal_id,
        store_id=store_id,
        status="active",
        version=1,
    )
    await platform.store.put("goals", goal_id, goal, expected_version=0)
    incident = Incident(
        incident_id="inc_intervention",
        store_id=store_id,
        goal_id=goal_id,
        goal_version=1,
        signal_id="sig_intervention",
        signal_type="inventory_plan_at_risk",
        severity="critical",
        status=status,
        priority=2,
        deduplication_key="inventory_plan_at_risk:HAIR-OIL-100",
        entity_ids=["HAIR-OIL-100"],
        correlation_id="corr_intervention",
        root_trigger_id="evt_intervention",
        opened_at=datetime.now(UTC),
    )
    await platform.store.put(
        "incidents",
        incident.incident_id,
        incident.model_dump(mode="json"),
        expected_version=0,
    )
    stored = await platform.store.get("incidents", incident.incident_id)
    assert stored is not None
    return stored
