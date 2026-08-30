"""Deterministic merchant narratives projected from persisted incident artifacts."""

from datetime import datetime
from importlib import import_module
from importlib.util import find_spec

import pytest

from .conftest import STORE_ID, make_contract

INCIDENT_ID = "inc_story_inventory"
GOAL_ID = "goal_story"
CORRELATION_ID = "corr_story"
ROOT_EVENT_ID = "evt_story_order"


def _service():
    module_name = "margvia_commerce.domain.narrative_service"
    assert find_spec(module_name) is not None, "narrative service must exist"
    return import_module(module_name)


async def _seed_inventory_story(platform, *, status: str = "RESOLVED") -> dict:
    store = platform.store
    goal = make_contract(goal_id=GOAL_ID, status="active")
    await store.put("goals", GOAL_ID, goal)
    await store.put(
        "products",
        "p_shampoo",
        {
            "product_id": "p_shampoo",
            "store_id": STORE_ID,
            "sku": "SKU-1",
            "name": "Herbal Shampoo",
            "price": 21.0,
            "unit_cost": 8.0,
            "category": "hair",
            "active": True,
        },
    )
    await store.put(
        "events",
        ROOT_EVENT_ID,
        {
            "event_id": ROOT_EVENT_ID,
            "event_type": "order.created",
            "store_id": STORE_ID,
            "entity_ids": ["SKU-1"],
            "occurred_at": "2026-08-25T10:00:00+00:00",
            "source": "storefront",
            "correlation_id": CORRELATION_ID,
            "root_trigger_id": ROOT_EVENT_ID,
            "payload": {
                "order_id": "ord_story",
                "items": [{"sku": "SKU-1", "quantity": 26}],
            },
        },
    )
    await store.put(
        "detector_runs",
        "detector_story",
        {
            "detector_run_id": "detector_story",
            "detector_name": "inventory_plan_at_risk",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "correlation_id": CORRELATION_ID,
            "root_trigger_id": ROOT_EVENT_ID,
            "input_event_ids": [ROOT_EVENT_ID],
            "input_state_version": 9,
            "observed_value": 0.8,
            "threshold_value": 0.65,
            "estimated_impact": 450.0,
            "eligible_actions_count": 2,
            "decision": "TRIGGERED",
            "reason_code": "THRESHOLD_EXCEEDED",
            "evaluated_at": "2026-08-25T10:01:00+00:00",
        },
    )
    await store.put(
        "signals",
        "sig_story",
        {
            "signal_id": "sig_story",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "type": "inventory_plan_at_risk",
            "severity": "high",
            "entity_ids": ["SKU-1"],
            "detected_at": "2026-08-25T10:02:00+00:00",
            "detector_run_id": "detector_story",
            "correlation_id": CORRELATION_ID,
            "root_trigger_id": ROOT_EVENT_ID,
            "input_state_version": 9,
            "evidence": {
                "available_inventory": 20,
                "forecast_demand_until_goal_end": 40,
                "projected_stockout_date": "2026-08-28",
                "stockout_probability": 0.8,
            },
            "goal_impact": {
                "estimated_revenue_at_risk": 450.0,
                "constraint_at_risk": False,
            },
            "goal_relevance": {
                "relationship": "direct",
                "objective_or_constraint": (
                    "risk_constraints.maximum_stockout_probability_after_action"
                ),
                "explanation": (
                    "Projected availability exceeds the goal's accepted stockout-risk limit."
                ),
                "estimated_goal_impact": 450.0,
                "impact_calculation": {
                    "estimated_revenue_at_risk": 450.0,
                    "constraint_at_risk": False,
                },
                "action_authorized": True,
            },
            "eligible_actions": ["update_product_price", "reorder_storefront"],
            "materiality_score": 0.82,
            "deduplication_key": "inventory_plan_at_risk:SKU-1",
            "verification_policy": {"window_type": "hours", "window_value": 6},
            "incident_id": INCIDENT_ID,
        },
    )
    await store.put(
        "incidents",
        INCIDENT_ID,
        {
            "incident_id": INCIDENT_ID,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "signal_id": "sig_story",
            "signal_type": "inventory_plan_at_risk",
            "severity": "high",
            "status": status,
            "priority": 2,
            "deduplication_key": "inventory_plan_at_risk:SKU-1",
            "entity_ids": ["SKU-1"],
            "locked_entity_ids": [],
            "replan_count": 0,
            "workflow_run_ids": ["run_story"],
            "correlation_id": CORRELATION_ID,
            "root_trigger_id": ROOT_EVENT_ID,
            "evidence": {},
            "opened_at": "2026-08-25T10:03:00+00:00",
            "resolved_at": (
                "2026-08-25T16:05:00+00:00" if status == "RESOLVED" else None
            ),
        },
    )
    await store.put(
        "agent_runs",
        "run_story",
        {
            "workflow_run_id": "run_story",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "incident_id": INCIDENT_ID,
            "trigger_type": "signal",
            "trigger_ref": "sig_story",
            "started_at": "2026-08-25T10:04:00+00:00",
            "completed_at": "2026-08-25T10:05:00+00:00",
            "status": "COMPLETED",
            "selected_plan_id": "plan_price",
        },
    )
    await store.put(
        "plans",
        "plan_price",
        {
            "plan_id": "plan_price",
            "incident_id": INCIDENT_ID,
            "store_id": STORE_ID,
            "created_at": "2026-08-25T10:04:30+00:00",
            "hypothesis": "A five percent price increase should slow demand.",
            "steps": [
                {
                    "step": 1,
                    "tool": "update_product_price",
                    "parameters": {
                        "sku": "SKU-1",
                        "old_price": 20.0,
                        "new_price": 21.0,
                    },
                }
            ],
            "simulation": {
                "stockout_probability": 0.38,
                "expected_gross_margin_pct": 0.34,
                "expected_incremental_revenue": 115.0,
                "confidence": 0.84,
            },
            "policy": {"allowed": True, "reason_codes": []},
            "selected": True,
        },
    )
    await store.put(
        "plans",
        "plan_substitute",
        {
            "plan_id": "plan_substitute",
            "incident_id": INCIDENT_ID,
            "store_id": STORE_ID,
            "created_at": "2026-08-25T10:04:31+00:00",
            "hypothesis": "Feature a well-stocked substitute.",
            "steps": [
                {
                    "step": 1,
                    "tool": "set_featured_product",
                    "parameters": {"product_id": "p_soap"},
                }
            ],
            "simulation": {"expected_incremental_revenue": 70.0, "confidence": 0.78},
            "policy": {"allowed": True, "reason_codes": []},
            "rank": 2,
            "selected": False,
        },
    )
    await store.put(
        "actions",
        "act_story",
        {
            "action_id": "act_story",
            "plan_id": "plan_price",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "incident_id": INCIDENT_ID,
            "workflow_run_id": "run_story",
            "correlation_id": CORRELATION_ID,
            "root_trigger_id": ROOT_EVENT_ID,
            "tool": "update_product_price",
            "parameters": {"sku": "SKU-1", "old_price": 20.0, "new_price": 21.0},
            "before_state": {"sku": "SKU-1", "price": 20.0},
            "after_state": {"sku": "SKU-1", "price": 21.0},
            "status": "SUCCESS",
            "started_at": "2026-08-25T10:06:00+00:00",
            "completed_at": "2026-08-25T10:06:01+00:00",
            "idempotency_key": "story-price",
            "generated_event_ids": [],
        },
    )
    await store.put(
        "verifications",
        "ver_story",
        {
            "verification_run_id": "ver_story",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "incident_id": INCIDENT_ID,
            "plan_id": "plan_price",
            "action_id": "act_story",
            "correlation_id": CORRELATION_ID,
            "root_trigger_id": ROOT_EVENT_ID,
            "primary_metric": "stockout_probability",
            "expected_direction": "decrease",
            "success_threshold": 0.4,
            "baseline_value": 0.8,
            "observed_value": 0.35 if status == "RESOLVED" else None,
            "window_type": "hours",
            "window_value": 6,
            "effective_window_seconds": 6 * 3600,
            "window_shortened": False,
            "scheduled_for": "2026-08-25T16:00:00+00:00",
            # Six hours after it was scheduled: when the answer is actually due.
            "due_at": "2026-08-25T22:00:00+00:00",
            "evaluated_at": (
                "2026-08-25T16:04:00+00:00" if status == "RESOLVED" else None
            ),
            "outcome": "SUCCESS" if status == "RESOLVED" else None,
            "next_decision": "RESOLVE" if status == "RESOLVED" else None,
        },
    )
    return goal


async def test_inventory_story_resolves_names_and_explains_specific_change(platform):
    goal = await _seed_inventory_story(platform)
    service = _service()

    story = await service.project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["headline"] == "Herbal Shampoo may sell out before the goal ends"
    assert story["status"] == "Resolved"
    assert "SKU-1" not in story["headline"]
    assert story["business_impact"] == (
        "Stockout risk is 80%, putting an estimated $450.00 in revenue at risk."
    )
    assert story["decision"]["selected_action"] == (
        "Increase Herbal Shampoo's price by 5%, from $20.00 to $21.00."
    )
    assert story["actions"][0]["what_changed"] == (
        "Herbal Shampoo's price changed from $20.00 to $21.00."
    )
    assert story["actions"][0]["tool"] == "update_product_price"
    assert story["actions"][0]["storefront_url"] == "/product/p_shampoo"
    assert story["outcome"] == (
        "Stockout risk decreased from 80% to 35%. The change met its target."
    )
    assert story["technical_evidence"]["incident_id"] == INCIDENT_ID


async def test_repeated_plans_do_not_duplicate_a_business_alternative(platform):
    goal = await _seed_inventory_story(platform)
    duplicate = await platform.store.get("plans", "plan_substitute")
    assert duplicate is not None
    await platform.store.put(
        "plans",
        "plan_substitute_retry",
        {**duplicate, "plan_id": "plan_substitute_retry"},
    )

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    summaries = [
        alternative["summary"]
        for alternative in story["decision"]["alternatives_considered"]
    ]
    assert summaries == ["Feature a well-stocked substitute."]


async def test_memory_guarded_alternative_says_why_the_safety_review_stopped_it(platform):
    """A REJECTED_AUDIT plan is not "lower risk-adjusted"; the memory flag says why."""
    goal = await _seed_inventory_story(platform)
    await platform.store.patch(
        "plans",
        "plan_substitute",
        {
            "status": "REJECTED_AUDIT",
            "audit_flags": [
                {
                    "plan_id": "plan_substitute",
                    "concern": (
                        "REPEATS_HARMFUL_ACTION: set_featured_product on p_cond "
                        "verified HARMFUL on 2026-08-18T16:00:00+00:00"
                    ),
                    "severity": "block",
                }
            ],
        },
    )

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    alternative = story["decision"]["alternatives_considered"][0]
    assert alternative["summary"] == "Feature a well-stocked substitute."
    assert alternative["reason_not_selected"] == (
        "The safety review stopped it: it would repeat a change this goal"
        " already verified as harmful and rolled back."
    )


async def _memory_guarded_reason(platform, concern: str) -> str:
    goal = await _seed_inventory_story(platform)
    await platform.store.patch(
        "plans",
        "plan_substitute",
        {
            "status": "REJECTED_AUDIT",
            "audit_flags": [
                {"plan_id": "plan_substitute", "concern": concern, "severity": "block"}
            ],
        },
    )
    story = await _service().project_business_story(platform, INCIDENT_ID, goal)
    assert story is not None
    return story["decision"]["alternatives_considered"][0]["reason_not_selected"]


async def test_memory_guarded_alternative_says_the_metric_recovered_when_the_action_was_the_cause(
    platform,
):
    """The rollback experiment's token, not its prose, drives the merchant wording."""
    reason = await _memory_guarded_reason(
        platform,
        "REPEATS_HARMFUL_ACTION: set_featured_product on p_cond verified HARMFUL on "
        "2026-08-18T16:00:00+00:00; the metric recovered once it was undone [attribution=action]",
    )
    assert reason == (
        "The safety review stopped it: it would repeat a change this goal already verified as"
        " harmful and rolled back, and the metric recovered once that change was undone."
    )


async def test_memory_guarded_alternative_says_recovery_is_still_being_measured(platform):
    reason = await _memory_guarded_reason(
        platform,
        "REPEATS_HARMFUL_ACTION: set_featured_product on p_cond verified HARMFUL on "
        "2026-08-18T16:00:00+00:00; rolled back, recovery not yet measured [attribution=pending]",
    )
    assert reason == (
        "The safety review stopped it: it would repeat a change this goal already verified as"
        " harmful and rolled back; whether the metric recovers without it is still being measured."
    )


async def _seed_harmful_story_with_post_rollback_read(
    platform, *, attribution: str | None, observed: float | None = 0.82
) -> dict:
    """The inventory story's verification verified HARMFUL and was rolled back."""
    goal = await _seed_inventory_story(platform, status="RESOLVED")
    await platform.store.patch(
        "verifications",
        "ver_story",
        {"outcome": "HARMFUL", "next_decision": "ROLLBACK_AND_REPLAN", "observed_value": 0.9},
    )
    if attribution is not None:
        evaluated = attribution != "unread"
        await platform.store.put(
            "verifications",
            "ver_story:post_rollback",
            {
                "verification_run_id": "ver_story:post_rollback",
                "kind": "post_rollback",
                "source_verification_id": "ver_story",
                "store_id": STORE_ID,
                "goal_id": GOAL_ID,
                "incident_id": INCIDENT_ID,
                "plan_id": "plan_price",
                "action_id": "act_story",
                "action_ids": ["act_story"],
                "correlation_id": CORRELATION_ID,
                "root_trigger_id": ROOT_EVENT_ID,
                "primary_metric": "stockout_probability",
                "expected_direction": "decrease",
                "baseline_value": 0.8,
                "observed_value": observed if evaluated else None,
                "outcome": None,
                "next_decision": None,
                "attribution": attribution if evaluated else "pending",
                "scheduled_for": "2026-08-25T16:05:00+00:00",
                # LATER than the verdict: the latest-pick must still skip it.
                "evaluated_at": "2026-08-25T22:05:00+00:00" if evaluated else None,
                "business_evaluated_at": "2026-08-25T22:05:00+00:00" if evaluated else None,
            },
        )
    return goal


async def test_post_rollback_read_never_becomes_the_story_outcome(platform):
    goal = await _seed_harmful_story_with_post_rollback_read(platform, attribution="unread")
    story = await _service().project_business_story(platform, INCIDENT_ID, goal)
    assert story is not None
    # The verdict is the HARMFUL verification's; the pending read is announced, not judged.
    assert story["outcome"] == (
        "Stockout risk increased from 80% to 90%. The harmful change was reversed."
        " Margvia is now measuring whether stockout risk recovers with the change undone,"
        " to learn whether the change itself was the cause."
    )
    assert story["next_check"] is None


async def test_story_outcome_blames_the_change_when_the_metric_recovered(platform):
    goal = await _seed_harmful_story_with_post_rollback_read(platform, attribution="action", observed=0.8)
    story = await _service().project_business_story(platform, INCIDENT_ID, goal)
    assert story["outcome"] == (
        "Stockout risk increased from 80% to 90%. The harmful change was reversed."
        " Once it was undone, stockout risk recovered, so the change itself was the cause"
        " and Margvia will not repeat it."
    )


async def test_story_outcome_blames_the_environment_when_the_metric_stayed_down(platform):
    goal = await _seed_harmful_story_with_post_rollback_read(
        platform, attribution="environment", observed=0.88
    )
    story = await _service().project_business_story(platform, INCIDENT_ID, goal)
    assert story["outcome"] == (
        "Stockout risk increased from 80% to 90%. The harmful change was reversed."
        " Once it was undone, stockout risk did not recover, so the decline came from elsewhere;"
        " the change is not blamed and may be tried again."
    )


async def test_replanned_incident_narrates_the_latest_selected_plan(platform):
    goal = await _seed_inventory_story(platform)
    store = platform.store
    await store.patch(
        "incidents",
        INCIDENT_ID,
        {"replan_count": 1, "workflow_run_ids": ["run_story", "run_story_replan"]},
    )
    await store.put(
        "agent_runs",
        "run_story_replan",
        {
            "workflow_run_id": "run_story_replan",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "incident_id": INCIDENT_ID,
            "trigger_type": "verification",
            "trigger_ref": "ver_story",
            "started_at": "2026-08-25T12:00:00+00:00",
            "completed_at": "2026-08-25T12:01:00+00:00",
            "status": "COMPLETED",
            "selected_plan_id": "plan_price_2",
        },
    )
    await store.put(
        "plans",
        "plan_price_2",
        {
            "plan_id": "plan_price_2",
            "incident_id": INCIDENT_ID,
            "store_id": STORE_ID,
            "created_at": "2026-08-25T12:00:30+00:00",
            "hypothesis": "A stronger price increase should protect the remaining stock.",
            "steps": [
                {
                    "step": 1,
                    "tool": "update_product_price",
                    "parameters": {"sku": "SKU-1", "old_price": 21.0, "new_price": 23.1},
                }
            ],
            "simulation": {
                "stockout_probability": 0.22,
                "expected_gross_margin_pct": 0.4,
                "expected_incremental_revenue": 160.0,
                "confidence": 0.81,
            },
            "policy": {"allowed": True, "reason_codes": []},
            "selected": True,
        },
    )
    await store.put(
        "actions",
        "act_story_replan",
        {
            "action_id": "act_story_replan",
            "plan_id": "plan_price_2",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "incident_id": INCIDENT_ID,
            "workflow_run_id": "run_story_replan",
            "correlation_id": CORRELATION_ID,
            "root_trigger_id": ROOT_EVENT_ID,
            "tool": "update_product_price",
            "parameters": {"sku": "SKU-1", "old_price": 21.0, "new_price": 23.1},
            "before_state": {"sku": "SKU-1", "price": 21.0},
            "after_state": {"sku": "SKU-1", "price": 23.1},
            "status": "SUCCESS",
            "started_at": "2026-08-25T12:02:00+00:00",
            "completed_at": "2026-08-25T12:02:01+00:00",
            "idempotency_key": "story-price-replan",
            "generated_event_ids": [],
        },
    )

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["decision"]["selected_action"] == (
        "Increase Herbal Shampoo's price by 10%, from $21.00 to $23.10."
    )
    assert story["decision"]["why_selected"] == (
        "A stronger price increase should protect the remaining stock."
    )
    # 22% is an improvement but the goal caps stockout risk at 10%, so the
    # projection says so rather than leaving the merchant to compare the two
    # numbers themselves.
    assert story["decision"]["expected_effect"] == (
        "Reduce stockout risk to 22%; keep gross margin at 40%"
        " This does not bring stockout risk within the goal's 10% limit."
    )
    summaries = [
        alternative["summary"]
        for alternative in story["decision"]["alternatives_considered"]
    ]
    assert summaries == ["Feature a well-stocked substitute."]


async def test_global_actions_link_to_the_storefront_home(platform):
    goal = await _seed_inventory_story(platform)
    await platform.store.patch(
        "actions",
        "act_story",
        {
            "tool": "reorder_storefront",
            "parameters": {"product_ids": ["p_shampoo"]},
            "before_state": {"product_order": ["p_soap", "p_shampoo"]},
            "after_state": {"product_order": ["p_shampoo", "p_soap"]},
        },
    )

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["actions"][0]["storefront_url"] == "/"


async def test_failed_actions_do_not_offer_storefront_proof(platform):
    goal = await _seed_inventory_story(platform)
    await platform.store.patch("actions", "act_story", {"status": "FAILED"})

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["actions"][0]["storefront_url"] is None
    assert story["actions"][0]["what_changed"] == (
        "Margvia attempted the selected change, but it was not applied."
    )
    assert "price changed" not in story["actions"][0]["what_changed"].lower()


@pytest.mark.parametrize(
    ("internal", "visible"),
    [
        ("OPEN", "Evaluating options"),
        ("PLANNING", "Evaluating options"),
        ("EXECUTING", "Taking action"),
        ("MONITORING", "Measuring results"),
        ("REPLANNING", "Adjusting strategy"),
        ("ROLLING_BACK", "Change reversed"),
        ("ROLLED_BACK", "Change reversed"),
        ("RESOLVED", "Resolved"),
        ("POLICY_BLOCKED", "Blocked — needs your review"),
        ("NO_ACTION", "Reviewed — no action worth taking"),
        ("FAILED", "Attempt failed — needs you"),
        ("CLOSED_BY_MERCHANT", "Closed by you"),
    ],
)
def test_merchant_status_hides_internal_lifecycle(internal: str, visible: str):
    service = _service()

    assert service.merchant_status(internal) == visible


async def test_pending_verification_names_the_next_check(platform):
    goal = await _seed_inventory_story(platform, status="MONITORING")

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["status"] == "Measuring results"
    assert story["outcome"] is None
    # The moment the answer is DUE (16:00 + a 6-hour window), not the 16:00 the
    # verification was created at — that one is already in the past when the
    # merchant reads this and answers a question nobody asked.
    assert story["next_check"] == "Results will be evaluated Aug 25 at 10:00 PM."


async def test_a_shortened_window_says_so(platform):
    goal = await _seed_inventory_story(platform, status="MONITORING")
    await platform.store.patch(
        "verifications", "ver_story", {"window_shortened": True}
    )

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["next_check"] == (
        "Results will be evaluated Aug 25 at 10:00 PM. Margvia shortened the check "
        "so the answer arrives before your goal's deadline, rather than after it."
    )


async def test_a_verification_with_no_due_stamp_stays_vague_rather_than_wrong(platform):
    # Documents written before the due stamp existed: say nothing about timing
    # instead of naming the creation moment, which was never the answer.
    goal = await _seed_inventory_story(platform, status="MONITORING")
    await platform.store.patch("verifications", "ver_story", {"due_at": None})

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["next_check"] == (
        "Results will be evaluated after the observation window closes."
    )


async def test_prose_moments_prefer_business_time(platform):
    goal = await _seed_inventory_story(platform, status="MONITORING")
    await platform.store.patch(
        "verifications",
        "ver_story",
        {"business_due_at": "2026-08-26T09:00:00+00:00"},
    )
    await platform.store.patch(
        "actions",
        "act_story",
        {"business_started_at": "2026-08-25T11:30:00+00:00"},
    )

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["next_check"] == "Results will be evaluated Aug 26 at 9:00 AM."
    assert story["actions"][0]["started_at"] == "2026-08-25T11:30:00+00:00"


async def test_latest_verification_is_chosen_on_business_time(platform):
    goal = await _seed_inventory_story(platform, status="RESOLVED")
    original = await platform.store.get("verifications", "ver_story")
    assert original is not None
    # Older on the real clock, newer on the business clock: business time wins.
    await platform.store.put(
        "verifications",
        "ver_story_late",
        {
            **original,
            "verification_run_id": "ver_story_late",
            "evaluated_at": "2026-08-25T12:00:00+00:00",
            "business_evaluated_at": "2026-08-27T10:00:00+00:00",
            "observed_value": 0.2,
        },
    )

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["outcome"] == (
        "Stockout risk decreased from 80% to 20%. The change met its target."
    )


async def test_harmful_verification_explains_the_reversal(platform):
    goal = await _seed_inventory_story(platform, status="MONITORING")
    await platform.store.patch(
        "incidents",
        INCIDENT_ID,
        {"status": "ROLLED_BACK", "resolved_at": "2026-08-25T16:05:00+00:00"},
    )
    await platform.store.patch(
        "verifications",
        "ver_story",
        {
            "observed_value": 0.92,
            "evaluated_at": "2026-08-25T16:04:00+00:00",
            "outcome": "HARMFUL",
            "next_decision": "ROLLBACK_AND_REPLAN",
        },
    )

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["status"] == "Change reversed"
    assert story["outcome"] == (
        "Stockout risk increased from 80% to 92%. The harmful change was reversed."
    )


def _story_row(story_id: str, headline: str, status: str) -> dict:
    return {"story_id": story_id, "headline": headline, "status": status}


def test_operating_summary_handles_no_goal_empty_work_and_many_stories():
    service = _service()
    generated_at = "2026-08-25T12:00:00+00:00"

    no_goal = service.compose_operating_summary(None, [], generated_at=generated_at)
    assert no_goal["sentence"] == (
        "No goal is active. Margvia is monitoring business activity but will not make "
        "autonomous changes."
    )

    goal = make_contract(goal_id=GOAL_ID, status="active")
    empty = service.compose_operating_summary(goal, [], generated_at=generated_at)
    assert empty["sentence"] == (
        "Your revenue goal is on track and no business situation currently requires action."
    )

    stories = [
        _story_row(f"story_{index}", headline, status)
        for index, (headline, status) in enumerate(
            [
                ("Hair Oil may sell out before the goal ends", "Taking action"),
                ("VIP campaign is losing money", "Evaluating options"),
                ("Customers frequently buy Shampoo and Conditioner together", "Watching"),
                ("More customers are abandoning checkout", "Measuring results"),
                ("Projected margin is below the goal minimum", "Adjusting strategy"),
            ]
        )
    ]
    many = service.compose_operating_summary(goal, stories, generated_at=generated_at)
    assert many["active_story_count"] == 5
    assert many["primary_story_id"] == "story_4"
    assert many["sentence"] == (
        "Your revenue goal is at risk. Margvia is handling five situations; the most "
        "pressing: projected margin is below the goal minimum."
    )


def test_operating_summary_preserves_product_names_and_joins_grammatically():
    service = _service()
    goal = make_contract(goal_id=GOAL_ID, status="active")

    summary = service.compose_operating_summary(
        goal,
        [
            _story_row(
                "story_oil",
                "Silk Finish Hair Oil may sell out before the goal ends",
                "Taking action",
            ),
            _story_row("story_vip", "Skin Ritual VIP Preview is losing money", "Measuring results"),
        ],
        generated_at="2026-08-25T12:00:00+00:00",
    )

    assert summary["sentence"] == (
        "Your revenue goal is on track; Margvia is handling two situations: "
        "Silk Finish Hair Oil may sell out before the goal ends, and "
        "Skin Ritual VIP Preview is losing money."
    )
    assert " being " not in summary["sentence"]


def test_operating_summary_never_presents_terminal_stories_as_handled():
    service = _service()
    goal = make_contract(goal_id=GOAL_ID, status="active")

    summary = service.compose_operating_summary(
        goal,
        [
            _story_row(
                "story_blocked",
                "Silk Finish Hair Oil may sell out before the goal ends",
                "Blocked — needs your review",
            ),
            _story_row(
                "story_failed",
                "Skin Ritual VIP Preview is losing money",
                "Attempt failed — needs you",
            ),
            _story_row("story_done", "Fewer visitors are completing a purchase", "Resolved"),
        ],
        generated_at="2026-08-25T12:00:00+00:00",
    )

    assert summary["active_story_count"] == 0
    assert "is handling" not in summary["sentence"]
    assert summary["goal_health"] == "at_risk"
    assert summary["sentence"] == (
        "Your revenue goal is at risk. Two situations need your review: "
        "Silk Finish Hair Oil may sell out before the goal ends, and "
        "Skin Ritual VIP Preview is losing money."
    )
    assert summary["primary_story_id"] == "story_blocked"
    assert summary["evidence_refs"] == ["story_blocked", "story_failed"]


def test_operating_summary_closes_a_deliberate_no_action_without_alarming():
    """A considered no-action is settled work, not something waiting on the merchant."""
    service = _service()
    goal = make_contract(goal_id=GOAL_ID, status="active")

    summary = service.compose_operating_summary(
        goal,
        [
            _story_row(
                "story_considered",
                "Projected margin is below the goal minimum",
                "Reviewed — no action worth taking",
            )
        ],
        generated_at="2026-08-25T12:00:00+00:00",
    )

    assert summary["active_story_count"] == 0
    assert "is handling" not in summary["sentence"]
    assert "need your review" not in summary["sentence"]
    # The agent's judgement is not evidence the goal is at risk.
    assert summary["goal_health"] == "on_track"
    assert summary["sentence"] == (
        "Your revenue goal is on track and no business situation currently requires action."
    )


def test_operating_summary_mentions_blocked_work_next_to_live_work():
    service = _service()
    goal = make_contract(goal_id=GOAL_ID, status="active")

    summary = service.compose_operating_summary(
        goal,
        [
            _story_row("story_live", "More customers are abandoning checkout", "Taking action"),
            _story_row(
                "story_blocked",
                "Skin Ritual VIP Preview is losing money",
                "Blocked — needs your review",
            ),
        ],
        generated_at="2026-08-25T12:00:00+00:00",
    )

    assert summary["active_story_count"] == 1
    assert summary["primary_story_id"] == "story_live"
    assert summary["sentence"] == (
        "Your revenue goal is at risk; Margvia is handling one situation: "
        "More customers are abandoning checkout. "
        "One situation needs your review: Skin Ritual VIP Preview is losing money."
    )


def test_operating_summary_switches_to_week_complete_wording():
    service = _service()
    generated_at = "2026-08-29T12:00:00+00:00"
    goal = make_contract(
        goal_id=GOAL_ID,
        status="active",
        horizon={
            "start_at": "2026-08-20T00:00:00+00:00",
            "end_at": "2026-08-27T00:00:00+00:00",
            "timezone": "UTC",
        },
    )
    after_week = datetime.fromisoformat("2026-08-29T12:00:00+00:00")

    all_closed = service.compose_operating_summary(
        goal,
        [_story_row("story_done", "Fewer visitors are completing a purchase", "Resolved")],
        generated_at=generated_at,
        business_now=after_week,
    )
    assert all_closed["sentence"] == (
        "Your goal week is complete. Every situation Margvia handled is closed."
    )
    assert all_closed["active_story_count"] == 0

    needs_review = service.compose_operating_summary(
        goal,
        [
            _story_row(
                "story_blocked",
                "Silk Finish Hair Oil may sell out before the goal ends",
                "Blocked — needs your review",
            ),
            _story_row(
                "story_failed",
                "Skin Ritual VIP Preview is losing money",
                "Attempt failed — needs you",
            ),
        ],
        generated_at=generated_at,
        business_now=after_week,
    )
    assert needs_review["sentence"] == (
        "Your goal week is complete. Two situations still need your review: "
        "Silk Finish Hair Oil may sell out before the goal ends, and "
        "Skin Ritual VIP Preview is losing money."
    )
    assert "is handling" not in needs_review["sentence"]

    quiet_week = service.compose_operating_summary(
        goal, [], generated_at=generated_at, business_now=after_week
    )
    assert quiet_week["sentence"] == (
        "Your goal week is complete. No business situation required action during the week."
    )

    still_measuring = service.compose_operating_summary(
        goal,
        [_story_row("story_watch", "More customers are abandoning checkout", "Measuring results")],
        generated_at=generated_at,
        business_now=after_week,
    )
    assert still_measuring["sentence"] == (
        "Your goal week is complete. Margvia is still watching one open situation."
    )

    before_week_end = service.compose_operating_summary(
        goal,
        [_story_row("story_live", "More customers are abandoning checkout", "Taking action")],
        generated_at=generated_at,
        business_now=datetime.fromisoformat("2026-08-25T12:00:00+00:00"),
    )
    assert before_week_end["sentence"].startswith(
        "Your revenue goal is on track; Margvia is handling one situation:"
    )


async def _seed_simple_story(
    platform,
    *,
    incident_id: str,
    signal_type: str,
    entity_ids: list[str],
    evidence: dict,
    impact: float,
    relationship: str = "indirect",
) -> dict:
    store = platform.store
    goal = make_contract(goal_id=GOAL_ID, status="active")
    await store.put("goals", GOAL_ID, goal)
    await store.put(
        "products",
        "p_shampoo",
        {
            "product_id": "p_shampoo",
            "store_id": STORE_ID,
            "sku": "SKU-1",
            "name": "Herbal Shampoo",
            "price": 20.0,
        },
    )
    await store.put(
        "products",
        "p_soap",
        {
            "product_id": "p_soap",
            "store_id": STORE_ID,
            "sku": "SKU-2",
            "name": "Charcoal Soap",
            "price": 6.0,
        },
    )
    await store.put(
        "campaigns",
        "cmp_1",
        {
            "campaign_id": "cmp_1",
            "store_id": STORE_ID,
            "name": "Hair Care Push",
            "status": "active",
        },
    )
    await store.put(
        "signals",
        f"sig_{incident_id}",
        {
            "signal_id": f"sig_{incident_id}",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "type": signal_type,
            "severity": "high",
            "entity_ids": entity_ids,
            "detected_at": "2026-08-25T10:02:00+00:00",
            "detector_run_id": f"detector_{incident_id}",
            "correlation_id": f"corr_{incident_id}",
            "root_trigger_id": f"evt_{incident_id}",
            "evidence": evidence,
            "goal_impact": {
                "estimated_revenue_at_risk": impact,
                "constraint_at_risk": relationship == "direct",
            },
            "goal_relevance": {
                "relationship": relationship,
                "objective_or_constraint": (
                    "hard_constraints.minimum_gross_margin_pct"
                    if signal_type == "margin_floor_at_risk"
                    else "objective.net_revenue"
                ),
                "explanation": "The situation has a material effect on the active goal.",
                "estimated_goal_impact": impact,
                "impact_calculation": {"estimated_revenue_at_risk": impact},
                "action_authorized": True,
            },
        },
    )
    await store.put(
        "incidents",
        incident_id,
        {
            "incident_id": incident_id,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "signal_id": f"sig_{incident_id}",
            "signal_type": signal_type,
            "severity": "high",
            "status": "OPEN",
            "priority": 3,
            "deduplication_key": f"{signal_type}:{incident_id}",
            "entity_ids": entity_ids,
            "correlation_id": f"corr_{incident_id}",
            "root_trigger_id": f"evt_{incident_id}",
            "opened_at": "2026-08-25T10:03:00+00:00",
        },
    )
    return goal


@pytest.mark.parametrize(
    ("signal_type", "entity_ids", "evidence", "impact", "headline", "impact_phrase"),
    [
        (
            "inventory_plan_at_risk",
            ["SKU-1"],
            {"stockout_probability": 0.8, "available_inventory": 20},
            450.0,
            "Herbal Shampoo may sell out before the goal ends",
            "stockout risk",
        ),
        (
            "conversion_drop_detected",
            [],
            {
                "sessions": 200,
                "conversion_rate": 0.03,
                "baseline_conversion_rate": 0.06,
                "relative_drop": 0.5,
                "estimated_lost_revenue": 240.0,
            },
            240.0,
            "Fewer visitors are completing a purchase",
            "revenue at risk",
        ),
        (
            "margin_floor_at_risk",
            [],
            {
                "projected_gross_margin_pct": 0.2475,
                "minimum_gross_margin_pct": 0.3,
                "margin_shortfall_pct": 0.0525,
            },
            262.5,
            "Projected margin is below the goal minimum",
            "margin target",
        ),
        (
            "campaign_underperforming",
            ["cmp_1"],
            {
                "campaign_id": "cmp_1",
                "spend": 140.0,
                "attributable_revenue": 20.38,
                "incremental_profit": -119.62,
            },
            119.62,
            "Hair Care Push is losing money",
            "incremental profit",
        ),
        (
            "bundle_opportunity_detected",
            ["SKU-1", "SKU-2"],
            {
                "sku_a": "SKU-1",
                "sku_b": "SKU-2",
                "lift": 2.86,
                "confidence": 0.42,
                "support": 0.12,
            },
            180.0,
            "Customers frequently buy Herbal Shampoo and Charcoal Soap together",
            "purchase affinity",
        ),
        (
            "overstock_risk_detected",
            ["SKU-1"],
            {
                "sku": "SKU-1",
                "days_of_supply": 99.0,
                "excess_units": 50,
                "capital_at_risk": 400.0,
            },
            400.0,
            "Herbal Shampoo may remain unsold for too long",
            "capital tied up",
        ),
        (
            "checkout_friction_detected",
            [],
            {
                "checkout_starts": 100,
                "completion_rate": 0.42,
                "baseline_completion_rate": 0.65,
                "completion_drop_points": 0.23,
                "top_abandon_reason": "shipping_cost",
            },
            920.0,
            "More customers are abandoning checkout",
            "lost revenue",
        ),
    ],
)
async def test_all_supported_situations_have_business_copy(
    platform,
    signal_type: str,
    entity_ids: list[str],
    evidence: dict,
    impact: float,
    headline: str,
    impact_phrase: str,
):
    incident_id = f"inc_{signal_type}"
    goal = await _seed_simple_story(
        platform,
        incident_id=incident_id,
        signal_type=signal_type,
        entity_ids=entity_ids,
        evidence=evidence,
        impact=impact,
        relationship="direct" if signal_type in {
            "inventory_plan_at_risk",
            "margin_floor_at_risk",
            "campaign_underperforming",
        } else "indirect",
    )

    story = await _service().project_business_story(platform, incident_id, goal)

    assert story is not None
    assert story["headline"] == headline
    assert impact_phrase in story["business_impact"].lower()
    merchant_text = " ".join(
        [story["headline"], story["what_happened"], story["business_impact"]]
    )
    assert signal_type not in merchant_text
    assert "_" not in merchant_text


async def test_non_inventory_story_projects_its_selected_change(platform):
    incident_id = "inc_conversion_action"
    goal = await _seed_simple_story(
        platform,
        incident_id=incident_id,
        signal_type="conversion_drop_detected",
        entity_ids=["SKU-1"],
        evidence={
            "sessions": 200,
            "conversion_rate": 0.03,
            "baseline_conversion_rate": 0.06,
        },
        impact=240.0,
    )
    await platform.store.put(
        "agent_runs",
        "run_conversion",
        {
            "workflow_run_id": "run_conversion",
            "incident_id": incident_id,
            "store_id": STORE_ID,
            "selected_plan_id": "plan_feature",
            "started_at": "2026-08-25T10:04:00+00:00",
        },
    )
    await platform.store.put(
        "plans",
        "plan_feature",
        {
            "plan_id": "plan_feature",
            "incident_id": incident_id,
            "store_id": STORE_ID,
            "hypothesis": "Feature p_soap instead of SKU-1 to improve purchase intent.",
            "steps": [
                {
                    "step": 1,
                    "tool": "set_featured_product",
                    "parameters": {"product_id": "p_soap"},
                }
            ],
            "simulation": {
                "expected_incremental_revenue": 120.0,
                "expected_gross_margin_pct": 0.41,
            },
            "selected": True,
        },
    )
    await platform.store.put(
        "actions",
        "act_feature",
        {
            "action_id": "act_feature",
            "incident_id": incident_id,
            "plan_id": "plan_feature",
            "store_id": STORE_ID,
            "tool": "set_featured_product",
            "parameters": {"product_id": "p_soap"},
            "before_state": {"featured_product_id": "p_shampoo"},
            "after_state": {"featured_product_id": "p_soap"},
            "status": "SUCCESS",
            "started_at": "2026-08-25T10:05:00+00:00",
        },
    )

    story = await _service().project_business_story(platform, incident_id, goal)

    assert story is not None
    assert story["decision"]["selected_action"] == (
        "Make Charcoal Soap the featured product."
    )
    assert story["decision"]["why_selected"] == (
        "Feature Charcoal Soap instead of Herbal Shampoo to improve purchase intent."
    )
    assert story["actions"][0]["what_changed"] == (
        "Charcoal Soap became the featured product."
    )
    assert story["actions"][0]["storefront_url"] == "/product/p_soap"


async def test_campaign_loss_uses_standard_negative_currency(platform):
    incident_id = "inc_campaign_loss_copy"
    goal = await _seed_simple_story(
        platform,
        incident_id=incident_id,
        signal_type="campaign_underperforming",
        entity_ids=["cmp_1"],
        evidence={
            "campaign_id": "cmp_1",
            "spend": 140.0,
            "attributable_revenue": 20.38,
            "incremental_profit": -119.62,
        },
        impact=119.62,
        relationship="direct",
    )

    story = await _service().project_business_story(platform, incident_id, goal)

    assert story is not None
    assert "Incremental profit is -$119.62" in story["business_impact"]


# --- the projection contradicts the planner's prose when it has to -------------------------------


def test_projection_says_when_the_action_leaves_a_constraint_unmet():
    """``why_selected`` is model prose; the simulation gets the last word.

    A real run rendered "reducing stockout probability below the 0.1
    constraint" — the planner's own hypothesis — two lines above a projected
    59%. The gate was never fooled (it reads the simulated number), but the
    merchant was reading a panel that contradicted itself.
    """
    plan = {"simulation": {"stockout_probability": 0.59}}
    goal = {"risk_constraints": {"maximum_stockout_probability_after_action": 0.1}}
    assert _service()._unmet_constraint_note(plan, goal) == (
        "This does not bring stockout risk within the goal's 10% limit."
    )


def test_projection_stays_quiet_when_the_action_meets_the_constraint():
    plan = {"simulation": {"stockout_probability": 0.04}}
    goal = {"risk_constraints": {"maximum_stockout_probability_after_action": 0.1}}
    assert _service()._unmet_constraint_note(plan, goal) is None


def test_projection_says_when_the_action_breaks_the_margin_floor():
    """Fires alone, so it must read as a whole sentence on its own."""
    plan = {"simulation": {"expected_gross_margin_pct": 0.28}}
    goal = {"hard_constraints": {"minimum_gross_margin_pct": 0.32}}
    assert _service()._unmet_constraint_note(plan, goal) == (
        "Projected gross margin stays under the goal's 32% floor."
    )


def test_projection_has_nothing_to_check_without_a_goal():
    plan = {"simulation": {"stockout_probability": 0.99}}
    assert _service()._unmet_constraint_note(plan, None) is None


# --- update_product_status reads as a sales decision, not a flag flip ---------------------------


@pytest.mark.parametrize(
    ("active", "selected_action", "what_changed"),
    [
        pytest.param(
            False,
            "Stop selling Herbal Shampoo until stock recovers.",
            "Herbal Shampoo was taken off sale.",
            id="off-sale",
        ),
        pytest.param(
            True,
            "Put Herbal Shampoo back on sale.",
            "Herbal Shampoo went back on sale.",
            id="back-on-sale",
        ),
    ],
)
async def test_product_status_story_names_the_product_and_the_direction(
    platform, active, selected_action, what_changed
):
    """The merchant reads the product's name and what happened to it — never
    ``active: false`` — for both directions of the switch."""
    goal = await _seed_inventory_story(platform)
    await platform.store.patch(
        "plans",
        "plan_price",
        {
            "steps": [
                {
                    "step": 1,
                    "tool": "update_product_status",
                    "parameters": {"sku": "SKU-1", "active": active},
                }
            ]
        },
    )
    await platform.store.patch(
        "actions",
        "act_story",
        {
            "tool": "update_product_status",
            "parameters": {"sku": "SKU-1", "active": active},
            "before_state": {"sku": "SKU-1", "active": not active},
            "after_state": {"sku": "SKU-1", "active": active},
        },
    )

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["decision"]["selected_action"] == selected_action
    assert story["actions"][0]["what_changed"] == what_changed
    assert "SKU-1" not in selected_action + what_changed


async def test_restock_success_projects_the_merchant_follow_up(platform):
    """``request_restock`` is the one tool the owner must finish by hand (the
    real supplier order), so the story carries a structured hand-off the
    Console can render as a card — every value a persisted field, no
    economics recomputed."""
    goal = await _seed_inventory_story(platform)
    await platform.store.patch(
        "actions",
        "act_story",
        {
            "tool": "request_restock",
            "parameters": {"sku": "SKU-1", "units": 10, "lead_time_days": 3},
            "before_state": {"sku": "SKU-1", "on_hand": 2, "inbound": []},
            "after_state": {
                "sku": "SKU-1",
                "on_hand": 2,
                "inbound": [{"eta": "2026-09-02", "quantity": 10}],
            },
        },
    )

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["actions"][0]["merchant_follow_up"] == {
        "kind": "restock_confirmation",
        "sku": "SKU-1",
        "product_name": "Herbal Shampoo",
        "units": 10,
        "lead_time_days": 3,
        "eta": "2026-09-02",
    }


async def test_restock_follow_up_picks_this_actions_lot_among_several(platform):
    """Another actor's lot may sit in the same ``inbound`` list; the ETA comes
    from the lot whose quantity matches this action, latest if tied, and is
    absent when the lot was not persisted."""
    goal = await _seed_inventory_story(platform)
    await platform.store.patch(
        "actions",
        "act_story",
        {
            "tool": "request_restock",
            "parameters": {"sku": "SKU-1", "units": 10},
            "before_state": {"sku": "SKU-1"},
            "after_state": {
                "sku": "SKU-1",
                "inbound": [
                    {"eta": "2026-09-01", "quantity": 10},
                    {"eta": "2026-09-04", "quantity": 25},
                    {"eta": "2026-09-03", "quantity": 10},
                ],
            },
        },
    )

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    follow_up = story["actions"][0]["merchant_follow_up"]
    assert follow_up["eta"] == "2026-09-03"
    assert follow_up["lead_time_days"] is None

    await platform.store.patch("actions", "act_story", {"after_state": {"sku": "SKU-1"}})
    story = await _service().project_business_story(platform, INCIDENT_ID, goal)
    assert story is not None
    assert story["actions"][0]["merchant_follow_up"]["eta"] is None


async def test_other_tools_carry_no_merchant_follow_up(platform):
    """The key is always present so the shape is stable; only a successful
    restock fills it."""
    goal = await _seed_inventory_story(platform)  # act_story is update_product_price

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert "merchant_follow_up" in story["actions"][0]
    assert story["actions"][0]["merchant_follow_up"] is None


async def test_failed_restock_carries_no_merchant_follow_up(platform):
    goal = await _seed_inventory_story(platform)
    await platform.store.patch(
        "actions",
        "act_story",
        {
            "tool": "request_restock",
            "status": "FAILED",
            "parameters": {"sku": "SKU-1", "units": 10, "lead_time_days": 3},
            "after_state": {"sku": "SKU-1", "inbound": [{"eta": "2026-09-02", "quantity": 10}]},
        },
    )

    story = await _service().project_business_story(platform, INCIDENT_ID, goal)

    assert story is not None
    assert story["actions"][0]["merchant_follow_up"] is None
