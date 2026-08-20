"""Shared factories for policy-engine tests.

Defaults mirror the PRD 10.2 goal contract example, the 16.1 candidate-plan
example and the 16.2 simulation example, so every test starts from a plan
that fully passes the gate and tweaks exactly one dimension.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from margvia_domain import (
    TOOL_NAMES,
    CandidatePlan,
    GoalContract,
    PlanStep,
    PolicyResult,
    SimulationResult,
    VerificationPolicy,
)
from margvia_policy import evaluate_plan

#: Every registered tool (PRD section 17).
REGISTERED_TOOLS: frozenset[str] = TOOL_NAMES

#: PRD 10.2 example allowlist: the 11 merchant-facing tools (no rollback_action).
DEFAULT_ALLOWED_ACTIONS: tuple[str, ...] = (
    "update_product_price",
    "update_product_discount",
    "create_bundle",
    "pause_bundle",
    "replace_bundle_product",
    "reorder_storefront",
    "set_featured_product",
    "create_campaign",
    "pause_campaign",
    "update_free_shipping_threshold",
    "update_checkout_message",
)


def _make_goal(
    *,
    minimum_gross_margin_pct: float = 0.30,
    maximum_marketing_spend: float = 300.0,
    maximum_price_change_pct_per_action: float = 0.08,
    maximum_discount_pct: float = 0.15,
    maximum_stockout_probability_after_action: float = 0.10,
    maximum_expected_downside: float = 200.0,
    minimum_plan_confidence: float = 0.70,
    allowed_actions: tuple[str, ...] = DEFAULT_ALLOWED_ACTIONS,
) -> GoalContract:
    return GoalContract.model_validate(
        {
            "goal_id": "goal_001",
            "store_id": "demo_store",
            "source_text": (
                "Maximize revenue this week while maintaining gross margin above 30%, "
                "spending no more than $300 on marketing, and avoiding stockouts."
            ),
            "objective": {
                "metric": "net_revenue",
                "direction": "maximize",
                "target_value": None,
                "comparison_baseline": "forecast_no_action",
            },
            "horizon": {
                "start_at": datetime(2026, 8, 24, tzinfo=UTC),
                "end_at": datetime(2026, 8, 30, 23, 59, 59, tzinfo=UTC),
                "timezone": "UTC",
            },
            "hard_constraints": {
                "minimum_gross_margin_pct": minimum_gross_margin_pct,
                "maximum_marketing_spend": maximum_marketing_spend,
            },
            "risk_constraints": {
                "maximum_price_change_pct_per_action": maximum_price_change_pct_per_action,
                "maximum_discount_pct": maximum_discount_pct,
                "maximum_stockout_probability_after_action": (
                    maximum_stockout_probability_after_action
                ),
                "maximum_expected_downside": maximum_expected_downside,
                "minimum_plan_confidence": minimum_plan_confidence,
            },
            "allowed_actions": list(allowed_actions),
            "autonomy_mode": "autonomous_within_policy",
            "status": "draft",
            "version": 1,
        }
    )


#: PRD 16.1 example steps (pause bundle, replace product, reorder storefront).
DEFAULT_STEPS: tuple[dict[str, Any], ...] = (
    {"step": 1, "tool": "pause_bundle", "parameters": {"bundle_id": "bundle_7"}},
    {
        "step": 2,
        "tool": "replace_bundle_product",
        "parameters": {"bundle_id": "bundle_7", "old_sku": "sku_A", "new_sku": "sku_C"},
    },
    {"step": 3, "tool": "reorder_storefront", "parameters": {"featured_ids": ["bundle_7"]}},
)


def _make_plan(
    steps: list[dict[str, Any]] | None = None,
    *,
    plan_id: str = "plan_001",
) -> CandidatePlan:
    step_dicts = list(DEFAULT_STEPS) if steps is None else steps
    return CandidatePlan(
        plan_id=plan_id,
        incident_id="inc_001",
        hypothesis="Replacing the constrained bundle item preserves demand.",
        steps=[PlanStep.model_validate(item) for item in step_dicts],
        verification=VerificationPolicy(
            primary_metric="stockout_probability",
            expected_direction="decrease",
            success_threshold=0.40,
            window_type="hours",
            window_value=6,
        ),
    )


def _make_sim(*, plan_id: str = "plan_001", **overrides: Any) -> SimulationResult:
    data: dict[str, Any] = {
        "plan_id": plan_id,
        "expected_incremental_revenue": 310.0,
        "expected_gross_margin_pct": 0.334,
        "expected_marketing_spend": 0.0,
        "stockout_probability": 0.08,
        "expected_downside": 70.0,
        "confidence": 0.82,
        "constraint_results": {},
        "risk_adjusted_score": 0.0,
    }
    data.update(overrides)
    return SimulationResult.model_validate(data)


#: Authoritative store prices the gate measures price changes against.
DEFAULT_CURRENT_PRICES: dict[str, float] = {"sku_A": 100.0, "sku_B": 40.0, "sku_C": 25.0}


def _run_gate(
    plan: CandidatePlan | None = None,
    sim: SimulationResult | None = None,
    goal: GoalContract | None = None,
    *,
    remaining_budget: Decimal = Decimal("300.00"),
    locked_entity_ids: set[str] | None = None,
    registered_tools: set[str] | None = None,
    rollback_available: bool = True,
    current_prices: dict[str, float] | None = DEFAULT_CURRENT_PRICES,
    strict_improvement_skus: set[str] | None = None,
) -> PolicyResult:
    return evaluate_plan(
        plan if plan is not None else _make_plan(),
        sim if sim is not None else _make_sim(),
        goal if goal is not None else _make_goal(),
        remaining_budget=remaining_budget,
        locked_entity_ids=locked_entity_ids if locked_entity_ids is not None else set(),
        registered_tools=(
            registered_tools if registered_tools is not None else set(REGISTERED_TOOLS)
        ),
        rollback_available=rollback_available,
        current_prices=current_prices,
        strict_improvement_skus=strict_improvement_skus,
    )


@pytest.fixture
def make_goal():
    return _make_goal


@pytest.fixture
def make_plan():
    return _make_plan


@pytest.fixture
def make_sim():
    return _make_sim


@pytest.fixture
def run_gate():
    return _run_gate
