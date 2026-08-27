"""A replan sees what the verification already reversed (PRD 9.5).

``ROLLBACK_AND_REPLAN`` re-enters planning with the same signal and the same
context, so without the reversed tool call on record the planner is free to
propose the byte-identical step again — the demo's "roll back or replace an
underperforming action" goal would then be met by a rollback that is undone in
the same instant. ``RunContext.rolled_back_steps`` carries those calls, and the
planner context hands them to the ActionPlanner stage.
"""

from margvia_agents.context import load_run_context, planner_context
from margvia_platform.ports import Platform

from .conftest import GOAL_ID, INCIDENT_ID, SIGNAL_ID, STORE_ID

REVERSED_STEP = {"featured_ids": ["p_soap", "p_conditioner"]}


async def seed_rolled_back_action(platform: Platform) -> None:
    await platform.store.put(
        "actions",
        "act_reordered001",
        {
            "action_id": "act_reordered001",
            "incident_id": INCIDENT_ID,
            "goal_id": GOAL_ID,
            "store_id": STORE_ID,
            "tool": "reorder_storefront",
            "parameters": dict(REVERSED_STEP),
            "status": "SUCCESS",
        },
    )
    await platform.store.put(
        "actions",
        "act_rollback0001",
        {
            "action_id": "act_rollback0001",
            "incident_id": INCIDENT_ID,
            "goal_id": GOAL_ID,
            "store_id": STORE_ID,
            "tool": "rollback_action",
            "parameters": {"action_id": "act_reordered001", "requested_by": "verifier"},
            "status": "SUCCESS",
        },
    )


async def load(platform: Platform):
    return await load_run_context(
        platform,
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        signal_id=SIGNAL_ID,
        incident_id=INCIDENT_ID,
    )


async def test_rolled_back_steps_are_empty_before_any_rollback(platform) -> None:
    ctx = await load(platform)
    assert ctx.rolled_back_steps == []


async def test_context_carries_the_reversed_tool_call_to_the_planner(platform) -> None:
    await seed_rolled_back_action(platform)
    ctx = await load(platform)
    assert ctx.rolled_back_steps == [
        {"tool": "reorder_storefront", "parameters": REVERSED_STEP}
    ]
    context = planner_context(ctx, "verification", {"summary": "s"})
    assert context["rolled_back_steps"] == ctx.rolled_back_steps


async def test_a_failed_rollback_does_not_bar_the_step(platform) -> None:
    await seed_rolled_back_action(platform)
    await platform.store.patch("actions", "act_rollback0001", {"status": "FAILED"})
    ctx = await load(platform)
    assert ctx.rolled_back_steps == [], "only a SUCCESSFUL reversal bars the step"


async def test_planner_context_exposes_the_current_storefront(platform) -> None:
    """Without the live layout the planner cannot tell a real change from a no-op."""
    ctx = await load(platform)
    storefront = planner_context(ctx, "signal", {"summary": "s"})["storefront"]
    assert storefront["featured_ids"] == ["p_shampoo"]
    assert storefront["featured_product_id"] == "p_shampoo"
    assert storefront["free_shipping_threshold"] == 50.0


async def test_scoped_replan_context_is_structured_and_contains_no_raw_message(platform) -> None:
    ctx = await load(platform)
    context = planner_context(
        ctx,
        "merchant_instruction",
        {"summary": "s"},
        preferred_tools=["request_restock"],
        excluded_tools=["update_product_price"],
    )

    assert context["preferred_tools"] == ["request_restock"]
    assert context["excluded_tools"] == ["update_product_price"]
    assert "source_text" not in context
    assert "update_product_price" not in context["eligible_actions"]
