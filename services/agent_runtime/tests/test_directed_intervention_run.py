"""Merchant selection bypasses ranking only; deterministic controls still win."""

from margvia_agents.runner import TriggerPayload
from margvia_domain import ExecuteActionDirective

from .conftest import (
    CORRELATION_ID,
    GOAL_ID,
    INCIDENT_ID,
    ROOT_TRIGGER_ID,
    SIGNAL_ID,
    STORE_ID,
)


async def seed_no_action_with_verification(platform) -> dict:
    goal = await platform.store.get("goals", GOAL_ID)
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert goal is not None and incident is not None
    await platform.store.patch(
        "goals",
        GOAL_ID,
        {"allowed_actions": [*goal["allowed_actions"], "request_restock"]},
        expected_version=int(goal["_version"]),
    )
    await platform.store.patch(
        "incidents",
        INCIDENT_ID,
        {"status": "NO_ACTION", "goal_version": 1},
        expected_version=int(incident["_version"]),
    )
    await platform.store.put(
        "plans",
        "plan_prior_ranked",
        {
            "plan_id": "plan_prior_ranked",
            "store_id": STORE_ID,
            "incident_id": INCIDENT_ID,
            "goal_id": GOAL_ID,
            "goal_version": 1,
            "created_at": platform.clock.now().isoformat(),
            "verification": {
                "primary_metric": "stockout_probability",
                "expected_direction": "decrease",
                "success_threshold": 0.40,
                "window_type": "hours",
                "window_value": 6,
            },
        },
    )
    current = await platform.store.get("incidents", INCIDENT_ID)
    assert current is not None
    return current


def trigger_for(instruction_id: str) -> TriggerPayload:
    return TriggerPayload(
        trigger_type="merchant_instruction",
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        signal_id=SIGNAL_ID,
        incident_id=INCIDENT_ID,
        correlation_id=CORRELATION_ID,
        root_trigger_id=ROOT_TRIGGER_ID,
        merchant_instruction_id=instruction_id,
        goal_version=1,
        causation_ref={"artifact_type": "merchant_instruction", "artifact_id": instruction_id},
    )


async def test_merchant_selected_restock_can_beat_ranking(agent_app, platform) -> None:
    await seed_no_action_with_verification(platform)

    summary = await agent_app.state.engine.run_directed(
        trigger_for("minst_directed_ok"),
        ExecuteActionDirective(
            tool="request_restock",
            parameters={"sku": "SKU-SHAMPOO", "units": 20, "lead_time_days": 2},
        ),
    )

    assert summary["status"] == "SUCCESS"
    plan = await platform.store.get("plans", summary["selected_plan_id"])
    assert plan["selection_basis"] == "merchant_instruction"
    assert plan["policy"]["allowed"] is True
    assert [step["tool"] for step in plan["steps"]] == ["request_restock"]
    actions = await platform.store.query("actions")
    assert [action["actor"] for action in actions] == ["merchant"]


async def test_merchant_selected_price_change_still_loses_to_policy(
    agent_app, platform
) -> None:
    await seed_no_action_with_verification(platform)

    summary = await agent_app.state.engine.run_directed(
        trigger_for("minst_directed_blocked"),
        ExecuteActionDirective(
            tool="update_product_price",
            parameters={"sku": "SKU-SHAMPOO", "new_price": 18.0},
        ),
    )

    assert summary["status"] == "REJECTED_POLICY"
    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert plans[0]["policy"]["reason_codes"] == ["PRICE_CHANGE_LIMIT"]
    assert await platform.store.query("actions") == []
