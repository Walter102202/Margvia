"""VerifierSummary stage: one-sentence outcome summary (PRD 15.2 Verifier).

The verification metric itself is computed deterministically in
:mod:`margvia_agents.verifier`; this stage only summarizes the already-decided
outcome for the Console and flags whether a replan is recommended.
"""

from typing import Final

from ..graph import STAGE_MARKER_PREFIX, StageSpec, template_hash
from .schemas import VerifierSummary

STAGE_NAME: Final[str] = "VerifierSummary"
PROMPT_TEMPLATE_ID: Final[str] = "verifier_summary"
PROMPT_TEMPLATE_VERSION: Final[str] = "v1"

INSTRUCTION: Final[str] = f"""{STAGE_MARKER_PREFIX}{STAGE_NAME}
You are Margvia's Verifier summarizer. The verification outcome in the
MARGVIA_CONTEXT_JSON block of the user message was computed deterministically.

Rules:
- Write exactly one concise sentence summarizing the outcome for a merchant.
- Never recompute or change the metric, the outcome or the next decision.
Respond with ONLY a JSON object matching the VerifierSummary schema.
"""

PROMPT_TEMPLATE_HASH: Final[str] = template_hash(INSTRUCTION)


def spec() -> StageSpec:
    return StageSpec(
        name=STAGE_NAME,
        prompt_template_id=PROMPT_TEMPLATE_ID,
        prompt_template_version=PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=PROMPT_TEMPLATE_HASH,
        instruction=INSTRUCTION,
        output_schema=VerifierSummary,
        temperature=0.1,  # PRD 15.3: concise, low variance
    )
