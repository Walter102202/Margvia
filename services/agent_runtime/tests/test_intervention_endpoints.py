"""Asynchronous, causal compilation of durable merchant instructions."""

import pytest

from .conftest import AUTH
from .intervention_fixtures import seed_instruction_chain


async def test_compile_instruction_is_causal_idempotent_and_does_not_dispatch(
    client, platform
) -> None:
    instruction = await seed_instruction_chain(platform)
    path = (
        f"/internal/merchant-instructions/{instruction['merchant_instruction_id']}/compile"
    )
    task = {"expected_instruction_version": instruction["_version"], "attempt": 0}

    response = await client.post(path, json=task, headers=AUTH)

    assert response.status_code == 200, response.text
    compiled = response.json()
    assert compiled["status"] == "VALIDATED"
    assert compiled["compiled_goal_version"] == 1
    assert compiled["directive"] == {
        "kind": "EXECUTE_ACTION",
        "tool": "request_restock",
        "parameters": {"sku": "SKU-SHAMPOO", "units": 20, "lead_time_days": 2},
    }
    run = await platform.store.get("agent_runs", compiled["compile_workflow_run_id"])
    assert run["trigger_type"] == "merchant_instruction_compile"
    assert run["causation_ref"] == {
        "artifact_type": "merchant_instruction",
        "artifact_id": instruction["merchant_instruction_id"],
    }
    assert run["goal_version"] == 1
    assert run["tool_call_count"] == 0
    assert await platform.store.query("actions") == []
    dispatch_task = platform.tasks.tasks[0]
    assert dispatch_task["target_url"].endswith(
        f"/internal/merchant-instructions/{instruction['merchant_instruction_id']}/dispatch"
    )
    assert dispatch_task["payload"]["expected_instruction_version"] == compiled["_version"]

    duplicate = await client.post(path, json=task, headers=AUTH)
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True
    assert duplicate.json()["compile_workflow_run_id"] == compiled["compile_workflow_run_id"]
    assert len(await platform.store.query("agent_runs")) == 1


async def test_compile_retry_recovers_a_failed_dispatch_handoff(
    agent_app, platform, monkeypatch
) -> None:
    instruction = await seed_instruction_chain(platform)
    processor = agent_app.state.instruction_processor
    original_enqueue = platform.tasks.enqueue

    async def fail_enqueue(*_args, **_kwargs):
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(platform.tasks, "enqueue", fail_enqueue)
    with pytest.raises(RuntimeError, match="queue unavailable"):
        await processor.compile(instruction["merchant_instruction_id"], instruction["_version"], 0)

    monkeypatch.setattr(platform.tasks, "enqueue", original_enqueue)
    recovered = await processor.compile(
        instruction["merchant_instruction_id"], instruction["_version"], 0
    )

    assert recovered.instruction["status"] == "VALIDATED"
    assert recovered.duplicate is True
    assert len(platform.tasks.tasks) == 1
    assert len(await platform.store.query("agent_runs")) == 1
