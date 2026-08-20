"""``campaign_underperforming`` detector (PRD section 14.4).

Trigger, per campaign: at least four simulated hours active, and at least 100
recipients or $20 spend, and incremental profit negative or conversion at least
30% below its baseline. The worst-performing qualifying campaign (lowest
incremental profit, ties broken by campaign id) drives the signal.

Observed/threshold semantics: the profit path records
``observed = incremental_profit`` against ``threshold = 0.0``; the
conversion-only path (profit non-negative) records the relative conversion
drop against the 0.30 threshold.
"""

from __future__ import annotations

from typing import Any, ClassVar

from margvia_domain import CampaignSnapshot, Severity
from margvia_forecasting import campaign_incremental_profit

from margvia_detectors.base import BaseDetector, Detection, DetectorContext, blended_gross_margin

#: PRD 14.4 eligible actions mapped onto the section 17 tool catalog:
#: pause; "change segment/product/offer" = pause + create replacement; "reduce offer".
ELIGIBLE_ACTIONS: tuple[str, ...] = (
    "pause_campaign",
    "create_campaign",
    "update_product_discount",
)


def _incremental_profit(ctx: DetectorContext, campaign: CampaignSnapshot) -> float:
    if campaign.incremental_profit is not None:
        return campaign.incremental_profit
    return float(
        campaign_incremental_profit(
            campaign.attributable_revenue, blended_gross_margin(ctx), campaign.spend
        )
    )


def _conversion_drop(campaign: CampaignSnapshot) -> float | None:
    if (
        campaign.conversion_rate is None
        or campaign.baseline_conversion_rate is None
        or campaign.baseline_conversion_rate <= 0
    ):
        return None
    return 1.0 - campaign.conversion_rate / campaign.baseline_conversion_rate


class CampaignUnderperformingDetector(BaseDetector):
    name: ClassVar[str] = "campaign_underperforming"
    signal_type: ClassVar[str] = "campaign_underperforming"

    def _detect(self, ctx: DetectorContext) -> Detection:
        cfg = ctx.config.campaign_underperforming
        campaigns = [ctx.snapshot.campaigns[key] for key in sorted(ctx.snapshot.campaigns)]

        common = {
            "eligible_actions": list(ELIGIBLE_ACTIONS),
            "verification_window": cfg.verification_window,
        }

        if not campaigns:
            return Detection(
                triggered=False,
                observed_value=None,
                threshold_value=0.0,
                entity_id=ctx.store_id,
                entity_ids=[ctx.store_id],
                severity=Severity.LOW,
                estimated_impact=None,
                evidence={},
                **common,
            )

        candidates: list[tuple[float, str, CampaignSnapshot]] = []
        for campaign in campaigns:
            sample_reached = campaign.hours_active >= cfg.min_hours_active and (
                campaign.recipients >= cfg.min_recipients or campaign.spend >= cfg.min_spend_usd
            )
            if not sample_reached:
                continue
            profit = _incremental_profit(ctx, campaign)
            drop = _conversion_drop(campaign)
            underperforming = profit < 0 or (
                drop is not None and drop >= cfg.activate_conversion_drop
            )
            if underperforming:
                candidates.append((profit, campaign.campaign_id, campaign))

        if candidates:
            profit, _, campaign = min(candidates, key=lambda item: (item[0], item[1]))
            triggered = True
        else:
            # Persist the least-profitable campaign's evaluation even when nothing triggers.
            scored = [(_incremental_profit(ctx, c), c.campaign_id, c) for c in campaigns]
            profit, _, campaign = min(scored, key=lambda item: (item[0], item[1]))
            triggered = False

        drop = _conversion_drop(campaign)
        spend_per_hour = (
            campaign.spend / campaign.hours_active if campaign.hours_active > 0 else 0.0
        )
        projected_spend = spend_per_hour * cfg.projected_spend_hours
        loss_so_far = max(-profit, 0.0)
        estimated_impact = round(loss_so_far + projected_spend, 2)

        if profit < 0 or not triggered:
            # Primary metric: incremental profit vs zero (also persisted when nothing triggers).
            observed: float | None = round(profit, 2)
            threshold = 0.0
            if profit <= -cfg.critical_loss_usd:
                severity = Severity.CRITICAL
            elif profit < 0:
                severity = Severity.HIGH
            else:
                severity = Severity.MEDIUM
        else:
            # Triggered purely by the conversion-drop branch while still profitable.
            observed = round(drop, 4) if drop is not None else None
            threshold = cfg.activate_conversion_drop
            severity = Severity.MEDIUM

        evidence: dict[str, Any] = {
            "campaign_id": campaign.campaign_id,
            "spend": round(campaign.spend, 2),
            "attributable_revenue": round(campaign.attributable_revenue, 2),
            "recipients": campaign.recipients,
            "conversions": campaign.conversions,
            "conversion_rate": campaign.conversion_rate,
            "baseline_conversion_rate": campaign.baseline_conversion_rate,
            "conversion_relative_drop": round(drop, 4) if drop is not None else None,
            "incremental_profit": round(profit, 2),
            "hours_active": campaign.hours_active,
            "projected_spend_next_window": round(projected_spend, 2),
        }
        return Detection(
            triggered=triggered,
            observed_value=observed,
            threshold_value=threshold,
            entity_id=campaign.campaign_id,
            entity_ids=[campaign.campaign_id],
            severity=severity,
            estimated_impact=estimated_impact,
            evidence=evidence,
            **common,
        )
