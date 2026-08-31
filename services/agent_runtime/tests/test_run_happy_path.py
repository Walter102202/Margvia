"""Full bounded run over the seeded conversion-drop signal (PRD 9.2, 15.1, 27).

Drives the real agent_runtime app end-to-end with FakeGeminiLlm and the
in-process commerce stub, then asserts the section 27 traceability invariants:
model_call_count == persisted ModelCallSummaries, tool calls == ledger entries,
token totals and cost roll up exactly, plans persisted with sims + policy +
ranking, verification created and scheduled, incident transitioned.
"""

from decimal import Decimal

import httpx
import pytest
from margvia_platform.ports import Platform

from .conftest import (
    AUTH,
    GOAL_ID,
    INCIDENT_ID,
    SIGNAL_ID,
    RecordingTaskQueue,
    signal_trigger_payload,
)


@pytest.fixture
async def run_summary(client: httpx.AsyncClient) -> dict:
    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_run_completes_with_selected_plan(run_summary: dict) -> None:
    assert run_summary["status"] == "SUCCESS"
    assert run_summary["selected_plan_id"] is not None
    assert run_summary["completed_at"] is not None
    assert run_summary["trigger_type"] == "signal"
    assert run_summary["trigger_ref"] == SIGNAL_ID


async def test_agent_run_summary_is_persisted_and_finalized(
    run_summary: dict, platform: Platform
) -> None:
    doc = await platform.store.get("agent_runs", run_summary["workflow_run_id"])
    assert doc is not None
    assert doc["status"] == "SUCCESS"
    assert doc["completed_at"] is not None
    # workflow_run_id maps to the native ADK session id (PRD 15.1).
    assert doc["adk_session_id"] == run_summary["workflow_run_id"]


async def test_model_call_count_matches_persisted_summaries(
    run_summary: dict, platform: Platform
) -> None:
    calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", run_summary["workflow_run_id"])]
    )
    # CommerceDirector + ActionPlanner + RiskAuditor = 3 model calls, no more.
    assert run_summary["model_call_count"] == len(calls) == 3
    stages = {call["agent_stage"] for call in calls}
    assert stages == {"CommerceDirector", "ActionPlanner", "RiskAuditor"}


async def test_model_calls_carry_prd_24_5_fields(
    run_summary: dict, platform: Platform
) -> None:
    calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", run_summary["workflow_run_id"])]
    )
    for call in calls:
        assert call["model"] == "fake-gemini"
        assert call["model_version"] == "fake-gemini-001"
        assert call["prompt_template_id"]
        expected_version = {"ActionPlanner": "v9", "RiskAuditor": "v3"}.get(
            call["agent_stage"], "v1"
        )
        assert call["prompt_template_version"] == expected_version
        assert len(call["prompt_template_hash"]) == 64
        assert call["adk_session_id"] == run_summary["workflow_run_id"]
        assert call["adk_invocation_id"]
        assert call["adk_event_id"]
        assert call["status"] == "SUCCESS"
        assert call["usage"]["prompt_tokens"] > 0
        assert call["usage"]["total_tokens"] == (
            call["usage"]["prompt_tokens"]
            + call["usage"]["candidate_tokens"]
            + call["usage"]["thought_tokens"]
        )
        assert call["pricing_catalog_version"] == "pricing_v1"
        assert Decimal(call["estimated_cost_usd"]) > 0


async def test_token_totals_and_cost_roll_up_exactly(
    run_summary: dict, platform: Platform
) -> None:
    calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", run_summary["workflow_run_id"])]
    )
    for key in ("prompt_tokens", "candidate_tokens", "thought_tokens", "total_tokens"):
        assert run_summary["token_totals"][key] == sum(call["usage"][key] for call in calls)
    expected_cost = sum(Decimal(call["estimated_cost_usd"]) for call in calls)
    assert Decimal(run_summary["estimated_model_cost_usd"]) == expected_cost


async def test_tool_calls_match_action_ledger(
    run_summary: dict, platform: Platform
) -> None:
    actions = await platform.store.query(
        "actions", [("workflow_run_id", "==", run_summary["workflow_run_id"])]
    )
    assert run_summary["tool_call_count"] == len(actions) == 1
    action = actions[0]
    assert action["goal_id"] == GOAL_ID
    assert action["incident_id"] == INCIDENT_ID
    assert action["plan_id"] == run_summary["selected_plan_id"]
    assert action["status"] == "SUCCESS"


async def test_all_candidates_persisted_with_sim_policy_and_ranking(
    run_summary: dict, platform: Platform
) -> None:
    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", run_summary["workflow_run_id"])]
    )
    assert 2 <= len(plans) <= 4
    selected = [plan for plan in plans if plan["selected"]]
    assert len(selected) == 1
    assert selected[0]["plan_id"] == run_summary["selected_plan_id"]
    assert selected[0]["status"] == "EXECUTED"
    for plan in plans:
        assert plan["simulation"]["plan_id"] == plan["plan_id"]
        assert "allowed" in plan["policy"]
        assert plan["goal_id"] == GOAL_ID
    # A NO_ACTION candidate (zero steps) was proposed and persisted (PRD 15.2).
    assert any(len(plan["steps"]) == 0 for plan in plans)


async def test_incident_transitioned_to_monitoring(
    run_summary: dict, platform: Platform
) -> None:
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident is not None
    assert incident["status"] == "MONITORING"
    assert run_summary["workflow_run_id"] in incident["workflow_run_ids"]


async def test_verification_created_and_scheduled(
    run_summary: dict, platform: Platform, task_queue: RecordingTaskQueue
) -> None:
    verifications = await platform.store.query(
        "verifications", [("workflow_run_id", "==", run_summary["workflow_run_id"])]
    )
    assert len(verifications) == 1
    verification = verifications[0]
    assert verification["plan_id"] == run_summary["selected_plan_id"]
    assert verification["goal_id"] == GOAL_ID
    assert verification["incident_id"] == INCIDENT_ID
    assert verification["baseline_value"] == pytest.approx(0.03)
    assert verification["primary_metric"] == "conversion_rate"
    assert verification["action_ids"], "verification must link the executed actions"

    scheduled = [
        task for task in task_queue.tasks if task["queue"] == "verification-tasks"
    ]
    assert len(scheduled) == 1
    task = scheduled[0]
    assert task["target_url"].endswith(
        f"/internal/verifications/{verification['verification_run_id']}/run"
    )
    # Conversion fixes verify over a one-day window (traffic AFTER the fix).
    assert task["delay_seconds"] == pytest.approx(86_400.0)


async def test_storefront_actually_mutated_by_selected_plan(
    run_summary: dict, platform: Platform
) -> None:
    store_doc = await platform.store.get("stores", "demo_store")
    assert store_doc is not None
    # The reorder plan rotates the featured block that failed to convert
    # (``p_shampoo``, the seeded layout) out for the best-stocked products
    # shoppers have not just been shown — PRD 14.2 "remove an underperforming
    # featured offer". Deterministic, and a real change to the storefront.
    assert store_doc["storefront"]["featured_ids"] == ["p_soap", "p_conditioner"]


async def test_deterministic_stages_recorded_on_summary(run_summary: dict) -> None:
    visited = run_summary["agents_visited"]
    for stage in (
        "LoadContext",
        "CommerceDirector",
        "ActionPlanner",
        "DeterministicSimulation",
        "PolicyGate",
        "RiskAuditor",
        "PlanSelector",
        "ActionExecutor",
        "ScheduleVerification",
    ):
        assert stage in visited
    # The graph order is preserved for LLM + deterministic stages (PRD 15.1).
    assert visited.index("CommerceDirector") < visited.index("ActionPlanner")
    assert visited.index("PolicyGate") < visited.index("RiskAuditor")
    assert visited.index("RiskAuditor") < visited.index("PlanSelector")


async def test_schema_repair_count_zero_on_clean_run(run_summary: dict) -> None:
    assert run_summary["schema_repair_count"] == 0
    assert run_summary["errors"] == []
