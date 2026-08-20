"""``conversion_drop_detected`` detector (PRD section 14.2).

Trigger: at least 100 eligible sessions in the current window and conversion at
least 25% below the comparable historical baseline. Impact translates the lost
orders of the observed window into USD via the configured demo AOV.
"""

from __future__ import annotations

from typing import ClassVar

from margvia_domain import Severity

from margvia_detectors.base import BaseDetector, Detection, DetectorContext

#: PRD 14.2 eligible actions mapped onto the section 17 tool catalog.
ELIGIBLE_ACTIONS: tuple[str, ...] = ("reorder_storefront", "set_featured_product")


class ConversionDropDetector(BaseDetector):
    name: ClassVar[str] = "conversion_drop"
    signal_type: ClassVar[str] = "conversion_drop_detected"

    def _detect(self, ctx: DetectorContext) -> Detection:
        cfg = ctx.config.conversion_drop
        window = ctx.snapshot.conversion
        rate = window.conversion_rate
        baseline = window.baseline_conversion_rate

        common = {
            "entity_id": ctx.store_id,
            "entity_ids": [ctx.store_id],
            "eligible_actions": list(ELIGIBLE_ACTIONS),
            "verification_window": cfg.verification_window,
        }

        if rate is None or baseline is None or baseline <= 0:
            return Detection(
                triggered=False,
                observed_value=None,
                threshold_value=cfg.activate_relative_drop,
                severity=Severity.LOW,
                estimated_impact=None,
                evidence={
                    "sessions": window.sessions,
                    "conversion_rate": rate,
                    "baseline_conversion_rate": baseline,
                },
                **common,
            )

        relative_drop = 1.0 - rate / baseline
        lost_revenue = round(
            max(baseline - rate, 0.0) * window.sessions * ctx.config.average_order_value, 2
        )
        if relative_drop >= cfg.critical_relative_drop:
            severity = Severity.CRITICAL
        elif relative_drop >= cfg.high_relative_drop:
            severity = Severity.HIGH
        else:
            severity = Severity.MEDIUM

        triggered = (
            window.sessions >= cfg.min_sessions and relative_drop >= cfg.activate_relative_drop
        )
        evidence = {
            "sessions": window.sessions,
            "orders": window.orders,
            "conversion_rate": round(rate, 4),
            "baseline_conversion_rate": round(baseline, 4),
            "relative_drop": round(relative_drop, 4),
            "estimated_lost_revenue": lost_revenue,
        }
        return Detection(
            triggered=triggered,
            observed_value=round(relative_drop, 4),
            threshold_value=cfg.activate_relative_drop,
            severity=severity,
            estimated_impact=lost_revenue,
            evidence=evidence,
            **common,
        )
