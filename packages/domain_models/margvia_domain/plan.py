"""Candidate plans, simulation output and policy results (PRD sections 16.1-16.3)."""

from typing import Any, Final

from pydantic import Field, field_validator

from ._base import DomainModel
from .enums import ExpectedDirection, ToolName, WindowType

#: Maximum plan size: three sequential atomic actions (PRD section 8 locked decision).
MAX_PLAN_STEPS: Final[int] = 3


class PlanStep(DomainModel):
    """One atomic tool invocation inside a candidate plan (PRD 16.1)."""

    step: int = Field(ge=1)
    tool: ToolName
    parameters: dict[str, Any] = Field(default_factory=dict)


class VerificationWindow(DomainModel):
    """Observation window shape used by signals (PRD 13.1 ``verification_policy``)."""

    window_type: WindowType
    window_value: float = Field(gt=0)


class VerificationPolicy(DomainModel):
    """Full verification contract attached to a candidate plan (PRD 16.1 ``verification``)."""

    primary_metric: str
    expected_direction: ExpectedDirection
    success_threshold: float
    window_type: WindowType
    window_value: float = Field(gt=0)


class CandidatePlan(DomainModel):
    """LLM-proposed plan, schema per PRD 16.1 (field names verbatim).

    ``steps`` may be empty for an explicit ``NO_ACTION`` candidate and never
    exceeds :data:`MAX_PLAN_STEPS` (PRD section 8).
    """

    plan_id: str
    incident_id: str
    goal_version: int = Field(default=1, ge=1)
    hypothesis: str
    steps: list[PlanStep] = Field(default_factory=list)
    verification: VerificationPolicy

    @field_validator("steps")
    @classmethod
    def _validate_steps(cls, steps: list[PlanStep]) -> list[PlanStep]:
        if len(steps) > MAX_PLAN_STEPS:
            raise ValueError(
                f"A plan may contain at most {MAX_PLAN_STEPS} sequential atomic actions "
                f"(PRD section 8); got {len(steps)}."
            )
        numbers = [item.step for item in steps]
        if numbers != sorted(numbers) or len(set(numbers)) != len(numbers):
            raise ValueError("Plan step numbers must be strictly increasing.")
        return steps


class SimulationResult(DomainModel):
    """Deterministic simulation output for one candidate plan (PRD 16.2, verbatim fields).

    ``risk_adjusted_score`` defaults to 0.0; plan ranking (PRD 16.4) owns its value.
    """

    plan_id: str
    expected_incremental_revenue: float
    expected_gross_margin_pct: float
    expected_marketing_spend: float
    stockout_probability: float = Field(ge=0, le=1)
    expected_downside: float
    confidence: float = Field(ge=0, le=1)
    constraint_results: dict[str, Any] = Field(default_factory=dict)
    risk_adjusted_score: float = 0.0


class PolicyResult(DomainModel):
    """Deterministic policy-gate verdict for one plan (PRD 16.3).

    ``reason_codes`` lists the deterministic codes of every failed rule and
    ``evaluated_values`` records ``{rule: {limit, observed}}`` details so every
    rejection is explainable.
    """

    plan_id: str | None = None
    allowed: bool
    reason_codes: list[str] = Field(default_factory=list)
    evaluated_values: dict[str, Any] = Field(default_factory=dict)
