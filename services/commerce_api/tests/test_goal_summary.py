"""End-of-horizon goal summary (PRD 9.6): a deterministic projection over persisted artifacts.

Every counter is derived from a minimal synthetic fixture so a reader can trace each
number in the summary back to one document. No LLM, no invented values (PRD 24.10).
"""

from decimal import Decimal

import pytest
from margvia_commerce.domain.goal_summary_service import (
    GOAL_SUMMARIES,
    build_goal_summary,
    materialize_goal_summary,
)

from .conftest import STORE_ID, make_contract

GOAL_ID = "goal_summary_test"
OTHER_GOAL = "goal_other"
HORIZON_START = "2026-08-19T00:00:00+00:00"
HORIZON_END = "2026-08-26T00:00:00+00:00"


def _snapshot(snapshot_id: str, *, as_of: str, state_version: int, revenue: float) -> dict:
    return {
        "snapshot_id": snapshot_id,
        "store_id": STORE_ID,
        "state_version": state_version,
        "as_of": as_of,
        "rolling_7d_net_revenue": revenue,
        "rolling_7d_cogs": revenue * 0.6,
        "rolling_7d_gross_margin_pct": 0.35,
        "projected_weekly_revenue": revenue + 100.0,
        "marketing_spend_total": 120.0,
        "sku_velocity": {
            "SKU-1": {"recent_daily_velocity": 4.0, "adjusted_daily_forecast": 4.0},
            "SKU-2": {"recent_daily_velocity": 0.5, "adjusted_daily_forecast": 0.5},
            "SKU-3": {"recent_daily_velocity": 1.0, "adjusted_daily_forecast": 1.0},
        },
        "stock": {
            "SKU-1": {"on_hand": 8, "reserved": 3, "available": 5, "safety_stock": 10},
            "SKU-2": {"on_hand": 90, "reserved": 0, "available": 90, "safety_stock": 15},
            "SKU-3": {"on_hand": 2, "reserved": 2, "available": 0, "safety_stock": 1},
        },
        "conversion": {"sessions": 200, "orders": 6},
        "checkout": {"started": 40, "completed": 30},
        "campaigns": {},
        "extras": {"projected_gross_margin_pct": 0.40},
        "schema_version": 1,
    }


def _detector_run(run_id: str, decision: str, *, goal_id: str = GOAL_ID) -> dict:
    return {
        "detector_run_id": run_id,
        "detector_name": "inventory_plan_at_risk",
        "store_id": STORE_ID,
        "goal_id": goal_id,
        "correlation_id": f"corr_{run_id}",
        "root_trigger_id": f"evt_{run_id}",
        "input_state_version": 1,
        "decision": decision,
        "reason_code": "THRESHOLD_EXCEEDED",
        "evaluated_at": "2026-08-20T10:00:00+00:00",
    }


def _event(event_id: str, occurred_at: str, *, source: str = "scenario") -> dict:
    return {
        "event_id": event_id,
        "event_type": "order.created",
        "store_id": STORE_ID,
        "occurred_at": occurred_at,
        "source": source,
        "correlation_id": f"corr_{event_id}",
        "root_trigger_id": event_id,
    }


def _model_call(call_id: str, *, run_id: str, stage: str, day: str, cost: str) -> dict:
    return {
        "model_call_id": call_id,
        "workflow_run_id": run_id,
        "goal_id": GOAL_ID,
        "incident_id": "inc_1",
        "agent_stage": stage,
        "model": "fake-gemini",
        "prompt_template_id": stage.lower(),
        "prompt_template_version": "v1",
        "prompt_template_hash": "deadbeef",
        "started_at": f"{day}T09:00:00+00:00",
        "latency_ms": 100,
        "status": "SUCCESS",
        "usage": {
            "prompt_tokens": 100,
            "candidate_tokens": 50,
            "cached_content_tokens": 0,
            "tool_use_prompt_tokens": 0,
            "thought_tokens": 20,
            "total_tokens": 170,
        },
        "pricing_catalog_version": "pricing_v1",
        "estimated_cost_usd": cost,
        "store_id": STORE_ID,
        "schema_version": 1,
    }


def _action(action_id: str, *, actor: str, tool: str, incident_id: str = "inc_1") -> dict:
    return {
        "action_id": action_id,
        "plan_id": "plan_1",
        "goal_id": GOAL_ID,
        "incident_id": incident_id,
        "workflow_run_id": "run_1",
        "correlation_id": "corr_1",
        "root_trigger_id": "evt_1",
        "actor": actor,
        "tool": tool,
        "parameters": {},
        "idempotency_key": f"idem_{action_id}",
        "status": "SUCCESS",
        "started_at": "2026-08-20T10:05:00+00:00",
        "store_id": STORE_ID,
    }


def _verification(verification_id: str, outcome: str | None, *, incident_id: str) -> dict:
    return {
        "verification_run_id": verification_id,
        "store_id": STORE_ID,
        "goal_id": GOAL_ID,
        "incident_id": incident_id,
        "correlation_id": "corr_1",
        "root_trigger_id": "evt_1",
        "primary_metric": "net_revenue",
        "expected_direction": "increase",
        "outcome": outcome,
    }


def _incident(incident_id: str, status: str, *, replan_count: int = 0, human=()) -> dict:
    return {
        "incident_id": incident_id,
        "store_id": STORE_ID,
        "goal_id": GOAL_ID,
        "signal_type": "inventory_plan_at_risk",
        "severity": "high",
        "status": status,
        "priority": 2,
        "deduplication_key": f"dedup_{incident_id}",
        "replan_count": replan_count,
        "human_interventions": list(human),
        "correlation_id": f"corr_{incident_id}",
        "root_trigger_id": f"evt_{incident_id}",
    }


@pytest.fixture
async def summary_fixture(platform):
    store = platform.store
    goal = make_contract(
        horizon={"start_at": HORIZON_START, "end_at": HORIZON_END, "timezone": "UTC"},
        status="active",
        version=2,
    )
    goal["goal_id"] = GOAL_ID
    goal["baseline_weekly_revenue"] = 1000.0
    # Marketing spend is projected from the campaign documents against the
    # baseline frozen at activation, never the snapshot's lifetime aggregate
    # (margvia_domain.marketing_ledger): $90 of the $120 predates the goal.
    goal["marketing_spend_baseline"] = {"cmp_hist": 90.0, "cmp_running": 0.0}
    await store.put("goals", GOAL_ID, goal)
    for campaign_id, status, spend in (
        ("cmp_hist", "ended", 90.0),
        ("cmp_running", "active", 30.0),
    ):
        await store.put(
            "campaigns",
            campaign_id,
            {
                "campaign_id": campaign_id,
                "store_id": STORE_ID,
                "name": f"Campaign {campaign_id}",
                "segment_id": "seg_all",
                "status": status,
                "budget": 200.0,
                "spend": spend,
            },
        )

    # Business clock: the weekly run is paused on day 4 of 7.
    await store.put(
        "scenario_runs",
        "scn_1",
        {
            "scenario_run_id": "scn_1",
            "scenario_id": "weekly_autopilot",
            "store_id": STORE_ID,
            "status": "paused",
            "virtual_start": HORIZON_START,
            "virtual_now": "2026-08-22T06:00:00+00:00",
            "total_virtual_days": 7,
            "time_scale": 1.0,
        },
    )

    # Snapshots: the closing one is the LAST whose as_of <= horizon.end_at —
    # never the pointer doc, which already reflects a post-horizon state.
    snapshots = [
        _snapshot("snap_1", as_of="2026-08-20T00:00:00Z", state_version=1, revenue=500.0),
        _snapshot("snap_2", as_of="2026-08-25T12:00:00Z", state_version=2, revenue=1200.0),
        _snapshot("snap_3", as_of="2026-08-27T00:00:00Z", state_version=3, revenue=9999.0),
    ]
    for snapshot in snapshots:
        await store.put("business_snapshots", snapshot["snapshot_id"], snapshot)
    await store.put("business_snapshots", f"current_{STORE_ID}", snapshots[-1])

    # The catalog the snapshot's stock map belongs to: the closing summary counts
    # products still on sale, the same rule the Console hero uses
    # (margvia_domain.tracked_products), so a store with stock but no catalog
    # would report nothing.
    for sku in ("SKU-1", "SKU-2", "SKU-3"):
        await store.put(
            "products",
            sku,
            {
                "product_id": sku,
                "sku": sku,
                "store_id": STORE_ID,
                "active": True,
                "schema_version": 1,
            },
        )

    for run_id, decision in (
        ("dr_1", "TRIGGERED"),
        ("dr_2", "TRIGGERED"),
        ("dr_3", "UPDATED_EXISTING_INCIDENT"),
        ("dr_4", "SUPPRESSED"),
        ("dr_5", "SUPPRESSED"),
        ("dr_6", "NO_MATERIAL_CHANGE"),
        ("dr_7", "NO_MATERIAL_CHANGE"),
        ("dr_8", "NO_MATERIAL_CHANGE"),
    ):
        await store.put("detector_runs", run_id, _detector_run(run_id, decision))
    await store.put(
        "detector_runs", "dr_other", _detector_run("dr_other", "TRIGGERED", goal_id=OTHER_GOAL)
    )

    for signal_id in ("sig_1", "sig_2", "sig_3"):
        await store.put(
            "signals",
            signal_id,
            {"signal_id": signal_id, "store_id": STORE_ID, "goal_id": GOAL_ID},
        )

    for plan_id, status in (
        ("plan_1", "EXECUTED"),
        ("plan_2", "EXECUTED"),
        ("plan_3", "NOT_SELECTED"),
        ("plan_4", "NOT_SELECTED"),
        ("plan_5", "NOT_SELECTED"),
        ("plan_6", "REJECTED_POLICY"),
        ("plan_7", "REJECTED_AUDIT"),
    ):
        await store.put(
            "plans",
            plan_id,
            {"plan_id": plan_id, "store_id": STORE_ID, "goal_id": GOAL_ID, "status": status},
        )

    for action in (
        _action("act_1", actor="agent", tool="update_product_price"),
        _action("act_2", actor="agent", tool="create_campaign", incident_id="inc_2"),
        _action("act_3", actor="verifier", tool="rollback_action"),
        _action("act_4", actor="merchant", tool="rollback_action", incident_id="inc_2"),
    ):
        await store.put("actions", action["action_id"], action)

    for verification in (
        _verification("ver_1", "SUCCESS", incident_id="inc_1"),
        _verification("ver_2", "HARMFUL", incident_id="inc_1"),
        _verification("ver_3", "INCONCLUSIVE", incident_id="inc_2"),
        _verification("ver_4", None, incident_id="inc_2"),
    ):
        await store.put("verifications", verification["verification_run_id"], verification)

    # inc_2's record is the SAME click as act_4 (POST /v1/actions/{id}/rollback
    # writes both); inc_3's record has no action twin and must count on its own.
    manual = {"type": "manual_rollback", "action_id": "act_4", "requested_by": "merchant"}
    note = {"type": "manual_pause", "requested_by": "merchant"}
    for incident in (
        _incident("inc_1", "RESOLVED", replan_count=1),
        _incident("inc_2", "RESOLVED", human=[manual]),
        _incident("inc_3", "POLICY_BLOCKED", human=[note]),
    ):
        await store.put("incidents", incident["incident_id"], incident)

    # Merchant messages (each one a person typing) and the goal amendment the
    # merchant confirmed from one of them; a declined amendment is not applied.
    for instruction_id, status, goal_id in (
        ("mi_1", "APPLIED", GOAL_ID),
        ("mi_2", "UNSUPPORTED", GOAL_ID),
        ("mi_other", "APPLIED", OTHER_GOAL),
    ):
        await store.put(
            "merchant_instructions",
            instruction_id,
            {
                "merchant_instruction_id": instruction_id,
                "store_id": STORE_ID,
                "goal_id": goal_id,
                "incident_id": "inc_3",
                "actor_type": "merchant",
                "status": status,
            },
        )
    for amendment_id, status in (("ga_1", "CONFIRMED"), ("ga_2", "DECLINED")):
        await store.put(
            "goal_amendments",
            amendment_id,
            {
                "goal_amendment_id": amendment_id,
                "store_id": STORE_ID,
                "goal_id": GOAL_ID,
                "incident_id": "inc_3",
                "merchant_instruction_id": "mi_1",
                "status": status,
            },
        )

    for request_id, status in (("ir_1", "OPEN"), ("ir_2", "ANSWERED")):
        await store.put(
            "intervention_requests",
            request_id,
            {
                "intervention_request_id": request_id,
                "store_id": STORE_ID,
                "goal_id": GOAL_ID,
                "incident_id": "inc_3",
                "reason": "POLICY_BLOCKED",
                "status": status,
            },
        )

    for run_id, calls, trigger in (
        ("run_1", 3, "signal"),
        ("run_2", 2, "daily_review"),
        ("run_3", 0, "verification"),
    ):
        await store.put(
            "agent_runs",
            run_id,
            {
                "workflow_run_id": run_id,
                "store_id": STORE_ID,
                "goal_id": GOAL_ID,
                "trigger_type": trigger,
                "trigger_ref": "x",
                "started_at": "2026-08-20T09:00:00+00:00",
                "status": "COMPLETED",
                "model_call_count": calls,
            },
        )

    for call in (
        _model_call("llm_1", run_id="run_1", stage="CommerceDirector", day="2026-08-20", cost="0.001"),
        _model_call("llm_2", run_id="run_1", stage="ActionPlanner", day="2026-08-20", cost="0.002"),
        _model_call("llm_3", run_id="run_1", stage="RiskAuditor", day="2026-08-20", cost="0.003"),
        _model_call("llm_4", run_id="run_2", stage="CommerceDirector", day="2026-08-21", cost="0.004"),
        _model_call("llm_5", run_id="run_2", stage="ActionPlanner", day="2026-08-21", cost="0.005"),
    ):
        await store.put("model_calls", call["model_call_id"], call)

    events = [_event(f"evt_{i}", f"2026-08-2{i % 5}T08:00:00+00:00") for i in range(10)]
    events.append(_event("evt_tool", "2026-08-21T09:00:00+00:00", source="tool_gateway"))
    events.append(_event("evt_before", "2026-08-18T23:59:59+00:00"))
    events.append(_event("evt_after", "2026-08-26T00:00:01+00:00"))
    for event in events:
        await store.put("events", event["event_id"], event)

    return goal


async def test_summary_counts_every_artifact_family(platform, summary_fixture):
    summary = await build_goal_summary(platform, GOAL_ID)

    assert summary["schema_version"] == 1
    assert summary["goal_id"] == GOAL_ID
    assert summary["goal_version"] == 2
    assert summary["goal_status"] == "active"
    assert summary["horizon"] == {"start_at": HORIZON_START, "end_at": HORIZON_END, "days": 7}
    assert summary["causation_ref"] == {"artifact_type": "goal", "artifact_id": GOAL_ID}

    counts = summary["counts"]
    assert counts["events"] == {"total": 11, "raw": 10, "tool_generated": 1}
    assert counts["detector_runs"] == {
        "total": 8,
        "material": 3,
        "suppressed": 2,
        "by_decision": {
            "TRIGGERED": 2,
            "UPDATED_EXISTING_INCIDENT": 1,
            "SUPPRESSED": 2,
            "NO_MATERIAL_CHANGE": 3,
        },
    }
    assert counts["signals"] == 3
    assert counts["incidents"] == {
        "total": 3,
        "replans": 1,
        "by_status": {"RESOLVED": 2, "POLICY_BLOCKED": 1},
    }
    assert counts["plans"] == {
        "proposed": 7,
        "executed": 2,
        # PRD 9.6 "maintained": a SUCCESS verification keeps the plan (PRD 9.5).
        "maintained": 1,
        "by_status": {
            "EXECUTED": 2,
            "NOT_SELECTED": 3,
            "REJECTED_POLICY": 1,
            "REJECTED_AUDIT": 1,
        },
    }
    assert counts["verifications"] == {
        "total": 4,
        "pending": 1,
        "by_outcome": {"SUCCESS": 1, "HARMFUL": 1, "INCONCLUSIVE": 1},
    }
    assert counts["rollbacks"] == {"total": 2, "by_actor": {"verifier": 1, "merchant": 1}}


async def test_financials_come_from_the_closing_snapshot(platform, summary_fixture):
    summary = await build_goal_summary(platform, GOAL_ID)
    financials = summary["financials"]

    # snap_2 is the last snapshot inside the horizon; snap_3 (and the pointer) are after it.
    assert financials["closing_snapshot_id"] == "snap_2"
    assert financials["closing_as_of"] == "2026-08-25T12:00:00+00:00"
    assert financials["revenue_realized"] == 1200.0
    assert financials["baseline_forecast"] == 1000.0
    assert financials["current_forecast"] == 1300.0
    assert financials["revenue_lift"] == 300.0
    assert financials["revenue_vs_baseline_pct"] == pytest.approx(0.2)
    assert financials["gross_margin_pct"] == 0.35
    assert financials["minimum_gross_margin_pct"] == 0.30
    assert financials["marketing_spend"] == 30.0
    assert financials["maximum_marketing_spend"] == 300.0
    assert financials["remaining_budget"] == 270.0
    stockout = financials["stockout"]
    assert stockout["stocked_out_skus"] == ["SKU-3"]
    assert stockout["stocked_out_count"] == 1
    assert stockout["at_risk_count"] == 2  # SKU-1 (below safety) + SKU-3 (0 available)
    assert financials["inventory_coverage_days_min"] == 0.0


async def test_closing_stockout_ignores_products_taken_off_sale(platform, summary_fixture):
    """The closing summary and the Console hero count the same M (PRD 9.6)."""
    store = platform.store
    product = await store.get("products", "SKU-1")
    await store.put("products", "SKU-1", {**product, "active": False})

    summary = await build_goal_summary(platform, GOAL_ID)
    stockout = summary["financials"]["stockout"]

    # SKU-1 was the below-safety one; off sale it can no longer cost a sale.
    assert stockout["at_risk_count"] == 1
    # ...but it is still out of stock, which is a fact about the shelf, not the listing.
    assert stockout["stocked_out_skus"] == ["SKU-3"]


async def test_partial_follows_the_business_clock(platform, summary_fixture):
    summary = await build_goal_summary(platform, GOAL_ID)
    assert summary["partial"] is True
    assert summary["day_index"] == 4
    assert summary["total_days"] == 7
    assert summary["computed_at"] == "2026-08-22T06:00:00+00:00"

    # The run finishes: business time reaches the end of the horizon.
    await platform.store.patch(
        "scenario_runs",
        "scn_1",
        {"status": "completed", "virtual_now": "2026-08-26T00:01:00+00:00"},
    )
    summary = await build_goal_summary(platform, GOAL_ID)
    assert summary["partial"] is False
    assert summary["day_index"] == 7
    assert summary["computed_at"] == "2026-08-26T00:01:00+00:00"


async def test_approvals_required_is_structural_and_review_requests_are_not(
    platform, summary_fixture
):
    autonomy = (await build_goal_summary(platform, GOAL_ID))["autonomy"]
    # Margvia never waits for approval to execute (PRD 9.1): 0 by construction …
    assert autonomy["approvals_required"] == 0
    # … while review requests opened by POLICY_BLOCKED incidents are real and counted.
    assert autonomy["review_requests_opened"] == {
        "total": 2,
        "by_status": {"OPEN": 1, "ANSWERED": 1},
    }
    # One merchant click is one intervention: act_4 and inc_2's manual_rollback
    # record are the same rollback, so they count once; inc_3's record has no
    # action twin and counts; every merchant message and confirmed amendment counts.
    assert autonomy["human_interventions"] == {
        "total": 5,
        "manual_actions": 1,
        "incident_records": 1,
        "merchant_instructions": {"total": 2, "by_status": {"APPLIED": 1, "UNSUPPORTED": 1}},
        "goal_amendments_confirmed": 1,
    }
    assert autonomy["actions_by_actor"] == {"agent": 2, "verifier": 1, "merchant": 1}


async def test_a_merchant_message_counts_even_without_an_executing_action(platform):
    """A merchant who answers a review request with a non-executing directive left
    no action and no incident record, yet intervened; the strip must not read
    "no human intervention" (PRD 7.10)."""
    store = platform.store
    goal = make_contract(
        horizon={"start_at": HORIZON_START, "end_at": HORIZON_END, "timezone": "UTC"},
        status="active",
    )
    goal["goal_id"] = GOAL_ID
    await store.put("goals", GOAL_ID, goal)
    await store.put(
        "intervention_requests",
        "ir_1",
        {"intervention_request_id": "ir_1", "store_id": STORE_ID, "goal_id": GOAL_ID,
         "incident_id": "inc_1", "reason": "POLICY_BLOCKED", "status": "ANSWERED"},
    )
    await store.put(
        "merchant_instructions",
        "mi_1",
        {"merchant_instruction_id": "mi_1", "store_id": STORE_ID, "goal_id": GOAL_ID,
         "incident_id": "inc_1", "actor_type": "merchant", "status": "UNSUPPORTED"},
    )

    autonomy = (await build_goal_summary(platform, GOAL_ID))["autonomy"]
    assert autonomy["review_requests_opened"]["by_status"] == {"ANSWERED": 1}
    assert autonomy["human_interventions"]["total"] == 1
    assert autonomy["human_interventions"]["manual_actions"] == 0


async def test_closing_snapshot_survives_a_long_in_horizon_history(platform, summary_fixture):
    """The closing-snapshot query is bounded (one doc per event on Firestore); the
    newest in-horizon snapshot must still win over any number of older ones."""
    for i in range(80):
        snapshot = _snapshot(
            f"snap_old_{i}", as_of=f"2026-08-19T{i % 24:02d}:{i % 60:02d}:00Z",
            state_version=0, revenue=1.0,
        )
        await platform.store.put("business_snapshots", snapshot["snapshot_id"], snapshot)
    financials = (await build_goal_summary(platform, GOAL_ID))["financials"]
    assert financials["closing_snapshot_id"] == "snap_2"


async def test_model_usage_versus_events(platform, summary_fixture):
    usage = (await build_goal_summary(platform, GOAL_ID))["model_usage"]
    assert usage["agent_run_count"] == 3
    assert usage["model_call_count"] == 5
    assert usage["event_count"] == 11
    assert usage["llm_runs_per_1000_events"] == pytest.approx(3 / 11 * 1000, abs=0.01)
    cost = usage["cost"]
    assert cost["total"]["model_call_count"] == 5
    assert Decimal(cost["total"]["estimated_cost_usd"]) == Decimal("0.015")
    assert {row["agent_stage"]: row["model_call_count"] for row in cost["by_stage"]} == {
        "ActionPlanner": 2,
        "CommerceDirector": 2,
        "RiskAuditor": 1,
    }
    assert {row["date"]: row["estimated_cost_usd"] for row in cost["by_day"]} == {
        "2026-08-20": "0.006",
        "2026-08-21": "0.009",
    }


async def test_missing_goal_yields_none(platform):
    assert await build_goal_summary(platform, "goal_missing") is None


async def test_materialize_persists_and_replaces(platform, summary_fixture):
    first = await materialize_goal_summary(platform, GOAL_ID)
    stored = await platform.store.get(GOAL_SUMMARIES, GOAL_ID)
    assert stored is not None
    assert stored["goal_id"] == GOAL_ID
    assert stored["_version"] == 1

    # Nothing changed: the recomputation is byte-identical and is NOT re-written
    # (the console polls this route; an unchanged projection must not churn the doc).
    second = await materialize_goal_summary(platform, GOAL_ID)
    stored = await platform.store.get(GOAL_SUMMARIES, GOAL_ID)
    assert stored["_version"] == 1
    assert second == first

    # Business time moved on: the projection differs and replaces the document.
    await platform.store.patch(
        "scenario_runs", "scn_1", {"virtual_now": "2026-08-23T06:00:00+00:00"}
    )
    third = await materialize_goal_summary(platform, GOAL_ID)
    stored = await platform.store.get(GOAL_SUMMARIES, GOAL_ID)
    assert stored["_version"] == 2
    assert third["day_index"] == 5
    assert {k: v for k, v in stored.items() if not k.startswith("_")} == third


async def test_summary_route(client, platform, summary_fixture):
    response = await client.get(f"/v1/goals/{GOAL_ID}/summary")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["partial"] is True
    assert payload["autonomy"]["approvals_required"] == 0
    assert await platform.store.get(GOAL_SUMMARIES, GOAL_ID) is not None

    missing = await client.get("/v1/goals/goal_missing/summary")
    assert missing.status_code == 404


async def test_marketing_spend_falls_back_to_lifetime_without_a_frozen_baseline(
    platform, summary_fixture
):
    """A goal activated before the freeze existed keeps the previous figure."""
    goal = await platform.store.get("goals", GOAL_ID)
    del goal["marketing_spend_baseline"]
    await platform.store.put("goals", GOAL_ID, goal)

    financials = (await build_goal_summary(platform, GOAL_ID))["financials"]

    assert financials["marketing_spend"] == 120.0
    assert financials["remaining_budget"] == 180.0
