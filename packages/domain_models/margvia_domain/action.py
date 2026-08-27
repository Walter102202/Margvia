"""Immutable action-ledger record (PRD section 18 "Action ledger")."""

from datetime import datetime
from typing import Any

from pydantic import Field

from ._base import CausationRef, DomainModel
from .enums import ExecutionStatus, ToolName, VerificationOutcome


class ActionRecord(DomainModel):
    """One executed (or attempted) atomic action, persisted immutably.

    Field coverage follows the PRD section 18 ledger bullet list: action/plan IDs;
    goal, incident and workflow-run IDs; correlation and root-trigger IDs; actor and
    model version; tool name and validated parameters; before/after state; expected
    commercial effect; constraint evaluation; idempotency key; execution timestamps;
    rollback payload; generated event IDs; verification status and observed result;
    and the technical trace reference when available.
    """

    action_id: str
    plan_id: str
    goal_id: str
    goal_version: int = Field(default=1, ge=1)
    incident_id: str
    workflow_run_id: str
    signal_id: str | None = None
    correlation_id: str
    root_trigger_id: str
    causation_ref: CausationRef | None = None
    actor: str = "agent"
    model_version: str | None = None
    tool: ToolName
    parameters: dict[str, Any] = Field(default_factory=dict)
    before_state: dict[str, Any] = Field(default_factory=dict)
    after_state: dict[str, Any] = Field(default_factory=dict)
    expected_effect: dict[str, Any] = Field(default_factory=dict)
    constraint_evaluation: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str
    status: ExecutionStatus = "SUCCESS"
    error_code: str | None = None
    resource_version: int | None = None
    latency_ms: int | None = Field(default=None, ge=0)
    started_at: datetime
    completed_at: datetime | None = None
    rollback_payload: dict[str, Any] = Field(default_factory=dict)
    generated_event_ids: list[str] = Field(default_factory=list)
    verification_status: VerificationOutcome | None = None
    observed_result: dict[str, Any] = Field(default_factory=dict)
    tool_call_id: str | None = None
    trace_id: str | None = None
    span_id: str | None = None
    store_id: str = "demo_store"
    schema_version: int = 1
