"""Shared fixtures for the simulator tests.

The fixture economy is chosen so every expected value is hand-computable:

- Horizon: 7 days.
- sku_a: price 20, cost 8, elasticity -2.0, demand 10/day, available 100, safety 10.
- sku_b: price 10, cost 4, elasticity -2.0, demand 5/day (0.70x5 + 0.30x5), available 500.
- sku_c: price 12, cost 5, elasticity -2.0, demand 3/day, available 300.
- Baseline horizon revenue = (10x20 + 5x10 + 3x12) x 7 = 286 x 7 = 2002.
- Baseline horizon COGS   = (10x8 + 5x4 + 3x5) x 7 = 115 x 7 = 805.
- Baseline daily orders = 3150 / 7 / 45 = 10; checkout completion 0.60; blended margin 0.60.
- Campaign cmp_1: spend 84 over 48h -> 42/day; attributable revenue 140 -> 70/day.
  No conversion rates, so incremental attribution never engages on the base
  snapshot; ``snapshot_underperforming_campaign`` supplies them.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from margvia_domain.goal import (
    GoalContract,
    HardConstraints,
    Horizon,
    Objective,
    RiskConstraints,
)
from margvia_domain.plan import CandidatePlan, PlanStep, SimulationResult, VerificationPolicy
from margvia_domain.summaries import (
    BusinessSnapshot,
    CampaignSnapshot,
    CheckoutWindow,
    SkuStock,
    SkuVelocity,
)
from margvia_sim import BundleEconomics, SimulationConfig, SkuEconomics, simulate_plan

AS_OF = datetime(2026, 8, 19, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def snapshot() -> BusinessSnapshot:
    return BusinessSnapshot(
        snapshot_id="snap_test",
        store_id="demo_store",
        state_version=1,
        as_of=AS_OF,
        rolling_7d_net_revenue=3150.0,
        rolling_7d_cogs=1260.0,
        rolling_7d_gross_margin_pct=0.60,
        projected_weekly_revenue=3150.0,
        marketing_spend_total=84.0,
        sku_velocity={
            "sku_a": SkuVelocity(adjusted_daily_forecast=10.0),
            "sku_b": SkuVelocity(recent_daily_velocity=5.0, same_weekday_baseline=5.0),
            "sku_c": SkuVelocity(adjusted_daily_forecast=3.0),
        },
        stock={
            "sku_a": SkuStock(on_hand=110, reserved=10, available=100, safety_stock=10),
            "sku_b": SkuStock(on_hand=500, available=500, safety_stock=0),
            "sku_c": SkuStock(on_hand=300, available=300, safety_stock=0),
        },
        checkout=CheckoutWindow(started=100, completed=60, completion_rate=0.60),
        campaigns={
            "cmp_1": CampaignSnapshot(
                campaign_id="cmp_1",
                spend=84.0,
                attributable_revenue=140.0,
                hours_active=48.0,
            )
        },
    )


def _campaign(conversion: float, baseline: float) -> CampaignSnapshot:
    """cmp_1 with the same money but explicit conversion rates."""
    return CampaignSnapshot(
        campaign_id="cmp_1",
        spend=84.0,
        attributable_revenue=140.0,
        hours_active=48.0,
        conversion_rate=conversion,
        baseline_conversion_rate=baseline,
    )


@pytest.fixture
def snapshot_underperforming_campaign(snapshot: BusinessSnapshot) -> BusinessSnapshot:
    """cmp_1 converting at 0.01/recipient against a 0.03/session organic baseline.

    The worker fills these two fields from structurally different denominators
    (campaign conversions/recipients vs storefront orders/sessions), so the raw
    ratio ``1 - 0.03/0.01`` is -2.0 — the case the incremental share is clamped
    for. Nothing about it should make pausing look revenue-positive.
    """
    return snapshot.model_copy(update={"campaigns": {"cmp_1": _campaign(0.01, 0.03)}})


@pytest.fixture
def snapshot_incremental_campaign(snapshot: BusinessSnapshot) -> BusinessSnapshot:
    """cmp_1 converting at 0.04 against a 0.03 baseline -> 0.25 incremental share."""
    return snapshot.model_copy(update={"campaigns": {"cmp_1": _campaign(0.04, 0.03)}})


@pytest.fixture
def goal() -> GoalContract:
    start = datetime(2026, 8, 19, 0, 0, 0, tzinfo=UTC)
    return GoalContract(
        goal_id="goal_test",
        store_id="demo_store",
        source_text="Maximize net revenue for 7 days with margin >= 30% and spend <= $300.",
        objective=Objective(metric="net_revenue", direction="maximize"),
        horizon=Horizon(start_at=start, end_at=start + timedelta(days=7), timezone="UTC"),
        hard_constraints=HardConstraints(
            minimum_gross_margin_pct=0.30, maximum_marketing_spend=300.0
        ),
        risk_constraints=RiskConstraints(
            maximum_price_change_pct_per_action=0.20,
            maximum_discount_pct=0.25,
            maximum_stockout_probability_after_action=0.35,
            maximum_expected_downside=150.0,
            minimum_plan_confidence=0.55,
        ),
        allowed_actions=[
            "update_product_price",
            "update_product_discount",
            "create_bundle",
            "create_campaign",
        ],
    )


@pytest.fixture
def config() -> SimulationConfig:
    return SimulationConfig(
        sku_economics={
            "sku_a": SkuEconomics(unit_price=20.0, unit_cost=8.0, elasticity=-2.0),
            "sku_b": SkuEconomics(unit_price=10.0, unit_cost=4.0, elasticity=-2.0),
            "sku_c": SkuEconomics(unit_price=12.0, unit_cost=5.0, elasticity=-2.0),
        },
        product_id_to_sku={"prod_a": "sku_a"},
        current_free_shipping_threshold=75.0,
    )


@pytest.fixture
def config_incremental_attribution(config: SimulationConfig) -> SimulationConfig:
    """Same economy with the incremental-attribution pause model switched on."""
    return config.model_copy(update={"campaign_pause_incremental_attribution": True})


@pytest.fixture
def config_reallocation(config: SimulationConfig) -> SimulationConfig:
    """Same economy with placement reallocation on; sku_a currently holds a featured-list slot."""
    return config.model_copy(
        update={
            "placement_demand_reallocation": True,
            "current_featured_ids": ["sku_a"],
        }
    )


@pytest.fixture
def config_with_bundle(config: SimulationConfig) -> SimulationConfig:
    """Same economy plus one existing active bundle bnd_1 = [sku_a, sku_b] @ $27, 2 units/day."""
    return config.model_copy(
        update={
            "bundles": {
                "bnd_1": BundleEconomics(
                    product_skus=["sku_a", "sku_b"],
                    bundle_price=27.0,
                    attach_rate_per_day=2.0,
                )
            }
        }
    )


@pytest.fixture
def make_plan() -> Callable[..., CandidatePlan]:
    def _make(steps: list[tuple[str, dict[str, Any]]], plan_id: str = "plan_test") -> CandidatePlan:
        return CandidatePlan(
            plan_id=plan_id,
            incident_id="inc_test",
            hypothesis="test plan",
            steps=[
                PlanStep(step=index + 1, tool=tool, parameters=params)
                for index, (tool, params) in enumerate(steps)
            ],
            verification=VerificationPolicy(
                primary_metric="net_revenue",
                expected_direction="increase",
                success_threshold=0.0,
                window_type="hours",
                window_value=24.0,
            ),
        )

    return _make


@pytest.fixture
def run_sim(
    snapshot: BusinessSnapshot,
    goal: GoalContract,
    config: SimulationConfig,
    make_plan: Callable[..., CandidatePlan],
) -> Callable[..., SimulationResult]:
    """Simulate a list of (tool, params) steps against the shared fixture economy."""

    def _run(
        steps: list[tuple[str, dict[str, Any]]],
        *,
        sim_config: SimulationConfig | None = None,
        sim_snapshot: BusinessSnapshot | None = None,
        seed: int = 42,
    ) -> SimulationResult:
        return simulate_plan(
            make_plan(steps),
            sim_snapshot if sim_snapshot is not None else snapshot,
            goal,
            sim_config if sim_config is not None else config,
            seed=seed,
        )

    return _run
