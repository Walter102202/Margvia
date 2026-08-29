"""Enumerations and literal types shared across the Margvia domain (PRD sections 13, 16-18, 24)."""

from enum import IntEnum, StrEnum
from typing import Literal

# --- Tool catalog (the PRD section 17 dozen plus request_restock, update_product_status) ---------

ToolName = Literal[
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
    "rollback_action",
]

TOOL_NAMES: frozenset[str] = frozenset(
    {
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
        "rollback_action",
    }
)

# --- Signals (PRD section 14 overview table) -----------------------------------------------------

SignalType = Literal[
    "inventory_plan_at_risk",
    "conversion_drop_detected",
    "margin_floor_at_risk",
    "campaign_underperforming",
    "bundle_opportunity_detected",
    "overstock_risk_detected",
    "checkout_friction_detected",
]

SIGNAL_TYPES: frozenset[str] = frozenset(
    {
        "inventory_plan_at_risk",
        "conversion_drop_detected",
        "margin_floor_at_risk",
        "campaign_underperforming",
        "bundle_opportunity_detected",
        "overstock_risk_detected",
        "checkout_friction_detected",
    }
)


class Severity(StrEnum):
    """Signal / incident severity. Lowercase values match the PRD section 13.1 example."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

    @property
    def rank(self) -> int:
        """Ordering helper so detectors can decide whether severity increased (PRD 13.4)."""
        return ("low", "medium", "high", "critical").index(self.value)

# --- Goal lifecycle (PRD sections 10.2, 22.1) ----------------------------------------------------


class GoalStatus(StrEnum):
    """Goal lifecycle states (PRD 10.2 example plus 22.1 controls: pause/resume/cancel)."""

    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


AutonomyMode = Literal["autonomous_within_policy"]

# --- Incident lifecycle (PRD section 18) ---------------------------------------------------------


class IncidentStatus(StrEnum):
    OPEN = "OPEN"
    PLANNING = "PLANNING"
    #: Every action plan the agent proposed was removed before ranking — the
    #: policy gate rejected it or the risk auditor blocked it.
    POLICY_BLOCKED = "POLICY_BLOCKED"
    #: Permitted options survived, and deterministic ranking still judged none
    #: worth taking (PRD 16.4: highest risk-adjusted score ≤ 0). Distinct from
    #: POLICY_BLOCKED: nothing was forbidden, the agent chose to act on none.
    NO_ACTION = "NO_ACTION"
    EXECUTING = "EXECUTING"
    MONITORING = "MONITORING"
    RESOLVED = "RESOLVED"
    REPLANNING = "REPLANNING"
    ROLLING_BACK = "ROLLING_BACK"
    ROLLED_BACK = "ROLLED_BACK"
    FAILED = "FAILED"
    #: The merchant deliberately accepted the current outcome or residual risk.
    #: This is not RESOLVED: the underlying business condition may still exist.
    CLOSED_BY_MERCHANT = "CLOSED_BY_MERCHANT"


class IncidentPriority(IntEnum):
    """PRD section 18 priority list; serializes to the integer rank (1 = highest priority)."""

    HARD_CONSTRAINT_BREACH = 1
    IMMINENT_STOCKOUT_OR_HARMFUL_ACTION = 2
    MARGIN_RISK = 3
    CHECKOUT_OR_CONVERSION_DEGRADATION = 4
    CAMPAIGN_UNDERPERFORMANCE = 5
    GOAL_OFF_TRACK_DAILY_REVIEW = 6
    PROACTIVE_OPPORTUNITY = 7


# --- Detector outcomes (PRD section 13.3) --------------------------------------------------------


class DetectorDecision(StrEnum):
    TRIGGERED = "TRIGGERED"
    UPDATED_EXISTING_INCIDENT = "UPDATED_EXISTING_INCIDENT"
    SUPPRESSED = "SUPPRESSED"
    NO_MATERIAL_CHANGE = "NO_MATERIAL_CHANGE"


class CooldownStatus(StrEnum):
    """Cooldown state at evaluation time; ``BYPASSED`` covers severity-increase bypass (PRD 13.4)."""

    CLEAR = "CLEAR"
    ACTIVE = "ACTIVE"
    BYPASSED = "BYPASSED"


DetectorReasonCode = Literal[
    "THRESHOLD_EXCEEDED",
    "BELOW_THRESHOLD",
    "BELOW_MATERIALITY",
    "COOLDOWN_ACTIVE",
    "DUPLICATE_INCIDENT",
    "NO_ELIGIBLE_ACTION",
    "GOAL_NOT_AFFECTED",
    "SEVERITY_NOT_INCREASED",
]

PolicyReasonCode = Literal[
    "MARGIN_BELOW_MINIMUM",
    "BUDGET_EXCEEDED",
    "PRICE_CHANGE_LIMIT",
    "DISCOUNT_LIMIT",
    "STOCKOUT_RISK_LIMIT",
    "DOWNSIDE_LIMIT",
    "CONFIDENCE_BELOW_MINIMUM",
    "TOOL_NOT_ALLOWED",
    "RESOURCE_LOCKED",
    "NO_ROLLBACK_STRATEGY",
]

ReasonCode = DetectorReasonCode | PolicyReasonCode

DETECTOR_REASON_CODES: frozenset[str] = frozenset(
    {
        "THRESHOLD_EXCEEDED",
        "BELOW_THRESHOLD",
        "BELOW_MATERIALITY",
        "COOLDOWN_ACTIVE",
        "DUPLICATE_INCIDENT",
        "NO_ELIGIBLE_ACTION",
        "GOAL_NOT_AFFECTED",
        "SEVERITY_NOT_INCREASED",
    }
)

POLICY_REASON_CODES: frozenset[str] = frozenset(
    {
        "MARGIN_BELOW_MINIMUM",
        "BUDGET_EXCEEDED",
        "PRICE_CHANGE_LIMIT",
        "DISCOUNT_LIMIT",
        "STOCKOUT_RISK_LIMIT",
        "DOWNSIDE_LIMIT",
        "CONFIDENCE_BELOW_MINIMUM",
        "TOOL_NOT_ALLOWED",
        "RESOURCE_LOCKED",
        "NO_ROLLBACK_STRATEGY",
    }
)

# --- Verification (PRD section 9.5) --------------------------------------------------------------


class VerificationOutcome(StrEnum):
    SUCCESS = "SUCCESS"
    UNDERPERFORMING = "UNDERPERFORMING"
    HARMFUL = "HARMFUL"
    INCONCLUSIVE = "INCONCLUSIVE"
    POLICY_BREACH = "POLICY_BREACH"


NextDecision = Literal[
    "RESOLVE",
    "REPLAN",
    "ROLLBACK_AND_REPLAN",
    "EXTEND_WINDOW",
    "ROLLBACK_AND_MARK_CRITICAL",
]

# --- Misc shared literals ------------------------------------------------------------------------

ExpectedDirection = Literal["increase", "decrease"]

WindowType = Literal["hours", "days", "sessions", "orders"]

TriggerType = Literal[
    "signal",
    "daily_review",
    "goal_activated",
    "verification",
    "merchant_instruction_compile",
    "merchant_instruction",
    "goal_amendment",
]

ExecutionStatus = Literal["SUCCESS", "FAILED", "SKIPPED_IDEMPOTENT"]
