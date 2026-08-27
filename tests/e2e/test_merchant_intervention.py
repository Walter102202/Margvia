"""One full-path regression for merchant recovery from a deliberate NO_ACTION."""

from __future__ import annotations

import httpx

from ._runner import drive_scenario

NO_ACTION_PLANNER_OUTPUT = {
    "plans": [
        {
            "key": "no-action",
            "hypothesis": "No action is clearly beneficial yet.",
            "steps": [],
            "verification": {
                "primary_metric": "stockout_probability",
                "expected_direction": "decrease",
                "success_threshold": 0.4,
                "window_type": "days",
                "window_value": 1,
            },
            "expected_effect": {},
        },
        {
            "key": "hold-and-observe",
            "hypothesis": "Hold and let the merchant choose the next move.",
            "steps": [],
            "verification": {
                "primary_metric": "stockout_probability",
                "expected_direction": "decrease",
                "success_threshold": 0.4,
                "window_type": "days",
                "window_value": 1,
            },
            "expected_effect": {},
        },
    ],
    "rationale": "The current options do not justify an autonomous action.",
}


async def test_hair_oil_no_action_can_be_resumed_by_merchant() -> None:
    outcome = await drive_scenario(
        "inventory_risk",
        queued_stage_outputs={"ActionPlanner": [NO_ACTION_PLANNER_OUTPUT]},
    )
    incident = outcome.expected_incident()
    incident_id = str(incident["incident_id"])
    current_incident = await outcome.store.get("incidents", incident_id)
    current_goal = await outcome.store.get("goals", outcome.goal_id)
    assert current_incident is not None and current_incident["status"] == "NO_ACTION"
    assert current_goal is not None

    async with httpx.AsyncClient(
        transport=outcome.transport,
        base_url=outcome.settings.commerce_api_url,
        timeout=60.0,
    ) as client:
        submitted = await client.post(
            f"/v1/incidents/{incident_id}/messages",
            json={
                "source_text": "Request 20 Hair Oil units with a two-day lead time.",
                "expected_incident_version": current_incident["_version"],
                "expected_goal_version": current_goal["version"],
                "idempotency_key": "e2e-hair-oil-restock",
                "channel": "console",
            },
        )
        assert submitted.status_code == 202, submitted.text
        instruction_id = str(submitted.json()["merchant_instruction_id"])

        await outcome.tasks.drain()

        thread_response = await client.get(f"/v1/incidents/{incident_id}/thread")
        assert thread_response.status_code == 200, thread_response.text
        trace_response = await client.get(f"/v1/incidents/{incident_id}/trace")
        assert trace_response.status_code == 200, trace_response.text

    applied = next(
        row
        for row in thread_response.json()["instructions"]
        if row["merchant_instruction_id"] == instruction_id
    )
    assert applied["status"] == "APPLIED"

    actions = await outcome.store.query(
        "actions", [("incident_id", "==", incident_id), ("tool", "==", "request_restock")]
    )
    assert len(actions) == 1
    action = actions[0]
    assert action["parameters"] == {
        "sku": "HAIR-OIL-100",
        "units": 20,
        "lead_time_days": 2.0,
    }
    assert action["causation_ref"]["artifact_type"] == "plan"

    verifications = await outcome.store.query(
        "verifications", [("incident_id", "==", incident_id)]
    )
    assert any(row.get("outcome") for row in verifications)
    stages = [entry["stage"] for entry in trace_response.json()["timeline"]]
    assert stages.index("merchant_instruction") < stages.index("tool_executed")
    assert stages.index("tool_executed") < stages.index("verification_result")
