"""The budget the agent plans against is the goal's, not the store's lifetime spend.

``context.remaining_budget`` feeds policy rule 2 (``BUDGET_EXCEEDED``) and the
planner's constraint projection; the verifier's PRD 9.5 ``POLICY_BREACH`` read
uses the same figure. Both switched from ``snapshot.marketing_spend_total`` to
``margvia_domain.marketing_ledger.goal_marketing_spend``.
"""

from decimal import Decimal

from margvia_agents.context import load_run_context, planner_context
from margvia_agents.verifier import VerificationEngine
from margvia_domain import BusinessSnapshot, GoalContract
from margvia_platform.ports import Platform

from .conftest import GOAL_ID, INCIDENT_ID, SIGNAL_ID, STORE_ID


async def freeze_baseline(platform: Platform, baseline: dict[str, float]) -> None:
    goal = await platform.store.get("goals", GOAL_ID)
    assert goal is not None
    goal["marketing_spend_baseline"] = baseline
    await platform.store.put("goals", GOAL_ID, goal)


async def set_campaign_spend(platform: Platform, campaign_id: str, spend: float) -> None:
    campaign = await platform.store.get("campaigns", campaign_id)
    assert campaign is not None
    campaign["spend"] = spend
    await platform.store.put("campaigns", campaign_id, campaign)


async def load(platform: Platform):
    return await load_run_context(
        platform,
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        signal_id=SIGNAL_ID,
        incident_id=INCIDENT_ID,
    )


async def test_a_freshly_activated_goal_has_its_whole_budget(platform: Platform) -> None:
    """The seed campaign spent $40 before the goal existed; the goal owes none of it."""
    await freeze_baseline(platform, {"cmp_loyal": 40.0})

    ctx = await load(platform)

    assert ctx.remaining_budget == Decimal("300.0")
    assert planner_context(ctx, "daily_review", {})["constraints"]["remaining_budget"] == 300.0


async def test_only_spend_incurred_since_activation_consumes_the_budget(
    platform: Platform,
) -> None:
    await freeze_baseline(platform, {"cmp_loyal": 40.0})
    await set_campaign_spend(platform, "cmp_loyal", 100.0)

    ctx = await load(platform)

    assert ctx.remaining_budget == Decimal("240.0")


async def test_a_goal_without_a_frozen_baseline_keeps_the_lifetime_figure(
    platform: Platform,
) -> None:
    ctx = await load(platform)

    assert ctx.remaining_budget == Decimal("260.0")


def _engine(platform: Platform) -> VerificationEngine:
    return VerificationEngine(platform, run_engine=None)  # type: ignore[arg-type]


def _goal(maximum_marketing_spend: float = 300.0) -> GoalContract:
    return GoalContract.model_validate(
        {
            "goal_id": GOAL_ID,
            "store_id": STORE_ID,
            "source_text": "Maximize net revenue this week within policy.",
            "objective": {"metric": "net_revenue", "direction": "maximize"},
            "horizon": {
                "start_at": "2026-08-19T00:00:00+00:00",
                "end_at": "2026-08-26T00:00:00+00:00",
                "timezone": "UTC",
            },
            "hard_constraints": {
                "minimum_gross_margin_pct": 0.30,
                "maximum_marketing_spend": maximum_marketing_spend,
            },
            "risk_constraints": {
                "maximum_price_change_pct_per_action": 0.08,
                "maximum_discount_pct": 0.14,
                "maximum_stockout_probability_after_action": 0.30,
                "maximum_expected_downside": 200.0,
                "minimum_plan_confidence": 0.60,
            },
            "allowed_actions": ["create_campaign", "pause_campaign"],
            "status": "active",
        }
    )


def _snapshot(marketing_spend_total: float) -> BusinessSnapshot:
    return BusinessSnapshot(
        snapshot_id="snap_breach00001",
        store_id=STORE_ID,
        state_version=1,
        as_of="2026-08-22T00:00:00+00:00",  # type: ignore[arg-type]
        rolling_7d_gross_margin_pct=0.40,
        marketing_spend_total=marketing_spend_total,
    )


async def test_lifetime_overspend_is_not_a_goal_policy_breach(platform: Platform) -> None:
    """$900 of historical campaign spend must not roll back this week's plan."""
    engine = _engine(platform)

    breached = engine._hard_constraint_breached(_goal(), _snapshot(900.0), 120.0)

    assert breached is False


async def test_the_goal_overspending_its_own_budget_is_a_policy_breach(
    platform: Platform,
) -> None:
    engine = _engine(platform)

    breached = engine._hard_constraint_breached(_goal(), _snapshot(0.0), 301.0)

    assert breached is True


async def test_the_margin_floor_still_breaches_independently(platform: Platform) -> None:
    engine = _engine(platform)
    snapshot = _snapshot(0.0).model_copy(update={"rolling_7d_gross_margin_pct": 0.10})

    assert engine._hard_constraint_breached(_goal(), snapshot, 0.0) is True
