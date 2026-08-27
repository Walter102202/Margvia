"""Incident lifecycle with the PRD section 18 state machine.

Legal edges (PRD 18, transcribed literally)::

    OPEN         -> PLANNING
    PLANNING     -> POLICY_BLOCKED | EXECUTING
    EXECUTING    -> MONITORING
    MONITORING   -> RESOLVED | REPLANNING | ROLLING_BACK | FAILED
    REPLANNING   -> EXECUTING | POLICY_BLOCKED | FAILED
    ROLLING_BACK -> ROLLED_BACK | FAILED

Three documented extensions:

- ``ROLLED_BACK -> REPLANNING`` supports the PRD 9.5 ``HARMFUL`` verification
  outcome ("roll back immediately and replan"), which is unreachable with the
  section 18 edges alone.
- ``PLANNING -> FAILED`` supports the PRD 15.3 ``FAILED_SCHEMA`` outcome:
  invalid model output after the single repair retry executes zero tools, so
  the incident must close terminally instead of staying live in ``PLANNING``
  forever (the run that would have advanced it is over).
- ``PLANNING | REPLANNING -> NO_ACTION`` carries the explicit ``NO_ACTION``
  outcome the PRD mandates as a first-class result of every run (§9.2 step 9,
  §15.2, §16.4, §24.6) but for which its section 18 state machine offers no
  status. Folding it into ``POLICY_BLOCKED`` would tell the merchant their
  policy forbade every option when in fact permitted options existed and the
  agent judged none worth taking — opposite levers (loosen the constraint vs.
  accept or override a judgement), so they cannot share a status.

``POLICY_BLOCKED``, ``NO_ACTION``, ``RESOLVED``, ``FAILED`` and
``CLOSED_BY_MERCHANT`` are terminal for autonomous runs.  A separate merchant
transition table permits explicit reopen or acceptance without weakening the
automatic state machine.
"""

from datetime import datetime
from typing import Any, Final

from pydantic import Field

from ._base import CausationRef, DomainModel
from .enums import IncidentPriority, IncidentStatus, Severity, SignalType

#: Maximum replans per incident (PRD section 8 locked decision).
MAX_REPLANS: Final[int] = 2

LEGAL_TRANSITIONS: Final[dict[IncidentStatus, frozenset[IncidentStatus]]] = {
    IncidentStatus.OPEN: frozenset({IncidentStatus.PLANNING}),
    # PLANNING -> FAILED is the documented extension for FAILED_SCHEMA runs
    # (PRD 15.3): the run is over with zero tools executed, so the incident
    # closes terminally instead of staying live in PLANNING.
    IncidentStatus.PLANNING: frozenset(
        {
            IncidentStatus.POLICY_BLOCKED,
            IncidentStatus.NO_ACTION,
            IncidentStatus.EXECUTING,
            IncidentStatus.FAILED,
        }
    ),
    IncidentStatus.POLICY_BLOCKED: frozenset(),
    IncidentStatus.NO_ACTION: frozenset(),
    IncidentStatus.EXECUTING: frozenset({IncidentStatus.MONITORING}),
    IncidentStatus.MONITORING: frozenset(
        {
            IncidentStatus.RESOLVED,
            IncidentStatus.REPLANNING,
            IncidentStatus.ROLLING_BACK,
            IncidentStatus.FAILED,
        }
    ),
    IncidentStatus.RESOLVED: frozenset(),
    IncidentStatus.REPLANNING: frozenset(
        {
            IncidentStatus.EXECUTING,
            IncidentStatus.POLICY_BLOCKED,
            IncidentStatus.NO_ACTION,
            IncidentStatus.FAILED,
        }
    ),
    IncidentStatus.ROLLING_BACK: frozenset(
        {IncidentStatus.ROLLED_BACK, IncidentStatus.FAILED}
    ),
    # Documented extension for the PRD 9.5 HARMFUL outcome (rollback then replan).
    IncidentStatus.ROLLED_BACK: frozenset({IncidentStatus.REPLANNING}),
    IncidentStatus.FAILED: frozenset(),
    IncidentStatus.CLOSED_BY_MERCHANT: frozenset(),
}

MERCHANT_TRANSITIONS: Final[dict[IncidentStatus, frozenset[IncidentStatus]]] = {
    IncidentStatus.POLICY_BLOCKED: frozenset(
        {
            IncidentStatus.PLANNING,
            IncidentStatus.REPLANNING,
            IncidentStatus.CLOSED_BY_MERCHANT,
        }
    ),
    IncidentStatus.NO_ACTION: frozenset(
        {
            IncidentStatus.PLANNING,
            IncidentStatus.REPLANNING,
            IncidentStatus.CLOSED_BY_MERCHANT,
        }
    ),
    IncidentStatus.FAILED: frozenset(
        {
            IncidentStatus.PLANNING,
            IncidentStatus.REPLANNING,
            IncidentStatus.CLOSED_BY_MERCHANT,
        }
    ),
}


class IllegalTransitionError(ValueError):
    """Raised when an incident transition violates the PRD section 18 state machine."""


class ReplanLimitExceededError(IllegalTransitionError):
    """Raised when an incident would exceed the maximum of two replans (PRD section 8)."""


class Incident(DomainModel):
    """Material business issue or opportunity being handled (PRD sections 13.4, 18, 24.4)."""

    incident_id: str
    store_id: str
    goal_id: str | None = None
    goal_version: int = Field(default=1, ge=1)
    signal_id: str | None = None
    signal_type: SignalType
    severity: Severity
    status: IncidentStatus = IncidentStatus.OPEN
    priority: IncidentPriority
    deduplication_key: str
    entity_ids: list[str] = Field(default_factory=list)
    locked_entity_ids: list[str] = Field(default_factory=list)
    replan_count: int = Field(default=0, ge=0, le=MAX_REPLANS)
    workflow_run_ids: list[str] = Field(default_factory=list)
    active_instruction_id: str | None = None
    correlation_id: str
    root_trigger_id: str
    causation_ref: CausationRef | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)
    opened_at: datetime
    resolved_at: datetime | None = None
    merchant_disposition: str | None = None
    #: Outbound decision notices (design extension, Telegram channel): one
    #: ``{channel, status, external_ref, kind, at[, error]}`` per attempt, so
    #: the trace can show that — and whether — a decision left the product.
    notifications: list[dict[str, Any]] = Field(default_factory=list)
    schema_version: int = 1

    def transition(self, to: IncidentStatus | str) -> IncidentStatus:
        """Move the incident to ``to``, enforcing the PRD 18 edges and the replan cap.

        Entering ``REPLANNING`` increments ``replan_count`` and raises
        :class:`ReplanLimitExceededError` once the incident has already been
        replanned :data:`MAX_REPLANS` times.

        Raises:
            IllegalTransitionError: if the move is not a legal PRD 18 edge.
        """
        try:
            target = IncidentStatus(to)
        except ValueError as exc:
            raise IllegalTransitionError(f"Unknown incident status {to!r}.") from exc

        if target not in LEGAL_TRANSITIONS[self.status]:
            raise IllegalTransitionError(
                f"Illegal incident transition {self.status.value} -> {target.value}."
            )
        if target is IncidentStatus.REPLANNING:
            if self.replan_count >= MAX_REPLANS:
                raise ReplanLimitExceededError(
                    f"Incident {self.incident_id} already replanned "
                    f"{self.replan_count} times (max {MAX_REPLANS})."
                )
            self.replan_count += 1
        self.status = target
        return target

    def transition_merchant(self, to: IncidentStatus | str) -> IncidentStatus:
        """Apply an explicit merchant transition without changing autonomous edges."""
        try:
            target = IncidentStatus(to)
        except ValueError as exc:
            raise IllegalTransitionError(f"Unknown incident status {to!r}.") from exc

        if target not in MERCHANT_TRANSITIONS.get(self.status, frozenset()):
            raise IllegalTransitionError(
                f"Illegal merchant incident transition {self.status.value} -> {target.value}."
            )
        if target is IncidentStatus.REPLANNING:
            if self.replan_count >= MAX_REPLANS:
                raise ReplanLimitExceededError(
                    f"Incident {self.incident_id} already replanned "
                    f"{self.replan_count} times (max {MAX_REPLANS})."
                )
            self.replan_count += 1
        self.status = target
        return target

    @property
    def is_terminal(self) -> bool:
        """True when the incident has no legal outgoing transition."""
        return not LEGAL_TRANSITIONS[self.status]
