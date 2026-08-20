"""Deterministic policy reason codes and rule descriptions (PRD section 16.3).

The nine PRD 16.3 rules map to ten reason codes because the combined
"price or discount change exceeds its limit" rule splits into one code per
change family (``PRICE_CHANGE_LIMIT`` / ``DISCOUNT_LIMIT``). The canonical
frozenset lives in ``margvia_domain.enums.POLICY_REASON_CODES``; this module
re-exports it next to the individual constants so callers never hard-code
strings.
"""

from typing import Final

from margvia_domain import POLICY_REASON_CODES

MARGIN_BELOW_MINIMUM: Final[str] = "MARGIN_BELOW_MINIMUM"
BUDGET_EXCEEDED: Final[str] = "BUDGET_EXCEEDED"
PRICE_CHANGE_LIMIT: Final[str] = "PRICE_CHANGE_LIMIT"
DISCOUNT_LIMIT: Final[str] = "DISCOUNT_LIMIT"
STOCKOUT_RISK_LIMIT: Final[str] = "STOCKOUT_RISK_LIMIT"
DOWNSIDE_LIMIT: Final[str] = "DOWNSIDE_LIMIT"
CONFIDENCE_BELOW_MINIMUM: Final[str] = "CONFIDENCE_BELOW_MINIMUM"
TOOL_NOT_ALLOWED: Final[str] = "TOOL_NOT_ALLOWED"
RESOURCE_LOCKED: Final[str] = "RESOURCE_LOCKED"
NO_ROLLBACK_STRATEGY: Final[str] = "NO_ROLLBACK_STRATEGY"

#: Human-readable rule text (PRD 16.3 bullet list, near-verbatim) keyed by reason code.
RULE_DESCRIPTIONS: Final[dict[str, str]] = {
    MARGIN_BELOW_MINIMUM: "Expected gross margin is below the minimum.",
    BUDGET_EXCEEDED: "Total projected marketing spend exceeds the remaining budget.",
    PRICE_CHANGE_LIMIT: "A price change exceeds its limit.",
    DISCOUNT_LIMIT: "A discount change exceeds its limit.",
    STOCKOUT_RISK_LIMIT: "Post-action stockout probability exceeds the maximum.",
    DOWNSIDE_LIMIT: "Expected downside exceeds the merchant's limit.",
    CONFIDENCE_BELOW_MINIMUM: "Confidence is below the minimum.",
    TOOL_NOT_ALLOWED: "A requested tool is not allowed.",
    RESOURCE_LOCKED: "A product or campaign is locked by another higher-priority incident.",
    NO_ROLLBACK_STRATEGY: "A step lacks a valid rollback strategy when rollback is required.",
}

__all__ = [
    "BUDGET_EXCEEDED",
    "CONFIDENCE_BELOW_MINIMUM",
    "DISCOUNT_LIMIT",
    "DOWNSIDE_LIMIT",
    "MARGIN_BELOW_MINIMUM",
    "NO_ROLLBACK_STRATEGY",
    "POLICY_REASON_CODES",
    "PRICE_CHANGE_LIMIT",
    "RESOURCE_LOCKED",
    "RULE_DESCRIPTIONS",
    "STOCKOUT_RISK_LIMIT",
    "TOOL_NOT_ALLOWED",
]
