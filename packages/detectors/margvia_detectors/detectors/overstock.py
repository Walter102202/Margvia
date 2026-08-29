"""``overstock_risk_detected`` detector (PRD section 14.6, opportunity signal).

Trigger, per SKU: more than 45 days of supply, at least 30 days of inventory
age, and the item is not already part of an active mitigation. "Active
mitigation" means the SKU appears in the entity or locked-entity list of an
open incident of a *different* signal type; incidents with this detector's own
deduplication key are handled by the standard duplicate/severity gate instead.
The worst SKU (highest days of supply, ties on the lexically smaller SKU) wins.

Impact model: capital tied up in the excess units —
``max(available - activate_days x daily_forecast, 0) x unit_cost``.
"""

from __future__ import annotations

import math
from typing import Any, ClassVar

from margvia_domain import Severity
from margvia_forecasting import days_of_supply

from margvia_detectors.base import (
    BaseDetector,
    Detection,
    DetectorContext,
    adjusted_daily,
    unit_cost,
)

#: PRD 14.6 eligible actions mapped onto the section 17 tool catalog.
ELIGIBLE_ACTIONS: tuple[str, ...] = (
    "set_featured_product",
    "create_bundle",
    "update_product_discount",
    "create_campaign",
)


def _actively_mitigated(ctx: DetectorContext, sku: str, own_signal_type: str) -> bool:
    for incident in ctx.open_incidents:
        if incident.is_terminal or incident.signal_type == own_signal_type:
            continue
        if sku in incident.entity_ids or sku in incident.locked_entity_ids:
            return True
    return False


class OverstockDetector(BaseDetector):
    name: ClassVar[str] = "overstock"
    signal_type: ClassVar[str] = "overstock_risk_detected"

    def _detect(self, ctx: DetectorContext) -> Detection:
        cfg = ctx.config.overstock

        common = {
            "eligible_actions": list(ELIGIBLE_ACTIONS),
            "verification_window": cfg.verification_window,
        }

        best: tuple[float, str] | None = None  # qualifying (dos desc, sku asc)
        fallback: tuple[float, str] | None = None  # worst dos regardless
        for sku in sorted(ctx.snapshot.stock):
            if sku in ctx.off_sale_skus:
                # Zero demand on a product Margvia took off sale is Margvia's
                # own doing, not evidence of a slow mover.
                continue
            stock = ctx.snapshot.stock[sku]
            supply_days = days_of_supply(stock.available, adjusted_daily(ctx, sku))
            if fallback is None or supply_days > fallback[0]:
                fallback = (supply_days, sku)
            qualifies = (
                supply_days > cfg.activate_days_of_supply
                and stock.age_days >= cfg.min_inventory_age_days
                and not _actively_mitigated(ctx, sku, self.signal_type)
            )
            if qualifies and (best is None or supply_days > best[0]):
                best = (supply_days, sku)

        if fallback is None:
            return Detection(
                triggered=False,
                observed_value=None,
                threshold_value=cfg.activate_days_of_supply,
                entity_id=ctx.store_id,
                entity_ids=[ctx.store_id],
                severity=Severity.LOW,
                estimated_impact=None,
                evidence={},
                **common,
            )

        triggered = best is not None
        supply_days, sku = best if best is not None else fallback
        stock = ctx.snapshot.stock[sku]
        daily = adjusted_daily(ctx, sku)
        excess_units = max(stock.available - math.ceil(cfg.activate_days_of_supply * daily), 0)
        capital_at_risk = round(excess_units * unit_cost(ctx, sku), 2)

        evidence: dict[str, Any] = {
            "sku": sku,
            "available_inventory": stock.available,
            "adjusted_daily_forecast": round(daily, 4),
            "days_of_supply": round(supply_days, 2),
            "inventory_age_days": stock.age_days,
            "excess_units": excess_units,
            "capital_at_risk": capital_at_risk,
        }
        return Detection(
            triggered=triggered,
            observed_value=round(supply_days, 2),
            threshold_value=cfg.activate_days_of_supply,
            entity_id=sku,
            entity_ids=[sku],
            severity=(
                Severity.MEDIUM if supply_days >= cfg.medium_days_of_supply else Severity.LOW
            ),
            estimated_impact=capital_at_risk,
            evidence=evidence,
            **common,
        )
