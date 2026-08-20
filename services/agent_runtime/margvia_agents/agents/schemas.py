"""Strict Pydantic output schemas for every LLM stage (PRD 15.3: strict structured schemas).

Every schema forbids extra fields so an out-of-contract model output fails
validation and enters the single schema-repair retry (PRD 15.3). The planner
schema deliberately carries no artifact IDs: the deterministic layer mints
``plan_id``s and attaches ``incident_id`` — the LLM proposes, code controls
(PRD 7.4).
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Urgency = Literal["low", "medium", "high", "critical"]


class StageOutput(BaseModel):
    """Base class for stage output schemas (strict validation)."""

    model_config = ConfigDict(extra="forbid")


# --- ObjectiveCompiler -----------------------------------------------------------------------


class CompiledObjective(StageOutput):
    metric: str
    direction: str
    target_value: float | None = None
    comparison_baseline: str = "forecast_no_action"


class CompiledHardConstraints(StageOutput):
    minimum_gross_margin_pct: float
    maximum_marketing_spend: float


class CompiledRiskConstraints(StageOutput):
    maximum_price_change_pct_per_action: float
    maximum_discount_pct: float
    maximum_stockout_probability_after_action: float
    maximum_expected_downside: float
    minimum_plan_confidence: float


class CompiledContract(StageOutput):
    """Contract draft fields the compiler extracts; timestamps are set by code.

    ``horizon_days`` (not start/end timestamps) keeps the LLM away from clock
    values: the deterministic layer anchors the horizon at ``clock.now()``.
    """

    source_text: str
    objective: CompiledObjective
    horizon_days: int = Field(ge=1, le=30)
    hard_constraints: CompiledHardConstraints
    risk_constraints: CompiledRiskConstraints
    allowed_actions: list[str]


class CompiledGoal(StageOutput):
    """ObjectiveCompiler output: a draft contract or an explicit unsupported verdict."""

    supported: bool
    explanation: str
    contract: CompiledContract | None = None


# --- CommerceDirector ------------------------------------------------------------------------


class Diagnosis(StageOutput):
    """Concise diagnosis, urgency and decision context (PRD 15.2). No tool calls."""

    summary: str
    urgency: Urgency
    signal_type: str | None = None
    key_evidence: dict[str, Any] = Field(default_factory=dict)
    risks: list[str] = Field(default_factory=list)
    recommended_focus: str = ""


# --- ActionPlanner ---------------------------------------------------------------------------


class PlannedStep(StageOutput):
    step: int = Field(ge=1)
    tool: str
    parameters: dict[str, Any] = Field(default_factory=dict)


#: The metrics ``verifier.read_metric`` can observe deterministically. Anything
#: else would read as ``None`` -> INCONCLUSIVE twice -> a FAILED incident, so an
#: unsupported name must fail schema validation into the PRD 15.3 repair retry.
VerificationMetric = Literal[
    "conversion_rate",
    "checkout_completion_rate",
    "gross_margin_pct",
    "net_revenue",
    "campaign_incremental_profit",
    "stockout_probability",
    "days_of_supply",
]


class PlannedVerification(StageOutput):
    primary_metric: VerificationMetric
    expected_direction: Literal["increase", "decrease"]
    success_threshold: float
    window_type: Literal["hours", "days", "sessions", "orders"]
    window_value: float = Field(gt=0)


class PlannedPlan(StageOutput):
    """One candidate plan proposal. Zero steps = an explicit NO_ACTION candidate."""

    key: str = Field(min_length=1, description="Deterministic label, e.g. 'raise-price'.")
    hypothesis: str
    steps: list[PlannedStep] = Field(default_factory=list, max_length=3)
    verification: PlannedVerification
    expected_effect: dict[str, Any] = Field(default_factory=dict)


class CandidatePlanSet(StageOutput):
    """Two to four candidate plans; NO_ACTION included when acting is not clearly beneficial."""

    plans: list[PlannedPlan] = Field(min_length=2, max_length=4)
    rationale: str = ""


# --- RiskAuditor -----------------------------------------------------------------------------


class RiskAuditFlag(StageOutput):
    plan_id: str
    concern: str
    severity: Literal["info", "warning", "block"]


class RiskAudit(StageOutput):
    """Audit over policy-passing plans only; it can remove plans but never resurrect one."""

    flags: list[RiskAuditFlag] = Field(default_factory=list)
    approved_plan_ids: list[str] = Field(default_factory=list)
    notes: str = ""


# --- VerifierSummary -------------------------------------------------------------------------


class VerifierSummary(StageOutput):
    """One-sentence outcome summary; the metric itself is computed deterministically."""

    outcome: str
    summary: str
    recommend_replan: bool = False
