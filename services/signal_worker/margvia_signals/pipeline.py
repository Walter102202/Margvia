"""Signal pipeline: incident lifecycle, business-signal messages, daily review gate.

Implements the deterministic half of PRD sections 9.3-9.4, 13.4 and 18 that
lives in the signal worker:

- priority mapping from signal type to the PRD section 18 priority ladder,
- transactional incident open / update with one open incident per
  deduplication key (PRD 13.4),
- the WF3 addendum item-1 ``business-signals`` message payload/attributes,
- the deterministic PRD section 9.3 daily-review gate, persisted as a
  ``detector_runs`` document with ``detector_name = "daily_review_gate"``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from margvia_detectors import AffinityPair, DetectorConfig, DetectorOutcome
from margvia_domain import (
    BusinessSignal,
    BusinessSnapshot,
    CausationRef,
    DetectorDecision,
    GoalContract,
    GoalStatus,
    Incident,
    IncidentPriority,
    IncidentStatus,
    Severity,
    new_id,
)
from margvia_domain.marketing_ledger import goal_marketing_spend
from margvia_events import RawEvent
from margvia_forecasting import confidence, days_of_supply, lift, support
from margvia_obs import attrs_inject
from margvia_platform.ports import Txn

from margvia_signals.state import (
    INCIDENTS,
    SIGNALS,
    SourceDocs,
    as_utc,
    realized_net_revenue,
)

# --- Priority mapping (PRD section 18) -------------------------------------------------------------

PRIORITY_BY_SIGNAL_TYPE: Final[dict[str, IncidentPriority]] = {
    "inventory_plan_at_risk": IncidentPriority.IMMINENT_STOCKOUT_OR_HARMFUL_ACTION,
    "margin_floor_at_risk": IncidentPriority.MARGIN_RISK,
    "conversion_drop_detected": IncidentPriority.CHECKOUT_OR_CONVERSION_DEGRADATION,
    "checkout_friction_detected": IncidentPriority.CHECKOUT_OR_CONVERSION_DEGRADATION,
    "campaign_underperforming": IncidentPriority.CAMPAIGN_UNDERPERFORMANCE,
    "bundle_opportunity_detected": IncidentPriority.PROACTIVE_OPPORTUNITY,
    "overstock_risk_detected": IncidentPriority.PROACTIVE_OPPORTUNITY,
}

#: Incidents at or above this priority (numerically <=) lock their entities (PRD 18:
#: "Higher-priority incidents can lock products or campaigns").
LOCKING_PRIORITY_THRESHOLD: Final[int] = int(IncidentPriority.MARGIN_RISK)


def priority_for(signal: BusinessSignal) -> IncidentPriority:
    """PRD section 18 priority for a signal.

    An *active* hard-constraint breach (``goal_impact.constraint_at_risk`` with
    critical severity, i.e. the constraint is already violated) ranks first;
    otherwise the priority follows the signal type.
    """
    if signal.goal_impact.get("constraint_at_risk") and signal.severity is Severity.CRITICAL:
        return IncidentPriority.HARD_CONSTRAINT_BREACH
    return PRIORITY_BY_SIGNAL_TYPE[signal.type]


# --- Incident open / update (transactional) --------------------------------------------------------


def _locked_entities(priority: int, current: list[str], entity_ids: list[str]) -> list[str]:
    if priority <= LOCKING_PRIORITY_THRESHOLD:
        return sorted(set(current) | set(entity_ids))
    return sorted(set(current))


async def apply_signal(
    txn: Txn, outcome: DetectorOutcome, now: datetime
) -> tuple[BusinessSignal, str]:
    """Persist one emitted signal and open/update its incident inside ``txn``.

    Returns the persisted signal (with ``incident_id`` filled) and the incident
    id. ``UPDATED_EXISTING_INCIDENT`` merges evidence, raises severity and
    priority monotonically and re-points ``signal_id`` at the newest signal
    (PRD 13.4 "new raw events update evidence on the existing incident").
    """
    signal = outcome.signal
    assert signal is not None  # callers only pass emitting outcomes
    decision = outcome.detector_run.decision
    mapped_priority = priority_for(signal)
    incident_id: str | None = None

    if decision is DetectorDecision.UPDATED_EXISTING_INCIDENT and signal.incident_id:
        existing = await txn.get(INCIDENTS, signal.incident_id)
        if existing is not None:
            incident_id = signal.incident_id
            current_severity = Severity(existing.get("severity", Severity.LOW.value))
            severity = (
                signal.severity
                if signal.severity.rank > current_severity.rank
                else current_severity
            )
            priority = min(int(existing.get("priority", 7)), int(mapped_priority))
            entity_ids = sorted(set(existing.get("entity_ids") or []) | set(signal.entity_ids))
            await txn.patch(
                INCIDENTS,
                incident_id,
                {
                    "severity": severity.value,
                    "priority": priority,
                    "entity_ids": entity_ids,
                    "locked_entity_ids": _locked_entities(
                        priority, existing.get("locked_entity_ids") or [], signal.entity_ids
                    ),
                    "evidence": {**(existing.get("evidence") or {}), **signal.evidence},
                    "signal_id": signal.signal_id,
                    "goal_version": signal.goal_version,
                },
            )

    if incident_id is None:
        incident = Incident(
            incident_id=new_id("inc"),
            store_id=signal.store_id,
            goal_id=signal.goal_id,
            goal_version=signal.goal_version,
            signal_id=signal.signal_id,
            signal_type=signal.type,
            severity=signal.severity,
            status=IncidentStatus.OPEN,
            priority=mapped_priority,
            deduplication_key=signal.deduplication_key,
            entity_ids=list(signal.entity_ids),
            locked_entity_ids=_locked_entities(int(mapped_priority), [], signal.entity_ids),
            correlation_id=signal.correlation_id,
            root_trigger_id=signal.root_trigger_id,
            causation_ref=CausationRef(artifact_type="signal", artifact_id=signal.signal_id),
            evidence=dict(signal.evidence),
            opened_at=now,
        )
        incident_id = incident.incident_id
        await txn.put(INCIDENTS, incident_id, incident.model_dump(mode="json"))

    persisted = signal.model_copy(update={"incident_id": incident_id})
    await txn.put(SIGNALS, persisted.signal_id, persisted.model_dump(mode="json"))
    return persisted, incident_id


# --- business-signals messages (WF3 addendum item 1) ------------------------------------------------


def business_signal_message(
    *,
    trigger_type: str,
    store_id: str,
    goal_id: str | None,
    signal_id: str | None,
    incident_id: str | None,
    correlation_id: str,
    root_trigger_id: str,
    occurred_at: datetime,
    event_type: str,
    goal_version: int | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Build the locked ``business-signals`` payload and its bus attributes.

    Attributes carry the causal ids plus the active W3C trace context
    (PRD 19.6) via :func:`margvia_obs.attrs_inject`.
    """
    payload = {
        "trigger_type": trigger_type,
        "store_id": store_id,
        "goal_id": goal_id,
        "signal_id": signal_id,
        "incident_id": incident_id,
        "correlation_id": correlation_id,
        "root_trigger_id": root_trigger_id,
        "occurred_at": occurred_at.isoformat(),
    }
    if goal_version is not None:
        payload["goal_version"] = goal_version
    attributes: dict[str, str] = {
        "trigger_type": trigger_type,
        "event_type": event_type,
        "store_id": store_id,
        "correlation_id": correlation_id,
        "root_trigger_id": root_trigger_id,
    }
    for key, value in (("goal_id", goal_id), ("signal_id", signal_id), ("incident_id", incident_id)):
        if value:
            attributes[key] = value
    if goal_version is not None:
        attributes["goal_version"] = str(goal_version)
    attrs_inject(attributes)
    return payload, attributes


# --- Daily review gate (PRD section 9.3) -------------------------------------------------------------

#: Realized revenue may lag the baseline pace by up to this fraction before the
#: goal counts as underperforming (demo configuration, not a universal rule).
PACE_TOLERANCE: Final[float] = 0.05

#: Incident statuses that mean "this situation closed without being addressed,
#: so the daily strategic loop should look at it again". NO_ACTION belongs here
#: for the same reason POLICY_BLOCKED does — the underlying condition is still
#: standing — even though nothing was forbidden; PRD 9.3 lets the daily review
#: deterministically record NO_ACTION again with a full-week view.
REVISION_STATUSES: Final[frozenset[str]] = frozenset(
    {
        IncidentStatus.POLICY_BLOCKED.value,
        IncidentStatus.NO_ACTION.value,
        IncidentStatus.REPLANNING.value,
        IncidentStatus.ROLLED_BACK.value,
    }
)

#: Tools that can act on an overstock opportunity (PRD 14.6 principal actions).
OVERSTOCK_OPPORTUNITY_ACTIONS: Final[frozenset[str]] = frozenset(
    {"set_featured_product", "create_campaign", "update_product_discount", "create_bundle"}
)

GATE_DETECTOR_NAME: Final[str] = "daily_review_gate"


@dataclass
class GateDecision:
    """Outcome of one deterministic daily-review evaluation."""

    triggered: bool
    reason_code: str
    detector_run_id: str
    doc: dict[str, Any]


def eligible_opportunities(
    snapshot: BusinessSnapshot,
    goal: GoalContract,
    config: DetectorConfig,
    affinity_pairs: list[AffinityPair],
) -> list[dict[str, Any]]:
    """Feasible proactive opportunities derivable from the snapshot (PRD 9.3).

    Two deterministic families: overstock exposure (PRD 14.6 thresholds) and
    bundle affinity (PRD 14.5 thresholds), each only when the goal allows a
    tool that could act on it.
    """
    allowed = set(goal.allowed_actions)
    opportunities: list[dict[str, Any]] = []

    if allowed & OVERSTOCK_OPPORTUNITY_ACTIONS:
        overstock_cfg = config.overstock
        for sku in sorted(snapshot.stock):
            stock = snapshot.stock[sku]
            velocity = snapshot.sku_velocity.get(sku)
            adjusted = (
                velocity.adjusted_daily_forecast
                if velocity is not None and velocity.adjusted_daily_forecast is not None
                else 0.0
            )
            supply_days = days_of_supply(stock.available, adjusted)
            if (
                supply_days > overstock_cfg.activate_days_of_supply
                and stock.age_days >= overstock_cfg.min_inventory_age_days
            ):
                opportunities.append(
                    {"kind": "overstock", "sku": sku, "days_of_supply": round(supply_days, 2)}
                )

    if "create_bundle" in allowed:
        bundle_cfg = config.bundle_opportunity
        for pair in affinity_pairs:
            if pair.total_orders == 0:
                continue
            pair_support = support(pair.orders_with_both, pair.total_orders)
            pair_confidence = confidence(pair.orders_with_both, pair.orders_with_a)
            pair_lift = lift(pair_confidence, pair.orders_with_b / pair.total_orders)
            if (
                pair_support >= bundle_cfg.min_support
                and pair_confidence >= bundle_cfg.min_confidence
                and pair_lift >= bundle_cfg.min_lift
            ):
                opportunities.append(
                    {
                        "kind": "bundle",
                        "sku_a": pair.sku_a,
                        "sku_b": pair.sku_b,
                        "support": round(pair_support, 4),
                        "confidence": round(pair_confidence, 4),
                        "lift": round(pair_lift, 4),
                    }
                )
    return opportunities


def evaluate_daily_review_gate(
    *,
    event: RawEvent,
    snapshot: BusinessSnapshot,
    goal: GoalContract | None,
    incident_docs: list[dict],
    config: DetectorConfig,
    source: SourceDocs,
    affinity_pairs: list[AffinityPair],
    now: datetime,
    goal_doc: Mapping[str, Any] | None = None,
) -> GateDecision:
    """Deterministic PRD section 9.3 gate for a ``goal.daily_review_due`` event.

    The agent is invoked only when the goal is projected to underperform the
    baseline pace, a feasible opportunity is available, or a previous plan
    requires strategic revision. The decision is persisted as a
    ``detector_runs`` document with ``detector_name = "daily_review_gate"``
    (assembled as a plain mapping because the ``DetectorRun`` model types
    ``detector_name`` to the seven signal types).
    """
    detector_run_id = new_id("detector")
    gate: dict[str, Any] = {}
    observed: float | None = None
    threshold: float | None = None
    estimated_impact: float | None = None

    if goal is None or goal.status is not GoalStatus.ACTIVE:
        triggered = False
        reason_code = "GOAL_NOT_AFFECTED"
        gate["reason"] = "no active goal"
    else:
        start = as_utc(goal.horizon.start_at)
        end = as_utc(goal.horizon.end_at)
        assert start is not None and end is not None
        elapsed_days = max((now - start).total_seconds() / 86_400.0, 0.0)
        horizon_days = (end - start).total_seconds() / 86_400.0
        remaining_days = max(horizon_days - elapsed_days, 0.0)
        realized_revenue = realized_net_revenue(source, start, now)
        baseline_daily_revenue = snapshot.projected_weekly_revenue / 7.0
        target_pace = round(baseline_daily_revenue * min(elapsed_days, horizon_days), 2)
        underperforming = (
            elapsed_days >= 1.0 and realized_revenue < target_pace * (1.0 - PACE_TOLERANCE)
        )
        # Goal-scoped marketing spend, never the store's lifetime figure: the
        # cap the merchant set is "this week" (margvia_domain.marketing_ledger).
        # Without the raw goal document there is no frozen baseline to subtract,
        # and the helper falls back to the lifetime total.
        remaining_budget = round(
            goal.hard_constraints.maximum_marketing_spend
            - goal_marketing_spend(goal_doc, source.campaigns),
            2,
        )
        revision_incident_ids = sorted(
            str(doc.get("incident_id"))
            for doc in incident_docs
            if doc.get("status") in REVISION_STATUSES
        )
        opportunities = eligible_opportunities(snapshot, goal, config, affinity_pairs)

        observed = realized_revenue
        threshold = target_pace
        estimated_impact = round(max(target_pace - realized_revenue, 0.0), 2)
        gate = {
            "elapsed_days": round(elapsed_days, 4),
            "remaining_days": round(remaining_days, 4),
            "realized_revenue": realized_revenue,
            "baseline_daily_revenue": round(baseline_daily_revenue, 2),
            "target_pace": target_pace,
            "pace_tolerance": PACE_TOLERANCE,
            "underperforming": underperforming,
            "remaining_budget": remaining_budget,
            "revision_incident_ids": revision_incident_ids,
            "opportunities": opportunities,
            "open_incident_count": len(
                [doc for doc in incident_docs if doc.get("status") not in ("RESOLVED", "FAILED")]
            ),
        }

        if remaining_days <= 0:
            triggered = False
            reason_code = "GOAL_NOT_AFFECTED"
            gate["reason"] = "goal horizon ended"
        elif underperforming or opportunities or revision_incident_ids:
            triggered = True
            reason_code = "THRESHOLD_EXCEEDED"
        else:
            triggered = False
            reason_code = "BELOW_THRESHOLD"

    doc: dict[str, Any] = {
        "detector_run_id": detector_run_id,
        "detector_name": GATE_DETECTOR_NAME,
        "store_id": event.store_id,
        "goal_id": goal.goal_id if goal is not None else None,
        "correlation_id": event.correlation_id,
        "root_trigger_id": event.root_trigger_id,
        "causation_ref": {"artifact_type": "event", "artifact_id": event.event_id},
        "input_event_ids": [event.event_id],
        "input_state_version": snapshot.state_version,
        "observed_value": observed,
        "threshold_value": threshold,
        "estimated_impact": estimated_impact,
        "eligible_actions_count": len(goal.allowed_actions) if goal is not None else 0,
        "cooldown_status": "CLEAR",
        "decision": "TRIGGERED" if triggered else "SUPPRESSED",
        "reason_code": reason_code,
        "evaluated_at": now.isoformat(),
        "gate": gate,
        "schema_version": 1,
    }
    return GateDecision(
        triggered=triggered, reason_code=reason_code, detector_run_id=detector_run_id, doc=doc
    )
