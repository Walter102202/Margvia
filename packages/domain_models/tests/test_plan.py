"""CandidatePlan / SimulationResult round-trips and plan-shape rules (PRD 16.1, 16.2)."""

import pytest
from margvia_domain.plan import (
    MAX_PLAN_STEPS,
    CandidatePlan,
    PlanStep,
    PolicyResult,
    SimulationResult,
    VerificationPolicy,
)
from pydantic import ValidationError

# PRD section 16.1 schema example, verbatim.
PRD_16_1_CANDIDATE_PLAN = """
{
  "plan_id": "plan_001",
  "incident_id": "inc_001",
  "goal_version": 1,
  "hypothesis": "Replacing the constrained bundle item preserves demand while removing stockout risk.",
  "steps": [
    {
      "step": 1,
      "tool": "pause_bundle",
      "parameters": {"bundle_id": "bundle_7"}
    },
    {
      "step": 2,
      "tool": "replace_bundle_product",
      "parameters": {
        "bundle_id": "bundle_7",
        "old_sku": "sku_A",
        "new_sku": "sku_C"
      }
    },
    {
      "step": 3,
      "tool": "reorder_storefront",
      "parameters": {"featured_ids": ["bundle_7"]}
    }
  ],
  "verification": {
    "primary_metric": "stockout_probability",
    "expected_direction": "decrease",
    "success_threshold": 0.40,
    "window_type": "hours",
    "window_value": 6
  }
}
"""

# PRD section 16.2 simulation output example, verbatim.
PRD_16_2_SIMULATION_RESULT = """
{
  "plan_id": "plan_001",
  "expected_incremental_revenue": 310.0,
  "expected_gross_margin_pct": 0.334,
  "expected_marketing_spend": 0.0,
  "stockout_probability": 0.08,
  "expected_downside": 70.0,
  "confidence": 0.82,
  "constraint_results": {},
  "risk_adjusted_score": 183.2
}
"""


def test_prd_16_1_example_round_trips_exactly(exact_round_trip):
    plan = exact_round_trip(CandidatePlan, PRD_16_1_CANDIDATE_PLAN)
    assert [item.tool for item in plan.steps] == [
        "pause_bundle",
        "replace_bundle_product",
        "reorder_storefront",
    ]
    assert plan.verification.expected_direction == "decrease"
    assert plan.verification.success_threshold == 0.40


def test_prd_16_2_example_round_trips_exactly(exact_round_trip):
    sim = exact_round_trip(SimulationResult, PRD_16_2_SIMULATION_RESULT)
    assert sim.risk_adjusted_score == 183.2
    assert sim.constraint_results == {}


def _verification() -> VerificationPolicy:
    return VerificationPolicy(
        primary_metric="stockout_probability",
        expected_direction="decrease",
        success_threshold=0.40,
        window_type="hours",
        window_value=6,
    )


def test_plan_rejects_more_than_three_steps():
    steps = [
        PlanStep(step=index, tool="reorder_storefront", parameters={})
        for index in range(1, MAX_PLAN_STEPS + 2)
    ]
    with pytest.raises(ValidationError, match="at most 3"):
        CandidatePlan(
            plan_id="plan_x",
            incident_id="inc_x",
            hypothesis="too many steps",
            steps=steps,
            verification=_verification(),
        )


def test_plan_rejects_non_increasing_step_numbers():
    steps = [
        PlanStep(step=2, tool="pause_bundle", parameters={}),
        PlanStep(step=1, tool="reorder_storefront", parameters={}),
    ]
    with pytest.raises(ValidationError, match="strictly increasing"):
        CandidatePlan(
            plan_id="plan_x",
            incident_id="inc_x",
            hypothesis="out of order",
            steps=steps,
            verification=_verification(),
        )


def test_no_action_candidate_allows_empty_steps():
    plan = CandidatePlan(
        plan_id="plan_noop",
        incident_id="inc_x",
        hypothesis="No action is the best option.",
        steps=[],
        verification=_verification(),
    )
    assert plan.steps == []


def test_plan_step_rejects_unknown_tool():
    with pytest.raises(ValidationError):
        PlanStep(step=1, tool="drop_database", parameters={})


def test_simulation_result_bounds():
    with pytest.raises(ValidationError):
        SimulationResult(
            plan_id="plan_x",
            expected_incremental_revenue=10.0,
            expected_gross_margin_pct=0.3,
            expected_marketing_spend=0.0,
            stockout_probability=1.5,
            expected_downside=0.0,
            confidence=0.5,
        )


def test_policy_result_shape():
    result = PolicyResult(
        plan_id="plan_001",
        allowed=False,
        reason_codes=["MARGIN_BELOW_MINIMUM"],
        evaluated_values={
            "MARGIN_BELOW_MINIMUM": {"rule": "minimum_gross_margin_pct", "limit": 0.30, "observed": 0.27}
        },
    )
    dumped = result.model_dump(mode="json")
    assert dumped["allowed"] is False
    assert dumped["reason_codes"] == ["MARGIN_BELOW_MINIMUM"]
    assert dumped["evaluated_values"]["MARGIN_BELOW_MINIMUM"]["observed"] == 0.27


def test_policy_result_defaults():
    result = PolicyResult(allowed=True)
    assert result.reason_codes == []
    assert result.evaluated_values == {}
    assert result.plan_id is None
