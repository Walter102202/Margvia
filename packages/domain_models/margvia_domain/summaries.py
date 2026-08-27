"""Audit and observability summaries (PRD sections 13.1, 13.3, 24.5, 24.6).

Contains the persisted signal-engine artifacts (``DetectorRun``, ``BusinessSignal``),
the model-cost observability records (``ModelCallSummary``, ``AgentRunSummary``) and
the deterministic ``BusinessSnapshot`` aggregate the signal worker maintains.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import Field, model_validator

from ._base import CausationRef, DomainModel
from .entities import InboundLot
from .enums import (
    CooldownStatus,
    DetectorDecision,
    DetectorReasonCode,
    Severity,
    SignalType,
    ToolName,
    TriggerType,
)
from .plan import VerificationWindow


class DetectorRun(DomainModel):
    """Persisted deterministic detector evaluation (PRD 13.3, field names verbatim)."""

    detector_run_id: str
    detector_name: SignalType
    store_id: str
    goal_id: str | None = None
    goal_version: int = Field(default=1, ge=1)
    correlation_id: str
    root_trigger_id: str
    causation_ref: CausationRef | None = None
    input_event_ids: list[str] = Field(default_factory=list)
    input_state_version: int
    observed_value: float | None = None
    threshold_value: float | None = None
    estimated_impact: float | None = None
    eligible_actions_count: int = Field(default=0, ge=0)
    cooldown_status: CooldownStatus = CooldownStatus.CLEAR
    decision: DetectorDecision
    reason_code: DetectorReasonCode
    evaluated_at: datetime


class GoalRelevance(DomainModel):
    """Persisted explanation of how a signal relates to the active goal."""

    relationship: Literal["direct", "indirect", "none"]
    objective_or_constraint: str
    explanation: str
    estimated_goal_impact: float | None = None
    impact_calculation: dict[str, Any] = Field(default_factory=dict)
    action_authorized: bool = False


# Single source for the signal-type → goal-relevance wording used by the live
# materiality gate, the v1-signal backfill below and the eval fixtures.
# tests/test_registry_sync.py enforces that the two tables cover SIGNAL_TYPES.
DIRECT_CONSTRAINT_BY_SIGNAL: dict[str, tuple[str, str]] = {
    "inventory_plan_at_risk": (
        "risk_constraints.maximum_stockout_probability_after_action",
        "Projected availability exceeds the goal's accepted stockout-risk limit.",
    ),
    "margin_floor_at_risk": (
        "hard_constraints.minimum_gross_margin_pct",
        "Projected gross margin is below the goal's minimum.",
    ),
    "campaign_underperforming": (
        "hard_constraints.maximum_marketing_spend",
        "Unprofitable campaign spend threatens the goal's marketing budget.",
    ),
}

INDIRECT_EXPLANATION_BY_SIGNAL: dict[str, str] = {
    "conversion_drop_detected": "Lower conversion puts projected net revenue at risk.",
    "bundle_opportunity_detected": (
        "Higher product affinity creates a material net-revenue opportunity."
    ),
    "overstock_risk_detected": (
        "Excess inventory ties up capital and reduces the net-revenue opportunity."
    ),
    "checkout_friction_detected": (
        "Checkout abandonment puts projected net revenue at risk."
    ),
}


def goal_relevance_wording(signal_type: str) -> tuple[str, str, str]:
    """Return ``(relationship, objective_or_constraint, explanation)`` for a signal type.

    Raises ``KeyError`` for a signal type without registered wording so the live
    emission path fails loudly instead of inventing copy.
    """
    direct = DIRECT_CONSTRAINT_BY_SIGNAL.get(signal_type)
    if direct is not None:
        objective_or_constraint, explanation = direct
        return "direct", objective_or_constraint, explanation
    return "indirect", "objective.net_revenue", INDIRECT_EXPLANATION_BY_SIGNAL[signal_type]


class BusinessSignal(DomainModel):
    """Material business signal emitted by a detector (PRD 13.1, field names verbatim).

    ``incident_id`` is an additive optional field: PRD 13.1 requires the signal to
    reference "the generated or updated incident" even though the JSON example
    omits the field; the signal worker fills it after opening/updating the incident.
    """

    @model_validator(mode="before")
    @classmethod
    def backfill_v1_goal_relevance(cls, value: Any) -> Any:
        """Read persisted v1 signals created before goal relevance was added.

        Version 2 makes the explanation mandatory.  We only synthesize it for
        an explicitly versioned v1 document, so malformed current documents
        continue to fail strict validation.
        """
        if not isinstance(value, dict):
            return value
        if value.get("schema_version") != 1 or "goal_relevance" in value:
            return value

        signal_type = str(value.get("type") or "")
        try:
            relationship, objective, explanation = goal_relevance_wording(signal_type)
        except KeyError:
            # Legacy documents may carry a signal type that no longer has
            # registered wording; migration stays lenient where emission is strict.
            relationship = "indirect"
            objective = "objective.net_revenue"
            explanation = "This material business change may affect projected net revenue."

        impact = dict(value.get("goal_impact") or {})
        estimated = impact.get("estimated_revenue_at_risk")
        migrated = dict(value)
        migrated["goal_relevance"] = {
            "relationship": relationship,
            "objective_or_constraint": objective,
            "explanation": explanation,
            "estimated_goal_impact": estimated,
            "impact_calculation": impact,
            "action_authorized": bool(value.get("eligible_actions")),
        }
        return migrated

    signal_id: str
    store_id: str
    goal_id: str | None = None
    goal_version: int = Field(default=1, ge=1)
    type: SignalType
    severity: Severity
    entity_ids: list[str] = Field(default_factory=list)
    detected_at: datetime
    detector_run_id: str
    correlation_id: str
    root_trigger_id: str
    causation_ref: CausationRef | None = None
    input_state_version: int
    evidence: dict[str, Any] = Field(default_factory=dict)
    goal_impact: dict[str, Any] = Field(default_factory=dict)
    goal_relevance: GoalRelevance
    eligible_actions: list[ToolName] = Field(default_factory=list)
    materiality_score: float
    deduplication_key: str
    cooldown_until: datetime | None = None
    verification_policy: VerificationWindow
    incident_id: str | None = None
    schema_version: int = 2


class ModelUsage(DomainModel):
    """Billable usage categories from response ``usage_metadata`` (PRD 24.5)."""

    prompt_tokens: int = Field(default=0, ge=0)
    candidate_tokens: int = Field(default=0, ge=0)
    cached_content_tokens: int = Field(default=0, ge=0)
    tool_use_prompt_tokens: int = Field(default=0, ge=0)
    thought_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class ModelCallSummary(DomainModel):
    """Compact per-model-response record (PRD 24.5, field names verbatim).

    ``usage``, ``pricing_catalog_version`` and ``estimated_cost_usd`` are ``None``
    when the provider returned no usage metadata (cost status ``USAGE_UNAVAILABLE``
    in the pricing package). ``status`` carries the call status (e.g. ``SUCCESS``,
    ``FAILED``, ``SCHEMA_INVALID``); no chain-of-thought or prompt bodies are
    persisted (PRD 24.8).
    """

    model_call_id: str
    workflow_run_id: str
    goal_id: str | None = None
    incident_id: str | None = None
    agent_stage: str
    adk_session_id: str | None = None
    adk_invocation_id: str | None = None
    adk_event_id: str | None = None
    model: str
    model_version: str | None = None
    prompt_template_id: str
    prompt_template_version: str
    prompt_template_hash: str
    started_at: datetime
    latency_ms: int = Field(ge=0)
    status: str = "SUCCESS"
    usage: ModelUsage | None = None
    pricing_catalog_version: str | None = None
    estimated_cost_usd: Decimal | None = None
    trace_id: str | None = None
    span_id: str | None = None
    store_id: str = "demo_store"
    schema_version: int = 1


#: Why the context projection dropped (or neutralised) one item before any LLM
#: stage saw it: the key is outside the evidence allowlist, a numeric key carried
#: a non-number, a token key carried free text, or an entity id was replaced by
#: the ``unrecognized_entity_id`` placeholder.
ContextDropReason = Literal["unknown_key", "non_numeric", "not_token", "placeholder"]


class DroppedContextItem(DomainModel):
    """One item the projection refused, with the deterministic reason (PRD 15.4)."""

    key: str = Field(max_length=200)
    reason: ContextDropReason


class ContextProjection(DomainModel):
    """What the signal projection received vs what the LLM stages were shown.

    Persisted on the run summary so the Console can prove "what came in vs what
    the model saw" from an artifact (PRD 7.10 / 24.10) instead of re-deriving it.
    ``evidence_in`` is detector evidence, never a prompt or a response (PRD 24.8);
    every string in it is cut to 200 characters and ``truncated`` says so.
    """

    evidence_in: dict[str, Any] = Field(default_factory=dict)
    evidence_out: dict[str, Any] = Field(default_factory=dict)
    entity_ids_in: list[str] = Field(default_factory=list)
    entity_ids_out: list[str] = Field(default_factory=list)
    dropped: list[DroppedContextItem] = Field(default_factory=list)
    truncated: bool = False


class AgentRunSummary(DomainModel):
    """Roll-up of one bounded workflow run (PRD 24.6 bullet list).

    ``selected_plan_id`` is ``None`` when the run selected ``NO_ACTION``. A workflow
    run cannot be marked complete until this summary is finalized (PRD 15.5).
    ``context_projection`` is recorded by LoadContext for signal-triggered runs and
    stays ``None`` for runs without a signal (and for documents that predate it).
    """

    workflow_run_id: str
    store_id: str = "demo_store"
    goal_id: str | None = None
    goal_version: int | None = Field(default=None, ge=1)
    incident_id: str | None = None
    trigger_type: TriggerType
    trigger_ref: str
    correlation_id: str | None = None
    root_trigger_id: str | None = None
    causation_ref: CausationRef | None = None
    adk_session_id: str | None = None
    adk_invocation_id: str | None = None
    started_at: datetime
    completed_at: datetime | None = None
    status: str = "RUNNING"
    agents_visited: list[str] = Field(default_factory=list)
    model_call_count: int = Field(default=0, ge=0)
    schema_repair_count: int = Field(default=0, ge=0)
    tool_call_count: int = Field(default=0, ge=0)
    token_totals: ModelUsage = Field(default_factory=ModelUsage)
    estimated_model_cost_usd: Decimal | None = None
    errors: list[str] = Field(default_factory=list)
    retry_count: int = Field(default=0, ge=0)
    selected_plan_id: str | None = None
    trace_id: str | None = None
    context_projection: ContextProjection | None = None
    schema_version: int = 1


# --- Business snapshot (deterministic aggregate state, PRD 13 / signal worker) -------------------


class SkuVelocity(DomainModel):
    """Per-SKU demand inputs for the PRD 11 forecast formula."""

    recent_daily_velocity: float = 0.0
    same_weekday_baseline: float = 0.0
    adjusted_daily_forecast: float | None = None


class SkuStock(DomainModel):
    """Per-SKU stock view inside a snapshot (available = on_hand - reserved)."""

    on_hand: int = Field(default=0, ge=0)
    reserved: int = Field(default=0, ge=0)
    available: int = 0
    safety_stock: int = Field(default=0, ge=0)
    inbound: list[InboundLot] = Field(default_factory=list)
    age_days: int = Field(default=0, ge=0)


class ConversionWindow(DomainModel):
    sessions: int = Field(default=0, ge=0)
    orders: int = Field(default=0, ge=0)
    conversion_rate: float | None = None
    baseline_conversion_rate: float | None = None


class CheckoutWindow(DomainModel):
    started: int = Field(default=0, ge=0)
    completed: int = Field(default=0, ge=0)
    completion_rate: float | None = None
    baseline_completion_rate: float | None = None
    abandon_reasons: dict[str, int] = Field(default_factory=dict)


class CampaignSnapshot(DomainModel):
    campaign_id: str
    spend: float = 0.0
    attributable_revenue: float = 0.0
    recipients: int = Field(default=0, ge=0)
    conversions: int = Field(default=0, ge=0)
    conversion_rate: float | None = None
    baseline_conversion_rate: float | None = None
    incremental_profit: float | None = None
    hours_active: float = 0.0


class BusinessSnapshot(DomainModel):
    """Deterministic aggregate business state the detectors evaluate against.

    Maintained transactionally by the signal worker (build plan Task 3.2):
    rolling 7-day revenue/COGS/margin, per-SKU sales velocity, conversion and
    checkout windows, campaign metrics, marketing spend and inventory state.
    ``extras`` is an explicit escape hatch for scenario-specific derived metrics.
    """

    snapshot_id: str
    store_id: str
    state_version: int = Field(ge=0)
    as_of: datetime
    rolling_7d_net_revenue: float = 0.0
    rolling_7d_cogs: float = 0.0
    rolling_7d_gross_margin_pct: float | None = None
    projected_weekly_revenue: float = 0.0
    marketing_spend_total: float = 0.0
    sku_velocity: dict[str, SkuVelocity] = Field(default_factory=dict)
    stock: dict[str, SkuStock] = Field(default_factory=dict)
    conversion: ConversionWindow = Field(default_factory=ConversionWindow)
    checkout: CheckoutWindow = Field(default_factory=CheckoutWindow)
    campaigns: dict[str, CampaignSnapshot] = Field(default_factory=dict)
    extras: dict[str, Any] = Field(default_factory=dict)
    schema_version: int = 1
