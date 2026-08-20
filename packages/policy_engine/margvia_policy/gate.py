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

* ``update_product_price``: ``sku`` + ``new_price``. The change fraction is
  ``|new_price - current_price| / current_price`` where ``current_price`` is
  the store's authoritative price for ``sku``, supplied by the caller through
  ``current_prices``. Any ``old_price`` / ``price_pct_change`` the planner
  wrote into the step is ignored: those keys are model-authored, are stripped
  before execution and no other layer validates them, so trusting them would
  let the model choose the number its own limit is measured against
  (PRD 7.4 — the LLM proposes, code controls). The absolute value is compared
  to ``risk_constraints.maximum_price_change_pct_per_action``.
* ``update_product_discount``: ``discount_pct`` (fraction in ``[0, 1]``;
  ``0.0`` removes the discount), compared to
  ``risk_constraints.maximum_discount_pct``.

A price/discount step whose magnitude cannot be determined fails closed: the
corresponding limit rule fails with ``observed: None``. For a price step that
means a missing or non-numeric ``sku``/``new_price``, or a SKU absent from (or
non-positive in) ``current_prices``.

``current_prices=None`` means the caller has no store catalog at all (offline
policy fixtures that declare the whole world in the step itself); the step's
declared ``old_price`` is then the only reference available. Every caller whose
plans can actually be executed MUST pass ``current_prices``.

Rule 4 (stockout) is evaluated per SKU against that SKU's own baseline — see the
comment at the rule itself.
"""

from collections.abc import Callable, Iterator, Mapping, Set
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

#: Key used for the store-wide fallback when a simulation carries no per-SKU
#: stockout diagnostics (never a real SKU id).
_STORE_WIDE = "__store__"

#: Post-vs-baseline stockout probabilities are 500-draw Monte Carlo estimates;
#: their standard error is up to ~0.022 (p=0.5), so an apparent worsening
#: smaller than this is estimator noise, not evidence the plan created risk.
#: The strict-improvement branch for the incident's own SKUs deliberately gets
#: no tolerance: exact equality there is the no-op signature being rejected.
STOCKOUT_NOISE_TOLERANCE = 0.01



def evaluate_plan(
    plan: CandidatePlan,
    sim: SimulationResult,
    goal: GoalContract,
    *,
    remaining_budget: Decimal,
    locked_entity_ids: set[str],
    registered_tools: set[str],
    rollback_available: bool = True,
    current_prices: Mapping[str, float] | None = None,
    strict_improvement_skus: Set[str] | None = None,
) -> PolicyResult:
    """Evaluate one candidate plan against the nine PRD 16.3 rules.

    ``current_prices`` is the authoritative ``sku -> current price`` mapping
    read from the store; it is the only source rule 3a trusts for the price a
    change is measured against (see the module docstring).

    ``strict_improvement_skus`` are the SKUs the current incident is about
    (the signal's entity ids): rule 4 demands a strict stockout improvement
    for them when they already breach the limit, because a plan produced FOR
    that incident that leaves them untouched is not mitigating anything.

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
        extract=lambda parameters: _price_change_fraction(parameters, current_prices),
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

    # Rule 4 — post-action stockout probability exceeds the maximum, PER SKU.
    # The limit bounds the risk an action may CREATE or WORSEN (PRD 10.2 names it
    # "maximum_stockout_probability_after_action"), and the comparison is made
    # SKU BY SKU against that SKU's own baseline. Comparing the store-wide max
    # against the store-wide baseline max — as this rule once did — hides every
    # breach a plan creates on a SKU that is not the worst one in the store: a
    # plan driving sku_B from 0.02 to 0.85 while sku_A sits at 0.90 leaves the
    # max unchanged and used to pass with no reason code.
    #
    # The carve-out is PRD 14.1 feasibility, now scoped to the individual SKU: a
    # SKU whose baseline risk already exceeds the limit — exactly the condition
    # an inventory incident is mitigating — may still exceed it afterwards as
    # long as the plan does not make it worse (PRD 25 item 14). For the SKUs
    # THIS incident is about (``strict_improvement_skus``) the bar is higher:
    # equality is a breach, because a plan produced for that incident that
    # leaves its at-risk SKU untouched is not mitigating anything — before the
    # simulator's placement_demand_reallocation model the gate rubber-stamped
    # exactly those no-ops (measured 1.00 -> 1.00). The strictness is scoped
    # to the incident's own SKUs so a standing breach never blocks unrelated
    # incidents from acting (a campaign pause is not required to fix the hair
    # oil's stockout). A SKU with no baseline diagnostic is compared against
    # 0.0, i.e. the plain literal rule (fail closed).
    #
    # A plan with no steps takes no action, so there is no "after action" state to
    # bound; NO_ACTION must stay selectable (PRD 16.1), exactly as rule 9 treats it.
    stockout_limit = risk.maximum_stockout_probability_after_action
    strict_skus = strict_improvement_skus or frozenset()
    if plan.steps:
        post_by_sku, baseline_by_sku = _stockout_by_sku(sim)
        breaching = [
            value
            for sku, value in post_by_sku.items()
            if value > stockout_limit
            and (
                value > baseline_by_sku.get(sku, 0.0) + STOCKOUT_NOISE_TOLERANCE
                or (sku in strict_skus and value >= baseline_by_sku.get(sku, 0.0))
            )
        ]
        if breaching:
            failures.append((STOCKOUT_RISK_LIMIT, stockout_limit, max(breaching)))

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


def _numeric_map(value: Any) -> dict[str, float]:
    """Coerce a ``{sku: probability}`` diagnostic into a plain float mapping."""
    if not isinstance(value, Mapping):
        return {}
    return {
        str(key): float(item) for key, item in value.items() if _is_number(item)
    }


def _stockout_by_sku(sim: SimulationResult) -> tuple[dict[str, float], dict[str, float]]:
    """Per-SKU post/baseline stockout probabilities from the simulation diagnostics.

    The simulator publishes ``stockout_by_sku`` / ``baseline_stockout_by_sku``
    (PRD 16.2 ``constraint_results``). A simulation that carries neither is
    evaluated on its scalar store-wide figures under a synthetic single key, so
    the rule still applies — never vacuously passes — for callers that build a
    :class:`SimulationResult` by hand.
    """
    post = _numeric_map(sim.constraint_results.get("stockout_by_sku"))
    baseline = _numeric_map(sim.constraint_results.get("baseline_stockout_by_sku"))
    if post:
        return post, baseline
    baseline_diag = sim.constraint_results.get("baseline")
    baseline_stockout = 0.0
    if isinstance(baseline_diag, Mapping) and _is_number(
        baseline_diag.get("stockout_probability")
    ):
        baseline_stockout = float(baseline_diag["stockout_probability"])
    return ({_STORE_WIDE: sim.stockout_probability}, {_STORE_WIDE: baseline_stockout})


def _reference_price(
    parameters: Mapping[str, Any], current_prices: Mapping[str, float] | None
) -> float | None:
    """The authoritative price a price change is measured against, or None.

    With a catalog the only accepted source is ``current_prices[sku]`` — the
    step's own ``old_price``/``price_pct_change`` are model-authored and never
    validated downstream, so they are ignored. An unknown or unpriced SKU
    yields None so the rule fails closed.
    """
    if current_prices is not None:
        sku = parameters.get("sku")
        if not isinstance(sku, str):
            return None
        current = current_prices.get(sku)
        return float(current) if _is_number(current) and float(current) > 0 else None
    old_price = parameters.get("old_price")
    return float(old_price) if _is_number(old_price) and float(old_price) > 0 else None


def _price_change_fraction(
    parameters: Mapping[str, Any], current_prices: Mapping[str, float] | None
) -> float | None:
    """Absolute price-change fraction of one ``update_product_price`` step, or None."""
    new_price = parameters.get("new_price")
    reference = _reference_price(parameters, current_prices)
    if not _is_number(new_price) or reference is None:
        return None
    return abs(float(new_price) - reference) / reference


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
