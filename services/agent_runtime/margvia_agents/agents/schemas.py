"""Strict Pydantic output schemas for every LLM stage (PRD 15.3: strict structured schemas).

Every schema forbids extra fields so an out-of-contract model output fails
validation and enters the single schema-repair retry (PRD 15.3). The planner
schema deliberately carries no artifact IDs: the deterministic layer mints
``plan_id``s and attaches ``incident_id`` — the LLM proposes, code controls
(PRD 7.4).
"""

from typing import Any, Final, Literal

from margvia_domain.enums import ToolName
from margvia_tools.params import PARAM_MODELS
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

Urgency = Literal["low", "medium", "high", "critical"]


class StageOutput(BaseModel):
    """Base class for stage output schemas (strict validation)."""

    model_config = ConfigDict(extra="forbid")


# --- ObjectiveCompiler -----------------------------------------------------------------------


COMPILER_ALLOWED_ACTIONS: Final[list[str]] = [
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
    "request_restock",
    "update_product_status",
]


class CompiledObjective(StageOutput):
    metric: Literal["net_revenue"]
    direction: Literal["maximize"]
    target_value: float | None = None
    comparison_baseline: str = Field(min_length=1, max_length=100)


class CompiledHardConstraints(StageOutput):
    minimum_gross_margin_pct: float = Field(gt=0.0, lt=1.0)
    maximum_marketing_spend: float = Field(ge=0.0)


class CompiledRiskConstraints(StageOutput):
    maximum_price_change_pct_per_action: float = Field(gt=0.0, le=0.5)
    maximum_discount_pct: float = Field(ge=0.0, le=0.9)
    maximum_stockout_probability_after_action: float = Field(ge=0.0, le=1.0)
    maximum_expected_downside: float = Field(ge=0.0)
    minimum_plan_confidence: float = Field(ge=0.0, le=1.0)


class CompiledContract(StageOutput):
    """Contract draft fields the compiler extracts; timestamps are set by code.

    ``horizon_days`` (not start/end timestamps) keeps the LLM away from clock
    values: the deterministic layer anchors the horizon at ``clock.now()``.
    """

    source_text: str = Field(min_length=1, max_length=2_000)
    objective: CompiledObjective
    horizon_days: int = Field(ge=3, le=14)
    hard_constraints: CompiledHardConstraints
    risk_constraints: CompiledRiskConstraints
    allowed_actions: list[str]

    @model_validator(mode="after")
    def _enforce_contract_domain(self) -> "CompiledContract":
        if self.allowed_actions != COMPILER_ALLOWED_ACTIONS:
            raise ValueError("allowed_actions must match the compiler allowlist exactly")
        if (
            self.risk_constraints.maximum_discount_pct
            >= self.hard_constraints.minimum_gross_margin_pct
        ):
            raise ValueError("maximum discount must stay below the minimum margin")
        return self


GoalIntakeStatus = Literal["clarifying", "ready", "unsupported"]
GoalIntakeField = Literal["objective", "horizon", "guardrails"]


class ClarificationOption(StageOutput):
    label: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=2, max_length=120, pattern=r"^[^_]+$")
    recommended: bool = False


class ClarificationQuestion(StageOutput):
    field: GoalIntakeField
    prompt: str = Field(min_length=1, max_length=300)
    options: list[ClarificationOption] = Field(min_length=1, max_length=4)


class CompiledGoal(StageOutput):
    """ObjectiveCompiler output for legacy compile and guided intake turns."""

    supported: bool
    explanation: str = Field(min_length=1, max_length=500)
    contract: CompiledContract | None = None
    status: GoalIntakeStatus
    assistant_message: str = Field(min_length=1, max_length=500)
    confirmed_fields: list[GoalIntakeField] = Field(max_length=3)
    question: ClarificationQuestion | None

    @model_validator(mode="after")
    def _enforce_intake_state(self) -> "CompiledGoal":
        order: tuple[GoalIntakeField, ...] = ("objective", "horizon", "guardrails")
        confirmed = tuple(self.confirmed_fields)
        if confirmed != order[: len(confirmed)]:
            raise ValueError("confirmed_fields must be a unique prefix of the intake order")
        if self.status == "unsupported":
            if self.supported or self.contract is not None:
                raise ValueError("unsupported intake turns cannot carry a supported contract")
            if confirmed:
                raise ValueError("unsupported intake turns cannot confirm goal decisions")
            if self.question is None or self.question.field != "objective":
                raise ValueError("unsupported intake turns require an objective recovery question")
            if not any(option.recommended for option in self.question.options):
                raise ValueError("unsupported recovery requires a recommended option")
            return self
        if not self.supported or self.contract is None:
            raise ValueError(f"{self.status} intake turns require a supported contract")
        if self.status == "ready":
            if confirmed != order or self.question is not None:
                raise ValueError("ready intake turns require every decision and no question")
            return self
        if len(confirmed) == len(order):
            raise ValueError("clarifying turns cannot have every decision confirmed")
        next_field = order[len(confirmed)]
        if self.question is None or self.question.field != next_field:
            raise ValueError("clarifying turns must ask for the first unconfirmed decision")
        if not any(option.recommended for option in self.question.options):
            raise ValueError("clarifying turns require a recommended option")
        return self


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


#: Proposal-only parameter keys per tool: they exist for the deterministic
#: policy gate (rule 3a measures a price change) and are stripped before
#: execution, so the gateway's strict param models never see them and
#: proposal-time validation must ignore them for the same reason.
POLICY_ONLY_PARAMETER_KEYS: Final[dict[str, frozenset[str]]] = {
    "update_product_price": frozenset({"old_price", "price_pct_change"}),
}


class PlannedStep(StageOutput):
    step: int = Field(ge=1)
    #: The closed tool registry, not a free string: an unregistered name fails
    #: field validation here and enters the PRD 15.3 repair retry. It must never
    #: reach the deterministic layer, where ``PlanStep.tool`` is the same closed
    #: type but its ValidationError is NOT a schema violation — it escapes the
    #: runner as an unhandled error and strands the incident in PLANNING. The
    #: literal also reaches the model: it is the only tool constraint in the
    #: response schema ADK generates, which is otherwise a bare string.
    tool: ToolName
    parameters: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _parameters_must_be_executable(self) -> "PlannedStep":
        """Validate and normalize parameters against the gateway's model (PRD 17).

        A step the gateway would reject with INVALID_PARAMETERS must fail HERE,
        at proposal time, entering the single PRD 15.3 repair retry — never
        surviving simulation, policy and ranking only to explode at execution.

        The validated values are written back. The gateway's models are lax, so
        ``60.0`` (or ``"60"``) validates for an ``int`` field and the gateway
        would execute it as ``60`` — but the simulator's effects are strict and
        score an un-normalized value as a no-op, which the policy gate then
        rejects for not improving. Keeping the raw value turned an executable
        plan into a silent POLICY_BLOCKED.
        """
        model = PARAM_MODELS.get(self.tool)
        if model is None:
            # Registry drift (tests/test_registry_sync.py guards it): fail closed
            # as a schema violation rather than escaping as an unhandled error.
            raise ValueError(
                f"step {self.step} tool '{self.tool}': no gateway param model is registered"
            )
        policy_only = POLICY_ONLY_PARAMETER_KEYS.get(self.tool, frozenset())
        executable = {
            key: value for key, value in self.parameters.items() if key not in policy_only
        }
        try:
            validated = model.model_validate(executable)
        except ValidationError as exc:
            raise ValueError(
                f"step {self.step} tool '{self.tool}': parameters would be rejected "
                f"by the tool gateway ({model.__name__}): {exc}"
            ) from exc
        # ``exclude_unset`` keeps this a normalization of what the planner sent:
        # a full dump would inject optional defaults (a null ``bundle_id``) that
        # the planner never proposed into what the gateway and console see.
        self.parameters = {**self.parameters, **validated.model_dump(exclude_unset=True)}
        return self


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


# --- MorningBriefWriter ----------------------------------------------------------------------


#: Ceilings on the merchant-facing brief. The brief is prose, so the schema is
#: the only thing bounding it: a headline that does not fit one line, or a wall
#: of text, is a worse brief, not a richer one.
BRIEF_HEADLINE_MAX_CHARS: Final[int] = 120
BRIEF_PARAGRAPH_MAX_CHARS: Final[int] = 320


class MorningBrief(StageOutput):
    """The daily review's merchant-facing prose (design extension over PRD 9.3).

    ``mentions`` is the anti-hallucination contract: every entity the brief
    names must already exist in the stage context. The membership check itself
    is deterministic and lives outside this model (the context is not available
    to a field validator) — :func:`margvia_agents.agents.morning_brief.spec`
    binds it as the stage's ``post_validate`` hook, so an invented product or
    campaign enters the single PRD 15.3 repair retry exactly like a malformed
    field would.
    """

    headline: str = Field(min_length=1, max_length=BRIEF_HEADLINE_MAX_CHARS)
    paragraphs: list[str] = Field(min_length=2, max_length=4)
    mentions: list[str] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def _paragraphs_are_bounded_prose(self) -> "MorningBrief":
        for index, paragraph in enumerate(self.paragraphs, start=1):
            text = paragraph.strip()
            if not text:
                raise ValueError(f"paragraph {index} is empty")
            if len(paragraph) > BRIEF_PARAGRAPH_MAX_CHARS:
                raise ValueError(
                    f"paragraph {index} is {len(paragraph)} characters; "
                    f"the limit is {BRIEF_PARAGRAPH_MAX_CHARS}"
                )
        return self
