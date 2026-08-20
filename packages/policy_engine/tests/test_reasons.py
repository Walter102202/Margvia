"""Reason-code catalog tests: policy codes stay in lockstep with margvia_domain."""

from margvia_domain import POLICY_REASON_CODES
from margvia_policy import reasons


def test_constants_match_the_domain_catalog_exactly():
    constants = {
        reasons.MARGIN_BELOW_MINIMUM,
        reasons.BUDGET_EXCEEDED,
        reasons.PRICE_CHANGE_LIMIT,
        reasons.DISCOUNT_LIMIT,
        reasons.STOCKOUT_RISK_LIMIT,
        reasons.DOWNSIDE_LIMIT,
        reasons.CONFIDENCE_BELOW_MINIMUM,
        reasons.TOOL_NOT_ALLOWED,
        reasons.RESOURCE_LOCKED,
        reasons.NO_ROLLBACK_STRATEGY,
    }
    assert constants == set(POLICY_REASON_CODES)
    assert len(constants) == 10


def test_every_code_has_a_rule_description():
    assert set(reasons.RULE_DESCRIPTIONS) == set(POLICY_REASON_CODES)
    assert all(text for text in reasons.RULE_DESCRIPTIONS.values())


def test_reexported_frozenset_is_the_domain_object():
    assert reasons.POLICY_REASON_CODES is POLICY_REASON_CODES
