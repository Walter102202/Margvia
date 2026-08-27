"""Goal cost aggregation (PRD 24.7): call -> run -> incident -> goal, no double counting."""

from decimal import Decimal

import pytest

from .conftest import STORE_ID, make_contract

GOAL_ID = "goal_cost_test"


def _model_call(
    call_id: str,
    *,
    run_id: str,
    incident_id: str | None,
    started_at: str,
    cost: str | None,
    prompt: int = 100,
    candidate: int = 50,
) -> dict:
    usage = None
    if cost is not None:
        usage = {
            "prompt_tokens": prompt,
            "candidate_tokens": candidate,
            "cached_content_tokens": 0,
            "tool_use_prompt_tokens": 0,
            "thought_tokens": 20,
            "total_tokens": prompt + candidate + 20,
        }
    return {
        "model_call_id": call_id,
        "workflow_run_id": run_id,
        "goal_id": GOAL_ID,
        "incident_id": incident_id,
        "agent_stage": "ActionPlanner",
        "model": "fake-gemini",
        "prompt_template_id": "action_planner",
        "prompt_template_version": "v1",
        "prompt_template_hash": "deadbeef",
        "started_at": started_at,
        "latency_ms": 120,
        "status": "SUCCESS",
        "usage": usage,
        "pricing_catalog_version": "pricing_v1" if cost is not None else None,
        "estimated_cost_usd": cost,
        "store_id": STORE_ID,
        "schema_version": 1,
    }


@pytest.fixture
async def cost_fixture(platform, client):
    response = await client.post("/v1/goals", json=make_contract())
    goal = response.json()
    # Re-key the goal under a fixed id for readable assertions.
    doc = await platform.store.get("goals", goal["goal_id"])
    doc["goal_id"] = GOAL_ID
    await platform.store.put("goals", GOAL_ID, doc)

    calls = [
        _model_call("llm_1", run_id="run_1", incident_id="inc_1",
                    started_at="2026-08-19T09:00:00+00:00", cost="0.001"),
        _model_call("llm_2", run_id="run_1", incident_id="inc_1",
                    started_at="2026-08-19T09:01:00+00:00", cost="0.002"),
        _model_call("llm_3", run_id="run_2", incident_id=None,
                    started_at="2026-08-20T09:00:00+00:00", cost="0.003"),
        _model_call("llm_4", run_id="run_2", incident_id=None,
                    started_at="2026-08-20T09:02:00+00:00", cost=None),  # USAGE_UNAVAILABLE
    ]
    for call in calls:
        await platform.store.put("model_calls", call["model_call_id"], call)
    # A call from another goal must never leak into this goal's ledger.
    other = _model_call("llm_other", run_id="run_x", incident_id=None,
                        started_at="2026-08-19T10:00:00+00:00", cost="9.999")
    other["goal_id"] = "goal_other"
    await platform.store.put("model_calls", "llm_other", other)

    for run_id, incident_id, trigger in (
        ("run_1", "inc_1", "signal"),
        ("run_2", None, "daily_review"),
    ):
        await platform.store.put(
            "agent_runs",
            run_id,
            {
                "workflow_run_id": run_id,
                "store_id": STORE_ID,
                "goal_id": GOAL_ID,
                "incident_id": incident_id,
                "trigger_type": trigger,
                "trigger_ref": "x",
                "started_at": "2026-08-19T09:00:00+00:00",
                "status": "COMPLETED",
            },
        )
    return platform


async def test_totals_across_levels(client, cost_fixture):
    response = await client.get(f"/v1/goals/{GOAL_ID}/costs")
    assert response.status_code == 200
    body = response.json()
    total = body["total"]
    assert total["model_call_count"] == 4
    assert total["agent_run_count"] == 2
    assert Decimal(total["estimated_cost_usd"]) == Decimal("0.006")
    assert total["tokens"]["prompt_tokens"] == 300  # three calls with usage
    assert total["tokens"]["thought_tokens"] == 60


async def test_by_day_partitions_the_total(client, cost_fixture):
    body = (await client.get(f"/v1/goals/{GOAL_ID}/costs")).json()
    days = {row["date"]: row for row in body["by_day"]}
    assert set(days) == {"2026-08-19", "2026-08-20"}
    assert days["2026-08-19"]["model_call_count"] == 2
    assert Decimal(days["2026-08-19"]["estimated_cost_usd"]) == Decimal("0.003")
    assert days["2026-08-20"]["model_call_count"] == 2
    assert Decimal(days["2026-08-20"]["estimated_cost_usd"]) == Decimal("0.003")
    # No double counting: day partition sums exactly to the total.
    assert sum(Decimal(row["estimated_cost_usd"]) for row in body["by_day"]) == Decimal(
        body["total"]["estimated_cost_usd"]
    )
    assert sum(row["model_call_count"] for row in body["by_day"]) == 4


async def test_by_run_and_by_incident_partition_the_total(client, cost_fixture):
    body = (await client.get(f"/v1/goals/{GOAL_ID}/costs")).json()

    runs = {row["workflow_run_id"]: row for row in body["by_run"]}
    assert set(runs) == {"run_1", "run_2"}
    assert runs["run_1"]["model_call_count"] == 2
    assert runs["run_1"]["incident_id"] == "inc_1"
    assert runs["run_1"]["status"] == "COMPLETED"
    assert Decimal(runs["run_1"]["estimated_cost_usd"]) == Decimal("0.003")
    assert sum(Decimal(row["estimated_cost_usd"]) for row in body["by_run"]) == Decimal(
        "0.006"
    )

    incidents = {row["incident_id"]: row for row in body["by_incident"]}
    assert set(incidents) == {"inc_1", None}
    assert incidents["inc_1"]["model_call_count"] == 2
    assert sum(Decimal(row["estimated_cost_usd"]) for row in body["by_incident"]) == Decimal(
        "0.006"
    )


async def test_by_stage_partitions_the_total(client, cost_fixture):
    """PRD 9.6 asks for model calls by agent stage; the bucket is a partition too."""
    body = (await client.get(f"/v1/goals/{GOAL_ID}/costs")).json()
    stages = {row["agent_stage"]: row for row in body["by_stage"]}
    assert set(stages) == {"ActionPlanner"}
    assert stages["ActionPlanner"]["model_call_count"] == 4
    assert stages["ActionPlanner"]["unpriced_call_count"] == 1
    assert Decimal(stages["ActionPlanner"]["estimated_cost_usd"]) == Decimal("0.006")


async def test_call_without_usage_counts_but_adds_no_cost(client, cost_fixture):
    body = (await client.get(f"/v1/goals/{GOAL_ID}/costs")).json()
    runs = {row["workflow_run_id"]: row for row in body["by_run"]}
    # run_2 has one costed call (0.003) and one USAGE_UNAVAILABLE call.
    assert runs["run_2"]["model_call_count"] == 2
    assert runs["run_2"]["unpriced_call_count"] == 1
    assert Decimal(runs["run_2"]["estimated_cost_usd"]) == Decimal("0.003")
    assert body["total"]["unpriced_call_count"] == 1


async def test_all_calls_unpriced_reports_null_never_a_silent_zero(client, platform):
    """A goal whose every call has no computable cost must expose null, not "$0"."""
    goal_id = (await client.post("/v1/goals", json=make_contract())).json()["goal_id"]
    for i in range(2):
        # NO_PRICING shape: usage metadata present, but the model has no catalog entry.
        call = _model_call(
            f"llm_np_{i}",
            run_id="run_np",
            incident_id=None,
            started_at=f"2026-08-19T09:0{i}:00+00:00",
            cost="0.001",  # only to get usage populated; overridden below
        )
        call["goal_id"] = goal_id
        call["model"] = "some-unknown-model"
        call["estimated_cost_usd"] = None
        call["pricing_catalog_version"] = None
        await platform.store.put("model_calls", call["model_call_id"], call)

    body = (await client.get(f"/v1/goals/{goal_id}/costs")).json()
    total = body["total"]
    assert total["model_call_count"] == 2
    assert total["unpriced_call_count"] == 2
    assert total["estimated_cost_usd"] is None
    runs = {row["workflow_run_id"]: row for row in body["by_run"]}
    assert runs["run_np"]["estimated_cost_usd"] is None


async def test_costs_unknown_goal_404(client):
    response = await client.get("/v1/goals/goal_missing/costs")
    assert response.status_code == 404
