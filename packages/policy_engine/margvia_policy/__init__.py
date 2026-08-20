"""Margvia policy engine: deterministic policy gate (PRD 16.3) and plan ranking (PRD 16.4).

``PolicyResult`` is re-exported from ``margvia_domain`` (single source of
truth); ``Ranking`` / ``RankedPlan`` are defined in this package.
"""

from margvia_domain import PolicyResult

from .gate import evaluate_plan
from .ranking import RankedPlan, Ranking, rank_plans
from .reasons import (
    BUDGET_EXCEEDED,
    CONFIDENCE_BELOW_MINIMUM,
    DISCOUNT_LIMIT,
    DOWNSIDE_LIMIT,
    MARGIN_BELOW_MINIMUM,
    NO_ROLLBACK_STRATEGY,
    POLICY_REASON_CODES,
    PRICE_CHANGE_LIMIT,
    RESOURCE_LOCKED,
    RULE_DESCRIPTIONS,
    STOCKOUT_RISK_LIMIT,
    TOOL_NOT_ALLOWED,
)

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
    "PolicyResult",
    "RankedPlan",
    "Ranking",
    "evaluate_plan",
    "rank_plans",
]
