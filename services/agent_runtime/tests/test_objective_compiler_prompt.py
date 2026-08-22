"""ObjectiveCompiler prompt v2: explicit units so a real model emits valid drafts.

A live gpt-5.6-luna compile emitted ``minimum_gross_margin_pct: 28.0`` (the
validator wants the fraction 0.28) and ``maximum_price_change_pct_per_action:
0.0`` (outside ``(0, 0.5]``) because the v1 prompt never stated units or
defaults — the fake backend always emitted fractions, masking the gap.
"""

from margvia_agents.agents import objective_compiler
from margvia_agents.graph import STAGE_MARKER_PREFIX
from margvia_agents.llm import fake
from margvia_domain import TOOL_NAMES


def test_prompt_v2_states_fraction_units_and_bounds() -> None:
    instruction = objective_compiler.INSTRUCTION
    assert objective_compiler.PROMPT_TEMPLATE_VERSION == "v2"
    assert instruction.startswith(f"{STAGE_MARKER_PREFIX}ObjectiveCompiler")
    # The exact failure modes seen live must be ruled out in the prompt text.
    assert '"28%" means 0.28' in instruction
    assert "(0.0, 0.5]" in instruction
    # Defaults for every unstated field, matching the fake backend's constants.
    for default in ("0.25", "300.0", "0.08", "0.15", "0.10", "0.20", "200.0", "0.60"):
        assert default in instruction, f"default {default} missing from prompt"


def test_prompt_lists_the_allowed_actions_verbatim() -> None:
    instruction = objective_compiler.INSTRUCTION
    for name in objective_compiler.COMPILER_ALLOWED_ACTIONS:
        assert name in instruction
    assert "rollback_action" not in instruction


def test_allowed_actions_have_a_single_source_of_truth() -> None:
    actions = objective_compiler.COMPILER_ALLOWED_ACTIONS
    assert fake.COMPILER_ALLOWED_ACTIONS is actions
    assert len(actions) == 11
    assert set(actions) <= TOOL_NAMES
    assert "rollback_action" not in actions
