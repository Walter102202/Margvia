"""Locked-entity ids are expanded with their catalog aliases (PRD 16.3 rule 8).

The gate matches step parameters against locked ids as plain strings, but an
inventory incident locks a SKU while the placement tools
(``set_featured_product``, ``reorder_storefront``) name product_ids. Without
the sku<->product_id expansion in ``load_run_context`` a strategic or review
run could stomp an active incident's remedy by featuring the locked product
under its other identifier.
"""

from margvia_agents.context import load_run_context
from margvia_platform.ports import Platform

from .conftest import GOAL_ID, INCIDENT_ID, SIGNAL_ID, STORE_ID


async def seed_lock_incident(platform: Platform, *entity_ids: str) -> None:
    """A higher-priority open incident whose locks the seeded run must honor."""
    await platform.store.put(
        "incidents",
        "inc_alias0000001",
        {
            "incident_id": "inc_alias0000001",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "signal_id": None,
            "signal_type": "inventory_plan_at_risk",
            "severity": "critical",
            "status": "EXECUTING",
            "priority": 1,
            "deduplication_key": "inventory_plan_at_risk:alias",
            "entity_ids": list(entity_ids),
            "locked_entity_ids": list(entity_ids),
            "replan_count": 0,
            "workflow_run_ids": [],
            "correlation_id": "corr_alias000001",
            "root_trigger_id": "evt_alias0000001",
            "evidence": {},
            "schema_version": 1,
        },
    )


async def test_locked_sku_also_locks_its_product_id(platform: Platform) -> None:
    await seed_lock_incident(platform, "SKU-SHAMPOO")
    ctx = await load_run_context(
        platform,
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        signal_id=SIGNAL_ID,
        incident_id=INCIDENT_ID,
    )
    assert {"SKU-SHAMPOO", "p_shampoo"} <= ctx.locked_entity_ids
    # Unrelated catalog entries stay unlocked.
    assert not {"SKU-SOAP", "p_soap"} & ctx.locked_entity_ids


async def test_locked_product_id_also_locks_its_sku(platform: Platform) -> None:
    await seed_lock_incident(platform, "p_conditioner")
    ctx = await load_run_context(
        platform,
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        signal_id=SIGNAL_ID,
        incident_id=INCIDENT_ID,
    )
    assert {"p_conditioner", "SKU-COND"} <= ctx.locked_entity_ids


async def test_strategic_run_without_incident_sees_expanded_locks(
    platform: Platform,
) -> None:
    """No own incident: every open incident's locks apply, aliases included."""
    await seed_lock_incident(platform, "SKU-SHAMPOO")
    ctx = await load_run_context(
        platform,
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        signal_id=None,
        incident_id=None,
    )
    assert {"SKU-SHAMPOO", "p_shampoo"} <= ctx.locked_entity_ids
