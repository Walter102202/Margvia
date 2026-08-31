"""Schema-violation handling: one repair retry, then FAILED_SCHEMA, no tools (PRD 15.3)."""

import httpx
from fastapi import FastAPI
from margvia_platform.ports import Platform

from .conftest import AUTH, RecordingTaskQueue, signal_trigger_payload


async def test_single_invalid_output_is_repaired_once(
    client: httpx.AsyncClient, platform: Platform, agent_app: FastAPI
) -> None:
    agent_app.state.engine._settings.agent_orchestrator = "workflow"
    fake = agent_app.state.model
    fake.inject_invalid_json("ActionPlanner", times=1)

    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["status"] == "SUCCESS"
    assert summary["schema_repair_count"] == 1
    # director(1) + planner invalid(1) + planner repair(1) + auditor(1) = 4.
    calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert summary["model_call_count"] == len(calls) == 4
    statuses = sorted(
        call["status"] for call in calls if call["agent_stage"] == "ActionPlanner"
    )
    assert statuses == ["SCHEMA_INVALID", "SUCCESS"]
    # The repair request carried the repair header and the original context.
    planner_requests = [
        request for request in fake.seen_requests if request["stage"] == "ActionPlanner"
    ]
    assert [request["repair"] for request in planner_requests] == [False, True]
    assert planner_requests[0]["context"] == planner_requests[1]["context"]


async def test_second_schema_failure_marks_run_failed_schema_with_zero_tools(
    client: httpx.AsyncClient,
    platform: Platform,
    agent_app: FastAPI,
    task_queue: RecordingTaskQueue,
) -> None:
    agent_app.state.engine._settings.agent_orchestrator = "workflow"
    fake = agent_app.state.model
    fake.inject_invalid_json("ActionPlanner", times=2)

    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["status"] == "FAILED_SCHEMA"
    assert summary["schema_repair_count"] == 1
    assert summary["tool_call_count"] == 0
    assert summary["selected_plan_id"] is None
    assert summary["errors"], "the schema failure is recorded on the summary"

    # Structural: no tool was called, no action ledger entry, nothing scheduled.
    actions = await platform.store.query(
        "actions", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert actions == []
    assert task_queue.tasks == []
    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert plans == []

    # Both invalid planner responses were still recorded as model calls (PRD 24.5).
    calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    planner_calls = [call for call in calls if call["agent_stage"] == "ActionPlanner"]
    assert [call["status"] for call in planner_calls] == ["SCHEMA_INVALID", "SCHEMA_INVALID"]

    # The run summary was still finalized (PRD 15.5 structural guarantee).
    run_doc = await platform.store.get("agent_runs", summary["workflow_run_id"])
    assert run_doc is not None and run_doc["completed_at"] is not None


async def test_failed_schema_run_closes_incident_terminally(
    client: httpx.AsyncClient, platform: Platform, agent_app: FastAPI
) -> None:
    """PRD 15.3 + 18: a FAILED_SCHEMA run must not leave a zombie PLANNING incident."""
    agent_app.state.model.inject_invalid_json("CommerceDirector", times=2)
    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    summary = response.json()
    assert summary["status"] == "FAILED_SCHEMA"
    incident = await platform.store.get("incidents", "inc_conv00000001")
    assert incident is not None
    # The incident never reached EXECUTING/MONITORING and is terminal — no run
    # will ever advance it again, so PLANNING would be an eternal open incident.
    assert incident["status"] == "FAILED"
    assert summary["workflow_run_id"] in incident["workflow_run_ids"]


def test_schema_violation_error_message_names_the_culprit_field() -> None:
    from margvia_agents.graph import SchemaViolationError

    detail = (
        "1 validation error for PlanSet\nplans.0.steps.0.tool\n"
        "  Field required [type=missing, input_value={}, input_type=dict]"
    )
    exc = SchemaViolationError("ActionPlanner", detail)
    assert "ActionPlanner" in str(exc)
    assert "plans.0.steps.0.tool" in str(exc)
    # Catchers that read .detail still get the full, untrimmed pydantic error.
    assert exc.detail == detail
