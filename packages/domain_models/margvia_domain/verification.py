"""Verification runs and outcome-to-decision mapping (PRD sections 9.5 and 24.4)."""

from datetime import datetime
from typing import Final, Literal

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


#: ``outcome`` is the PRD 9.5 verification of an executed plan; ``post_rollback``
#: is the read taken after a HARMFUL rollback to attribute the harm (the rollback
#: is the "off" switch of a natural experiment). Documents written before the
#: field existed carry no ``kind`` and are outcome verifications.
VerificationKind = Literal["outcome", "post_rollback"]

#: Post-rollback attribution of a HARMFUL verdict. ``action``: the metric came
#: back to its pre-change baseline once the change was undone, so the change
#: was the cause. ``environment``: it stayed down, so the decline came from
#: elsewhere and the change is not to blame. ``pending``: the read has not
#: landed (or could not observe the metric) — the memory treats it as a bar.
RollbackAttribution = Literal["pending", "action", "environment"]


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
    planned_goal_version: int = Field(default=1, ge=1)
    evaluated_goal_version: int = Field(default=1, ge=1)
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
    #: What code actually scheduled, in business seconds. The two window fields
    #: above record the observation window the PLAN asked for; this one records
    #: the window the goal horizon left available, which is never longer
    #: (PRD 9.5 requires "an appropriate observation window" but bounds it only
    #: from below, so a plan may ask to be measured after its own deadline).
    effective_window_seconds: float | None = None
    #: True when the two differ, so the merchant-facing story can say so
    #: without re-deriving the window arithmetic in another service.
    window_shortened: bool = False
    scheduled_for: datetime | None = None
    evaluated_at: datetime | None = None
    outcome: VerificationOutcome | None = None
    next_decision: NextDecision | None = None
    extension_count: int = Field(default=0, ge=0, le=1)
    trace_id: str | None = None
    span_id: str | None = None
    #: ``outcome`` (default, also for documents written before the field
    #: existed) or ``post_rollback``. A post-rollback read never carries an
    #: ``outcome`` / ``next_decision``: the PRD 9.5 vocabulary is for outcome
    #: verifications, and the read never rolls back, replans or transitions.
    kind: VerificationKind = "outcome"
    #: post_rollback only: the outcome verification whose HARMFUL verdict
    #: triggered the rollback this read measures (its ``baseline_value`` is
    #: copied, never re-read: the experiment compares against the value from
    #: BEFORE the change).
    source_verification_id: str | None = None
    #: post_rollback only: the ``rollback_action`` ledger row that threw the
    #: "off" switch (the first executed when a multi-step plan was reversed).
    rollback_action_id: str | None = None
    #: post_rollback only; ``pending`` from creation until the read lands.
    attribution: RollbackAttribution | None = None
    schema_version: int = 1
