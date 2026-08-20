"""Revenue, margin, inventory and rate formulas (PRD section 11, verbatim).

All functions are pure and deterministic. Monetary math uses ``Decimal`` so
results are exact and reproducible; rates are plain floats.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import Protocol, runtime_checkable

__all__ = [
    "LineItem",
    "available_inventory",
    "campaign_incremental_profit",
    "checkout_completion_rate",
    "cogs",
    "conversion_rate",
    "days_of_supply",
    "gross_margin_pct",
    "net_revenue",
]


@runtime_checkable
class LineItem(Protocol):
    """Structural shape of one order line, as consumed by the revenue formulas.

    Any object exposing these four attributes qualifies (e.g. a
    ``margvia_domain`` ``OrderItem`` or a plain dataclass in tests):

    - ``unit_price: Decimal`` — selling price per unit, USD.
    - ``quantity: int`` — units on the line.
    - ``item_discount: Decimal`` — absolute USD discount for the whole line
      (not per unit, not a percentage).
    - ``unit_cost: Decimal`` — cost of goods per unit, USD.

    Attribute values may also be ``int``/``float``/``str``; they are
    normalized with ``Decimal(str(value))`` before any arithmetic so float
    inputs never leak binary-float error into monetary results.
    """

    unit_price: Decimal
    quantity: int
    item_discount: Decimal
    unit_cost: Decimal


def _as_decimal(value: Decimal | int | float | str) -> Decimal:
    """Normalize any numeric input to an exact ``Decimal`` via its string form."""
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def net_revenue(items: Iterable[LineItem]) -> Decimal:
    """``net_revenue = Σ(unit_price × quantity − item_discount)`` (PRD §11)."""
    total = Decimal("0")
    for item in items:
        total += _as_decimal(item.unit_price) * item.quantity - _as_decimal(item.item_discount)
    return total


def cogs(items: Iterable[LineItem]) -> Decimal:
    """``COGS = Σ(unit_cost × quantity)`` (PRD §11)."""
    total = Decimal("0")
    for item in items:
        total += _as_decimal(item.unit_cost) * item.quantity
    return total


def gross_margin_pct(net_rev: Decimal | float, cogs: Decimal | float) -> float:
    """``gross_margin_pct = (net_revenue − COGS) / net_revenue`` (PRD §11).

    Marketing spend is a separate constraint and is never subtracted here.
    Returns ``0.0`` when ``net_revenue`` is zero (no revenue ⇒ no margin),
    keeping the return type a plain float for downstream comparisons.
    """
    net = _as_decimal(net_rev)
    if net == 0:
        return 0.0
    return float((net - _as_decimal(cogs)) / net)


def available_inventory(on_hand: int, reserved: int) -> int:
    """``available_inventory = on_hand − reserved`` (PRD §11)."""
    return on_hand - reserved


def conversion_rate(completed_orders: int, eligible_sessions: int) -> float | None:
    """``conversion_rate = completed_orders / eligible_sessions`` (PRD §11).

    Returns ``None`` when there are zero eligible sessions — the rate is
    undefined, and callers must not treat it as 0%.
    """
    if eligible_sessions == 0:
        return None
    return completed_orders / eligible_sessions


def checkout_completion_rate(completed: int, started: int) -> float | None:
    """``checkout_completion_rate = completed_checkouts / checkout_started`` (PRD §11).

    Returns ``None`` when zero checkouts were started (rate undefined).
    """
    if started == 0:
        return None
    return completed / started


def days_of_supply(available: int, adjusted_daily: float) -> float:
    """``days_of_supply = available_inventory / max(adjusted_daily, 0.1)`` (PRD §11).

    The 0.1 floor on the denominator keeps the metric finite for SKUs with
    (near-)zero forecast demand.
    """
    return available / max(adjusted_daily, 0.1)


def campaign_incremental_profit(
    attributable_revenue: Decimal | float,
    blended_margin_pct: float,
    spend: Decimal | float,
) -> Decimal:
    """``attributable_revenue × blended_gross_margin_pct − campaign_spend`` (PRD §11).

    Effects measured with this formula are *observed or simulated*, never
    claimed as proven causal effects (PRD §11).
    """
    revenue = _as_decimal(attributable_revenue)
    margin = _as_decimal(blended_margin_pct)
    return revenue * margin - _as_decimal(spend)
