"""Merchant selection bypasses ranking only; deterministic controls still win."""

from margvia_agents.intervention_verification import (
    _SIGNAL_VERIFICATION_FALLBACKS,
    resolve_directed_verification,
)
from margvia_agents.runner import TriggerPayload
from margvia_agents.verifier import read_metric
from margvia_domain import BusinessSnapshot, CampaignSnapshot, ExecuteActionDirective
from margvia_sim import SimulationConfig

from .conftest import (
    CORRELATION_ID,
    GOAL_ID,
    INCIDENT_ID,
    ROOT_TRIGGER_ID,
    SIGNAL_ID,
    STORE_ID,
)


async def seed_no_action_with_verification(platform) -> dict:
    goal = await platform.store.get("goals", GOAL_ID)
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert goal is not None and incident is not None
    await platform.store.patch(
        "goals",
        GOAL_ID,
        {"allowed_actions": [*goal["allowed_actions"], "request_restock"]},
        expected_version=int(goal["_version"]),
    )
    await platform.store.patch(
        "incidents",
        INCIDENT_ID,
        {"status": "NO_ACTION", "goal_version": 1},
        expected_version=int(incident["_version"]),
    )
    await platform.store.put(
        "plans",
        "plan_prior_ranked",
        {
            "plan_id": "plan_prior_ranked",
            "store_id": STORE_ID,
            "incident_id": INCIDENT_ID,
            "goal_id": GOAL_ID,
            "goal_version": 1,
            "created_at": platform.clock.now().isoformat(),
            "verification": {
                "primary_metric": "stockout_probability",
                "expected_direction": "decrease",
                "success_threshold": 0.40,
                "window_type": "hours",
                "window_value": 6,
            },
        },
    )
    current = await platform.store.get("incidents", INCIDENT_ID)
    assert current is not None
    return current


def trigger_for(instruction_id: str) -> TriggerPayload:
    return TriggerPayload(
        trigger_type="merchant_instruction",
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        signal_id=SIGNAL_ID,
        incident_id=INCIDENT_ID,
        correlation_id=CORRELATION_ID,
        root_trigger_id=ROOT_TRIGGER_ID,
        merchant_instruction_id=instruction_id,
        goal_version=1,
        causation_ref={"artifact_type": "merchant_instruction", "artifact_id": instruction_id},
    )


async def test_merchant_selected_restock_can_beat_ranking(agent_app, platform) -> None:
    await seed_no_action_with_verification(platform)

    summary = await agent_app.state.engine.run_directed(
        trigger_for("minst_directed_ok"),
        ExecuteActionDirective(
            tool="request_restock",
            parameters={"sku": "SKU-SHAMPOO", "units": 20, "lead_time_days": 2},
        ),
    )

    assert summary["status"] == "SUCCESS"
    plan = await platform.store.get("plans", summary["selected_plan_id"])
    assert plan["selection_basis"] == "merchant_instruction"
    assert plan["policy"]["allowed"] is True
    assert [step["tool"] for step in plan["steps"]] == ["request_restock"]
    actions = await platform.store.query("actions")
    assert [action["actor"] for action in actions] == ["merchant"]


async def test_merchant_selected_price_change_still_loses_to_policy(
    agent_app, platform
) -> None:
    await seed_no_action_with_verification(platform)

    summary = await agent_app.state.engine.run_directed(
        trigger_for("minst_directed_blocked"),
        ExecuteActionDirective(
            tool="update_product_price",
            parameters={"sku": "SKU-SHAMPOO", "new_price": 18.0},
        ),
    )

    assert summary["status"] == "REJECTED_POLICY"
    plans = await platform.store.query(
        "plans", [("workflow_run_id", "==", summary["workflow_run_id"])]
    )
    assert plans[0]["policy"]["reason_codes"] == ["PRICE_CHANGE_LIMIT"]
    assert await platform.store.query("actions") == []


# --- the directed fallback verification must survive the action it verifies ------------------


def test_no_directed_fallback_verifies_on_a_metric_its_own_mitigation_destroys() -> None:
    """A merchant-directed pause must not be verified by the paused entity's metric.

    ``state.compute_snapshot`` projects only ACTIVE campaigns, so
    ``campaign_incremental_profit`` is the one metric in the closed
    ``VerificationMetric`` set that stops being readable the instant the
    directive executes ``pause_campaign`` — the principal mitigation of
    ``campaign_underperforming`` (PRD 14.3). A fallback naming it could only
    ever land INCONCLUSIVE, and ``read_metric``'s single-campaign fallback can
    answer it with an unrelated campaign's losses, rolling back a pause the
    merchant asked for. The planner (prompt v8 + ``llm/fake``) already carries
    this rule; the deterministic fallback is the third producer of a
    verification policy and must carry it too.
    """
    for signal_type, policy in _SIGNAL_VERIFICATION_FALLBACKS.items():
        assert policy["primary_metric"] != "campaign_incremental_profit", (
            f"{signal_type} falls back to a metric that its own mitigation makes unreadable"
        )


async def test_the_campaign_underperforming_fallback_is_readable_after_the_pause(
    platform,
) -> None:
    """End-to-end: resolve the fallback, then read it off the post-pause store.

    The snapshot carries no campaign at all (the directed pause removed the only
    one) plus one unrelated campaign bleeding money, which is exactly the shape
    that made the old metric answer with the wrong entity.
    """
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident is not None
    # No persisted plan contract carries a verification, so the closed signal
    # fallback is what a merchant-directed pause would be verified against.
    for plan in await platform.store.query(
        "plans", [("store_id", "==", STORE_ID), ("incident_id", "==", INCIDENT_ID)]
    ):
        await platform.store.patch(
            "plans",
            str(plan["plan_id"]),
            {"verification": None},
            expected_version=int(plan["_version"]),
        )

    policy = await resolve_directed_verification(
        platform.store, INCIDENT_ID, "campaign_underperforming"
    )
    assert policy is not None

    bleeding = -500.0
    snapshot = BusinessSnapshot(
        snapshot_id="snap_afterpause2",
        store_id=STORE_ID,
        state_version=1,
        as_of="2026-08-22T00:00:00+00:00",  # type: ignore[arg-type]
        rolling_7d_gross_margin_pct=0.41,
        campaigns={
            "cmp_unrelated": CampaignSnapshot(
                campaign_id="cmp_unrelated",
                spend=500.0,
                attributable_revenue=0.0,
                incremental_profit=bleeding,
            )
        },
    )
    observed = read_metric(
        policy.primary_metric,
        snapshot=snapshot,
        sim_config=SimulationConfig(),
        entity_ids=["cmp_paused_by_directive"],
        horizon_days=7,
        seed=1,
    )
    assert observed is not None, (
        f"{policy.primary_metric} is unreadable once the directed pause executes"
    )
    assert observed != bleeding, "an unrelated campaign answered for the paused one"
