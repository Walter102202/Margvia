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
from typing import get_args

from margvia_agents.agents import (
    action_planner,
    commerce_director,
    incident_directive_compiler,
    morning_brief,
    objective_compiler,
    risk_auditor,
    verifier_summary,
)
from margvia_agents.agents.schemas import COMPILER_ALLOWED_ACTIONS
from margvia_agents.llm.fake import _STAGE_GENERATORS
from margvia_agents.memory import (
    DIRECTIONAL_TOOLS,
    ENTITY_PARAMETER_KEYS,
    STORE_LEVEL_ENTITY,
    SUMMARY_PARAMETER_KEYS,
)
from margvia_commerce.domain.narrative_service import (
    _CLOSED_STORY_STATUSES,
    _NEEDS_REVIEW_STORY_STATUSES,
    _STRATEGIC_STATUS_BY_OUTCOME,
    DECISION_KINDS,
    STRATEGIC_KIND_BY_TRIGGER,
    _changes_made,
)
from margvia_commerce.domain.narrative_service import _MERCHANT_STATUS as MERCHANT_STATUS
from margvia_commerce.domain.trace_service import STAGE_ORDER
from margvia_detectors import REGISTRY
from margvia_domain.enums import SIGNAL_TYPES, TOOL_NAMES, IncidentStatus
from margvia_domain.intervention import (
    AMENDABLE_CONSTRAINTS,
    ConstraintPath,
    DirectiveKind,
    GoalAmendmentStatus,
    MerchantInstructionStatus,
)
from margvia_domain.latest_change import executed_changes_from_actions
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


def test_outcome_memory_knows_every_plannable_tool():
    """A tool absent from the memory maps is invisible to the outcome guard (PRD 15.4).

    ``project_prior_outcomes`` skips a ledger row whose tool it cannot name an
    entity for, so a repeat of a HARMFUL call with that tool would pass the
    guard silently — the same class of miss as a tool without ``_EFFECTS``.
    """
    plannable = TOOL_NAMES - {"rollback_action"}
    assert set(ENTITY_PARAMETER_KEYS) == plannable
    assert set(SUMMARY_PARAMETER_KEYS) == plannable
    assert set(DIRECTIONAL_TOOLS) <= plannable
    # A tool naming no entity parameter must act on a fixed store-level entity.
    assert set(STORE_LEVEL_ENTITY) == {
        tool for tool, keys in ENTITY_PARAMETER_KEYS.items() if not keys
    }


def test_fake_llm_generates_for_every_adk_stage():
    """A stage the deterministic double does not know escapes CI coverage."""
    stage_names = {
        module.spec().name
        for module in (
            objective_compiler,
            incident_directive_compiler,
            commerce_director,
            action_planner,
            risk_auditor,
            verifier_summary,
            morning_brief,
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
    return set(re.findall(r'"([^"]+)"', match.group(1)))


def test_web_tool_and_signal_unions_mirror_the_domain_enums():
    """The web app duplicates both enums in TypeScript; keep them in lockstep."""
    assert _web_union_members("ToolName") == TOOL_NAMES
    assert _web_union_members("SignalType") == SIGNAL_TYPES


def test_web_incident_status_union_mirrors_the_domain_enum():
    """A third enum the web duplicates — and the one the merchant copy keys off."""
    assert _web_union_members("IncidentStatus") == {status.value for status in IncidentStatus}


def test_intervention_registries_match_domain_and_web_contracts():
    assert _web_union_members("DirectiveKind") == set(get_args(DirectiveKind))
    assert _web_union_members("MerchantInstructionStatus") == {
        status.value for status in MerchantInstructionStatus
    }
    assert _web_union_members("GoalAmendmentStatus") == {
        status.value for status in GoalAmendmentStatus
    }
    assert _web_union_members("TraceStage") == set(STAGE_ORDER)
    assert set(AMENDABLE_CONSTRAINTS) == set(get_args(ConstraintPath))


def test_every_signal_type_has_a_merchant_notice_subject():
    """The outbound Telegram/console notice names the situation per signal type;
    a missing entry would fall back to the raw signal type in merchant copy."""
    from margvia_agents.notices import SIGNAL_SUBJECTS

    assert set(SIGNAL_SUBJECTS) == SIGNAL_TYPES


def _terraform_block(text: str, opener: str) -> str:
    """The HCL block that starts at ``opener`` up to its closing brace at the
    same indentation (text-level: terraform is not installed in CI)."""
    start = text.index(opener)
    line_start = text.rfind("\n", 0, start) + 1
    indent = text[line_start:start]
    end = text.index("\n" + indent + "}", start)
    return text[start:end]


def test_telegram_flag_is_wired_only_where_its_secrets_are_mounted():
    """Settings() fails fast when MARGVIA_TELEGRAM_ENABLED is true without the
    token and chat id, and all three Cloud Run services build Settings() at
    boot — so the flag must live ONLY in the agent_runtime service env, next
    to its two secret_key_ref mounts, never in the env map shared by all."""
    run = (REPO_ROOT / "infra/terraform/run.tf").read_text(encoding="utf-8")
    shared = _terraform_block(run, "margvia_gcp_env = {")
    assert "MARGVIA_TELEGRAM_ENABLED" not in shared
    assert "MARGVIA_CONSOLE_URL" in shared  # harmless everywhere; the deep-link base
    agent_runtime = _terraform_block(run, 'resource "google_cloud_run_v2_service" "agent_runtime"')
    for name in ("MARGVIA_TELEGRAM_ENABLED", "MARGVIA_TELEGRAM_BOT_TOKEN", "MARGVIA_TELEGRAM_CHAT_ID"):
        assert name in agent_runtime, name
    for service in ("commerce_api", "signal_worker"):
        block = _terraform_block(run, f'resource "google_cloud_run_v2_service" "{service}"')
        assert "TELEGRAM" not in block, service


def test_merchant_intervention_gcp_surfaces_are_wired_together():
    tasks = (REPO_ROOT / "infra/terraform/tasks.tf").read_text(encoding="utf-8")
    run = (REPO_ROOT / "infra/terraform/run.tf").read_text(encoding="utf-8")
    outputs = (REPO_ROOT / "infra/terraform/outputs.tf").read_text(encoding="utf-8")
    firestore = (REPO_ROOT / "infra/terraform/firestore.tf").read_text(encoding="utf-8")
    iam = (REPO_ROOT / "infra/terraform/iam.tf").read_text(encoding="utf-8")

    assert 'google_cloud_tasks_queue" "merchant_instructions' in tasks
    assert 'name     = "merchant-instruction-tasks"' in tasks
    assert "MARGVIA_QUEUE_MERCHANT_INSTRUCTIONS" in run
    assert "google_cloud_tasks_queue.merchant_instructions.name" in outputs
    assert 'collection = "merchant_instructions"' in firestore
    assert 'collection = "goal_amendments"' in firestore
    assert '"commerce_tasks_enqueuer"' in iam
    assert '"commerce_acts_as_agent_for_tasks"' in iam
    assert '"signal_tasks_enqueuer"' in iam
    assert '"signal_acts_as_agent_for_tasks"' in iam
    assert '"agent_invokes_signal_worker"' in iam


def _firestore_composite_indexes() -> set[tuple[str, tuple[str, ...]]]:
    """(collection, field paths) of every composite index declared in firestore.tf."""
    text = (REPO_ROOT / "infra/terraform/firestore.tf").read_text(encoding="utf-8")
    found: set[tuple[str, tuple[str, ...]]] = set()
    for match in re.finditer(
        r'collection\s*=\s*"(\w+)"\s*\n\s*fields\s*=\s*\[(.*?)\]\s*\n', text
    ):
        fields = tuple(re.findall(r'\["(\w+)",\s*"(?:ASCENDING|DESCENDING)"\]', match.group(2)))
        found.add((match.group(1), fields))
    assert found, "infra/terraform/firestore.tf: no composite index parsed"
    return found


def test_goal_summary_query_shapes_have_firestore_indexes():
    """Firestore needs a composite index for an equality filter combined with a
    range or order_by on another field. Locally the in-memory store serves any
    shape, so a missing index is invisible until the GCP deploy 500s on the
    route (FailedPrecondition). These are the shapes goal_summary_service and the
    business clock it depends on actually issue."""
    declared = _firestore_composite_indexes()
    required = {
        # goal_summary_service._closing_snapshot: store_id == + as_of <= + order_by as_of
        ("business_snapshots", ("store_id", "as_of")),
        # goal_summary_service.build_goal_summary: store_id == + occurred_at range
        ("events", ("store_id", "occurred_at")),
        # margvia_domain.business_clock.latest_scenario_run: store_id == + order_by virtual_start
        ("scenario_runs", ("store_id", "virtual_start")),
    }
    missing = required - declared
    assert not missing, f"composite indexes missing from firestore.tf: {sorted(missing)}"


def _web_merchant_status_table() -> dict[str, str]:
    """The causal feed's copy of the incident-status -> merchant-status table."""
    text = (REPO_ROOT / "apps/web/src/lib/causal-feed.ts").read_text(encoding="utf-8")
    match = re.search(r"MERCHANT_STATUS_BY_INCIDENT[^{]+\{([^}]+)\}", text)
    assert match, "apps/web/src/lib/causal-feed.ts: MERCHANT_STATUS_BY_INCIDENT not found"
    return dict(re.findall(r'(\w+): "([^"]+)"', match.group(1)))


def test_every_incident_status_has_merchant_wording():
    """A status missing here reads as the generic "Watching" fallback, which is a
    lie for any terminal state — the merchant is told work continues when it is
    over. The gap is silent: no type error, no runtime error, just wrong copy."""
    missing = {status.value for status in IncidentStatus} - set(MERCHANT_STATUS)
    assert not missing, f"incident statuses without merchant wording: {sorted(missing)}"


def test_web_merchant_status_table_mirrors_the_commerce_api():
    """Console and Scenario Lab must name the same outcome the same way."""
    assert _web_merchant_status_table() == MERCHANT_STATUS
    # Every wording the API can emit must exist in the web union, plus the
    # "Watching" fallback for a status the table does not cover.
    assert _web_union_members("MerchantDecisionStatus") == {
        *MERCHANT_STATUS.values(),
        "Watching",
    }


def _web_decision_kind_labels() -> dict[str, str]:
    """The Console's copy of the decision-kind chip table."""
    text = (REPO_ROOT / "apps/web/src/lib/console.ts").read_text(encoding="utf-8")
    match = re.search(r"DECISION_KIND_LABELS[^{]+\{([^}]+)\}", text)
    assert match, "apps/web/src/lib/console.ts: DECISION_KIND_LABELS not found"
    return dict(re.findall(r'(\w+): "([^"]+)"', match.group(1)))


def test_decision_kind_registries_stay_in_sync():
    """A kind the web cannot label falls back to "Situation" — which is exactly
    the lie this registry exists to prevent: a strategic run (goal activation,
    daily review) presented to the merchant as a detected business situation."""
    assert set(DECISION_KINDS) == _web_union_members("DecisionKind")
    assert set(_web_decision_kind_labels()) == set(DECISION_KINDS)
    assert set(STRATEGIC_KIND_BY_TRIGGER.values()) <= set(DECISION_KINDS)


def test_strategic_runs_borrow_incident_wording_instead_of_adding_a_status():
    """Strategic runs have no incident state machine (PRD 9.2 point 5), so every
    verdict they can report must resolve inside the incident wording table — no
    new IncidentStatus, and no status that reads as the "Watching" fallback."""
    assert set(_STRATEGIC_STATUS_BY_OUTCOME.values()) <= set(MERCHANT_STATUS)


def test_every_strategic_verdict_reads_as_settled_work():
    """A verdict on an incident-less run is the END of that decision.

    The verifier's follow-up steps are defined per incident: without one it does
    not replan (``ReplanSkippedNoIncident``) and has nothing left to schedule
    after the single window extension. Borrowing in-flight wording — "Adjusting
    strategy", "Measuring results" — would promise the merchant work that never
    comes and pin the decision to the top of the inbox forever. The two genuinely
    ongoing states (verification pending, extension pending) are decided before
    this table is consulted.
    """
    settled = _CLOSED_STORY_STATUSES | _NEEDS_REVIEW_STORY_STATUSES
    assert {
        MERCHANT_STATUS[status] for status in _STRATEGIC_STATUS_BY_OUTCOME.values()
    } <= settled


def _ledger_rows() -> list[dict]:
    """Two decisions Margvia executed: an incident that replanned, and a review."""
    return [
        {
            "action_id": "act_1",
            "incident_id": "inc_1",
            "plan_id": "plan_1",
            "workflow_run_id": "run_1",
            "tool": "update_product_price",
            "parameters": {"sku": "SKIN-SERUM-30"},
            "status": "SUCCESS",
            "business_started_at": "2026-08-22T09:00:00+00:00",
        },
        {
            "action_id": "act_2",
            "incident_id": "inc_1",
            "plan_id": "plan_2",
            "workflow_run_id": "run_2",
            "tool": "set_featured_product",
            "parameters": {"product_id": "p_serum"},
            "status": "SUCCESS",
            "business_started_at": "2026-08-23T09:00:00+00:00",
        },
        {
            "action_id": "act_3",
            "incident_id": "",
            "plan_id": "plan_3",
            "workflow_run_id": "run_review",
            "tool": "update_product_price",
            "parameters": {"sku": "HAIR-OIL-100"},
            "status": "SUCCESS",
            "business_started_at": "2026-08-24T09:00:00+00:00",
        },
        {
            "action_id": "act_4",
            "incident_id": "inc_1",
            "plan_id": "plan_2",
            "workflow_run_id": "run_verify",
            "tool": "rollback_action",
            "parameters": {"action_id": "act_2"},
            "status": "SUCCESS",
            "business_started_at": "2026-08-25T09:00:00+00:00",
        },
    ]


def _stories_for(rows: list[dict]) -> list[dict]:
    """The same work as the Console projects it: one story per decision."""
    stories: dict[str, dict] = {}
    for row in rows:
        decision_id = row["incident_id"] or row["workflow_run_id"]
        story = stories.setdefault(
            decision_id,
            {"decision_id": decision_id, "headline": f"Margvia acted on {decision_id}", "actions": []},
        )
        story["actions"].append({"status": row["status"], "started_at": row["business_started_at"]})
    return list(stories.values())


def test_both_merchant_surfaces_count_a_change_the_same_way():
    """"Margvia made N changes" has two authors and must be one number.

    The Console's operating summary counts projected decision stories; the
    morning brief's ``changes_made`` block counts the goal's action ledger.
    Both go through ``margvia_domain.latest_change``, so an incident that
    replanned is one change on both and a rollback row is a change on neither.
    """
    rows = _ledger_rows()

    sentence, console_count = _changes_made(_stories_for(rows))
    brief_count = len(executed_changes_from_actions(rows))

    assert console_count == brief_count == 2
    assert sentence is not None
    assert sentence.startswith("Since activation Margvia made two changes; latest: ")
def test_vertex_location_is_a_multi_region_endpoint_not_the_deploy_region():
    """Two different "locations" ride in the same Cloud Run service and mean
    opposite things. MARGVIA_GOOGLE_CLOUD_LOCATION is the Cloud Tasks queue
    path and must be the deploy region; GOOGLE_CLOUD_LOCATION is the Vertex
    client's endpoint, and `gemini-3.7-flash` is published on the multi-region
    endpoints (global/us/eu), not on individual regions -- us-central1 answers
    404 on the first generateContent call.

    Collapsing the two onto var.region reads as a tidy-up and breaks every ADK
    stage on the first live run, with nothing local reproducing it: the fake
    backend never calls Vertex.
    """
    run = (REPO_ROOT / "infra/terraform/run.tf").read_text(encoding="utf-8")
    variables = (REPO_ROOT / "infra/terraform/variables.tf").read_text(encoding="utf-8")

    shared = _terraform_block(run, "margvia_gcp_env = {")
    assert "MARGVIA_GOOGLE_CLOUD_LOCATION       = var.region" in shared

    agent_runtime = _terraform_block(run, 'resource "google_cloud_run_v2_service" "agent_runtime"')
    # Read the value paired with that exact env name rather than a text block:
    # `env {}` closes at a shallower indent than its own fields, so a block
    # scan here would overrun into the next resource and pass by accident.
    paired = re.search(
        r'name\s*=\s*"GOOGLE_CLOUD_LOCATION"\s*\n\s*value\s*=\s*(\S+)', agent_runtime
    )
    assert paired is not None, "agent_runtime must set GOOGLE_CLOUD_LOCATION"
    assert paired.group(1) == "var.vertex_location", paired.group(1)

    vertex_location = _terraform_block(variables, 'variable "vertex_location"')
    assert 'default     = "global"' in vertex_location
    # A regional value must fail at plan time, not on the first live model call.
    assert 'contains(["global", "us", "eu"], var.vertex_location)' in vertex_location
