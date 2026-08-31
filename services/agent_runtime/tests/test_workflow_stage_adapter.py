"""Recorded LLM stage nodes preserve Margvia's fail-closed contract."""

import importlib

import pytest
from margvia_agents.agents import commerce_director
from margvia_agents.agents.schemas import Diagnosis
from margvia_agents.context import director_context, load_run_context
from margvia_agents.recorder import RunRecorder

from .conftest import GOAL_ID, INCIDENT_ID, SIGNAL_ID, STORE_ID


def stage_adapter_type():
    try:
        module = importlib.import_module("margvia_agents.workflows.stages")
    except ModuleNotFoundError:
        pytest.fail("recorded workflow stage adapter is not implemented")
    return module.RecordedStageAdapter


async def test_recorded_stage_adapter_repairs_once_and_records_both_calls(
    platform, agent_app
):
    """Replacing the adapter with ADK automatic retry would either exceed the
    repair budget or lose the invalid-but-billed response."""
    engine = agent_app.state.engine
    fake = agent_app.state.model
    fake.inject_invalid_json("CommerceDirector", times=1)
    context = await load_run_context(
        platform,
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        signal_id=SIGNAL_ID,
        incident_id=INCIDENT_ID,
    )
    recorder = RunRecorder(
        platform,
        workflow_run_id="run_workflowrepair1",
        trigger_type="signal",
        trigger_ref=SIGNAL_ID,
        store_id=STORE_ID,
        model_name=engine.model_name,
        goal_id=GOAL_ID,
        incident_id=INCIDENT_ID,
        adk_session_id="run_workflowrepair1",
    )

    output = await stage_adapter_type()(engine.stage_invoker).invoke(
        commerce_director.spec(),
        director_context(context, "signal"),
        recorder,
    )

    assert isinstance(output, Diagnosis)
    assert recorder.summary.schema_repair_count == 1
    calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", recorder.workflow_run_id)]
    )
    assert [call["status"] for call in calls] == ["SCHEMA_INVALID", "SUCCESS"]
    assert [request["repair"] for request in fake.seen_requests] == [False, True]
