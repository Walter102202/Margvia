"""ActionPlanner stage: two to four typed candidate plans (PRD 15.2).

Each plan has zero to three sequential typed steps, an expected effect and a
verification policy. ``NO_ACTION`` (an empty-step plan) must be included when
acting is not clearly beneficial. The deterministic layer mints plan IDs,
simulates, gates and ranks — the planner only proposes.
"""

from typing import Any, Final

from ..graph import STAGE_MARKER_PREFIX, StageSpec, template_hash
from .schemas import CandidatePlanSet, PlannedPlan

STAGE_NAME: Final[str] = "ActionPlanner"
PROMPT_TEMPLATE_ID: Final[str] = "action_planner"
PROMPT_TEMPLATE_VERSION: Final[str] = "v9"

INSTRUCTION: Final[str] = f"""{STAGE_MARKER_PREFIX}{STAGE_NAME}
You are Margvia's Action Planner. Using ONLY the MARGVIA_CONTEXT_JSON block of
the user message (diagnosis, signal evidence, eligible actions, catalog and
constraints), propose AT LEAST 2 and at most 4 candidate plans.

Rules:
- You MUST return a minimum of 2 plans; a single-plan response is a schema
  violation. When any action plan is proposed, ALWAYS include exactly one
  NO_ACTION plan (zero steps) whose hypothesis justifies why not intervening is
  a defensible alternative. Even when one intervention is clearly right,
  return it PLUS the NO_ACTION plan: the deterministic ranking needs
  alternatives to compare.
- When eligible_actions is empty, return at least 2 distinct zero-step
  observation/NO_ACTION alternatives and no action step. Likewise, on a
  daily_review with signal=null and a low-urgency diagnosis showing no material
  deviation or constraint at risk, return only zero-step alternatives. The
  presence of allowed_actions describes authority, not evidence that an action
  is justified; never invent proactive work merely because a tool is allowed.
- Each plan has 0-3 sequential typed steps using ONLY tools listed in
  eligible_actions (or allowed_actions when no signal restricts the set).
- Parameters must be typed and concrete (skus, product ids, prices, fractions)
  and must contain EXACTLY the fields the named tool accepts — no extra keys
  (e.g. set_featured_product takes ONLY product_id; reorder_storefront takes
  ONLY featured_ids, a list of product ids in the desired order).
- Exact executable parameter fields (fields marked optional may be omitted):
  update_product_price -> [sku, new_price]; update_product_discount -> [sku,
  discount_pct]; create_bundle -> [product_skus, bundle_price, title, optional
  bundle_id]; pause_bundle -> [bundle_id]; replace_bundle_product -> [bundle_id,
  old_sku, new_sku]; reorder_storefront -> [featured_ids];
  set_featured_product -> [product_id]; create_campaign -> [segment_id,
  product_or_bundle_id, offer_pct, daily_budget, optional campaign_id];
  pause_campaign -> [campaign_id]; update_free_shipping_threshold -> [threshold];
  update_checkout_message -> [template_id, message]; request_restock -> [sku,
  units, lead_time_days]; update_product_status -> [sku, active];
  rollback_action -> [action_id, optional requested_by].
  update_product_status takes a product off sale (active=false) or puts it back
  on sale (active=true); it is the only way to stop the store accepting orders
  it cannot fill. Propose it only when the stock cannot cover the horizon and
  the levers that keep the product selling do not close the gap, and never with
  the value the catalog already shows for that sku.
  If an inventory_plan_at_risk has positive unserved_forecast_demand (or
  forecast_demand_until_goal_end greater than available_inventory),
  update_product_status is eligible, and request_restock is NOT eligible, you
  MUST include a candidate with update_product_status(active=false) for every
  affected SKU that is currently active and not in locked_entity_ids. Never
  re-pause an inactive product or touch a locked product. A price or storefront
  change is not a substitute candidate; deterministic simulation and ranking
  decide which alternative wins.
  For update_checkout_message, template_id must be one of:
  free_shipping_nudge, low_stock_urgency, bundle_promo, reassurance,
  seasonal_offer, default.
- Price steps carry sku, old_price and new_price; discounts carry discount_pct
  as a fraction in [0, 1).
- When a campaign_underperforming signal allows both pause_campaign and
  create_campaign, segments is non-empty, and the failing campaign exposes a
  product_or_bundle_id, include BOTH a pause-only intervention and a replacement
  intervention: pause the failing campaign, then create a campaign for that same
  target. Use a segment_id from segments exactly as shown; never invent a segment
  or target.
  The deterministic simulator, policy gate and ranking still decide whether
  that candidate is preferable to pausing without replacement, changing the
  offer, or NO_ACTION.
- Every plan defines expected_effect and a verification policy whose
  primary_metric is one of: conversion_rate, checkout_completion_rate,
  gross_margin_pct, net_revenue, campaign_incremental_profit,
  stockout_probability, days_of_supply.
- Never touch entities listed in locked_entity_ids.
- Never propose a step whose target state already equals the current state in
  the context (storefront, catalog, campaigns, bundles): a call that changes
  nothing is NO_ACTION, not a plan.
- Never re-issue a step listed in rolled_back_steps: a verification already
  reversed that exact call for this incident, so a replan must differ from it.
- On a goal_activated run, campaigns that were already running when the goal
  was activated count against the marketing budget from activation onward, so
  inheriting them is itself a decision. Evaluate every active campaign in
  campaigns: keep it (propose no step for it) when its incremental_profit is
  positive or unknown, and propose pause_campaign for it when incremental_profit
  is negative. Say in the hypothesis which campaigns you kept and why.
- A plan that pauses a campaign MUST verify on gross_margin_pct, never on
  campaign_incremental_profit: a paused campaign stops being observed, so its
  own profit can no longer be read once the pause lands and the verification
  could only be inconclusive. The same rule holds for any step that stops an
  entity being measured — verify on a metric the store still reports afterwards.
- prior_outcomes is what this goal already tried, per entity, and how each
  attempt verified (verification_outcome, observed_delta, rolled_back). Never
  propose a step whose tool acts on an entity where the same tool verified
  HARMFUL or was rolled back, unless your step moves in the opposite
  direction (e.g. a price increase after a harmful decrease). When you drop a
  candidate for this reason, say so in the hypothesis of the plan you keep,
  naming the entity and the prior outcome.
- A rolled-back row also carries attribution: "environment" means the metric
  did not recover once the change was undone, so the decline was not caused by
  that call and the entity is NOT barred (you may still choose not to repeat
  it; post_rollback_delta holds the numbers); "action" means it recovered, so
  the call was the cause; "pending" means the read has not landed — treat it
  as barred.
Respond with ONLY a JSON object matching the CandidatePlanSet schema.
"""

PROMPT_TEMPLATE_HASH: Final[str] = template_hash(INSTRUCTION)


def _is_pause_only(plan: PlannedPlan, campaign_id: str) -> bool:
    return len(plan.steps) == 1 and plan.steps[0].step == 1 and (
        plan.steps[0].tool == "pause_campaign"
        and plan.steps[0].parameters.get("campaign_id") == campaign_id
    )


def _is_replacement(
    plan: PlannedPlan,
    *,
    campaign_id: str,
    target_id: str,
    segment_ids: frozenset[str],
) -> bool:
    if len(plan.steps) != 2 or sorted(step.step for step in plan.steps) != [1, 2]:
        return False
    pause, create = sorted(plan.steps, key=lambda step: step.step)
    return (
        pause.tool == "pause_campaign"
        and pause.parameters.get("campaign_id") == campaign_id
        and create.tool == "create_campaign"
        and create.parameters.get("product_or_bundle_id") == target_id
        and create.parameters.get("segment_id") in segment_ids
    )


def spec(context: dict[str, Any] | None = None) -> StageSpec:
    """Stage spec, binding the real-model campaign-alternative contract when applicable."""
    projected = context or {}
    enforce_eligible_tools = context is not None and "eligible_actions" in projected

    def _validate(output: CandidatePlanSet) -> None:
        # The NO_ACTION guarantee (PRD 15.2). The prompt demands it, but
        # ``CandidatePlanSet`` only counts plans, so a real provider could return
        # action plans alone and nothing downstream would notice. Doing nothing
        # stays reachable either way — ``Ranking.selected is None`` means NO_ACTION
        # when nothing scores above zero — but the merchant-visible alternative,
        # carrying the model's own reason for not intervening, would be missing
        # from the decision record. A zero-step-only set is already that answer,
        # so the rule fires only once an action is actually on the table.
        if any(plan.steps for plan in output.plans) and all(
            plan.steps for plan in output.plans
        ):
            raise ValueError(
                "planner proposed action plans without a NO_ACTION alternative: "
                "one candidate must have zero steps"
            )
        signal = projected.get("signal") or {}
        eligible = set(projected.get("eligible_actions") or [])
        if enforce_eligible_tools:
            ineligible = sorted(
                {
                    step.tool
                    for plan in output.plans
                    for step in plan.steps
                    if step.tool not in eligible
                }
            )
            if ineligible:
                raise ValueError(
                    "planner proposed tools that are not eligible for this run: "
                    f"{ineligible}"
                )
        evidence = signal.get("evidence") or {}
        available = evidence.get("available_inventory")
        forecast = evidence.get("forecast_demand_until_goal_end")
        unserved = evidence.get("unserved_forecast_demand")
        inventory_deficit = (
            isinstance(unserved, int | float)
            and not isinstance(unserved, bool)
            and unserved > 0
        ) or (
            isinstance(available, int | float)
            and not isinstance(available, bool)
            and isinstance(forecast, int | float)
            and not isinstance(forecast, bool)
            and forecast > available
        )
        if (
            signal.get("type") == "inventory_plan_at_risk"
            and inventory_deficit
            and "update_product_status" in eligible
            and "request_restock" not in eligible
        ):
            catalog = [
                row for row in projected.get("catalog") or [] if isinstance(row, dict)
            ]
            id_to_sku = {
                str(identifier): str(row["sku"])
                for row in catalog
                if row.get("sku")
                for identifier in (row.get("sku"), row.get("product_id"))
                if identifier
            }
            catalog_by_sku = {str(row["sku"]): row for row in catalog if row.get("sku")}
            affected_skus = {
                id_to_sku.get(str(identifier), str(identifier))
                for identifier in signal.get("entity_ids") or []
            }
            locked_skus = {
                id_to_sku.get(str(identifier), str(identifier))
                for identifier in projected.get("locked_entity_ids") or []
            }
            required_stop_skus = {
                sku
                for sku in affected_skus - locked_skus
                if catalog_by_sku.get(sku, {}).get("active") is not False
            }
            stopped_skus = {
                str(step.parameters.get("sku"))
                for plan in output.plans
                for step in plan.steps
                if step.tool == "update_product_status"
                and step.parameters.get("active") is False
                and step.parameters.get("sku")
            }
            missing_stop_skus = required_stop_skus - stopped_skus
            if missing_stop_skus:
                raise ValueError(
                    "inventory deficit without eligible restock requires a stop-selling "
                    f"candidate for affected active, unlocked SKUs: {sorted(missing_stop_skus)}"
                )
        segments = projected.get("segments") or []
        if (
            signal.get("type") != "campaign_underperforming"
            or not {"pause_campaign", "create_campaign"} <= eligible
            or not segments
        ):
            return
        entity_ids = set(signal.get("entity_ids") or [])
        failing = next(
            (
                campaign
                for campaign in projected.get("campaigns") or []
                if campaign.get("campaign_id") in entity_ids
                and campaign.get("product_or_bundle_id")
            ),
            None,
        )
        if failing is None:
            return
        campaign_id = str(failing["campaign_id"])
        target_id = str(failing["product_or_bundle_id"])
        segment_ids = frozenset(str(segment["segment_id"]) for segment in segments)
        if not any(_is_pause_only(plan, campaign_id) for plan in output.plans):
            raise ValueError(
                "campaign_underperforming requires a pause-only candidate for "
                f"{campaign_id}"
            )
        if not any(
            _is_replacement(
                plan,
                campaign_id=campaign_id,
                target_id=target_id,
                segment_ids=segment_ids,
            )
            for plan in output.plans
        ):
            raise ValueError(
                "campaign_underperforming requires a replacement campaign candidate "
                f"for {campaign_id} targeting {target_id}"
            )

    return StageSpec(
        name=STAGE_NAME,
        prompt_template_id=PROMPT_TEMPLATE_ID,
        prompt_template_version=PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=PROMPT_TEMPLATE_HASH,
        instruction=INSTRUCTION,
        output_schema=CandidatePlanSet,
        temperature=0.7,  # PRD 15.3: controlled diversity
        post_validate=_validate,
    )
