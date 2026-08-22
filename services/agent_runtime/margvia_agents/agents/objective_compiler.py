"""ObjectiveCompiler stage: natural language -> GoalContract draft (PRD 10, 15.2).

The stage never activates a goal and never invents unsupported behavior: an
unsupported objective is returned explicitly (``supported=false``) and the
deterministic validator (:func:`margvia_domain.validate_contract`) runs after
the LLM draft (build plan Task 3.3 endpoint contract).
"""

from typing import Final

from ..graph import STAGE_MARKER_PREFIX, StageSpec, template_hash
from .schemas import CompiledGoal

STAGE_NAME: Final[str] = "ObjectiveCompiler"
PROMPT_TEMPLATE_ID: Final[str] = "objective_compiler"
PROMPT_TEMPLATE_VERSION: Final[str] = "v2"

# The 11 actions a compiled goal may allow (PRD 10.2): every ToolName except
# rollback_action, which only the verifier path may invoke. Single source of
# truth — the fake backend imports this list.
COMPILER_ALLOWED_ACTIONS: Final[list[str]] = [
    "update_product_price",
    "update_product_discount",
    "create_bundle",
    "pause_bundle",
    "replace_bundle_product",
    "reorder_storefront",
    "set_featured_product",
    "create_campaign",
    "pause_campaign",
    "update_free_shipping_threshold",
    "update_checkout_message",
]

# v2: explicit units, bounds and defaults. A live model emitted "28%" as 28.0
# (the validator wants the fraction 0.28) and a price-change cap of 0.0
# (outside (0.0, 0.5]) because v1 never stated units — the fake backend always
# emitted fractions, so the gap only surfaced on a real backend.
INSTRUCTION: Final[str] = f"""{STAGE_MARKER_PREFIX}{STAGE_NAME}
You are Margvia's Objective Compiler. Convert the merchant's natural-language
goal (provided in the MARGVIA_CONTEXT_JSON block of the user message) into a
structured GoalContract draft.

Rules:
- Supported objective: maximize net_revenue only. Anything else is unsupported.
- horizon_days must be 3-14; "this week" means 7 days.
- UNITS: every percentage and probability field is a FRACTION strictly between
  0 and 1 — "28%" means 0.28, never 28.0. Money fields are plain dollars.
- hard_constraints: minimum_gross_margin_pct is a fraction in (0, 1); default
  0.25 when the merchant does not state a margin. maximum_marketing_spend is
  in dollars; default 300.0 when no budget is stated.
- risk_constraints — use these defaults for anything the merchant does not
  state, and never emit 0.0 for a maximum:
  - maximum_price_change_pct_per_action: 0.08, must stay in (0.0, 0.5]
  - maximum_discount_pct: the smaller of 0.15 and half the minimum margin
  - maximum_stockout_probability_after_action: 0.10 when the merchant wants to
    avoid stockouts, otherwise 0.20
  - maximum_expected_downside: 200.0 (dollars)
  - minimum_plan_confidence: 0.60
- allowed_actions must be exactly this list, in this order:
  {", ".join(COMPILER_ALLOWED_ACTIONS)}
- Never activate the goal; never invent constraints that were not stated or defaulted.
- If the objective is unsupported or ambiguous, set supported=false and explain why.
Respond with ONLY a JSON object matching the CompiledGoal schema.
"""

PROMPT_TEMPLATE_HASH: Final[str] = template_hash(INSTRUCTION)


def spec() -> StageSpec:
    return StageSpec(
        name=STAGE_NAME,
        prompt_template_id=PROMPT_TEMPLATE_ID,
        prompt_template_version=PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=PROMPT_TEMPLATE_HASH,
        instruction=INSTRUCTION,
        output_schema=CompiledGoal,
        temperature=0.1,  # PRD 15.3: low variance
    )
