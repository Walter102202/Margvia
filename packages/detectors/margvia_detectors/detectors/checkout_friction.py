"""``checkout_friction_detected`` detector (PRD section 14.7).

Trigger: at least 50 checkout starts, completion rate at least 15 percentage
points below baseline, and at least 40% of abandonments sharing the same
*supported* reason (e.g. shipping cost). Reason shares are computed over the
recorded abandon-reason counts; the top reason breaks ties alphabetically.
"""

from __future__ import annotations

from typing import Any, ClassVar

from margvia_domain import Severity

from margvia_detectors.base import BaseDetector, Detection, DetectorContext

#: PRD 14.7 eligible actions mapped onto the section 17 tool catalog
#: (a product recommendation ships through the checkout message).
ELIGIBLE_ACTIONS: tuple[str, ...] = ("update_free_shipping_threshold", "update_checkout_message")


class CheckoutFrictionDetector(BaseDetector):
    name: ClassVar[str] = "checkout_friction"
    signal_type: ClassVar[str] = "checkout_friction_detected"

    def _detect(self, ctx: DetectorContext) -> Detection:
        cfg = ctx.config.checkout_friction
        window = ctx.snapshot.checkout
        rate = window.completion_rate
        baseline = window.baseline_completion_rate

        common = {
            "entity_id": ctx.store_id,
            "entity_ids": [ctx.store_id],
            "eligible_actions": list(ELIGIBLE_ACTIONS),
            "verification_window": cfg.verification_window,
        }

        if rate is None or baseline is None:
            return Detection(
                triggered=False,
                observed_value=None,
                threshold_value=cfg.activate_completion_drop_points,
                severity=Severity.LOW,
                estimated_impact=None,
                evidence={
                    "checkout_starts": window.started,
                    "completion_rate": rate,
                    "baseline_completion_rate": baseline,
                },
                **common,
            )

        drop_points = baseline - rate
        total_abandon_reasons = sum(window.abandon_reasons.values())
        if total_abandon_reasons > 0:
            # Highest count wins; alphabetical tie-break keeps the choice deterministic.
            top_reason = min(
                window.abandon_reasons, key=lambda reason: (-window.abandon_reasons[reason], reason)
            )
            top_share = window.abandon_reasons[top_reason] / total_abandon_reasons
        else:
            top_reason = None
            top_share = 0.0

        triggered = (
            window.started >= cfg.min_checkout_starts
            and drop_points >= cfg.activate_completion_drop_points
            and top_share >= cfg.min_common_reason_share
            and top_reason in cfg.supported_reasons
        )
        estimated_impact = round(
            max(drop_points, 0.0) * window.started * ctx.config.average_order_value, 2
        )
        severity = (
            Severity.HIGH if drop_points >= cfg.high_completion_drop_points else Severity.MEDIUM
        )
        evidence: dict[str, Any] = {
            "checkout_starts": window.started,
            "completed": window.completed,
            "completion_rate": round(rate, 4),
            "baseline_completion_rate": round(baseline, 4),
            "completion_drop_points": round(drop_points, 4),
            "top_abandon_reason": top_reason,
            "top_abandon_reason_share": round(top_share, 4),
            "abandon_reasons": dict(window.abandon_reasons),
        }
        return Detection(
            triggered=triggered,
            observed_value=round(drop_points, 4),
            threshold_value=cfg.activate_completion_drop_points,
            severity=severity,
            estimated_impact=estimated_impact,
            evidence=evidence,
            **common,
        )
