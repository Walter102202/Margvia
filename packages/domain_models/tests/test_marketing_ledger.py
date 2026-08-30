"""Goal-scoped marketing spend and the audit ledger behind the budget card."""

import pytest
from margvia_domain.marketing_ledger import (
    build_marketing_ledger,
    campaign_spend_baseline,
    goal_marketing_spend,
)


def campaign(campaign_id: str, spend: float, status: str = "active", **extra: object) -> dict:
    return {
        "campaign_id": campaign_id,
        "store_id": "demo_store",
        "name": extra.pop("name", campaign_id.replace("cmp_", "").replace("_", " ").title()),
        "segment_id": "seg_vip",
        "status": status,
        "budget": 150.0,
        "spend": spend,
        **extra,
    }


def action(
    action_id: str,
    tool: str,
    campaign_id: str,
    *,
    started_at: str = "2026-08-19T01:00:00+00:00",
    status: str = "SUCCESS",
    incident_id: str = "inc_1",
    workflow_run_id: str = "run_1",
    minted: bool = False,
) -> dict:
    parameters: dict[str, object] = {} if minted else {"campaign_id": campaign_id}
    return {
        "action_id": action_id,
        "tool": tool,
        "goal_id": "goal_1",
        "incident_id": incident_id,
        "workflow_run_id": workflow_run_id,
        "status": status,
        "started_at": started_at,
        "parameters": parameters,
        "after_state": {"campaign_id": campaign_id},
    }


SEED = [
    campaign("cmp_hist_spring_glow", 45.0, "ended", name="Spring Glow Skincare Push"),
    campaign("cmp_hist_summer_hair", 30.0, "ended", name="Summer Hair Repair Week"),
    campaign("cmp_active_skin_ritual", 18.0, "active", name="Skin Ritual VIP Preview"),
]


# --- campaign_spend_baseline --------------------------------------------------------------------


def test_baseline_freezes_every_campaign_present_whatever_its_status() -> None:
    assert campaign_spend_baseline(SEED) == {
        "cmp_hist_spring_glow": 45.0,
        "cmp_hist_summer_hair": 30.0,
        "cmp_active_skin_ritual": 18.0,
    }


def test_baseline_skips_documents_without_a_campaign_id() -> None:
    assert campaign_spend_baseline([{"spend": 10.0}, {"campaign_id": "", "spend": 5.0}]) == {}


def test_baseline_reads_a_missing_or_unparseable_spend_as_zero() -> None:
    docs = [{"campaign_id": "cmp_a"}, {"campaign_id": "cmp_b", "spend": None}]
    assert campaign_spend_baseline(docs) == {"cmp_a": 0.0, "cmp_b": 0.0}


# --- goal_marketing_spend -----------------------------------------------------------------------


def test_spend_is_zero_the_moment_the_goal_is_activated() -> None:
    goal = {"marketing_spend_baseline": campaign_spend_baseline(SEED)}

    assert goal_marketing_spend(goal, SEED) == 0.0


def test_only_the_delta_of_an_inherited_campaign_counts() -> None:
    """The day-1 sync raises the running campaign from $18 to $60 -> $42.00."""
    goal = {"marketing_spend_baseline": campaign_spend_baseline(SEED)}
    campaigns = [*SEED[:2], campaign("cmp_active_skin_ritual", 60.0, name="Skin Ritual VIP Preview")]

    assert goal_marketing_spend(goal, campaigns) == 42.0


def test_a_campaign_margvia_created_counts_in_full() -> None:
    goal = {"marketing_spend_baseline": campaign_spend_baseline(SEED)}
    campaigns = [*SEED, campaign("cmp_new_vip", 25.0)]

    assert goal_marketing_spend(goal, campaigns) == 25.0


def test_a_campaign_that_ended_before_activation_never_contributes() -> None:
    goal = {"marketing_spend_baseline": campaign_spend_baseline(SEED)}

    assert goal_marketing_spend(goal, SEED[:2]) == 0.0


def test_a_negative_delta_is_clamped_to_zero_per_campaign() -> None:
    """A corrected metrics sync must never credit budget back to the goal."""
    goal = {"marketing_spend_baseline": {"cmp_a": 50.0, "cmp_b": 10.0}}
    campaigns = [campaign("cmp_a", 20.0), campaign("cmp_b", 30.0)]

    assert goal_marketing_spend(goal, campaigns) == 20.0


def test_a_goal_without_a_frozen_baseline_falls_back_to_the_lifetime_figure() -> None:
    """Goals activated before the freeze existed keep today's behaviour."""
    assert goal_marketing_spend({}, SEED) == 93.0
    assert goal_marketing_spend({"marketing_spend_baseline": None}, SEED) == 93.0
    assert goal_marketing_spend({"marketing_spend_baseline": "nonsense"}, SEED) == 93.0


def test_spend_never_raises_on_a_missing_goal() -> None:
    assert goal_marketing_spend(None, SEED) == 93.0


# --- build_marketing_ledger ---------------------------------------------------------------------


GOAL = {
    "goal_id": "goal_1",
    "version": 2,
    "hard_constraints": {"minimum_gross_margin_pct": 0.3, "maximum_marketing_spend": 300.0},
    "marketing_spend_baseline": campaign_spend_baseline(SEED),
}

ACTIVATION_RUN = {
    "workflow_run_id": "run_activation",
    "goal_id": "goal_1",
    "trigger_type": "goal_activated",
    "status": "SUCCESS",
}


def test_ledger_totals_the_goal_scoped_spend_and_the_remaining_budget() -> None:
    campaigns = [*SEED[:2], campaign("cmp_active_skin_ritual", 60.0, name="Skin Ritual VIP Preview")]

    ledger = build_marketing_ledger(GOAL, campaigns, [], [ACTIVATION_RUN])

    assert ledger.goal_id == "goal_1"
    assert ledger.goal_version == 2
    assert ledger.baseline_missing is False
    assert ledger.maximum_marketing_spend == 300.0
    assert ledger.spent == 42.0
    assert ledger.remaining == 258.0


def test_an_inherited_campaign_still_running_is_kept_by_the_activation_run() -> None:
    campaigns = [*SEED[:2], campaign("cmp_active_skin_ritual", 60.0, name="Skin Ritual VIP Preview")]

    ledger = build_marketing_ledger(GOAL, campaigns, [], [ACTIVATION_RUN])
    line = next(row for row in ledger.lines if row.campaign_id == "cmp_active_skin_ritual")

    assert line.origin == "inherited"
    assert line.name == "Skin Ritual VIP Preview"
    assert line.spend_at_activation == 18.0
    assert line.spend_now == 60.0
    assert line.spend_since_activation == 42.0
    assert line.decision is not None
    assert line.decision.kind == "kept_at_activation"
    assert line.decision.workflow_run_id == "run_activation"
    assert line.decision.action_id is None


def test_an_inherited_campaign_that_ended_before_activation_carries_no_decision() -> None:
    ledger = build_marketing_ledger(GOAL, SEED, [], [ACTIVATION_RUN])
    line = next(row for row in ledger.lines if row.campaign_id == "cmp_hist_spring_glow")

    assert line.origin == "inherited"
    assert line.status == "ended"
    assert line.spend_since_activation == 0.0
    assert line.decision is None


def test_a_paused_inherited_campaign_is_attributed_to_the_pause_action() -> None:
    campaigns = [*SEED[:2], campaign("cmp_active_skin_ritual", 24.0, "paused", name="Skin Ritual VIP Preview")]
    actions = [
        action("act_pause", "pause_campaign", "cmp_active_skin_ritual", incident_id=None)
    ]

    ledger = build_marketing_ledger(GOAL, campaigns, actions, [ACTIVATION_RUN])
    line = next(row for row in ledger.lines if row.campaign_id == "cmp_active_skin_ritual")

    assert line.decision is not None
    assert line.decision.kind == "paused"
    assert line.decision.action_id == "act_pause"
    assert line.decision.workflow_run_id == "run_1"
    assert line.decision.incident_id is None


def test_a_campaign_margvia_created_is_attributed_to_its_create_action() -> None:
    campaigns = [*SEED, campaign("cmp_minted", 25.0)]
    actions = [action("act_create", "create_campaign", "cmp_minted", minted=True)]

    ledger = build_marketing_ledger(GOAL, campaigns, actions, [ACTIVATION_RUN])
    line = next(row for row in ledger.lines if row.campaign_id == "cmp_minted")

    assert line.origin == "created_by_margvia"
    assert line.spend_at_activation == 0.0
    assert line.spend_since_activation == 25.0
    assert line.decision is not None
    assert line.decision.kind == "created"
    assert line.decision.action_id == "act_create"
    assert line.decision.incident_id == "inc_1"


def test_the_latest_action_wins_when_margvia_creates_then_pauses_a_campaign() -> None:
    campaigns = [*SEED, campaign("cmp_minted", 25.0, "paused")]
    actions = [
        action("act_create", "create_campaign", "cmp_minted", started_at="2026-08-20T00:00:00+00:00"),
        action("act_pause", "pause_campaign", "cmp_minted", started_at="2026-08-21T00:00:00+00:00"),
    ]

    ledger = build_marketing_ledger(GOAL, campaigns, actions, [ACTIVATION_RUN])
    line = next(row for row in ledger.lines if row.campaign_id == "cmp_minted")

    assert line.origin == "created_by_margvia"
    assert line.decision is not None
    assert line.decision.kind == "paused"


def test_a_failed_tool_call_never_attributes_a_decision() -> None:
    campaigns = [*SEED[:2], campaign("cmp_active_skin_ritual", 60.0, name="Skin Ritual VIP Preview")]
    actions = [
        action("act_pause", "pause_campaign", "cmp_active_skin_ritual", status="FAILED")
    ]

    ledger = build_marketing_ledger(GOAL, campaigns, actions, [ACTIVATION_RUN])
    line = next(row for row in ledger.lines if row.campaign_id == "cmp_active_skin_ritual")

    assert line.decision is not None
    assert line.decision.kind == "kept_at_activation"


def test_without_a_successful_activation_run_nothing_is_kept_by_margvia() -> None:
    campaigns = [*SEED[:2], campaign("cmp_active_skin_ritual", 60.0, name="Skin Ritual VIP Preview")]
    runs = [{**ACTIVATION_RUN, "status": "FAILED"}]

    ledger = build_marketing_ledger(GOAL, campaigns, [], runs)
    line = next(row for row in ledger.lines if row.campaign_id == "cmp_active_skin_ritual")

    assert line.decision is None


def test_lines_are_ordered_by_spend_since_activation_then_campaign_id() -> None:
    campaigns = [
        *SEED[:2],
        campaign("cmp_active_skin_ritual", 60.0, name="Skin Ritual VIP Preview"),
        campaign("cmp_zebra", 5.0),
        campaign("cmp_alpha", 5.0),
    ]

    ledger = build_marketing_ledger(GOAL, campaigns, [], [ACTIVATION_RUN])

    assert [row.campaign_id for row in ledger.lines] == [
        "cmp_active_skin_ritual",
        "cmp_alpha",
        "cmp_zebra",
        "cmp_hist_spring_glow",
        "cmp_hist_summer_hair",
    ]


def test_a_goal_without_a_baseline_is_flagged_and_every_campaign_reads_inherited() -> None:
    goal = {k: v for k, v in GOAL.items() if k != "marketing_spend_baseline"}

    ledger = build_marketing_ledger(goal, SEED, [], [ACTIVATION_RUN])

    assert ledger.baseline_missing is True
    assert ledger.spent == 93.0
    assert ledger.remaining == 207.0
    assert {row.origin for row in ledger.lines} == {"inherited"}
    assert all(row.spend_at_activation == 0.0 for row in ledger.lines)


def test_a_goal_without_a_baseline_still_names_what_margvia_created() -> None:
    goal = {k: v for k, v in GOAL.items() if k != "marketing_spend_baseline"}
    campaigns = [*SEED, campaign("cmp_minted", 25.0)]
    actions = [action("act_create", "create_campaign", "cmp_minted")]

    ledger = build_marketing_ledger(goal, campaigns, actions, [ACTIVATION_RUN])
    line = next(row for row in ledger.lines if row.campaign_id == "cmp_minted")

    assert line.origin == "created_by_margvia"


def test_a_goal_without_a_budget_cap_has_no_remaining_figure() -> None:
    goal = {**GOAL, "hard_constraints": {}}

    ledger = build_marketing_ledger(goal, SEED, [], [ACTIVATION_RUN])

    assert ledger.maximum_marketing_spend is None
    assert ledger.remaining is None
    assert ledger.spent == 0.0


def test_the_ledger_is_empty_when_the_store_has_no_campaigns() -> None:
    ledger = build_marketing_ledger(GOAL, [], [], [ACTIVATION_RUN])

    assert ledger.lines == []
    assert ledger.spent == 0.0
    assert ledger.remaining == 300.0


def test_actions_of_another_goal_or_tool_never_attribute_a_decision() -> None:
    campaigns = [*SEED[:2], campaign("cmp_active_skin_ritual", 60.0, name="Skin Ritual VIP Preview")]
    actions = [
        action("act_other_goal", "pause_campaign", "cmp_active_skin_ritual") | {"goal_id": "goal_2"},
        action("act_other_tool", "update_product_price", "cmp_active_skin_ritual"),
    ]

    ledger = build_marketing_ledger(GOAL, campaigns, actions, [ACTIVATION_RUN])
    line = next(row for row in ledger.lines if row.campaign_id == "cmp_active_skin_ritual")

    assert line.decision is not None
    assert line.decision.kind == "kept_at_activation"


def test_activation_runs_of_another_goal_are_ignored() -> None:
    campaigns = [*SEED[:2], campaign("cmp_active_skin_ritual", 60.0, name="Skin Ritual VIP Preview")]
    runs = [{**ACTIVATION_RUN, "goal_id": "goal_2"}]

    ledger = build_marketing_ledger(GOAL, campaigns, [], runs)
    line = next(row for row in ledger.lines if row.campaign_id == "cmp_active_skin_ritual")

    assert line.decision is None


def test_the_ledger_rounds_money_to_cents() -> None:
    goal = {**GOAL, "marketing_spend_baseline": {"cmp_a": 0.1}}
    campaigns = [campaign("cmp_a", 0.3)]

    ledger = build_marketing_ledger(goal, campaigns, [], [ACTIVATION_RUN])

    assert ledger.spent == pytest.approx(0.2)
    assert ledger.lines[0].spend_since_activation == pytest.approx(0.2)
