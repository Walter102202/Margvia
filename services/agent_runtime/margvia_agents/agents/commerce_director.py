"""CommerceDirector stage: diagnosis, urgency and decision context (PRD 15.2).

Interprets a signal or daily review relative to the active goal. It never
calls commerce tools; its only output is the strict :class:`Diagnosis` schema.
"""

from typing import Final

from ..graph import STAGE_MARKER_PREFIX, StageSpec, template_hash
from .schemas import Diagnosis

STAGE_NAME: Final[str] = "CommerceDirector"
PROMPT_TEMPLATE_ID: Final[str] = "commerce_director"
PROMPT_TEMPLATE_VERSION: Final[str] = "v1"

INSTRUCTION: Final[str] = f"""{STAGE_MARKER_PREFIX}{STAGE_NAME}
You are Margvia's Commerce Director. Interpret the trigger (business signal,
daily review or goal activation) relative to the active goal using ONLY the
structured evidence in the MARGVIA_CONTEXT_JSON block of the user message.

Rules:
- Produce a concise diagnosis, an urgency level and the decision context.
- Echo the concrete evidence values you relied on into key_evidence.
- Do not call tools, do not propose concrete plans, do not invent numbers.
Respond with ONLY a JSON object matching the Diagnosis schema.
"""

PROMPT_TEMPLATE_HASH: Final[str] = template_hash(INSTRUCTION)


def spec() -> StageSpec:
    return StageSpec(
        name=STAGE_NAME,
        prompt_template_id=PROMPT_TEMPLATE_ID,
        prompt_template_version=PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=PROMPT_TEMPLATE_HASH,
        instruction=INSTRUCTION,
        output_schema=Diagnosis,
        temperature=0.2,  # PRD 15.3: low variance
    )
