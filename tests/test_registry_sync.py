"""Cross-registry sync guards for the fan-out points of tools, detectors and stages.

Adding a gateway tool or a detector fans out across registries in several packages,
and two of those points fail SILENTLY when missed: the simulator treats a tool with
no ``_EFFECTS`` entry as a no-op, and the fake LLM never plans a tool it does not
know, so nothing local ever exercises it. These tests turn every known fan-out
point into an immediate, named failure. The full checklists live in CLAUDE.md
("Adding a tool / adding a detector").
"""

import json
import re
from datetime import datetime
from pathlib import Path

from margvia_agents.agents import (
    action_planner,
    commerce_director,
    objective_compiler,
    risk_auditor,
    verifier_summary,
)
from margvia_agents.agents.schemas import COMPILER_ALLOWED_ACTIONS
from margvia_agents.llm.fake import _STAGE_GENERATORS
from margvia_detectors import REGISTRY
from margvia_domain.enums import SIGNAL_TYPES, TOOL_NAMES
from margvia_domain.summaries import (
    DIRECT_CONSTRAINT_BY_SIGNAL,
    INDIRECT_EXPLANATION_BY_SIGNAL,
)
from margvia_signals.pipeline import PRIORITY_BY_SIGNAL_TYPE
from margvia_sim.effects import _EFFECTS
from margvia_tools.catalog import TOOL_CATALOG

REPO_ROOT = Path(__file__).resolve().parents[1]

#: Every file that pins the seed anchor, with the pattern that extracts it.
_DATETIME_ANCHOR = re.compile(
    r"^ANCHOR = datetime\((\d+), (\d+), (\d+), (\d+), (\d+), tzinfo=UTC\)$", re.MULTILINE
)
_STRING_ANCHOR = re.compile(r'^DEFAULT_ANCHOR = "([0-9T:+-]+)"$', re.MULTILINE)
ANCHOR_SITES = {
    "tests/conftest.py": _DATETIME_ANCHOR,
    "tests/integration/_harness.py": _DATETIME_ANCHOR,
    "evals/runner.py": _DATETIME_ANCHOR,
    "scenarios/seed_store/generate.py": _STRING_ANCHOR,
}


def _anchor_of(rel_path: str, pattern: re.Pattern[str]) -> datetime:
    match = pattern.search((REPO_ROOT / rel_path).read_text(encoding="utf-8"))
    assert match, f"{rel_path}: anchor definition not found — update ANCHOR_SITES if it moved"
    if pattern is _STRING_ANCHOR:
        return datetime.fromisoformat(match.group(1))
    year, month, day, hour, minute = (int(g) for g in match.groups())
    return datetime(year, month, day, hour, minute).replace(tzinfo=None)


def test_anchor_is_identical_across_all_four_definition_sites():
    """The seed anchor is defined independently in four files; they must agree."""
    anchors = {
        rel_path: _anchor_of(rel_path, pattern).replace(tzinfo=None)
        for rel_path, pattern in ANCHOR_SITES.items()
    }
    distinct = set(anchors.values())
    assert len(distinct) == 1, f"ANCHOR values diverge: {anchors}"


def test_every_tool_is_in_the_gateway_catalog():
    assert set(TOOL_CATALOG) == TOOL_NAMES


def test_every_tool_has_a_simulation_effect():
    """A tool missing from ``_EFFECTS`` simulates as a silent no-op — never allow that."""
    assert set(_EFFECTS) == TOOL_NAMES


def test_compiler_allowed_actions_cover_every_plannable_tool():
    """``rollback_action`` is gateway-internal; every other tool must be plannable."""
    assert set(COMPILER_ALLOWED_ACTIONS) == TOOL_NAMES - {"rollback_action"}


def test_fake_llm_generates_for_every_adk_stage():
    """A stage the fake backend does not know can only be exercised on Vertex."""
    stage_names = {
        module.spec().name
        for module in (
            objective_compiler,
            commerce_director,
            action_planner,
            risk_auditor,
            verifier_summary,
        )
    }
    assert set(_STAGE_GENERATORS) == stage_names


def test_every_signal_type_maps_to_an_incident_priority():
    """``priority_for`` does a hard lookup; a missing entry is a runtime KeyError."""
    assert set(PRIORITY_BY_SIGNAL_TYPE) == SIGNAL_TYPES


def test_every_signal_type_has_goal_relevance_wording():
    """``goal_relevance_wording`` does a hard lookup on the live emission path;
    a signal type missing from both tables is a runtime KeyError in materiality."""
    assert (
        set(DIRECT_CONSTRAINT_BY_SIGNAL) | set(INDIRECT_EXPLANATION_BY_SIGNAL)
    ) == SIGNAL_TYPES
    assert not set(DIRECT_CONSTRAINT_BY_SIGNAL) & set(INDIRECT_EXPLANATION_BY_SIGNAL)


def test_detector_signal_types_match_the_domain_enum():
    assert {detector.signal_type for detector in REGISTRY.values()} == SIGNAL_TYPES


def test_every_detector_has_committed_config():
    config = json.loads(
        (REPO_ROOT / "scenarios/seed_store/data/detector_config.json").read_text(encoding="utf-8")
    )
    missing = set(REGISTRY) - set(config)
    assert not missing, f"detectors without detector_config.json entries: {sorted(missing)}"


def _web_union_members(type_name: str) -> set[str]:
    text = (REPO_ROOT / "apps/web/src/lib/types.ts").read_text(encoding="utf-8")
    match = re.search(rf"export type {type_name} =([^;]+);", text)
    assert match, f"apps/web/src/lib/types.ts: union {type_name} not found"
    return set(re.findall(r'"([a-z_]+)"', match.group(1)))


def test_web_tool_and_signal_unions_mirror_the_domain_enums():
    """The web app duplicates both enums in TypeScript; keep them in lockstep."""
    assert _web_union_members("ToolName") == TOOL_NAMES
    assert _web_union_members("SignalType") == SIGNAL_TYPES
