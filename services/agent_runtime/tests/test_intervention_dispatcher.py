"""Deterministic non-operational merchant directive dispatch."""

from .conftest import GOAL_ID, INCIDENT_ID, STORE_ID
from .intervention_fixtures import seed_validated_instruction


async def test_explanation_projects_persisted_policy_without_another_model_call(
    agent_app, platform
) -> None:
    instruction = await seed_validated_instruction(
        platform,
        {"kind": "REQUEST_EXPLANATION", "topic": "WHY_BLOCKED"},
        incident_status="POLICY_BLOCKED",
    )
    await platform.store.put(
        "plans",
        "plan_price_20pct",
        {
            "plan_id": "plan_price_20pct",
            "store_id": instruction["store_id"],
            "incident_id": instruction["incident_id"],
            "goal_version": 1,
            "created_at": platform.clock.now().isoformat(),
            "policy": {
                "allowed": False,
                "reason_codes": ["PRICE_CHANGE_LIMIT"],
                "evaluated_values": {
                    "maximum_price_change_pct_per_action": {
                        "limit": 0.08,
                        "observed": 0.20,
                    }
                },
            },
        },
    )
    before = len(await platform.store.query("model_calls"))

    result = await agent_app.state.instruction_processor.dispatch(
        instruction["merchant_instruction_id"], instruction["_version"], 0
    )

    after = len(await platform.store.query("model_calls"))
    assert result.instruction["status"] == "APPLIED"
    assert result.instruction["result_refs"]["explanation"] == {
        "copy_key": "policy_blocked",
        "reason_codes": ["PRICE_CHANGE_LIMIT"],
        "evaluated_values": {
            "maximum_price_change_pct_per_action": {"limit": 0.08, "observed": 0.20}
        },
        "plan_ids": ["plan_price_20pct"],
        "goal_version": 1,
        "topic": "WHY_BLOCKED",
    }
    assert after == before


async def test_accept_no_action_closes_truthfully_by_merchant(agent_app, platform) -> None:
    instruction = await seed_validated_instruction(
        platform,
        {"kind": "ACCEPT_AND_CLOSE", "disposition": "ACCEPT_NO_ACTION"},
        incident_status="NO_ACTION",
    )

    result = await agent_app.state.instruction_processor.dispatch(
        instruction["merchant_instruction_id"], instruction["_version"], 0
    )

    incident = await platform.store.get("incidents", instruction["incident_id"])
    assert result.instruction["status"] == "APPLIED"
    assert incident["status"] == "CLOSED_BY_MERCHANT"
    assert incident["merchant_disposition"] == "ACCEPT_NO_ACTION"


async def test_exact_action_dispatch_links_the_operational_run(agent_app, platform) -> None:
    goal = await platform.store.get("goals", GOAL_ID)
    assert goal is not None
    await platform.store.patch(
        "goals",
        GOAL_ID,
        {"allowed_actions": [*goal["allowed_actions"], "request_restock"]},
        expected_version=int(goal["_version"]),
    )
    instruction = await seed_validated_instruction(
        platform,
        {
            "kind": "EXECUTE_ACTION",
            "tool": "request_restock",
            "parameters": {"sku": "SKU-SHAMPOO", "units": 20, "lead_time_days": 2},
        },
        incident_status="NO_ACTION",
    )
    await platform.store.put(
        "plans",
        "plan_prior_verification",
        {
            "plan_id": "plan_prior_verification",
            "store_id": STORE_ID,
            "incident_id": INCIDENT_ID,
            "goal_id": GOAL_ID,
            "goal_version": 1,
            "verification": {
                "primary_metric": "stockout_probability",
                "expected_direction": "decrease",
                "success_threshold": 0.40,
                "window_type": "hours",
                "window_value": 6,
            },
        },
    )

    result = await agent_app.state.instruction_processor.dispatch(
        instruction["merchant_instruction_id"], instruction["_version"], 0
    )

    assert result.instruction["status"] == "APPLIED"
    run_id = result.instruction["operation_workflow_run_id"]
    run = await platform.store.get("agent_runs", run_id)
    assert run["causation_ref"]["artifact_id"] == instruction["merchant_instruction_id"]
    assert result.instruction["result_refs"]["selected_plan_id"]


async def test_request_replan_runs_once_with_structured_preferences(agent_app, platform) -> None:
    instruction = await seed_validated_instruction(
        platform,
        {
            "kind": "REQUEST_REPLAN",
            "scope": "CURRENT_INCIDENT_NEXT_RUN",
            "preferred_tools": ["set_featured_product"],
            "excluded_tools": ["update_product_price"],
        },
        incident_status="NO_ACTION",
    )
    await platform.store.put(
        "intervention_requests",
        "ireq_replan",
        {
            "intervention_request_id": "ireq_replan",
            "store_id": STORE_ID,
            "incident_id": INCIDENT_ID,
            "status": "OPEN",
        },
        expected_version=0,
    )
    await platform.store.patch(
        "merchant_instructions",
        instruction["merchant_instruction_id"],
        {"intervention_request_id": "ireq_replan"},
        expected_version=int(instruction["_version"]),
    )
    instruction = await platform.store.get(
        "merchant_instructions", instruction["merchant_instruction_id"]
    )

    result = await agent_app.state.instruction_processor.dispatch(
        instruction["merchant_instruction_id"], instruction["_version"], 0
    )

    assert result.instruction["operation_workflow_run_id"]
    run = await platform.store.get("agent_runs", result.instruction["operation_workflow_run_id"])
    assert run["causation_ref"] == {
        "artifact_type": "merchant_instruction",
        "artifact_id": instruction["merchant_instruction_id"],
    }
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident["replan_count"] == 1
    planner_request = next(
        item
        for item in agent_app.state.model.seen_requests
        if item["stage"] == "ActionPlanner"
    )
    assert planner_request["context"]["preferred_tools"] == ["set_featured_product"]
    assert planner_request["context"]["excluded_tools"] == ["update_product_price"]
    assert "source_text" not in planner_request["context"]
    request = await platform.store.get("intervention_requests", "ireq_replan")
    assert request["status"] == "ANSWERED"


async def test_goal_relaxation_stops_for_explicit_confirmation(agent_app, platform) -> None:
    instruction = await seed_validated_instruction(
        platform,
        {
            "kind": "AMEND_GOAL_CONTRACT",
            "change": {
                "type": "SET_CONSTRAINT_VALUE",
                "constraint_path": (
                    "risk_constraints.maximum_stockout_probability_after_action"
                ),
                "new_value": 0.40,
            },
        },
        incident_status="POLICY_BLOCKED",
    )
    parent = {key: value for key, value in instruction.items() if not key.startswith("_")}
    parent.update(
        {
            "merchant_instruction_id": "minst_rejected_parent",
            "parent_instruction_id": None,
            "idempotency_key": "rejected-parent",
            "payload_hash": "rejected-parent-hash",
            "status": "REJECTED_POLICY",
        }
    )
    await platform.store.put(
        "merchant_instructions", parent["merchant_instruction_id"], parent, expected_version=0
    )
    await platform.store.patch(
        "merchant_instructions",
        instruction["merchant_instruction_id"],
        {"parent_instruction_id": parent["merchant_instruction_id"]},
        expected_version=int(instruction["_version"]),
    )
    instruction = await platform.store.get(
        "merchant_instructions", instruction["merchant_instruction_id"]
    )
    goal_before = await platform.store.get("goals", GOAL_ID)

    result = await agent_app.state.instruction_processor.dispatch(
        instruction["merchant_instruction_id"], instruction["_version"], 0
    )

    goal_after = await platform.store.get("goals", GOAL_ID)
    assert result.instruction["status"] == "AWAITING_CONFIRMATION"
    amendment = await platform.store.get(
        "goal_amendments", result.instruction["result_refs"]["goal_amendment_id"]
    )
    assert amendment["horizon_preserved"] is True
    assert amendment["baseline_preserved"] is True
    assert amendment["effect"] == "RELAXATION"
    assert amendment["resume_instruction_id"] == parent["merchant_instruction_id"]
    assert goal_after["version"] == goal_before["version"]
    assert goal_after["risk_constraints"] == goal_before["risk_constraints"]
