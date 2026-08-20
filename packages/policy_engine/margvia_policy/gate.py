"""Deterministic policy gate (PRD section 16.3).

The gate is pure code: it runs before the Risk Auditor and no LLM stage can
override its verdict (PRD 7.4 — the LLM proposes, code controls). A plan is
rejected when any of the nine PRD 16.3 rules fails; every failed rule records
a deterministic reason code plus ``{rule, limit, observed}`` in
``PolicyResult.evaluated_values`` so each rejection is fully explainable.

Boundary semantics follow the PRD wording exactly: "below the minimum" fails
only when ``observed < limit`` (equality passes) and "exceeds" fails only when
``observed > limit`` (equality passes).

Typed step parameters inspected by the price/discount rules — kept consistent
with the PRD 16.1 example style (explicit ids/values such as
``old_sku`` / ``new_sku``):

* ``update_product_price``: either ``price_pct_change`` (signed fraction of
  the current price, e.g. ``-0.05`` for a 5% cut) or the pair
  ``new_price`` + ``old_price``, from which the fraction is derived as
  ``(new_price - old_price) / old_price``. The absolute value is compared to
  ``risk_constraints.maximum_price_change_pct_per_action``.
* ``update_product_discount``: ``discount_pct`` (fraction in ``[0, 1]``;
  ``0.0`` removes the discount), compared to
  ``risk_constraints.maximum_discount_pct``.

A price/discount step whose magnitude cannot be determined from its parameters
fails closed: the corresponding limit rule fails with ``observed: None``.
"""

from collections.abc import Callable, Iterator, Mapping
from decimal import Decimal
from typing import Any

from margvia_domain import CandidatePlan, GoalContract, PolicyResult, SimulationResult

from .reasons import (
    BUDGET_EXCEEDED,
    CONFIDENCE_BELOW_MINIMUM,
    DISCOUNT_LIMIT,
    DOWNSIDE_LIMIT,
    MARGIN_BELOW_MINIMUM,
    NO_ROLLBACK_STRATEGY,
    PRICE_CHANGE_LIMIT,
    RESOURCE_LOCKED,
    RULE_DESCRIPTIONS,
    STOCKOUT_RISK_LIMIT,
    TOOL_NOT_ALLOWED,
)

__all__ = ["evaluate_plan"]


def evaluate_plan(
    plan: CandidatePlan,
    sim: SimulationResult,
    goal: GoalContract,
    *,
    remaining_budget: Decimal,
    locked_entity_ids: set[str],
    registered_tools: set[str],
    rollback_available: bool = True,
) -> PolicyResult:
    """Evaluate one candidate plan against the nine PRD 16.3 rules.

    Returns a :class:`margvia_domain.PolicyResult` with ``allowed=False`` and
    one reason code per failed rule (PRD 16.3 order); each failure records
    ``{rule, limit, observed}`` in ``evaluated_values`` keyed by reason code.
    """
    # Each entry: (reason_code, limit, observed).
    failures: list[tuple[str, Any, Any]] = []
    hard = goal.hard_constraints
    risk = goal.risk_constraints

    # Rule 1 — expected gross margin below the minimum.
    if sim.expected_gross_margin_pct < hard.minimum_gross_margin_pct:
        failures.append(
            (MARGIN_BELOW_MINIMUM, hard.minimum_gross_margin_pct, sim.expected_gross_margin_pct)
        )

    # Rule 2 — projected marketing spend exceeds the remaining budget.
    if Decimal(str(sim.expected_marketing_spend)) > remaining_budget:
        failures.append((BUDGET_EXCEEDED, float(remaining_budget), sim.expected_marketing_spend))

    # Rule 3a — a price change exceeds its per-action limit.
    price_failed, price_observed = _step_limit_breached(
        plan,
        tool="update_product_price",
        extract=_price_change_fraction,
        limit=risk.maximum_price_change_pct_per_action,
    )
    if price_failed:
        failures.append(
            (PRICE_CHANGE_LIMIT, risk.maximum_price_change_pct_per_action, price_observed)
        )

    # Rule 3b — a discount change exceeds its limit.
    discount_failed, discount_observed = _step_limit_breached(
        plan,
        tool="update_product_discount",
        extract=_discount_fraction,
        limit=risk.maximum_discount_pct,
    )
    if discount_failed:
        failures.append((DISCOUNT_LIMIT, risk.maximum_discount_pct, discount_observed))

    # Rule 4 — post-action stockout probability exceeds the maximum.
    # The limit bounds the risk an action may CREATE or WORSEN (PRD 10.2 names it
    # "maximum_stockout_probability_after_action"): when the baseline probability
    # already exceeds the limit — exactly the condition an inventory incident is
    # mitigating (PRD 14.1) — a plan that does not increase it stays feasible,
    # otherwise no PRD 14.1 mitigation could ever pass the gate and the workflow
    # could never execute an action (PRD 25 item 14). A simulation without the
    # baseline diagnostic fails closed (baseline 0.0 == the plain literal rule).
    baseline_diag = sim.constraint_results.get("baseline")
    baseline_stockout = 0.0
    if isinstance(baseline_diag, Mapping):
        raw_baseline = baseline_diag.get("stockout_probability")
        if isinstance(raw_baseline, (int, float)):
            baseline_stockout = float(raw_baseline)
    if (
        sim.stockout_probability > risk.maximum_stockout_probability_after_action
        and sim.stockout_probability > baseline_stockout
    ):
        failures.append(
            (
                STOCKOUT_RISK_LIMIT,
                risk.maximum_stockout_probability_after_action,
                sim.stockout_probability,
            )
        )

    # Rule 5 — expected downside exceeds the merchant's limit.
    if sim.expected_downside > risk.maximum_expected_downside:
        failures.append((DOWNSIDE_LIMIT, risk.maximum_expected_downside, sim.expected_downside))

    # Rule 6 — confidence below the minimum.
    if sim.confidence < risk.minimum_plan_confidence:
        failures.append((CONFIDENCE_BELOW_MINIMUM, risk.minimum_plan_confidence, sim.confidence))

    # Rule 7 — a requested tool is not allowed (by the goal contract or the registry).
    allowed_tools = {str(tool) for tool in goal.allowed_actions} & registered_tools
    offending_tools = sorted({step.tool for step in plan.steps if step.tool not in allowed_tools})
    if offending_tools:
        failures.append((TOOL_NOT_ALLOWED, sorted(allowed_tools), offending_tools))

    # Rule 8 — a referenced entity is locked by another higher-priority incident.
    touched_locked = sorted(
        {
            value
            for step in plan.steps
            for value in _string_values(step.parameters)
            if value in locked_entity_ids
        }
    )
    if touched_locked:
        failures.append((RESOURCE_LOCKED, sorted(locked_entity_ids), touched_locked))

    # Rule 9 — a step lacks a valid rollback strategy when rollback is required.
    # Rollback is required whenever the plan mutates anything (has steps); the
    # caller reports whether a rollback strategy is available for every step.
    if plan.steps and not rollback_available:
        failures.append((NO_ROLLBACK_STRATEGY, True, rollback_available))

    return PolicyResult(
        plan_id=plan.plan_id,
        allowed=not failures,
        reason_codes=[code for code, _limit, _observed in failures],
        evaluated_values={
            code: {"rule": RULE_DESCRIPTIONS[code], "limit": limit, "observed": observed}
            for code, limit, observed in failures
        },
    )


# --- internal helpers -----------------------------------------------------------------------


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _price_change_fraction(parameters: Mapping[str, Any]) -> float | None:
    """Absolute price-change fraction of one ``update_product_price`` step, or None."""
    pct = parameters.get("price_pct_change")
    if _is_number(pct):
        return abs(float(pct))
    new_price = parameters.get("new_price")
    old_price = parameters.get("old_price")
    if _is_number(new_price) and _is_number(old_price) and float(old_price) > 0:
        return abs(float(new_price) - float(old_price)) / float(old_price)
    return None


def _discount_fraction(parameters: Mapping[str, Any]) -> float | None:
    """Discount fraction of one ``update_product_discount`` step, or None."""
    value = parameters.get("discount_pct")
    return float(value) if _is_number(value) else None


def _step_limit_breached(
    plan: CandidatePlan,
    *,
    tool: str,
    extract: Callable[[Mapping[str, Any]], float | None],
    limit: float,
) -> tuple[bool, float | None]:
    """Evaluate a per-step magnitude limit over every plan step using ``tool``.

    Returns ``(failed, observed)``:

    * no matching step → ``(False, None)`` — the rule passes vacuously;
    * any matching step unmeasurable → ``(True, None)`` — fail closed;
    * otherwise → ``(max_fraction > limit, max_fraction)``.
    """
    fractions = [extract(step.parameters) for step in plan.steps if step.tool == tool]
    if not fractions:
        return False, None
    if any(fraction is None for fraction in fractions):
        return True, None
    observed = max(fraction for fraction in fractions if fraction is not None)
    return observed > limit, observed


def _string_values(value: Any) -> Iterator[str]:
    """Yield every string found in a (possibly nested) parameter structure."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _string_values(item)
    elif isinstance(value, list | tuple | set | frozenset):
        for item in value:
            yield from _string_values(item)
