"""Verification runs and outcome-to-decision mapping (PRD sections 9.5 and 24.4)."""

from datetime import datetime
from typing import Final

from pydantic import Field

from ._base import CausationRef, DomainModel
from .enums import ExpectedDirection, NextDecision, VerificationOutcome, WindowType

#: Deterministic outcome -> next-decision mapping (PRD section 9.5).
OUTCOME_NEXT_DECISION: Final[dict[VerificationOutcome, NextDecision]] = {
    VerificationOutcome.SUCCESS: "RESOLVE",
    VerificationOutcome.UNDERPERFORMING: "REPLAN",
    VerificationOutcome.HARMFUL: "ROLLBACK_AND_REPLAN",
    VerificationOutcome.INCONCLUSIVE: "EXTEND_WINDOW",
    VerificationOutcome.POLICY_BREACH: "ROLLBACK_AND_MARK_CRITICAL",
}


def default_next_decision(outcome: VerificationOutcome) -> NextDecision:
    """Return the PRD 9.5 next decision for a verification outcome."""
    return OUTCOME_NEXT_DECISION[outcome]


class VerificationRun(DomainModel):
    """Deferred deterministic verification of an executed plan (PRD 9.5, 24.4).

    Required audit content per PRD 24.4: metric, baseline, observation, outcome,
    next decision and the linked prior action. Linkage identifiers follow PRD 9.5:
    ``goal_id``, ``incident_id``, ``action_id``, ``verification_run_id``,
    ``correlation_id``, ``root_trigger_id`` plus an OpenTelemetry reference when
    available. A verification may extend its window once (``INCONCLUSIVE``).
    """

    verification_run_id: str
    store_id: str = "demo_store"
    goal_id: str
    incident_id: str
    plan_id: str | None = None
    action_id: str | None = None
    workflow_run_id: str | None = None
    correlation_id: str
    root_trigger_id: str
    causation_ref: CausationRef | None = None
    primary_metric: str
    expected_direction: ExpectedDirection
    success_threshold: float | None = None
    baseline_value: float | None = None
    observed_value: float | None = None
    window_type: WindowType = "hours"
    window_value: float = Field(default=6.0, gt=0)
    scheduled_for: datetime | None = None
    evaluated_at: datetime | None = None
    outcome: VerificationOutcome | None = None
    next_decision: NextDecision | None = None
    extension_count: int = Field(default=0, ge=0, le=1)
    trace_id: str | None = None
    span_id: str | None = None
    schema_version: int = 1
