"""NO_ACTION paths and the structural policy-gate-before-auditor guarantee (PRD 16.3)."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from margvia_agents.runner import _every_action_plan_was_removed
from margvia_domain import CandidatePlan, PlanStep, PolicyResult, VerificationPolicy
from margvia_platform.ports import Platform

from .conftest import (
    AUTH,
    GOAL_ID,
    STORE_ID,
    RecordingTaskQueue,
    iso,
    now,
    signal_trigger_payload,
)


async def _make_snapshot_healthy(platform: Platform) -> None:
    await platform.store.patch(
        "business_snapshots",
        f"current_{STORE_ID}",
        {
            "conversion": {
                "sessions": 400,
                "orders": 20,
                "conversion_rate": 0.05,
                "baseline_conversion_rate": 0.045,
            }
        },
    )


async def test_daily_review_no_action_path(
    client: httpx.AsyncClient, platform: Platform, task_queue: RecordingTaskQueue
) -> None:
    """Healthy trajectory -> planner proposes only zero-step plans -> NO_ACTION."""
    await _make_snapshot_healthy(platform)
    response = await client.post(
        "/internal/agent-runs",
        json={"trigger_type": "daily_review", "store_id": STORE_ID, "goal_id": GOAL_ID},
        headers=AUTH,
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["status"] == "NO_ACTION"
    assert summary["selected_plan_id"] is None
    assert summary["tool_call_count"] == 0
    # No verification is scheduled for NO_ACTION.
    assert all(task["queue"] != "verification-tasks" for task in task_queue.tasks)
    # No action-ledger entries were produced.
    actions = await platform.store.query(
        "actions", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert actions == []
    # The NO_ACTION decision is still fully persisted: candidates + ranking.
    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert len(plans) >= 2
    assert all(not plan["selected"] for plan in plans)


async def _seed_margin_signal(platform: Platform, *, locked_sku: str | None) -> str:
    """Seed a margin_floor signal + incident; optionally a higher-priority lock."""
    signal_id = "sig_margin000001"
    incident_id = "inc_margin000001"
    await platform.store.put(
        "signals",
        signal_id,
        {
            "signal_id": signal_id,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "type": "margin_floor_at_risk",
            "severity": "high",
            "entity_ids": ["p_conditioner"],
            "detected_at": iso(now()),
            "detector_run_id": "detector_margin1",
            "correlation_id": "corr_margin00001",
            "root_trigger_id": "evt_margin000001",
            "input_state_version": 12,
            "evidence": {"projected_margin": 0.29, "minimum": 0.30},
            "goal_impact": {"constraint_at_risk": True},
            "goal_relevance": {
                "relationship": "direct",
                "objective_or_constraint": "hard_constraints.minimum_gross_margin_pct",
                "explanation": "Projected gross margin is below the goal's minimum.",
                "estimated_goal_impact": None,
                "impact_calculation": {"constraint_at_risk": True},
                "action_authorized": True,
            },
            "eligible_actions": ["update_product_discount", "update_product_price"],
            "materiality_score": 0.9,
            "deduplication_key": "margin_floor_at_risk:demo_store",
            "verification_policy": {"window_type": "hours", "window_value": 6},
            "incident_id": incident_id,
            "schema_version": 1,
        },
    )
    await platform.store.put(
        "incidents",
        incident_id,
        {
            "incident_id": incident_id,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "signal_id": signal_id,
            "signal_type": "margin_floor_at_risk",
            "severity": "high",
            "status": "OPEN",
            "priority": 3,
            "deduplication_key": "margin_floor_at_risk:demo_store",
            "entity_ids": ["p_conditioner"],
            "locked_entity_ids": [],
            "replan_count": 0,
            "workflow_run_ids": [],
            "correlation_id": "corr_margin00001",
            "root_trigger_id": "evt_margin000001",
            "evidence": {},
            "opened_at": iso(now()),
            "schema_version": 1,
        },
    )
    if locked_sku is not None:
        await platform.store.put(
            "incidents",
            "inc_lock00000001",
            {
                "incident_id": "inc_lock00000001",
                "store_id": STORE_ID,
                "goal_id": GOAL_ID,
                "signal_id": None,
                "signal_type": "inventory_plan_at_risk",
                "severity": "critical",
                "status": "EXECUTING",
                "priority": 2,
                "deduplication_key": "inventory_plan_at_risk:lock",
                "entity_ids": [locked_sku],
                "locked_entity_ids": [locked_sku],
                "replan_count": 0,
                "workflow_run_ids": [],
                "correlation_id": "corr_lock0000001",
                "root_trigger_id": "evt_lock00000001",
                "evidence": {},
                "opened_at": iso(now()),
                "schema_version": 1,
            },
        )
    return signal_id


def _trigger(signal_id: str, incident_id: str) -> dict[str, Any]:
    payload = signal_trigger_payload()
    payload.update(
        {
            "signal_id": signal_id,
            "incident_id": incident_id,
            "correlation_id": "corr_margin00001",
            "root_trigger_id": "evt_margin000001",
        }
    )
    return payload


async def test_policy_blocked_plans_never_reach_the_auditor(
    client: httpx.AsyncClient, platform: Platform, agent_app: FastAPI
) -> None:
    """Structural PRD 16.3/15.2 rule: the auditor sees only gate-passing plans."""
    signal_id = await _seed_margin_signal(platform, locked_sku="SKU-COND")
    response = await client.post(
        "/internal/agent-runs", json=_trigger(signal_id, "inc_margin000001"), headers=AUTH
    )
    assert response.status_code == 200
    summary = response.json()

    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    rejected = [plan for plan in plans if plan["status"] == "REJECTED_POLICY"]
    assert rejected, "the cut-discount plan touching the locked SKU must be gate-rejected"
    locked_plan = next(
        plan
        for plan in rejected
        if any(step["tool"] == "update_product_discount" for step in plan["steps"])
    )
    assert "RESOURCE_LOCKED" in locked_plan["policy"]["reason_codes"]
    assert locked_plan["policy"]["evaluated_values"]["RESOURCE_LOCKED"]["observed"] == [
        "SKU-COND"
    ]

    # The fake model records every request: the auditor's input set must not
    # contain the rejected plan (it cannot resurrect failures — structural).
    fake = agent_app.state.model
    auditor_requests = [
        request for request in fake.seen_requests if request["stage"] == "RiskAuditor"
    ]
    assert auditor_requests, "the auditor ran over the surviving plans"
    audited_ids = {
        plan["plan_id"] for plan in auditor_requests[-1]["context"]["plans"]
    }
    assert locked_plan["plan_id"] not in audited_ids
    assert audited_ids, "passing plans were audited"
    for plan_id in audited_ids:
        plan = next(item for item in plans if item["plan_id"] == plan_id)
        assert plan["policy"]["allowed"] is True


async def test_all_candidates_blocked_marks_incident_policy_blocked(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """Raise the confidence floor -> every action plan fails the gate -> NO_ACTION."""
    signal_id = await _seed_margin_signal(platform, locked_sku=None)
    goal = await platform.store.get("goals", GOAL_ID)
    assert goal is not None
    risk = dict(goal["risk_constraints"])
    risk["minimum_plan_confidence"] = 0.80  # pricing family confidence is 0.75
    await platform.store.patch("goals", GOAL_ID, {"risk_constraints": risk})

    response = await client.post(
        "/internal/agent-runs", json=_trigger(signal_id, "inc_margin000001"), headers=AUTH
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["status"] == "NO_ACTION"
    assert summary["tool_call_count"] == 0

    incident = await platform.store.get("incidents", "inc_margin000001")
    assert incident is not None
    assert incident["status"] == "POLICY_BLOCKED"

    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    action_plans = [plan for plan in plans if plan["steps"]]
    assert action_plans
    for plan in action_plans:
        assert plan["status"] == "REJECTED_POLICY"
        assert "CONFIDENCE_BELOW_MINIMUM" in plan["policy"]["reason_codes"]
        evaluated = plan["policy"]["evaluated_values"]["CONFIDENCE_BELOW_MINIMUM"]
        assert "rule" in evaluated and "limit" in evaluated and "observed" in evaluated
        assert evaluated["limit"] == 0.80
    # A NO_ACTION candidate passes the gate but scores 0 -> never selected (PRD 16.4).
    zero_step = [plan for plan in plans if not plan["steps"]]
    assert zero_step and all(plan["policy"]["allowed"] for plan in zero_step)
    requests = await platform.store.query(
        "intervention_requests", [("incident_id", "==", "inc_margin000001")]
    )
    assert len(requests) == 1
    assert requests[0]["status"] == "OPEN"
    assert requests[0]["reason"] == "POLICY_BLOCKED"


async def test_deliberate_no_action_is_not_labeled_policy_blocked(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """Nothing was forbidden — the agent simply judged no action worth taking.

    The merchant's lever differs from a real gate rejection ("loosen your
    constraints" vs. "accept this, or disagree with it"), so the two outcomes
    must not share a terminal status.
    """
    signal_id = await _seed_margin_signal(platform, locked_sku=None)
    # The signal's eligible actions include no margin corrective the planner
    # would propose, so it returns only zero-step candidates: nothing to block.
    await platform.store.patch("signals", signal_id, {"eligible_actions": ["request_restock"]})

    response = await client.post(
        "/internal/agent-runs", json=_trigger(signal_id, "inc_margin000001"), headers=AUTH
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["status"] == "NO_ACTION"
    assert summary["selected_plan_id"] is None
    assert summary["tool_call_count"] == 0

    incident = await platform.store.get("incidents", "inc_margin000001")
    assert incident is not None
    assert incident["status"] == "NO_ACTION"

    # The distinguishing evidence: the gate rejected nothing.
    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert plans
    assert all(plan["policy"]["allowed"] for plan in plans)
    assert all(plan["policy"]["reason_codes"] == [] for plan in plans)
    assert await platform.store.query(
        "intervention_requests", [("incident_id", "==", "inc_margin000001")]
    ) == []


def _plan(plan_id: str, *, steps: int) -> CandidatePlan:
    return CandidatePlan(
        plan_id=plan_id,
        incident_id="inc_margin000001",
        hypothesis="test candidate",
        steps=[
            PlanStep(step=index + 1, tool="update_product_price", parameters={})
            for index in range(steps)
        ],
        verification=VerificationPolicy(
            primary_metric="gross_margin_pct",
            expected_direction="increase",
            success_threshold=0.30,
            window_type="hours",
            window_value=6,
        ),
    )


@pytest.mark.parametrize(
    ("candidates", "allowed", "audit_blocked", "expected"),
    [
        # Only the planner's own zero-step candidate: nothing was ever blocked.
        pytest.param(["hold"], {"hold"}, set(), False, id="no-action-plan-proposed"),
        # Action plans existed and survived; ranking scored none above zero.
        pytest.param(
            ["hold", "act"], {"hold", "act"}, set(), False, id="permitted-but-not-worth-taking"
        ),
        # One of two action plans survived: still a judgement, not a block.
        pytest.param(
            ["act_a", "act_b"], {"act_b"}, set(), False, id="partially-rejected"
        ),
        # Every action plan rejected by the gate — a genuine block.
        pytest.param(["hold", "act"], {"hold"}, set(), True, id="gate-rejected-all"),
        # Every action plan removed by the auditor — also nothing left to run.
        pytest.param(
            ["hold", "act"], {"hold", "act"}, {"act"}, True, id="auditor-removed-all"
        ),
    ],
)
def test_block_discriminator(
    candidates: list[str], allowed: set[str], audit_blocked: set[str], expected: bool
) -> None:
    """``hold`` is the zero-step NO_ACTION candidate; every other id has steps."""
    plans = [_plan(plan_id, steps=0 if plan_id == "hold" else 1) for plan_id in candidates]
    policies = {
        plan_id: PolicyResult(plan_id=plan_id, allowed=plan_id in allowed)
        for plan_id in candidates
    }
    assert _every_action_plan_was_removed(plans, policies, audit_blocked) is expected
