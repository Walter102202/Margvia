"""Objective Compiler endpoint (PRD 10, WF3 addendum item 5)."""

import httpx
import pytest
from margvia_agents.graph import StageError
from margvia_domain import GoalContract, validate_contract
from margvia_platform.ports import Platform

from .conftest import AUTH

DEMO_SENTENCE = (
    "Maximize revenue this week while maintaining gross margin above 30%, "
    "spending no more than $300 on marketing, and avoiding stockouts."
)


async def test_demo_sentence_compiles_to_valid_draft(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/internal/compile",
        json={"source_text": DEMO_SENTENCE, "store_id": "demo_store"},
        headers=AUTH,
    )
    assert response.status_code == 200
    draft = response.json()
    assert "error" not in draft
    assert draft["status"] == "draft"
    assert draft["store_id"] == "demo_store"
    assert draft["source_text"] == DEMO_SENTENCE
    assert draft["objective"]["metric"] == "net_revenue"
    assert draft["hard_constraints"]["minimum_gross_margin_pct"] == 0.30
    assert draft["hard_constraints"]["maximum_marketing_spend"] == 300.0
    assert (
        draft["risk_constraints"]["maximum_stockout_probability_after_action"] == 0.10
    ), "avoiding stockouts caps the stockout risk constraint"
    # The returned draft passes the deterministic PRD 10.3 validator round-trip.
    contract = GoalContract.model_validate(draft)
    assert validate_contract(contract) == []
    assert "rollback_action" not in draft["allowed_actions"]


async def test_unsupported_objective_returns_unsupported_goal(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(
        "/internal/compile",
        json={"source_text": "Minimize customer churn next quarter", "store_id": "demo_store"},
        headers=AUTH,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["error"] == "UNSUPPORTED_GOAL"
    assert body["explanation"]


async def test_compile_records_model_call_and_run_summary(
    client: httpx.AsyncClient, platform: Platform, agent_app
) -> None:
    agent_app.state.engine._settings.agent_orchestrator = "workflow"
    await client.post(
        "/internal/compile",
        json={"source_text": DEMO_SENTENCE, "store_id": "demo_store"},
        headers=AUTH,
    )
    calls = await platform.store.query(
        "model_calls", [("agent_stage", "==", "ObjectiveCompiler")]
    )
    assert len(calls) == 1
    call = calls[0]
    assert call["prompt_template_id"] == "objective_compiler"
    run_doc = await platform.store.get("agent_runs", call["workflow_run_id"])
    assert run_doc is not None
    assert run_doc["status"] == "SUCCESS"
    assert run_doc["model_call_count"] == 1
    assert run_doc["adk_invocation_id"]


async def test_failed_workflow_compile_keeps_the_outer_adk_invocation_id(
    client: httpx.AsyncClient, platform: Platform, agent_app, monkeypatch
) -> None:
    """The run summary remains traceable when the nested compiler fails."""
    engine = agent_app.state.engine
    engine._settings.agent_orchestrator = "workflow"
    original_invoke = engine.stage_invoker.invoke

    async def fail_compiler(spec, *args, **kwargs):
        if spec.name == "ObjectiveCompiler":
            raise StageError("compiler transport failed")
        return await original_invoke(spec, *args, **kwargs)

    monkeypatch.setattr(engine.stage_invoker, "invoke", fail_compiler)

    with pytest.raises(StageError, match="compiler transport failed"):
        await client.post(
            "/internal/compile",
            json={"source_text": DEMO_SENTENCE, "store_id": "demo_store"},
            headers=AUTH,
        )

    runs = await platform.store.query("agent_runs")
    assert len(runs) == 1
    assert runs[0]["status"] == "FAILED"
    assert runs[0]["adk_invocation_id"]


async def test_compile_requires_source_text(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/internal/compile", json={"store_id": "demo_store"}, headers=AUTH
    )
    assert response.status_code == 422


async def test_compile_horizon_defaults_to_seven_days(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/internal/compile",
        json={"source_text": "Maximize revenue this week", "store_id": "demo_store"},
        headers=AUTH,
    )
    draft = response.json()
    assert "error" not in draft
    from datetime import datetime

    start = datetime.fromisoformat(draft["horizon"]["start_at"])
    end = datetime.fromisoformat(draft["horizon"]["end_at"])
    assert round((end - start).total_seconds() / 86_400) == 7


async def test_guided_compile_leads_an_incomplete_goal_to_a_valid_draft(
    client: httpx.AsyncClient,
) -> None:
    source_text = "Quiero vender más"
    messages = [{"role": "user", "content": source_text}]

    first_response = await client.post(
        "/internal/compile",
        json={
            "source_text": source_text,
            "store_id": "demo_store",
            "guided": True,
            "messages": messages,
        },
        headers=AUTH,
    )
    assert first_response.status_code == 200
    first = first_response.json()
    assert first["status"] == "clarifying"
    assert first["question"]["field"] == "horizon"
    assert first["assistant_message"]
    provisional = GoalContract.model_validate(first["draft"])
    assert validate_contract(provisional) == []
    first["draft"]["hard_constraints"]["minimum_gross_margin_pct"] = 0.40

    messages.extend(
        [
            {"role": "assistant", "content": first["assistant_message"]},
            {"role": "user", "content": "Durante 7 días"},
        ]
    )
    second_response = await client.post(
        "/internal/compile",
        json={
            "source_text": source_text,
            "store_id": "demo_store",
            "guided": True,
            "messages": messages,
            "draft": first["draft"],
            "edited_fields": ["hard_constraints.minimum_gross_margin_pct"],
        },
        headers=AUTH,
    )
    assert second_response.status_code == 200
    second = second_response.json()
    assert second["status"] == "clarifying"
    assert second["question"]["field"] == "guardrails"

    messages.extend(
        [
            {"role": "assistant", "content": second["assistant_message"]},
            {"role": "user", "content": "Usa los límites recomendados"},
        ]
    )
    final_response = await client.post(
        "/internal/compile",
        json={
            "source_text": source_text,
            "store_id": "demo_store",
            "guided": True,
            "messages": messages,
            "draft": second["draft"],
            "edited_fields": ["hard_constraints.minimum_gross_margin_pct"],
        },
        headers=AUTH,
    )
    assert final_response.status_code == 200
    final = final_response.json()
    assert final["status"] == "ready"
    assert final["question"] is None
    contract = GoalContract.model_validate(final["draft"])
    assert validate_contract(contract) == []
    assert contract.hard_constraints.minimum_gross_margin_pct == 0.40


async def test_compile_horizon_follows_the_business_clock(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    from datetime import UTC, datetime, timedelta

    virtual_now = datetime(2026, 8, 26, 9, 0, 0, tzinfo=UTC)
    await platform.store.put(
        "scenario_runs",
        "scn_clock",
        {
            "scenario_run_id": "scn_clock",
            "scenario_id": "weekly_autopilot",
            "store_id": "demo_store",
            "status": "paused",
            "time_scale": 20000,
            "virtual_start": (virtual_now - timedelta(days=4)).isoformat(),
            "virtual_now": virtual_now.isoformat(),
        },
    )

    response = await client.post(
        "/internal/compile",
        json={"source_text": DEMO_SENTENCE, "store_id": "demo_store"},
        headers=AUTH,
    )
    draft = response.json()
    assert "error" not in draft
    assert datetime.fromisoformat(draft["horizon"]["start_at"]) == virtual_now
    assert datetime.fromisoformat(draft["horizon"]["end_at"]) == virtual_now + timedelta(
        days=7
    )
