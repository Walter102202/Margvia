"""Strict, incident-scoped contracts for merchant intervention.

Natural language ends at :class:`DirectiveCompilation`.  Every downstream
operation consumes one of the closed directives below and remains subject to
deterministic validation, policy, audit, and execution controls.
"""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Final, Literal

from pydantic import Field, field_validator, model_validator

from ._base import CausationRef, DomainModel
from .enums import ToolName
from .goal import GoalContract
from .plan import VerificationPolicy

DirectiveKind = Literal[
    "EXECUTE_ACTION",
    "REQUEST_REPLAN",
    "ACCEPT_AND_CLOSE",
    "REQUEST_EXPLANATION",
    "AMEND_GOAL_CONTRACT",
]
DirectiveCompilationStatus = Literal["READY", "NEEDS_CLARIFICATION", "UNSUPPORTED"]
CompilationReasonCode = Literal[
    "AMBIGUOUS_INTENT",
    "MISSING_ACTION_PARAMETERS",
    "UNKNOWN_ENTITY",
    "UNSUPPORTED_ACTION",
    "UNSUPPORTED_GOAL_CHANGE",
]
DirectiveMissingField = Literal[
    "directive.kind",
    "directive.tool",
    "directive.parameters",
    "directive.parameters.sku",
    "directive.parameters.units",
    "directive.parameters.lead_time_days",
    "directive.scope",
    "directive.disposition",
    "directive.topic",
    "directive.change.type",
    "directive.change.constraint_path",
    "directive.change.new_value",
    "directive.change.tool",
]
MerchantDisposition = Literal[
    "ACCEPT_NO_ACTION", "ACCEPT_RESIDUAL_RISK", "HANDLE_EXTERNALLY"
]
ExplanationTopic = Literal[
    "WHY_BLOCKED", "WHY_NO_ACTION", "WHAT_WAS_TRIED", "WHAT_CAN_I_DO", "CURRENT_STATUS"
]


class MerchantInstructionStatus(StrEnum):
    """Durable lifecycle of one merchant instruction."""

    RECEIVED = "RECEIVED"
    QUEUE_FAILED = "QUEUE_FAILED"
    COMPILING = "COMPILING"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    UNSUPPORTED = "UNSUPPORTED"
    FAILED_SCHEMA = "FAILED_SCHEMA"
    VALIDATED = "VALIDATED"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    DECLINED = "DECLINED"
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    APPLIED = "APPLIED"
    REJECTED_POLICY = "REJECTED_POLICY"
    REJECTED_AUDIT = "REJECTED_AUDIT"
    REJECTED_STATE = "REJECTED_STATE"
    STALE_VERSION = "STALE_VERSION"
    FAILED = "FAILED"


class MerchantInstructionReasonCode(StrEnum):
    """Closed machine-readable reasons across compilation and dispatch."""

    AMBIGUOUS_INTENT = "AMBIGUOUS_INTENT"
    MISSING_ACTION_PARAMETERS = "MISSING_ACTION_PARAMETERS"
    UNKNOWN_ENTITY = "UNKNOWN_ENTITY"
    UNSUPPORTED_ACTION = "UNSUPPORTED_ACTION"
    UNSUPPORTED_GOAL_CHANGE = "UNSUPPORTED_GOAL_CHANGE"
    FAILED_SCHEMA = "FAILED_SCHEMA"
    QUEUE_FAILED = "QUEUE_FAILED"
    STALE_INCIDENT_VERSION = "STALE_INCIDENT_VERSION"
    STALE_GOAL_VERSION = "STALE_GOAL_VERSION"
    INCIDENT_BUSY = "INCIDENT_BUSY"
    DIRECTIVE_NOT_ALLOWED_IN_STATE = "DIRECTIVE_NOT_ALLOWED_IN_STATE"
    REPLAN_LIMIT_REACHED = "REPLAN_LIMIT_REACHED"
    TOOL_NOT_PLANNABLE = "TOOL_NOT_PLANNABLE"
    INVALID_TOOL_PARAMETERS = "INVALID_TOOL_PARAMETERS"
    NO_VERIFICATION_POLICY = "NO_VERIFICATION_POLICY"
    GOAL_AMENDMENT_REQUIRED = "GOAL_AMENDMENT_REQUIRED"
    FAILED_NOT_RECOVERABLE = "FAILED_NOT_RECOVERABLE"
    NO_CONTRACT_CHANGE = "NO_CONTRACT_CHANGE"
    INVALID_GOAL_AMENDMENT = "INVALID_GOAL_AMENDMENT"
    CLARIFICATION_LIMIT_REACHED = "CLARIFICATION_LIMIT_REACHED"
    GOAL_NOT_ACTIVE = "GOAL_NOT_ACTIVE"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    MARGIN_BELOW_MINIMUM = "MARGIN_BELOW_MINIMUM"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    PRICE_CHANGE_LIMIT = "PRICE_CHANGE_LIMIT"
    DISCOUNT_LIMIT = "DISCOUNT_LIMIT"
    STOCKOUT_RISK_LIMIT = "STOCKOUT_RISK_LIMIT"
    DOWNSIDE_LIMIT = "DOWNSIDE_LIMIT"
    CONFIDENCE_BELOW_MINIMUM = "CONFIDENCE_BELOW_MINIMUM"
    TOOL_NOT_ALLOWED = "TOOL_NOT_ALLOWED"
    RESOURCE_LOCKED = "RESOURCE_LOCKED"
    NO_ROLLBACK_STRATEGY = "NO_ROLLBACK_STRATEGY"
    AUDITOR_REJECTED = "AUDITOR_REJECTED"


class ExecuteActionDirective(DomainModel):
    kind: Literal["EXECUTE_ACTION"] = "EXECUTE_ACTION"
    tool: ToolName
    parameters: dict[str, Any] = Field(default_factory=dict)

    @field_validator("tool")
    @classmethod
    def reject_rollback(cls, tool: ToolName) -> ToolName:
        if tool == "rollback_action":
            raise ValueError("rollback_action is not a merchant-plannable action")
        return tool


class RequestReplanDirective(DomainModel):
    kind: Literal["REQUEST_REPLAN"] = "REQUEST_REPLAN"
    scope: Literal["CURRENT_INCIDENT_NEXT_RUN"] = "CURRENT_INCIDENT_NEXT_RUN"
    preferred_tools: list[ToolName] = Field(default_factory=list, max_length=5)
    excluded_tools: list[ToolName] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def validate_preferences(self) -> "RequestReplanDirective":
        preferred = set(self.preferred_tools)
        excluded = set(self.excluded_tools)
        if len(preferred) != len(self.preferred_tools) or len(excluded) != len(
            self.excluded_tools
        ):
            raise ValueError("tool preferences must be distinct")
        if preferred & excluded:
            raise ValueError("preferred_tools and excluded_tools must be disjoint")
        if "rollback_action" in preferred or "rollback_action" in excluded:
            raise ValueError("rollback_action cannot be a replan preference")
        return self


class AcceptAndCloseDirective(DomainModel):
    kind: Literal["ACCEPT_AND_CLOSE"] = "ACCEPT_AND_CLOSE"
    disposition: MerchantDisposition


class RequestExplanationDirective(DomainModel):
    kind: Literal["REQUEST_EXPLANATION"] = "REQUEST_EXPLANATION"
    topic: ExplanationTopic


ConstraintPath = Literal[
    "hard_constraints.minimum_gross_margin_pct",
    "hard_constraints.maximum_marketing_spend",
    "risk_constraints.maximum_price_change_pct_per_action",
    "risk_constraints.maximum_discount_pct",
    "risk_constraints.maximum_stockout_probability_after_action",
    "risk_constraints.maximum_expected_downside",
    "risk_constraints.minimum_plan_confidence",
]


class AmendableConstraint(DomainModel):
    """How a scalar constraint changes the amount of merchant permission."""

    relaxation_direction: Literal["increase", "decrease"]


AMENDABLE_CONSTRAINTS: Final[dict[ConstraintPath, AmendableConstraint]] = {
    "hard_constraints.minimum_gross_margin_pct": AmendableConstraint(
        relaxation_direction="decrease"
    ),
    "hard_constraints.maximum_marketing_spend": AmendableConstraint(
        relaxation_direction="increase"
    ),
    "risk_constraints.maximum_price_change_pct_per_action": AmendableConstraint(
        relaxation_direction="increase"
    ),
    "risk_constraints.maximum_discount_pct": AmendableConstraint(
        relaxation_direction="increase"
    ),
    "risk_constraints.maximum_stockout_probability_after_action": AmendableConstraint(
        relaxation_direction="increase"
    ),
    "risk_constraints.maximum_expected_downside": AmendableConstraint(
        relaxation_direction="increase"
    ),
    "risk_constraints.minimum_plan_confidence": AmendableConstraint(
        relaxation_direction="decrease"
    ),
}


class SetConstraintValue(DomainModel):
    type: Literal["SET_CONSTRAINT_VALUE"] = "SET_CONSTRAINT_VALUE"
    constraint_path: ConstraintPath
    new_value: float


class AddAllowedAction(DomainModel):
    type: Literal["ADD_ALLOWED_ACTION"] = "ADD_ALLOWED_ACTION"
    tool: ToolName

    @field_validator("tool")
    @classmethod
    def reject_rollback(cls, tool: ToolName) -> ToolName:
        if tool == "rollback_action":
            raise ValueError("rollback_action cannot be added to a goal")
        return tool


class RemoveAllowedAction(DomainModel):
    type: Literal["REMOVE_ALLOWED_ACTION"] = "REMOVE_ALLOWED_ACTION"
    tool: ToolName

    @field_validator("tool")
    @classmethod
    def reject_rollback(cls, tool: ToolName) -> ToolName:
        if tool == "rollback_action":
            raise ValueError("rollback_action is not an amendable goal permission")
        return tool


GoalContractChange = Annotated[
    SetConstraintValue | AddAllowedAction | RemoveAllowedAction,
    Field(discriminator="type"),
]


class AmendGoalContractDirective(DomainModel):
    kind: Literal["AMEND_GOAL_CONTRACT"] = "AMEND_GOAL_CONTRACT"
    change: GoalContractChange


IncidentDirective = Annotated[
    ExecuteActionDirective
    | RequestReplanDirective
    | AcceptAndCloseDirective
    | RequestExplanationDirective
    | AmendGoalContractDirective,
    Field(discriminator="kind"),
]


class DirectiveCompilation(DomainModel):
    status: DirectiveCompilationStatus
    directive: IncidentDirective | None = None
    reason_code: CompilationReasonCode | None = None
    missing_fields: list[DirectiveMissingField] = Field(default_factory=list)

    @model_validator(mode="after")
    def enforce_state(self) -> "DirectiveCompilation":
        if self.status == "READY":
            if self.directive is None or self.reason_code is not None or self.missing_fields:
                raise ValueError("READY requires exactly one directive")
        elif self.directive is not None or self.reason_code is None:
            raise ValueError(f"{self.status} cannot carry a directive")
        elif self.status == "NEEDS_CLARIFICATION" and not self.missing_fields:
            raise ValueError("NEEDS_CLARIFICATION requires at least one missing field")
        elif self.status == "UNSUPPORTED" and self.missing_fields:
            raise ValueError("UNSUPPORTED cannot carry missing fields")
        return self


class InterventionRequestStatus(StrEnum):
    OPEN = "OPEN"
    PENDING_CONFIRMATION = "PENDING_CONFIRMATION"
    ANSWERED = "ANSWERED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class InterventionRequestReason(StrEnum):
    POLICY_BLOCKED = "POLICY_BLOCKED"
    RECOVERABLE_FAILURE = "RECOVERABLE_FAILURE"
    REPLAN_EXHAUSTED = "REPLAN_EXHAUSTED"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"


class InterventionRequest(DomainModel):
    intervention_request_id: str
    store_id: str
    goal_id: str
    goal_version: int = Field(ge=1)
    incident_id: str
    workflow_run_id: str | None = None
    reason: InterventionRequestReason
    reason_codes: list[str] = Field(default_factory=list)
    evaluated_values: dict[str, Any] = Field(default_factory=dict)
    allowed_directives: list[DirectiveKind] = Field(default_factory=list)
    verification_policy: VerificationPolicy | None = None
    status: InterventionRequestStatus = InterventionRequestStatus.OPEN
    channel_delivery: dict[str, Any] | None = None
    correlation_id: str
    root_trigger_id: str
    causation_ref: CausationRef
    created_at: datetime
    answered_at: datetime | None = None
    expires_at: datetime
    schema_version: int = 1


DecisionNoticeKind = Literal[
    "ACTION_EXECUTED", "ROLLED_BACK", "POLICY_BLOCKED", "STOCK_EXHAUSTED"
]


class DecisionNotice(DomainModel):
    """One outbound "a decision left the product" message (design extension).

    Fired by code on incident state transitions — and on the business fact
    "stock exhausted" (``STOCK_EXHAUSTED``: a storefront purchase took a SKU
    to 0 available) — never a tool the model can pick, never an input to a
    decision (PRD principle 12: the decision is already persisted when the
    notice is built). ``headline``/``detail`` are a
    deterministic projection over persisted plan/action/verification
    documents (PRD 24.10); ``console_url`` is the deep link every message
    ends with.
    """

    incident_id: str
    goal_id: str
    kind: DecisionNoticeKind
    headline: str
    detail: str
    console_url: str
    correlation_id: str
    occurred_at: datetime


class InstructionStatusEntry(DomainModel):
    status: MerchantInstructionStatus
    at: datetime
    code: str | None = None
    artifact_ref: CausationRef | None = None


class DirectiveValidationError(DomainModel):
    code: MerchantInstructionReasonCode
    field: str | None = None
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class MerchantInstruction(DomainModel):
    merchant_instruction_id: str
    store_id: str
    goal_id: str
    compiled_goal_version: int | None = Field(default=None, ge=1)
    incident_id: str
    intervention_request_id: str | None = None
    parent_instruction_id: str | None = None
    source_text: str = Field(min_length=1, max_length=2_000)
    channel: Literal["console", "api", "telegram"] = "console"
    channel_context: dict[str, Any] = Field(default_factory=dict)
    actor_type: Literal["merchant", "operator", "system"] = "merchant"
    actor_ref: str | None = None
    expected_incident_version: int = Field(ge=1)
    expected_goal_store_version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1, max_length=200)
    payload_hash: str
    compilation: DirectiveCompilation | None = None
    directive: IncidentDirective | None = None
    status: MerchantInstructionStatus = MerchantInstructionStatus.RECEIVED
    status_history: list[InstructionStatusEntry] = Field(default_factory=list)
    validation_errors: list[DirectiveValidationError] = Field(default_factory=list)
    compile_workflow_run_id: str | None = None
    operation_workflow_run_id: str | None = None
    result_refs: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str
    root_trigger_id: str
    causation_ref: CausationRef
    created_at: datetime
    compiled_at: datetime | None = None
    completed_at: datetime | None = None
    schema_version: int = 1


class GoalAmendmentStatus(StrEnum):
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    CONFIRMED_PENDING_REEVALUATION = "CONFIRMED_PENDING_REEVALUATION"
    CONFIRMED = "CONFIRMED"
    DECLINED = "DECLINED"
    STALE = "STALE"
    INVALID = "INVALID"


class GoalAmendment(DomainModel):
    goal_amendment_id: str
    store_id: str
    goal_id: str
    incident_id: str
    merchant_instruction_id: str
    base_goal_version: int = Field(ge=1)
    proposed_goal_version: int = Field(ge=2)
    change: GoalContractChange
    before_value: Any
    after_value: Any
    effect: Literal["RELAXATION", "TIGHTENING", "PERMISSION_ADDED", "PERMISSION_REMOVED"]
    proposed_contract_hash: str
    proposed_contract: GoalContract
    horizon_preserved: Literal[True] = True
    baseline_preserved: Literal[True] = True
    status: GoalAmendmentStatus = GoalAmendmentStatus.AWAITING_CONFIRMATION
    expected_goal_store_version: int = Field(ge=1)
    confirmed_by: str | None = None
    confirmed_at: datetime | None = None
    declined_at: datetime | None = None
    resume_instruction_id: str | None = None
    amendment_event_id: str | None = None
    reevaluation_result: dict[str, Any] = Field(default_factory=dict)
    reevaluated_at: datetime | None = None
    correlation_id: str
    root_trigger_id: str
    causation_ref: CausationRef
    created_at: datetime
    schema_version: int = 1

    @model_validator(mode="after")
    def versions_are_consecutive(self) -> "GoalAmendment":
        if self.proposed_goal_version != self.base_goal_version + 1:
            raise ValueError("a goal amendment must propose the next consecutive version")
        return self


class GoalRevision(DomainModel):
    goal_revision_id: str
    store_id: str
    goal_id: str
    version: int = Field(ge=1)
    contract: GoalContract
    baseline_weekly_revenue: float | None = None
    effective_at: datetime
    contract_hash: str
    amendment_id: str | None = None
    correlation_id: str
    root_trigger_id: str
    causation_ref: CausationRef
    schema_version: int = 1

    @model_validator(mode="after")
    def contract_version_matches_revision(self) -> "GoalRevision":
        if self.contract.goal_id != self.goal_id or self.contract.version != self.version:
            raise ValueError("goal revision identity must match its contract snapshot")
        return self
