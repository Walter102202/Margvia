"""``bundle_opportunity_detected`` detector (PRD section 14.5, opportunity signal).

Trigger, per affinity pair: support >= 0.05, confidence >= 0.20, lift >= 1.5,
both SKUs covering the configured days of supply, and a feasible discount that
preserves the goal's minimum gross margin. The qualifying pair with the highest
lift wins (ties break on the sorted SKU pair).

Affinity counts arrive via the documented ``DetectorContext.affinity_pairs``
extension; with no pairs the detector reports ``BELOW_THRESHOLD``.

Impact model (deterministic demo estimate, derived only from the evidence):
``weekly orders containing A x max(confidence - B share, 0) x discounted price of B``
— the additional weekly attach revenue over the organic co-purchase base rate.
"""

from __future__ import annotations

from typing import Any, ClassVar

from margvia_domain import Severity
from margvia_forecasting import confidence, days_of_supply, lift, support

from margvia_detectors.base import (
    AffinityPair,
    BaseDetector,
    Detection,
    DetectorContext,
    adjusted_daily,
    blended_gross_margin,
    unit_cost,
    unit_price,
)

#: PRD 14.5 eligible actions mapped onto the section 17 tool catalog.
ELIGIBLE_ACTIONS: tuple[str, ...] = ("create_bundle", "set_featured_product")


def _pair_entity(pair: AffinityPair) -> str:
    """Direction-independent entity id so A->B and B->A share one deduplication key."""
    return "+".join(sorted((pair.sku_a, pair.sku_b)))


def _metrics(pair: AffinityPair) -> tuple[float, float, float, float]:
    """(support, confidence, b_share, lift) with zero-denominator metrics as 0.0."""
    pair_support = support(pair.orders_with_both, pair.total_orders)
    pair_confidence = confidence(pair.orders_with_both, pair.orders_with_a)
    b_share = pair.orders_with_b / pair.total_orders if pair.total_orders > 0 else 0.0
    return pair_support, pair_confidence, b_share, lift(pair_confidence, b_share)


def _sku_days_of_supply(ctx: DetectorContext, sku: str) -> float:
    stock = ctx.snapshot.stock.get(sku)
    if stock is None:
        return 0.0
    return days_of_supply(stock.available, adjusted_daily(ctx, sku))


def _margin_after_discount(ctx: DetectorContext, pair: AffinityPair, discount: float) -> float:
    """Bundle gross margin at the feasibility discount.

    Uses real per-SKU economics when the context provides them; otherwise
    approximates from the blended margin ``m`` as ``1 - (1 - m) / (1 - d)``.
    """
    if pair.sku_a in ctx.sku_prices and pair.sku_b in ctx.sku_prices:
        revenue = (unit_price(ctx, pair.sku_a) + unit_price(ctx, pair.sku_b)) * (1.0 - discount)
        cost = unit_cost(ctx, pair.sku_a) + unit_cost(ctx, pair.sku_b)
        return 1.0 - cost / revenue if revenue > 0 else 0.0
    blended = blended_gross_margin(ctx)
    return 1.0 - (1.0 - blended) / (1.0 - discount)


class BundleOpportunityDetector(BaseDetector):
    name: ClassVar[str] = "bundle_opportunity"
    signal_type: ClassVar[str] = "bundle_opportunity_detected"

    def _detect(self, ctx: DetectorContext) -> Detection:
        cfg = ctx.config.bundle_opportunity
        minimum_margin = (
            ctx.goal.hard_constraints.minimum_gross_margin_pct
            if ctx.goal is not None
            else ctx.config.fallback_gross_margin_pct
        )

        common = {
            "eligible_actions": list(ELIGIBLE_ACTIONS),
            "verification_window": cfg.verification_window,
        }

        # A bundle cannot offer a product nobody can buy: a pair naming a SKU
        # Margvia took off sale is not a candidate, however strong its affinity.
        pairs = [
            pair
            for pair in ctx.affinity_pairs
            if pair.sku_a not in ctx.off_sale_skus and pair.sku_b not in ctx.off_sale_skus
        ]
        if not pairs:
            return Detection(
                triggered=False,
                observed_value=0.0,
                threshold_value=cfg.min_lift,
                entity_id=ctx.store_id,
                entity_ids=[ctx.store_id],
                severity=Severity.LOW,
                estimated_impact=0.0,
                evidence={},
                **common,
            )

        best: tuple[float, str, AffinityPair] | None = None  # qualifying, by lift desc
        fallback: tuple[float, str, AffinityPair] | None = None  # best lift regardless
        for pair in pairs:
            pair_support, pair_confidence, b_share, pair_lift = _metrics(pair)
            key = (pair_lift, _pair_entity(pair))
            if fallback is None or (key[0], key[1]) > (fallback[0], fallback[1]):
                fallback = (pair_lift, _pair_entity(pair), pair)
            qualifies = (
                pair_support >= cfg.min_support
                and pair_confidence >= cfg.min_confidence
                and pair_lift >= cfg.min_lift
                and _sku_days_of_supply(ctx, pair.sku_a) >= cfg.min_days_of_supply
                and _sku_days_of_supply(ctx, pair.sku_b) >= cfg.min_days_of_supply
                and _margin_after_discount(ctx, pair, cfg.feasible_discount_pct) >= minimum_margin
            )
            if qualifies and (
                best is None or (pair_lift, _pair_entity(pair)) > (best[0], best[1])
            ):
                best = (pair_lift, _pair_entity(pair), pair)

        triggered = best is not None
        chosen = best if best is not None else fallback
        assert chosen is not None
        pair_lift, entity_id, pair = chosen
        pair_support, pair_confidence, b_share, _ = _metrics(pair)

        weekly_orders_with_a = adjusted_daily(ctx, pair.sku_a) * 7.0
        incremental_attach = max(pair_confidence - b_share, 0.0)
        discounted_price_b = unit_price(ctx, pair.sku_b) * (1.0 - cfg.feasible_discount_pct)
        estimated_impact = round(weekly_orders_with_a * incremental_attach * discounted_price_b, 2)
        margin_after = _margin_after_discount(ctx, pair, cfg.feasible_discount_pct)

        evidence: dict[str, Any] = {
            "sku_a": pair.sku_a,
            "sku_b": pair.sku_b,
            "support": round(pair_support, 4),
            "confidence": round(pair_confidence, 4),
            "lift": round(pair_lift, 4),
            "orders_with_both": pair.orders_with_both,
            "total_orders": pair.total_orders,
            "days_of_supply_a": round(_sku_days_of_supply(ctx, pair.sku_a), 2),
            "days_of_supply_b": round(_sku_days_of_supply(ctx, pair.sku_b), 2),
            "margin_after_discount": round(margin_after, 4),
            "feasible_discount_pct": cfg.feasible_discount_pct,
        }
        return Detection(
            triggered=triggered,
            observed_value=round(pair_lift, 4),
            threshold_value=cfg.min_lift,
            entity_id=entity_id,
            entity_ids=sorted((pair.sku_a, pair.sku_b)),
            severity=Severity.MEDIUM if pair_lift >= cfg.medium_lift else Severity.LOW,
            estimated_impact=estimated_impact,
            evidence=evidence,
            **common,
        )
