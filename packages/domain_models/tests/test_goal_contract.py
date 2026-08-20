"""GoalContract parsing and PRD 10.3 validation-rule tests."""

import copy
import json

import pytest
from margvia_domain.goal import (
    CONTRADICTORY_CONSTRAINTS,
    INVALID_BUDGET,
    INVALID_HORIZON,
    INVALID_MARGIN,
    RISK_CONSTRAINT_OUT_OF_BOUNDS,
    UNREGISTERED_ACTION,
    UNSUPPORTED_GOAL,
    GoalContract,
    validate_contract,
)
from pydantic import ValidationError

# PRD section 10.2 schema example, verbatim.
PRD_10_2_GOAL_CONTRACT = """
{
  "goal_id": "goal_001",
  "store_id": "demo_store",
  "source_text": "Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts.",
  "objective": {
    "metric": "net_revenue",
    "direction": "maximize",
    "target_value": null,
    "comparison_baseline": "forecast_no_action"
  },
  "horizon": {
    "start_at": "2026-08-24T00:00:00-04:00",
    "end_at": "2026-08-30T23:59:59-04:00",
    "timezone": "America/Santiago"
  },
  "hard_constraints": {
    "minimum_gross_margin_pct": 0.30,
    "maximum_marketing_spend": 300.0
  },
  "risk_constraints": {
    "maximum_price_change_pct_per_action": 0.08,
    "maximum_discount_pct": 0.15,
    "maximum_stockout_probability_after_action": 0.10,
    "maximum_expected_downside": 200.0,
    "minimum_plan_confidence": 0.70
  },
  "allowed_actions": [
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
    "update_checkout_message"
  ],
  "autonomy_mode": "autonomous_within_policy",
  "status": "draft",
  "version": 1
}
"""


@pytest.fixture
def valid_data() -> dict:
    return json.loads(PRD_10_2_GOAL_CONTRACT)


def mutated(data: dict, path: str, value) -> dict:
    clone = copy.deepcopy(data)
    keys = path.split(".")
    target = clone
    for key in keys[:-1]:
        target = target[key]
    target[keys[-1]] = value
    return clone


def codes(errors) -> set[str]:
    return {error.code for error in errors}


def test_prd_10_2_example_round_trips_exactly(exact_round_trip):
    goal = exact_round_trip(GoalContract, PRD_10_2_GOAL_CONTRACT)
    assert goal.objective.metric == "net_revenue"
    assert goal.hard_constraints.minimum_gross_margin_pct == 0.30
    assert goal.status == "draft"
    assert len(goal.allowed_actions) == 11


def test_valid_contract_produces_no_errors(valid_data):
    assert validate_contract(valid_data) == []
    goal = GoalContract.model_validate(valid_data)
    assert validate_contract(goal) == []


# --- unsupported metric / direction (UNSUPPORTED_GOAL) -------------------------------------------


def test_unsupported_metric(valid_data):
    errors = validate_contract(mutated(valid_data, "objective.metric", "brand_awareness"))
    assert codes(errors) == {UNSUPPORTED_GOAL}
    assert errors[0].field == "objective.metric"


def test_unsupported_direction(valid_data):
    errors = validate_contract(mutated(valid_data, "objective.direction", "minimize"))
    assert codes(errors) == {UNSUPPORTED_GOAL}


def test_unsupported_goal_raises_at_construction(valid_data):
    with pytest.raises(ValidationError, match="UNSUPPORTED_GOAL"):
        GoalContract.model_validate(mutated(valid_data, "objective.metric", "orders"))


# --- horizon (3-14 days inclusive) ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "end", "valid"),
    [
        ("2026-08-24T00:00:00Z", "2026-08-27T00:00:00Z", True),  # exactly 3 days
        ("2026-08-24T00:00:00Z", "2026-09-07T00:00:00Z", True),  # exactly 14 days
        ("2026-08-24T00:00:00Z", "2026-08-26T00:00:00Z", False),  # 2 days
        ("2026-08-24T00:00:00Z", "2026-09-08T00:00:00Z", False),  # 15 days
        ("2026-08-24T00:00:00Z", "2026-08-24T00:00:00Z", False),  # zero length
        ("2026-08-30T00:00:00Z", "2026-08-24T00:00:00Z", False),  # inverted
    ],
)
def test_horizon_bounds(valid_data, start: str, end: str, valid: bool):
    data = mutated(valid_data, "horizon.start_at", start)
    data = mutated(data, "horizon.end_at", end)
    errors = validate_contract(data)
    if valid:
        assert errors == []
    else:
        assert codes(errors) == {INVALID_HORIZON}


def test_seven_day_demo_horizon_is_valid(valid_data):
    assert validate_contract(valid_data) == []  # 2026-08-24 -> 2026-08-30T23:59:59 ~ 7 days


def test_unparseable_horizon(valid_data):
    errors = validate_contract(mutated(valid_data, "horizon.start_at", "not-a-date"))
    assert codes(errors) == {INVALID_HORIZON}


# --- margin (0, 1) exclusive ----------------------------------------------------------------------


@pytest.mark.parametrize("margin", [0.0, 1.0, -0.1, 1.5])
def test_invalid_margin(valid_data, margin: float):
    errors = validate_contract(
        mutated(valid_data, "hard_constraints.minimum_gross_margin_pct", margin)
    )
    assert INVALID_MARGIN in codes(errors)


def test_margin_boundaries_inside_range_valid(valid_data):
    data = mutated(valid_data, "hard_constraints.minimum_gross_margin_pct", 0.99)
    assert validate_contract(data) == []


# --- budget ---------------------------------------------------------------------------------------


def test_negative_budget(valid_data):
    errors = validate_contract(
        mutated(valid_data, "hard_constraints.maximum_marketing_spend", -1.0)
    )
    assert codes(errors) == {INVALID_BUDGET}


def test_zero_budget_is_valid(valid_data):
    data = mutated(valid_data, "hard_constraints.maximum_marketing_spend", 0.0)
    assert validate_contract(data) == []


# --- risk-constraint bounds ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("maximum_price_change_pct_per_action", 0.0),
        ("maximum_price_change_pct_per_action", 0.6),
        ("maximum_discount_pct", -0.01),
        ("maximum_discount_pct", 0.95),
        ("maximum_stockout_probability_after_action", 1.5),
        ("maximum_stockout_probability_after_action", -0.1),
        ("maximum_expected_downside", -5.0),
        ("minimum_plan_confidence", 1.2),
    ],
)
def test_risk_constraint_out_of_bounds(valid_data, field: str, value: float):
    errors = validate_contract(mutated(valid_data, f"risk_constraints.{field}", value))
    assert RISK_CONSTRAINT_OUT_OF_BOUNDS in codes(errors)
    assert any(error.field == f"risk_constraints.{field}" for error in errors)


# --- allowed actions --------------------------------------------------------------------------------


def test_unregistered_action(valid_data):
    data = copy.deepcopy(valid_data)
    data["allowed_actions"].append("delete_store")
    errors = validate_contract(data)
    assert codes(errors) == {UNREGISTERED_ACTION}
    assert errors[0].details == {"action": "delete_store"}


def test_unregistered_action_raises_at_construction(valid_data):
    data = copy.deepcopy(valid_data)
    data["allowed_actions"].append("delete_store")
    with pytest.raises(ValidationError):
        GoalContract.model_validate(data)


# --- contradiction: maximum_discount_pct vs minimum_gross_margin_pct -------------------------------


def test_contradictory_discount_and_margin(valid_data):
    data = mutated(valid_data, "hard_constraints.minimum_gross_margin_pct", 0.10)
    data = mutated(data, "risk_constraints.maximum_discount_pct", 0.15)
    errors = validate_contract(data)
    assert codes(errors) == {CONTRADICTORY_CONSTRAINTS}
    assert errors[0].details == {
        "maximum_discount_pct": 0.15,
        "minimum_gross_margin_pct": 0.10,
    }


def test_discount_equal_to_margin_floor_is_contradictory(valid_data):
    data = mutated(valid_data, "hard_constraints.minimum_gross_margin_pct", 0.15)
    errors = validate_contract(data)  # maximum_discount_pct is 0.15 in the example
    assert codes(errors) == {CONTRADICTORY_CONSTRAINTS}


def test_discount_below_margin_floor_is_not_contradictory(valid_data):
    assert validate_contract(valid_data) == []  # 0.15 < 0.30


# --- multiple simultaneous failures ----------------------------------------------------------------


def test_multiple_errors_reported_together(valid_data):
    data = mutated(valid_data, "objective.metric", "clicks")
    data = mutated(data, "hard_constraints.maximum_marketing_spend", -10)
    data = mutated(data, "horizon.end_at", "2026-08-25T00:00:00-04:00")
    errors = validate_contract(data)
    assert {UNSUPPORTED_GOAL, INVALID_BUDGET, INVALID_HORIZON} <= codes(errors)


def test_extra_field_forbidden(valid_data):
    data = copy.deepcopy(valid_data)
    data["surprise"] = True
    with pytest.raises(ValidationError):
        GoalContract.model_validate(data)
