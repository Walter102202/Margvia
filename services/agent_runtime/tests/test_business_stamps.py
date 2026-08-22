"""Merchant-facing agent artifacts carry business-time display stamps.

During a Scenario Lab run the decision trace (PRD 22.3) must live on the same
virtual timeline as the commerce facts it explains, so a decision made on
virtual day 5 reads as day 5 — not as "today". Only DISPLAY stamps move to
business time: the fields deterministic agent math reads (``started_at``,
``scheduled_for``, ``evaluated_at``) stay on the real clock (CLAUDE.md
determinism conventions). Without a scenario run the business clock IS the
real clock, so the GCP/evals paths are unchanged.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from margvia_platform.ports import Platform

from .conftest import AUTH, STORE_ID, signal_trigger_payload
from .test_verifier import (
    VER_ID,
    VER_INCIDENT,
    patch_conversion,
    run_verification,
    seed_monitoring_incident,
    seed_verification,
)

VIRTUAL_NOW = datetime(2026, 8, 26, 9, 0, 0, tzinfo=UTC)


async def freeze_business_clock(platform: Platform) -> None:
    """Paused scenario run: the business clock is frozen at VIRTUAL_NOW."""
    await platform.store.put(
        "scenario_runs",
        "scn_clock",
        {
            "scenario_run_id": "scn_clock",
            "scenario_id": "weekly_autopilot",
            "store_id": STORE_ID,
            "status": "paused",
            "time_scale": 20000,
            "total_virtual_days": 7,
            "virtual_start": (VIRTUAL_NOW - timedelta(days=4)).isoformat(),
            "virtual_now": VIRTUAL_NOW.isoformat(),
        },
    )


async def trigger_run(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_run_artifacts_carry_business_display_stamps(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await freeze_business_clock(platform)
    summary = await trigger_run(client)
    assert summary["status"] == "SUCCESS"
    run_id = summary["workflow_run_id"]

    run_doc = await platform.store.get("agent_runs", run_id)
    assert datetime.fromisoformat(run_doc["business_started_at"]) == VIRTUAL_NOW
    # The deterministic field underneath stays on the real clock.
    assert datetime.fromisoformat(run_doc["started_at"]) != VIRTUAL_NOW

    plans = await platform.store.query("plans", [("workflow_run_id", "==", run_id)])
    assert plans
    for plan in plans:
        assert datetime.fromisoformat(plan["business_created_at"]) == VIRTUAL_NOW

    actions = await platform.store.query("actions", [("workflow_run_id", "==", run_id)])
    assert actions
    for action in actions:
        assert datetime.fromisoformat(action["business_started_at"]) == VIRTUAL_NOW

    verifications = await platform.store.query(
        "verifications", [("workflow_run_id", "==", run_id)]
    )
    assert len(verifications) == 1
    verification = verifications[0]
    assert datetime.fromisoformat(verification["business_scheduled_for"]) == VIRTUAL_NOW
    assert datetime.fromisoformat(verification["scheduled_for"]) != VIRTUAL_NOW


async def test_verification_outcome_carries_business_display_stamps(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await freeze_business_clock(platform)
    await seed_monitoring_incident(platform)
    await seed_verification(platform)
    await patch_conversion(platform, 0.05)  # observed 0.05 >= threshold: SUCCESS

    result = await run_verification(client)
    assert result["outcome"] == "SUCCESS"

    doc = await platform.store.get("verifications", VER_ID)
    assert datetime.fromisoformat(doc["business_evaluated_at"]) == VIRTUAL_NOW
    assert datetime.fromisoformat(doc["evaluated_at"]) != VIRTUAL_NOW

    incident = await platform.store.get("incidents", VER_INCIDENT)
    assert incident["status"] == "RESOLVED"
    assert datetime.fromisoformat(incident["business_resolved_at"]) == VIRTUAL_NOW
    assert datetime.fromisoformat(incident["resolved_at"]) != VIRTUAL_NOW


async def test_without_a_scenario_run_business_stamps_track_the_real_clock(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    before = platform.clock.now()
    summary = await trigger_run(client)
    after = platform.clock.now()

    run_doc = await platform.store.get("agent_runs", summary["workflow_run_id"])
    stamped = datetime.fromisoformat(run_doc["business_started_at"])
    assert before <= stamped <= after
