"""Deterministic verification policy resolution for merchant-directed plans."""

from typing import Final

from margvia_domain import VerificationPolicy
from margvia_platform.ports import DocumentStore
from pydantic import ValidationError

_SIGNAL_VERIFICATION_FALLBACKS: Final[dict[str, dict]] = {
    "inventory_plan_at_risk": {
        "primary_metric": "stockout_probability",
        "expected_direction": "decrease",
        "success_threshold": 0.40,
        "window_type": "hours",
        "window_value": 6,
    },
    "conversion_drop_detected": {
        "primary_metric": "conversion_rate",
        "expected_direction": "increase",
        "success_threshold": 0.0,
        "window_type": "sessions",
        "window_value": 100,
    },
    "margin_floor_at_risk": {
        "primary_metric": "gross_margin_pct",
        "expected_direction": "increase",
        "success_threshold": 0.0,
        "window_type": "hours",
        "window_value": 6,
    },
    # The principal mitigation here is pause_campaign (PRD 14.3), and a paused
    # campaign leaves BusinessSnapshot.campaigns (state.compute_snapshot projects
    # only ACTIVE ones), so its own campaign_incremental_profit is unreadable the
    # instant the directive executes: the verification could only land
    # INCONCLUSIVE, and read_metric's single-campaign fallback would answer it
    # with an unrelated campaign's losses and roll the pause back. The blended
    # margin is the post-pause health read, exactly as the planner's own pause
    # plans verify (llm/fake._inherited_campaign_plan, prompt v8).
    # success_threshold 0.0 is the same convention as margin_floor_at_risk above,
    # not a floor: decide_outcome compares the ABSOLUTE observed value, so any
    # non-negative margin is SUCCESS. Deliberate - the fallback has no goal to
    # read hard_constraints.minimum_gross_margin_pct from, and for a directed
    # pause "never rolled back" is the safe failure mode. The planner's pause
    # plans, which DO have the goal, verify against the real floor.
    "campaign_underperforming": {
        "primary_metric": "gross_margin_pct",
        "expected_direction": "increase",
        "success_threshold": 0.0,
        "window_type": "hours",
        "window_value": 6,
    },
    "bundle_opportunity_detected": {
        "primary_metric": "net_revenue",
        "expected_direction": "increase",
        "success_threshold": 0.0,
        "window_type": "days",
        "window_value": 1,
    },
    "overstock_risk_detected": {
        "primary_metric": "days_of_supply",
        "expected_direction": "decrease",
        "success_threshold": 30.0,
        "window_type": "days",
        "window_value": 1,
    },
    "checkout_friction_detected": {
        "primary_metric": "checkout_completion_rate",
        "expected_direction": "increase",
        "success_threshold": 0.0,
        "window_type": "sessions",
        "window_value": 100,
    },
}


async def resolve_directed_verification(
    store: DocumentStore, incident_id: str, signal_type: str
) -> VerificationPolicy | None:
    """Prefer the latest persisted plan contract, then a closed signal fallback."""
    incident = await store.get("incidents", incident_id)
    if incident is None:
        return None
    plans = await store.query(
        "plans",
        [
            ("store_id", "==", incident.get("store_id")),
            ("incident_id", "==", incident_id),
        ],
    )
    plans.sort(
        key=lambda item: str(item.get("created_at") or item.get("_updated_at") or ""),
        reverse=True,
    )
    for plan in plans:
        raw = plan.get("verification")
        if not isinstance(raw, dict):
            continue
        try:
            return VerificationPolicy.model_validate(raw)
        except ValidationError:
            continue
    fallback = _SIGNAL_VERIFICATION_FALLBACKS.get(signal_type)
    return VerificationPolicy.model_validate(fallback) if fallback else None
