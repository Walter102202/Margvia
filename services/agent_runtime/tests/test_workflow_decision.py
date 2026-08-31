"""End-to-end behavior of the native bounded DecisionWorkflow."""

import httpx
from margvia_platform.ports import Platform

from .conftest import AUTH, INCIDENT_ID, signal_trigger_payload


async def test_workflow_orchestrator_runs_the_native_root_and_keeps_business_outcome(
    client: httpx.AsyncClient, agent_app, platform: Platform
):
    """Ignoring the orchestrator switch would keep the hand-written sequence
    and leave the root ADK invocation absent from the run audit."""
    agent_app.state.engine._settings.agent_orchestrator = "workflow"

    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )

    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["status"] == "SUCCESS"
    assert summary["selected_plan_id"]
    assert summary["adk_invocation_id"]
    assert summary["agents_visited"] == [
        "LoadContext",
        "CommerceDirector",
        "ActionPlanner",
        "DeterministicSimulation",
        "PolicyGate",
        "RiskAuditor",
        "PlanSelector",
        "ActionExecutor",
        "ScheduleVerification",
    ]
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident is not None
    assert incident["status"] == "MONITORING"


async def test_workflow_failed_execution_marks_the_persisted_incident_failed(
    client: httpx.AsyncClient, agent_app, platform: Platform
):
    """A reconstructed frame must carry EXECUTING into the failure terminal node."""
    agent_app.state.engine._settings.agent_orchestrator = "workflow"
    await platform.store.patch("products", "p_soap", {"active": False})

    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "FAILED_EXECUTION"
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident is not None
    assert incident["status"] == "FAILED"
