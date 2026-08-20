"""``margin_floor_at_risk`` detector (PRD section 14.3).

Trigger: projected horizon gross margin below ``minimum_gross_margin_pct + 0.01``
(one-point buffer). The snapshot's deterministic rolling 7-day margin is the
projection proxy for the horizon. Without a goal contract there is no floor to
protect, so the detector short-circuits to ``GOAL_NOT_AFFECTED``.
"""

from __future__ import annotations

from typing import ClassVar

from margvia_domain import Severity

from margvia_detectors.base import BaseDetector, Detection, DetectorContext

#: PRD 14.3 eligible actions mapped onto the section 17 tool catalog.
ELIGIBLE_ACTIONS: tuple[str, ...] = (
    "update_product_price",
    "update_product_discount",
    "pause_bundle",
    "pause_campaign",
)


class MarginFloorDetector(BaseDetector):
    name: ClassVar[str] = "margin_floor"
    signal_type: ClassVar[str] = "margin_floor_at_risk"

    def _detect(self, ctx: DetectorContext) -> Detection:
        cfg = ctx.config.margin_floor
        margin = ctx.snapshot.rolling_7d_gross_margin_pct

        common = {
            "entity_id": ctx.store_id,
            "entity_ids": [ctx.store_id],
            "eligible_actions": list(ELIGIBLE_ACTIONS),
            "verification_window": cfg.verification_window,
        }

        if ctx.goal is None:
            return Detection(
                triggered=False,
                observed_value=round(margin, 4) if margin is not None else None,
                threshold_value=None,
                severity=Severity.LOW,
                estimated_impact=None,
                evidence={"projected_gross_margin_pct": margin},
                not_applicable_reason="GOAL_NOT_AFFECTED",
                **common,
            )

        minimum = ctx.goal.hard_constraints.minimum_gross_margin_pct
        threshold = round(minimum + cfg.activation_buffer_pct, 6)

        if margin is None:
            return Detection(
                triggered=False,
                observed_value=None,
                threshold_value=threshold,
                severity=Severity.LOW,
                estimated_impact=None,
                evidence={"projected_gross_margin_pct": None},
                **common,
            )

        shortfall = max(threshold - margin, 0.0)
        estimated_impact = round(shortfall * ctx.snapshot.projected_weekly_revenue, 2)
        severity = Severity.CRITICAL if margin < minimum else Severity.HIGH
        evidence = {
            "projected_gross_margin_pct": round(margin, 4),
            "minimum_gross_margin_pct": minimum,
            "activation_buffer_pct": cfg.activation_buffer_pct,
            "margin_shortfall_pct": round(shortfall, 4),
            "projected_weekly_revenue": round(ctx.snapshot.projected_weekly_revenue, 2),
        }
        return Detection(
            triggered=margin < threshold,
            observed_value=round(margin, 4),
            threshold_value=threshold,
            severity=severity,
            estimated_impact=estimated_impact,
            evidence=evidence,
            goal_impact={
                "estimated_revenue_at_risk": estimated_impact,
                "constraint_at_risk": True,  # the minimum margin is a hard constraint (PRD 10.2)
            },
            **common,
        )
