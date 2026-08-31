"""Typed, JSON-safe payloads passed between native ADK workflow nodes."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, TypeAdapter

from ..context import RunContext

_RUN_CONTEXT_ADAPTER = TypeAdapter(RunContext)


class RunContextSnapshot(BaseModel):
    """Serializable form of the single context view loaded for a decision."""

    payload: dict[str, Any]


class DecisionFrame(BaseModel):
    """Accumulated state for one bounded decision workflow invocation."""

    workflow_run_id: str
    trigger: dict[str, Any]
    run_context: RunContextSnapshot | None = None
    diagnosis: dict[str, Any] | None = None
    candidate_plans: list[dict[str, Any]] = Field(default_factory=list)
    simulations_by_plan: dict[str, dict[str, Any]] = Field(default_factory=dict)
    policies_by_plan: dict[str, dict[str, Any]] = Field(default_factory=dict)
    risk_audit: dict[str, Any] | None = None
    audit_blocked_plan_ids: list[str] = Field(default_factory=list)
    ranking: dict[str, Any] | None = None
    selected_plan_id: str | None = None
    execution: dict[str, Any] | None = None
    verification: dict[str, Any] | None = None
    terminal_status: str | None = None
    failure_detail: str | None = None


class WorkflowOutcome(BaseModel):
    """Terminal result consumed by the outer run coordinator."""

    status: str
    selected_plan_id: str | None = None


def dump_run_context(context: RunContext) -> RunContextSnapshot:
    """Serialize the exact context snapshot without dropping typed fields."""

    payload = _RUN_CONTEXT_ADAPTER.dump_python(context, mode="json")
    assert isinstance(payload, dict)
    return RunContextSnapshot(payload=payload)


def load_run_context_snapshot(snapshot: RunContextSnapshot) -> RunContext:
    """Reconstruct the typed context used by deterministic business helpers."""

    return _RUN_CONTEXT_ADAPTER.validate_python(snapshot.payload)
