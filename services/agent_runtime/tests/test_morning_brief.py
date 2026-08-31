"""MorningBriefWriter: the daily review's merchant-facing prose (design extension).

PRD 9.3 gates PLANNING; it does not gate the brief. These tests pin the three
things that separates the two: a TRIGGERED review plans AND briefs, a
SUPPRESSED review only briefs, and a brief that fails its schema costs the
merchant a paragraph — never the day's decision.
"""

from __future__ import annotations

import json

import httpx
from fastapi import FastAPI
from margvia_agents.graph import StageError
from margvia_agents.runner import morning_brief_id
from margvia_platform.ports import Platform

from .conftest import AUTH, GOAL_ID, STORE_ID, signal_trigger_payload

GATE_FACTS = {
    "elapsed_days": 2.0,
    "remaining_days": 5.0,
    "realized_revenue": 1200.0,
    "baseline_daily_revenue": 300.0,
    "target_pace": 600.0,
    "underperforming": False,
    "remaining_budget": 260.0,
    "revision_incident_ids": [],
    "opportunities": [],
    "open_incident_count": 1,
}


def review_trigger(*, decision: str = "TRIGGERED", day_index: int | None = 3) -> dict:
    return {
        "trigger_type": "daily_review",
        "store_id": STORE_ID,
        "goal_id": GOAL_ID,
        "gate_decision": decision,
        "gate_reason_code": "THRESHOLD_EXCEEDED" if decision == "TRIGGERED" else "BELOW_THRESHOLD",
        "gate": GATE_FACTS,
        "day_index": day_index,
        "root_trigger_id": f"evt_review{decision.lower()[:6]}",
    }


async def briefs(platform: Platform) -> list[dict]:
    docs = await platform.store.query("daily_briefs", [("goal_id", "==", GOAL_ID)])
    return sorted(docs, key=lambda doc: str(doc["business_date"]))


async def test_triggered_review_plans_and_writes_the_brief(
    client: httpx.AsyncClient, platform: Platform, agent_app
) -> None:
    agent_app.state.engine._settings.agent_orchestrator = "workflow"
    response = await client.post("/internal/agent-runs", json=review_trigger(), headers=AUTH)
    assert response.status_code == 200
    summary = response.json()
    assert "ActionPlanner" in summary["agents_visited"]
    assert "MorningBriefWriter" in summary["agents_visited"]

    written = await briefs(platform)
    assert len(written) == 1
    brief = written[0]
    assert brief["status"] == "SUCCESS"
    assert brief["goal_id"] == GOAL_ID
    assert brief["store_id"] == STORE_ID
    assert brief["day_index"] == 3
    assert brief["gate_decision"] == "TRIGGERED"
    assert brief["workflow_run_id"] == summary["workflow_run_id"]
    assert brief["adk_invocation_id"]
    assert brief["brief_id"] == morning_brief_id(GOAL_ID, brief["business_date"])
    assert 1 <= len(brief["headline"]) <= 120
    assert 2 <= len(brief["paragraphs"]) <= 4
    assert all(len(paragraph) <= 320 for paragraph in brief["paragraphs"])
    # Every model call is priced like any other, the brief's included (PRD 24.5).
    calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    brief_calls = [call for call in calls if call["agent_stage"] == "MorningBriefWriter"]
    assert len(brief_calls) == 1
    assert brief_calls[0]["model_call_id"] == brief["model_call_id"]
    assert brief_calls[0]["estimated_cost_usd"] is not None


async def test_suppressed_review_writes_the_brief_without_planning(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    response = await client.post(
        "/internal/agent-runs", json=review_trigger(decision="SUPPRESSED"), headers=AUTH
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["status"] == "NO_ACTION"
    # Not one planning stage ran: the §9.3 gate said there was nothing to plan.
    assert summary["agents_visited"] == ["LoadContext", "MorningBriefWriter"]
    assert summary["tool_call_count"] == 0
    assert summary["selected_plan_id"] is None
    assert await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    ) == []

    written = await briefs(platform)
    assert len(written) == 1
    assert written[0]["status"] == "SUCCESS"
    assert written[0]["gate_decision"] == "SUPPRESSED"
    assert written[0]["headline"]


async def test_failed_workflow_brief_keeps_its_outer_adk_invocation_id(
    client: httpx.AsyncClient, platform: Platform, agent_app, monkeypatch
) -> None:
    """A brief-stage failure retains the brief root rather than the decision root."""
    engine = agent_app.state.engine
    engine._settings.agent_orchestrator = "workflow"
    original_invoke = engine.stage_invoker.invoke

    async def fail_brief(spec, *args, **kwargs):
        if spec.name == "MorningBriefWriter":
            raise StageError("brief transport failed")
        return await original_invoke(spec, *args, **kwargs)

    monkeypatch.setattr(engine.stage_invoker, "invoke", fail_brief)
    response = await client.post(
        "/internal/agent-runs", json=review_trigger(decision="SUPPRESSED"), headers=AUTH
    )

    assert response.status_code == 200
    written = await briefs(platform)
    assert len(written) == 1
    assert written[0]["status"] == "FAILED"
    assert written[0]["adk_invocation_id"]
    run = await platform.store.get("agent_runs", response.json()["workflow_run_id"])
    assert run is not None
    assert run["adk_invocation_id"] != written[0]["adk_invocation_id"]


async def test_unexpected_workflow_brief_failure_persists_outer_invocation_id(
    client: httpx.AsyncClient, platform: Platform, agent_app, monkeypatch
) -> None:
    """An unexpected writer crash persists a failed, separately rooted brief."""
    engine = agent_app.state.engine
    engine._settings.agent_orchestrator = "workflow"
    original_invoke = engine.stage_invoker.invoke

    async def crash_brief(spec, *args, **kwargs):
        if spec.name == "MorningBriefWriter":
            raise RuntimeError("brief writer crashed")
        return await original_invoke(spec, *args, **kwargs)

    monkeypatch.setattr(engine.stage_invoker, "invoke", crash_brief)
    response = await client.post(
        "/internal/agent-runs",
        json=review_trigger(decision="SUPPRESSED"),
        headers=AUTH,
    )

    assert response.status_code == 200
    written = await briefs(platform)
    assert len(written) == 1
    assert written[0]["status"] == "FAILED"
    assert written[0]["adk_invocation_id"]
    run = await platform.store.get("agent_runs", response.json()["workflow_run_id"])
    assert run is not None
    assert run["adk_invocation_id"] != written[0]["adk_invocation_id"]


async def test_no_output_workflow_brief_persists_outer_invocation_id(
    client: httpx.AsyncClient, platform: Platform, agent_app, monkeypatch
) -> None:
    """A root that emits no output still leaves a traceable failed brief."""
    from margvia_agents.workflows import morning_brief as workflow_module

    agent_app.state.engine._settings.agent_orchestrator = "workflow"

    class NoOutputRunner:
        def __init__(self, *args, **kwargs) -> None:
            del args, kwargs

        async def run_async(self, *args, **kwargs):
            del args, kwargs
            if False:
                yield None

    monkeypatch.setattr(workflow_module, "Runner", NoOutputRunner)

    response = await client.post(
        "/internal/agent-runs",
        json=review_trigger(decision="SUPPRESSED"),
        headers=AUTH,
    )

    assert response.status_code == 200
    written = await briefs(platform)
    assert len(written) == 1
    assert written[0]["status"] == "FAILED"
    assert written[0]["adk_invocation_id"]


async def test_brief_is_idempotent_per_goal_and_business_date(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """A second review on the same business day reuses the brief — and is not billed."""
    first = await client.post("/internal/agent-runs", json=review_trigger(), headers=AUTH)
    assert first.status_code == 200
    second = await client.post(
        "/internal/agent-runs",
        json=review_trigger(decision="SUPPRESSED", day_index=4),
        headers=AUTH,
    )
    assert second.status_code == 200

    written = await briefs(platform)
    assert len(written) == 1
    assert written[0]["day_index"] == 3, "the first brief of the day stands"
    brief_calls = await platform.store.query(
        "model_calls", [("agent_stage", "==", "MorningBriefWriter")]
    )
    assert len(brief_calls) == 1


async def test_invented_mentions_fail_the_brief_not_the_decision(
    client: httpx.AsyncClient, platform: Platform, agent_app: FastAPI
) -> None:
    """A hallucinated entity id is a schema violation, repaired once, then dropped."""
    fake = agent_app.state.model
    hallucinated = json.dumps(
        {
            "headline": "Day 3: revenue is on pace.",
            "paragraphs": ["Everything is fine.", "Nothing to report."],
            "mentions": ["SKU-DOES-NOT-EXIST"],
        }
    )
    fake.inject_response_text("MorningBriefWriter", hallucinated)
    fake.inject_response_text("MorningBriefWriter", hallucinated)

    response = await client.post("/internal/agent-runs", json=review_trigger(), headers=AUTH)
    assert response.status_code == 200
    summary = response.json()
    # The decision is untouched: the brief is prose, it gates nothing.
    assert summary["status"] in ("SUCCESS", "NO_ACTION")
    assert summary["schema_repair_count"] == 1

    written = await briefs(platform)
    assert len(written) == 1
    assert written[0]["status"] == "FAILED_SCHEMA"
    assert written[0]["headline"] == ""
    assert written[0]["paragraphs"] == []
    statuses = [
        call["status"]
        for call in await platform.store.query(
            "model_calls", [("agent_stage", "==", "MorningBriefWriter")]
        )
    ]
    assert sorted(statuses) == ["SCHEMA_INVALID", "SCHEMA_INVALID"]


async def test_signal_runs_write_no_brief(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    assert response.status_code == 200
    assert await platform.store.query("daily_briefs") == []


# --- the business date is the review's own, never the clock at the end of the run ---------------


async def test_business_date_is_the_review_instant_not_the_wall_clock(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """The brief's identity is derived from ``occurred_at``, not from ``now()``.

    ``business_date`` is the document id AND the idempotency key. Reading it
    off the live interpolated clock at the END of the run makes it depend on
    how long the run took: at ``time_scale=300`` a thirty-second run has moved
    the business clock two and a half hours, so a slow day and the next fast
    one can collide on one document (CLAUDE.md determinism rule).
    """
    trigger = review_trigger()
    trigger["occurred_at"] = "2026-08-22T20:00:00+00:00"
    response = await client.post("/internal/agent-runs", json=trigger, headers=AUTH)
    assert response.status_code == 200

    written = await briefs(platform)
    assert len(written) == 1
    assert written[0]["business_date"] == "2026-08-22"
    assert written[0]["generated_business_at"] == "2026-08-22T20:00:00+00:00"
    assert written[0]["brief_id"] == morning_brief_id(GOAL_ID, "2026-08-22")


async def test_business_date_follows_the_run_day_boundary(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """A lab day starts at ``virtual_start``, so 01:30 still belongs to yesterday."""
    await platform.store.put(
        "scenario_runs",
        "srun_brief",
        {
            "scenario_run_id": "srun_brief",
            "scenario_id": "weekly_autopilot",
            "store_id": STORE_ID,
            "status": "running",
            "virtual_start": "2026-08-22T20:00:00+00:00",
            "virtual_now": "2026-08-24T20:00:00+00:00",
            "clock_anchor_at": "2026-08-24T20:00:00+00:00",
            "time_scale": 300.0,
            "total_virtual_days": 7,
        },
    )
    trigger = review_trigger(day_index=None)
    # Day 2's review, delivered 5h30 into the business day that began at 20:00.
    trigger["occurred_at"] = "2026-08-25T01:30:00+00:00"
    response = await client.post("/internal/agent-runs", json=trigger, headers=AUTH)
    assert response.status_code == 200

    written = await briefs(platform)
    assert len(written) == 1
    assert written[0]["business_date"] == "2026-08-24"
    # The trigger carried no virtual_day: the fallback counts business days,
    # so it agrees with the business date instead of being one day ahead.
    assert written[0]["day_index"] == 2


# ---------------------------------------------------------- the brief's facts


async def _brief_context(platform: Platform) -> dict:
    """The stage context the writer is actually handed for a day-3 review."""
    from margvia_agents.context import load_run_context, morning_brief_context

    ctx = await load_run_context(
        platform, store_id=STORE_ID, goal_id=GOAL_ID, signal_id=None, incident_id=None
    )
    return morning_brief_context(
        ctx,
        business_date="2026-08-22",
        day_index=3,
        gate_decision="TRIGGERED",
        gate=dict(GATE_FACTS),
    )


async def test_the_brief_is_told_the_goals_spend_never_the_stores_lifetime(
    platform: Platform,
) -> None:
    """The seed campaign spent $40 before the goal existed and $60 since.

    The brief writes the merchant's own sentence about the budget, so handing
    it ``snapshot.marketing_spend_total`` would put "$100 of your $300 is gone"
    in prose beside a Console card reading "$60.00 used so far".
    """
    goal = await platform.store.get("goals", GOAL_ID)
    assert goal is not None
    goal["marketing_spend_baseline"] = {"cmp_loyal": 40.0}
    await platform.store.put("goals", GOAL_ID, goal)
    campaign = await platform.store.get("campaigns", "cmp_loyal")
    assert campaign is not None
    campaign["spend"] = 100.0
    await platform.store.put("campaigns", "cmp_loyal", campaign)

    context = await _brief_context(platform)

    assert context["budget"] == {
        "maximum_marketing_spend": 300.0,
        "spent_since_activation": 60.0,
        "remaining": 240.0,
    }
    # The lifetime aggregate is not merely unused: it must not be in the block
    # at all, or a real model will quote it.
    assert "marketing_spend_total" not in context["snapshot"]
    assert json.dumps(context).count("marketing_spend_total") == 0


async def test_the_brief_counts_changes_the_way_the_console_counts_them(
    platform: Platform,
) -> None:
    """One executed plan is one change, however many tools it ran."""
    for action_id, plan_id, tool, at in (
        ("act_1", "plan_a", "update_product_price", "2026-08-21T09:00:00+00:00"),
        ("act_2", "plan_a", "set_featured_product", "2026-08-21T09:00:10+00:00"),
        ("act_3", "plan_b", "update_product_price", "2026-08-22T09:00:00+00:00"),
    ):
        await platform.store.put(
            "actions",
            action_id,
            {
                "action_id": action_id,
                "plan_id": plan_id,
                "store_id": STORE_ID,
                "goal_id": GOAL_ID,
                "workflow_run_id": f"run_{plan_id}",
                "tool": tool,
                "parameters": {"sku": "SKU-A"},
                "status": "SUCCESS",
                "started_at": at,
                "business_started_at": at,
            },
        )

    context = await _brief_context(platform)

    assert context["changes_made"]["count"] == 2
    assert context["changes_made"]["latest"]["decision_id"] == "run_plan_b"
    assert context["changes_made"]["latest"]["entity_ids"] == ["SKU-A"]


async def test_no_change_yet_is_a_zero_the_writer_can_state(platform: Platform) -> None:
    context = await _brief_context(platform)

    assert context["changes_made"] == {"count": 0, "latest": None}
