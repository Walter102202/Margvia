"""``inventory_plan_at_risk`` detector (PRD section 14.1).

Trigger: seeded Monte Carlo stockout probability before the goal horizon end
exceeds 0.65 for any SKU (worst SKU wins; ties break on the lexically smaller
SKU). Evidence mirrors the PRD 13.1 example exactly: ``available_inventory``,
``forecast_demand_until_goal_end``, ``projected_stockout_date``,
``stockout_probability``.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, ClassVar

from margvia_domain import Severity
from margvia_forecasting import projected_stockout_date, stockout_probability

from margvia_detectors.base import (
    BaseDetector,
    Detection,
    DetectorContext,
    adjusted_daily,
    remaining_horizon_days,
    unit_price,
)

#: PRD 14.1 eligible actions, mirroring the PRD 13.1 example list and order.
ELIGIBLE_ACTIONS: tuple[str, ...] = (
    "pause_bundle",
    "replace_bundle_product",
    "update_product_price",
    "reorder_storefront",
)


class InventoryRiskDetector(BaseDetector):
    name: ClassVar[str] = "inventory_risk"
    signal_type: ClassVar[str] = "inventory_plan_at_risk"

    def _detect(self, ctx: DetectorContext) -> Detection:
        cfg = ctx.config.inventory_risk
        horizon_days = remaining_horizon_days(ctx, cfg.default_horizon_days)

        worst: tuple[float, str] | None = None
        for sku in sorted(ctx.snapshot.stock):
            daily = adjusted_daily(ctx, sku)
            if daily <= 0:
                continue  # no forecast demand -> no stockout risk for this SKU
            stock = ctx.snapshot.stock[sku]
            probability = stockout_probability(
                [daily] * horizon_days,
                stock.available,
                stock.safety_stock,
                seed=cfg.monte_carlo_seed,
                draws=cfg.monte_carlo_draws,
            )
            if worst is None or probability > worst[0]:
                worst = (probability, sku)

        if worst is None:
            return Detection(
                triggered=False,
                observed_value=0.0,
                threshold_value=cfg.activate_stockout_probability,
                entity_id=ctx.store_id,
                entity_ids=[ctx.store_id],
                severity=Severity.LOW,
                estimated_impact=0.0,
                evidence={},
                eligible_actions=list(ELIGIBLE_ACTIONS),
                verification_window=cfg.verification_window,
            )

        probability, sku = worst
        stock = ctx.snapshot.stock[sku]
        daily = adjusted_daily(ctx, sku)
        forecast_demand = daily * horizon_days

        start = ctx.now.date()
        daily_forecasts = [(start + timedelta(days=offset), daily) for offset in range(horizon_days)]
        inbound = [(lot.eta, lot.quantity) for lot in stock.inbound]
        stockout_date = projected_stockout_date(
            daily_forecasts, stock.available, inbound, stock.safety_stock
        )

        sellable = max(stock.available - stock.safety_stock, 0)
        unmet_units = max(forecast_demand - sellable, 0.0)
        estimated_impact = round(unmet_units * unit_price(ctx, sku), 2)

        severity = (
            Severity.CRITICAL
            if probability >= cfg.critical_stockout_probability
            else Severity.HIGH
        )
        evidence: dict[str, Any] = {
            "available_inventory": stock.available,
            "forecast_demand_until_goal_end": round(forecast_demand, 2),
            "projected_stockout_date": stockout_date.isoformat() if stockout_date else None,
            "stockout_probability": round(probability, 4),
        }
        return Detection(
            triggered=probability > cfg.activate_stockout_probability,
            observed_value=round(probability, 4),
            threshold_value=cfg.activate_stockout_probability,
            entity_id=sku,
            entity_ids=[sku],
            severity=severity,
            estimated_impact=estimated_impact,
            evidence=evidence,
            eligible_actions=list(ELIGIBLE_ACTIONS),
            verification_window=cfg.verification_window,
        )
