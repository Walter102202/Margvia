"""Materiality gate and final decision matrix (PRD sections 13.2-13.4).

A detector emits a business signal only when (PRD 13.2, evaluated in this order)::

    affects_active_goal = true
    AND estimated_impact >= max($100, 2% of projected weekly revenue)
    AND eligible_actions_count > 0
    AND no_equivalent_open_incident
    AND cooldown_not_active_or_severity_increased

Decision/reason mapping (all eight PRD 13.3 reason codes are reachable):

==============================  ============================  =======================
Situation                       Decision                      Reason code
==============================  ============================  =======================
Trigger condition not met       ``NO_MATERIAL_CHANGE``        ``BELOW_THRESHOLD``
No active goal                  ``SUPPRESSED``                ``GOAL_NOT_AFFECTED``
Impact below the gate           ``SUPPRESSED``                ``BELOW_MATERIALITY``
No eligible action remains      ``SUPPRESSED``                ``NO_ELIGIBLE_ACTION``
Open incident, severity up      ``UPDATED_EXISTING_INCIDENT`` ``THRESHOLD_EXCEEDED``
Open incident + cooldown        ``SUPPRESSED``                ``SEVERITY_NOT_INCREASED``
Open incident, cooldown clear   ``SUPPRESSED``                ``DUPLICATE_INCIDENT``
Cooldown only (no incident)     ``SUPPRESSED``                ``COOLDOWN_ACTIVE``
All gates pass                  ``TRIGGERED``                 ``THRESHOLD_EXCEEDED``
==============================  ============================  =======================

A severity increase over the equivalent open incident bypasses an active cooldown
(``cooldown_status = BYPASSED``, PRD 13.4) and updates that incident's evidence via
an ``UPDATED_EXISTING_INCIDENT`` signal carrying the existing ``incident_id``.
"""

from __future__ import annotations

from margvia_domain import (
    BusinessSignal,
    CausationRef,
    CooldownStatus,
    DetectorDecision,
    DetectorRun,
    GoalRelevance,
    GoalStatus,
    Incident,
    goal_relevance_wording,
    new_id,
)

from margvia_detectors.base import Detection, Detector, DetectorContext, DetectorOutcome
from margvia_detectors.cooldown import cooldown_until, is_cooldown_active

__all__ = [
    "find_equivalent_open_incident",
    "materiality_score",
    "materiality_threshold",
    "resolve_outcome",
]


def _goal_relevance(
    signal_type: str,
    detection: Detection,
    goal_impact: dict,
    *,
    action_authorized: bool,
) -> GoalRelevance:
    relationship, objective_or_constraint, explanation = goal_relevance_wording(signal_type)
    return GoalRelevance(
        relationship=relationship,
        objective_or_constraint=objective_or_constraint,
        explanation=explanation,
        estimated_goal_impact=detection.estimated_impact,
        impact_calculation=dict(goal_impact),
        action_authorized=action_authorized,
    )


def materiality_threshold(ctx: DetectorContext) -> float:
    """PRD 13.2: ``max($100, 2% of projected weekly revenue)`` (both configurable)."""
    materiality = ctx.config.materiality
    return max(
        materiality.min_impact_usd,
        materiality.projected_weekly_revenue_fraction * ctx.snapshot.projected_weekly_revenue,
    )


def materiality_score(estimated_impact: float | None, threshold: float) -> float:
    """Normalized materiality in [0, 1): ``impact / (impact + threshold)``.

    Deterministic and monotonic in the impact; an impact equal to the gate
    threshold scores 0.5, larger impacts approach 1.0 (mirrors the PRD 13.1
    example where a well-past-threshold signal scores 0.86).
    """
    if estimated_impact is None or estimated_impact <= 0:
        return 0.0
    return round(estimated_impact / (estimated_impact + threshold), 4)


def find_equivalent_open_incident(
    open_incidents: list[Incident], deduplication_key: str
) -> Incident | None:
    """First non-terminal incident sharing the deduplication key (one open per key, PRD 13.4)."""
    for incident in open_incidents:
        if incident.deduplication_key == deduplication_key and not incident.is_terminal:
            return incident
    return None


def resolve_outcome(
    detector: Detector, ctx: DetectorContext, detection: Detection
) -> DetectorOutcome:
    """Apply the PRD 13.2 gate to a raw detection and build the persisted artifacts."""
    deduplication_key = f"{detector.signal_type}:{detection.entity_id}"
    goal = ctx.goal
    goal_active = goal is not None and goal.status is GoalStatus.ACTIVE

    if goal_active:
        allowed = set(goal.allowed_actions)
        eligible = [action for action in detection.eligible_actions if action in allowed]
    else:
        eligible = list(detection.eligible_actions)

    gate_threshold = materiality_threshold(ctx)
    cooldown_active = is_cooldown_active(ctx.cooldowns, deduplication_key, ctx.now)
    ambient_cooldown = CooldownStatus.ACTIVE if cooldown_active else CooldownStatus.CLEAR
    incident = find_equivalent_open_incident(ctx.open_incidents, deduplication_key)

    def build_run(
        decision: DetectorDecision, reason_code: str, cooldown_status: CooldownStatus
    ) -> DetectorRun:
        return DetectorRun(
            detector_run_id=new_id("detector"),
            detector_name=detector.signal_type,  # type: ignore[arg-type]
            store_id=ctx.store_id,
            goal_id=goal.goal_id if goal is not None else None,
            goal_version=goal.version if goal is not None else 1,
            correlation_id=ctx.correlation_id,
            root_trigger_id=ctx.root_trigger_id,
            causation_ref=(
                CausationRef(artifact_type="event", artifact_id=ctx.input_event_ids[0])
                if ctx.input_event_ids
                else None
            ),
            input_event_ids=list(ctx.input_event_ids),
            input_state_version=ctx.state_version,
            observed_value=detection.observed_value,
            threshold_value=detection.threshold_value,
            estimated_impact=detection.estimated_impact,
            eligible_actions_count=len(eligible),
            cooldown_status=cooldown_status,
            decision=decision,
            reason_code=reason_code,  # type: ignore[arg-type]
            evaluated_at=ctx.now,
        )

    def suppressed(reason_code: str, cooldown_status: CooldownStatus) -> DetectorOutcome:
        return DetectorOutcome(
            detector_run=build_run(DetectorDecision.SUPPRESSED, reason_code, cooldown_status),
            signal=None,
        )

    def emit(
        decision: DetectorDecision, cooldown_status: CooldownStatus, incident_id: str | None
    ) -> DetectorOutcome:
        run = build_run(decision, "THRESHOLD_EXCEEDED", cooldown_status)
        impact = detection.estimated_impact or 0.0
        goal_impact = detection.goal_impact or {
            "estimated_revenue_at_risk": round(impact, 2),
            "constraint_at_risk": False,
        }
        assert goal is not None  # gate order guarantees an active goal on emission
        relevance = _goal_relevance(
            str(detector.signal_type),
            detection,
            goal_impact,
            action_authorized=bool(eligible),
        )
        signal = BusinessSignal(
            signal_id=new_id("sig"),
            store_id=ctx.store_id,
            goal_id=goal.goal_id,
            goal_version=goal.version,
            type=detector.signal_type,  # type: ignore[arg-type]
            severity=detection.severity,
            entity_ids=list(detection.entity_ids),
            detected_at=ctx.now,
            detector_run_id=run.detector_run_id,
            correlation_id=ctx.correlation_id,
            root_trigger_id=ctx.root_trigger_id,
            causation_ref=CausationRef(
                artifact_type="detector_run", artifact_id=run.detector_run_id
            ),
            input_state_version=ctx.state_version,
            evidence=dict(detection.evidence),
            goal_impact=goal_impact,
            goal_relevance=relevance,
            eligible_actions=list(eligible),  # type: ignore[arg-type]
            materiality_score=materiality_score(detection.estimated_impact, gate_threshold),
            deduplication_key=deduplication_key,
            cooldown_until=cooldown_until(ctx.now, detector.signal_type, ctx.config.cooldown),
            verification_policy=detection.verification_window,
            incident_id=incident_id,
        )
        return DetectorOutcome(detector_run=run, signal=signal)

    # Detector-declared short-circuit (e.g. margin floor without a goal contract).
    if detection.not_applicable_reason is not None:
        return suppressed(detection.not_applicable_reason, ambient_cooldown)

    if not detection.triggered:
        return DetectorOutcome(
            detector_run=build_run(
                DetectorDecision.NO_MATERIAL_CHANGE, "BELOW_THRESHOLD", ambient_cooldown
            ),
            signal=None,
        )

    # PRD 13.2 gate, in order.
    if not goal_active:
        return suppressed("GOAL_NOT_AFFECTED", ambient_cooldown)
    if detection.estimated_impact is None or detection.estimated_impact < gate_threshold:
        return suppressed("BELOW_MATERIALITY", ambient_cooldown)
    if not eligible:
        return suppressed("NO_ELIGIBLE_ACTION", ambient_cooldown)

    if incident is not None:
        if detection.severity.rank > incident.severity.rank:
            bypassed = CooldownStatus.BYPASSED if cooldown_active else CooldownStatus.CLEAR
            return emit(
                DetectorDecision.UPDATED_EXISTING_INCIDENT, bypassed, incident.incident_id
            )
        if cooldown_active:
            return suppressed("SEVERITY_NOT_INCREASED", CooldownStatus.ACTIVE)
        return suppressed("DUPLICATE_INCIDENT", CooldownStatus.CLEAR)

    if cooldown_active:
        return suppressed("COOLDOWN_ACTIVE", CooldownStatus.ACTIVE)

    return emit(DetectorDecision.TRIGGERED, CooldownStatus.CLEAR, None)
