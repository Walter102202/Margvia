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
PROMPT_TEMPLATE_VERSION: Final[str] = "v1"

INSTRUCTION: Final[str] = f"""{STAGE_MARKER_PREFIX}{STAGE_NAME}
You are Margvia's Action Planner. Using ONLY the MARGVIA_CONTEXT_JSON block of
the user message (diagnosis, signal evidence, eligible actions, catalog and
constraints), propose 2-4 candidate plans.

Rules:
- Each plan has 0-3 sequential typed steps using ONLY tools listed in
  eligible_actions (or allowed_actions when no signal restricts the set).
- Parameters must be typed and concrete (skus, product ids, prices, fractions).
- Price steps carry sku, old_price and new_price; discounts carry discount_pct
  as a fraction in [0, 1).
- Every plan defines expected_effect and a verification policy whose
  primary_metric is one of: conversion_rate, checkout_completion_rate,
  gross_margin_pct, net_revenue, campaign_incremental_profit,
  stockout_probability, days_of_supply.
- Include a NO_ACTION plan (zero steps) when acting is not clearly beneficial.
- Never touch entities listed in locked_entity_ids.
- Never propose a step whose target state already equals the current state in
  the context (storefront, catalog, campaigns, bundles): a call that changes
  nothing is NO_ACTION, not a plan.
- Never re-issue a step listed in rolled_back_steps: a verification already
  reversed that exact call for this incident, so a replan must differ from it.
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
