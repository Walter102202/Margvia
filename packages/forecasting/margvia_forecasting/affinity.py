"""Bundle affinity metrics: support, confidence, lift (PRD section 11).

Order-basket association metrics used by the bundle-opportunity detector::

    support(A,B)    = orders_with_A_and_B / total_orders
    confidence(A→B) = orders_with_A_and_B / orders_with_A
    lift(A→B)       = confidence(A→B) / orders_with_B_share

Zero denominators yield ``0.0`` — no orders means no evidence of affinity,
and the detector thresholds (support ≥ 0.05, confidence ≥ 0.20, lift ≥ 1.5)
then correctly never trigger.
"""

from __future__ import annotations

__all__ = ["confidence", "lift", "support"]


def support(a_and_b: int, total: int) -> float:
    """``support(A,B) = orders_with_A_and_B / total_orders``; 0.0 when ``total`` is 0."""
    if total == 0:
        return 0.0
    return a_and_b / total


def confidence(a_and_b: int, with_a: int) -> float:
    """``confidence(A→B) = orders_with_A_and_B / orders_with_A``; 0.0 when ``with_a`` is 0."""
    if with_a == 0:
        return 0.0
    return a_and_b / with_a


def lift(conf: float, b_share: float) -> float:
    """``lift(A→B) = confidence(A→B) / orders_with_B_share``; 0.0 when ``b_share`` is 0."""
    if b_share == 0:
        return 0.0
    return conf / b_share
