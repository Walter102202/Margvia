"""Asynchronous, causal compilation of durable merchant instructions."""

import asyncio

import pytest

from .conftest import AUTH
from .intervention_fixtures import seed_instruction_chain


async def test_compile_instruction_is_causal_idempotent_and_does_not_dispatch(
    client, platform, agent_app
) -> None:
    agent_app.state.engine._settings.agent_orchestrator = "workflow"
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
    assert run["adk_invocation_id"]
    original_invocation_id = run["adk_invocation_id"]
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
    unchanged_run = await platform.store.get(
        "agent_runs", compiled["compile_workflow_run_id"]
    )
    assert unchanged_run["adk_invocation_id"] == original_invocation_id


async def test_unexpected_workflow_compile_failure_keeps_outer_invocation_id(
    agent_app, platform, monkeypatch
) -> None:
    """An unexpected compiler crash still leaves the failed run traceable."""
    engine = agent_app.state.engine
    engine._settings.agent_orchestrator = "workflow"
    instruction = await seed_instruction_chain(platform)
    original_invoke = engine.stage_invoker.invoke

    async def crash_directive_compiler(spec, *args, **kwargs):
        if spec.name == "IncidentDirectiveCompiler":
            raise RuntimeError("directive compiler crashed")
        return await original_invoke(spec, *args, **kwargs)

    monkeypatch.setattr(engine.stage_invoker, "invoke", crash_directive_compiler)

    with pytest.raises(RuntimeError, match="directive compiler crashed"):
        await agent_app.state.instruction_processor.compile(
            instruction["merchant_instruction_id"], instruction["_version"], 0
        )

    runs = await platform.store.query("agent_runs")
    assert len(runs) == 1
    assert runs[0]["status"] == "FAILED"
    assert runs[0]["adk_invocation_id"]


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


async def test_a_redelivery_that_meets_a_live_claim_is_deferred_not_duplicated(
    client, agent_app, platform, monkeypatch
) -> None:
    # The lease exists for exactly this moment: Cloud Tasks redelivers while the
    # first delivery is still compiling. A terminal-state check alone would let
    # both through; the claim must answer the second one 503 so it comes back
    # later, and the model must run once.
    instruction = await seed_instruction_chain(platform)
    invoker = agent_app.state.instruction_processor._engine.stage_invoker
    original_invoke = invoker.invoke
    inside_model = asyncio.Event()
    release_model = asyncio.Event()

    async def held_invoke(*args, **kwargs):
        inside_model.set()
        await release_model.wait()
        return await original_invoke(*args, **kwargs)

    monkeypatch.setattr(invoker, "invoke", held_invoke)
    path = (
        f"/internal/merchant-instructions/{instruction['merchant_instruction_id']}/compile"
    )
    task = {"expected_instruction_version": instruction["_version"], "attempt": 0}

    winner = asyncio.create_task(client.post(path, json=task, headers=AUTH))
    await inside_model.wait()
    redelivery = await client.post(path, json=task, headers=AUTH)
    assert redelivery.status_code == 503, redelivery.text
    assert redelivery.json() == {"status": "IN_PROGRESS", "duplicate": True}

    release_model.set()
    first = await winner
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "VALIDATED"

    late = await client.post(path, json=task, headers=AUTH)
    assert late.status_code == 200
    assert late.json()["duplicate"] is True

    assert len(await platform.store.query("agent_runs")) == 1
    assert len(platform.tasks.tasks) == 1
