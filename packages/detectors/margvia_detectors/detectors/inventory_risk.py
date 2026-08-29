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
from margvia_forecasting import (
    projected_stockout_date,
    stockout_probability,
    unmet_demand_units,
)

from margvia_detectors.base import (
    BaseDetector,
    Detection,
    DetectorContext,
    adjusted_daily,
    remaining_horizon_days,
    unit_price,
)

#: PRD 14.1 eligible actions, mirroring the PRD 13.1 example list and order,
#: plus request_restock — the one action that resolves the supply constraint
#: itself instead of dampening demand around it — and update_product_status,
#: the one that concedes it: when nothing covers the horizon, the remaining
#: choice is to stop taking orders the store cannot fill.
ELIGIBLE_ACTIONS: tuple[str, ...] = (
    "pause_bundle",
    "replace_bundle_product",
    "update_product_price",
    "reorder_storefront",
    "request_restock",
    "update_product_status",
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
                # No forecast demand -> no stockout risk for this SKU. A product
                # off sale reads as zero demand here (adjusted_daily), so a
                # pause the agent made is never re-detected as a stockout.
                continue
            stock = ctx.snapshot.stock[sku]
            # Confirmed inbound is credited on its arrival day, the same rule
            # projected_stockout_date applies — a requested restock lowers the
            # probability instead of leaving the detector blind to it.
            inbound_offsets = [
                ((lot.eta - ctx.now.date()).days, lot.quantity) for lot in stock.inbound
            ]
            probability = stockout_probability(
                [daily] * horizon_days,
                stock.available,
                stock.safety_stock,
                seed=cfg.monte_carlo_seed,
                draws=cfg.monte_carlo_draws,
                inbound=inbound_offsets,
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

        # Measured over the same day walk that produced the stockout date, so
        # impact credits the confirmed inbound the probability already credits.
        # Against present stock alone, a replenishment already in flight left the
        # impact untouched and any order sized on that gap doubled up.
        unmet_units = unmet_demand_units(
            daily_forecasts, stock.available, inbound, stock.safety_stock
        )
        inbound_units = sum(quantity for _, quantity in inbound)
        estimated_impact = round(unmet_units * unit_price(ctx, sku), 2)

        severity = (
            Severity.CRITICAL
            if probability >= cfg.critical_stockout_probability
            else Severity.HIGH
        )
        evidence: dict[str, Any] = {
            "available_inventory": stock.available,
            "forecast_demand_until_goal_end": round(forecast_demand, 2),
            # Replenishment already ordered, and what it still leaves uncovered:
            # without both, a planner cannot tell a fresh shortage from one it
            # already acted on, and orders again on top of stock in transit.
            "confirmed_inbound_until_goal_end": inbound_units,
            "unserved_forecast_demand": round(unmet_units, 2),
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
