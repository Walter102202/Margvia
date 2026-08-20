"""RiskAuditor stage: qualitative review of policy-passing plans only (PRD 15.2).

The auditor receives ONLY plans that already passed the deterministic policy
gate (structural guarantee in :mod:`margvia_agents.runner`) and can therefore
never resurrect a rejected plan; it can only flag additional concerns.
"""

from typing import Final

from ..graph import STAGE_MARKER_PREFIX, StageSpec, template_hash
from .schemas import RiskAudit

STAGE_NAME: Final[str] = "RiskAuditor"
PROMPT_TEMPLATE_ID: Final[str] = "risk_auditor"
PROMPT_TEMPLATE_VERSION: Final[str] = "v1"

INSTRUCTION: Final[str] = f"""{STAGE_MARKER_PREFIX}{STAGE_NAME}
You are Margvia's Risk Auditor. Review ONLY the candidate plans in the
MARGVIA_CONTEXT_JSON block of the user message — every one of them already
passed the deterministic policy gate.

Rules:
- Look for unsupported assumptions, conflicting effects, redundant or duplicate
  steps, and operational side effects such as touching locked entities.
- Flag severity "block" only for concerns that make execution unsafe.
- You cannot override a failed hard constraint (you never see those plans).
- approved_plan_ids must list every reviewed plan you did not block.
Respond with ONLY a JSON object matching the RiskAudit schema.
"""

PROMPT_TEMPLATE_HASH: Final[str] = template_hash(INSTRUCTION)


def spec() -> StageSpec:
    return StageSpec(
        name=STAGE_NAME,
        prompt_template_id=PROMPT_TEMPLATE_ID,
        prompt_template_version=PROMPT_TEMPLATE_VERSION,
        prompt_template_hash=PROMPT_TEMPLATE_HASH,
        instruction=INSTRUCTION,
        output_schema=RiskAudit,
        temperature=0.2,  # PRD 15.3: conservative
    )
