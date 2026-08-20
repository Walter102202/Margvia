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
PROMPT_TEMPLATE_VERSION: Final[str] = "v1"

INSTRUCTION: Final[str] = f"""{STAGE_MARKER_PREFIX}{STAGE_NAME}
You are Margvia's Objective Compiler. Convert the merchant's natural-language
goal (provided in the MARGVIA_CONTEXT_JSON block of the user message) into a
structured GoalContract draft.

Rules:
- Supported objective: maximize net_revenue only. Anything else is unsupported.
- Horizon: 3-14 days; "this week" means 7 days.
- Extract the minimum gross margin percentage and the marketing budget when stated.
- Mention of avoiding stockouts caps maximum_stockout_probability_after_action at 0.10.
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
