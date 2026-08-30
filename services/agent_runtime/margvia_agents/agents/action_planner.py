"""ActionPlanner stage: two to four typed candidate plans (PRD 15.2).

Each plan has zero to three sequential typed steps, an expected effect and a
verification policy. ``NO_ACTION`` (an empty-step plan) must be included when
acting is not clearly beneficial. The deterministic layer mints plan IDs,
simulates, gates and ranks — the planner only proposes.
"""

from typing import Final

from ..graph import STAGE_MARKER_PREFIX, StageSpec, template_hash
from .schemas import CandidatePlanSet

STAGE_NAME: Final[str] = "ActionPlanner"
PROMPT_TEMPLATE_ID: Final[str] = "action_planner"
PROMPT_TEMPLATE_VERSION: Final[str] = "v7"

INSTRUCTION: Final[str] = f"""{STAGE_MARKER_PREFIX}{STAGE_NAME}
You are Margvia's Action Planner. Using ONLY the MARGVIA_CONTEXT_JSON block of
the user message (diagnosis, signal evidence, eligible actions, catalog and
constraints), propose AT LEAST 2 and at most 4 candidate plans.

Rules:
- You MUST return a minimum of 2 plans; a single-plan response is a schema
  violation. ALWAYS include exactly one NO_ACTION plan (zero steps) whose
  hypothesis justifies why not intervening is a defensible alternative. Even
  when one intervention is clearly right, return it PLUS the NO_ACTION plan:
  the deterministic ranking needs alternatives to compare.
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
  For update_checkout_message, template_id must be one of:
  free_shipping_nudge, low_stock_urgency, bundle_promo, reassurance,
  seasonal_offer, default.
- Price steps carry sku, old_price and new_price; discounts carry discount_pct
  as a fraction in [0, 1).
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


def spec() -> StageSpec:
    return StageSpec(
        name=STAGE_NAME,
        prompt_template_id=PROMPT_TEMPLATE_ID,
        prompt_template_version=PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=PROMPT_TEMPLATE_HASH,
        instruction=INSTRUCTION,
        output_schema=CandidatePlanSet,
        temperature=0.7,  # PRD 15.3: controlled diversity
    )
