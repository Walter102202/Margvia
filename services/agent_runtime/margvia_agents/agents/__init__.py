"""LLM stage definitions: one ADK ``LlmAgent`` per stage with a strict output schema.

Each stage module exposes:

- ``STAGE_NAME`` — the ``MARGVIA_STAGE`` marker value;
- ``PROMPT_TEMPLATE_ID`` / ``PROMPT_TEMPLATE_VERSION`` / ``PROMPT_TEMPLATE_HASH`` —
  versioned prompt-template metadata persisted on every ModelCallSummary (PRD 24.5);
- ``INSTRUCTION`` — the static instruction template embedding the stage marker;
- ``spec()`` — the :class:`margvia_agents.graph.StageSpec` used by the stage invoker.
"""

from . import (  # noqa: F401
    action_planner,
    commerce_director,
    incident_directive_compiler,
    morning_brief,
    objective_compiler,
    risk_auditor,
    verifier_summary,
)
