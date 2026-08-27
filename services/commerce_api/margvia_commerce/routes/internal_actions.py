"""Internal tool-execution endpoints (PRD section 21 "Internal"; WF3 addendum item 2).

All routes require the ``X-Margvia-Internal`` token; gcp mode additionally
accepts OIDC service-to-service identity (``margvia_platform.security`` is the
single shared predicate). These endpoints are how the agent runtime mutates
commerce state: exclusively through the typed ToolGateway.
"""

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from margvia_domain.plan import CandidatePlan
from margvia_platform.ports import Platform
from margvia_tools.executor import (
    PlanExecutionContext,
    ToolCallRequest,
    ToolGateway,
)
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..deps import get_gateway, get_platform
from ..security import require_internal

router = APIRouter(
    prefix="/internal", tags=["internal"], dependencies=[Depends(require_internal)]
)

Gateway = Annotated[ToolGateway, Depends(get_gateway)]


class ToolCallRequestIn(BaseModel):
    """Wire shape of :class:`margvia_tools.ToolCallRequest` (PRD section 17 fields)."""

    model_config = ConfigDict(extra="forbid")

    tool: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    action_id: str
    plan_id: str
    goal_id: str
    incident_id: str
    signal_id: str | None = None
    workflow_run_id: str
    tool_call_id: str
    correlation_id: str
    root_trigger_id: str
    idempotency_key: str
    expected_resource_version: int | None = None
    goal_version: int = Field(default=1, ge=1)


class PlanContextIn(BaseModel):
    """Wire shape of :class:`margvia_tools.PlanExecutionContext`."""

    model_config = ConfigDict(extra="forbid")

    goal_id: str
    goal_version: int = Field(default=1, ge=1)
    workflow_run_id: str
    correlation_id: str
    root_trigger_id: str
    signal_id: str | None = None
    actor: str = "agent"
    model_version: str | None = None
    expected_effect: dict[str, Any] = Field(default_factory=dict)


class PlanExecuteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: dict[str, Any]
    context: PlanContextIn


class RollbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_id: str = Field(min_length=1)
    requested_by: str = Field(min_length=1)
    #: Run that requested the rollback; the compensating ledger row is filed under
    #: it so the requester's tool-call count matches the ledger (PRD 27). Optional
    #: and additive: omitting it keeps the original action's run id.
    workflow_run_id: str | None = Field(default=None, min_length=1)


# NOTE: declared before "/actions/{tool_name}" so "rollback" is not captured
# as a tool name (FastAPI matches routes in declaration order).
@router.post("/actions/rollback")
async def internal_rollback(body: RollbackIn, gateway: Gateway) -> dict:
    result = await gateway.rollback_action(
        body.action_id,
        requested_by=body.requested_by,
        workflow_run_id=body.workflow_run_id,
    )
    return asdict(result)


@router.post("/actions/{tool_name}")
async def internal_execute_tool(
    tool_name: str, body: ToolCallRequestIn, gateway: Gateway
) -> dict:
    if body.tool != tool_name:
        raise HTTPException(
            status_code=400,
            detail=f"path tool {tool_name!r} does not match body tool {body.tool!r}",
        )
    request = ToolCallRequest(**body.model_dump())
    result = await gateway.execute(request)
    return asdict(result)


@router.post("/plans/execute")
async def internal_execute_plan(
    body: PlanExecuteIn,
    gateway: Gateway,
    platform: Annotated[Platform, Depends(get_platform)],
) -> dict:
    goal = await platform.store.get("goals", body.context.goal_id)
    if goal is None or goal.get("store_id") != platform.settings.store_id:
        raise HTTPException(status_code=404, detail={"code": "GOAL_NOT_FOUND"})
    current_goal_version = int(goal.get("version", 1))
    plan_goal_version = int(body.plan.get("goal_version", body.context.goal_version))
    if (
        body.context.goal_version != current_goal_version
        or plan_goal_version != current_goal_version
    ):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STALE_GOAL_VERSION",
                "planned_goal_version": body.context.goal_version,
                "current_goal_version": current_goal_version,
            },
        )
    try:
        plan = CandidatePlan.model_validate(body.plan)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=exc.errors(include_url=False, include_context=False, include_input=False),
        ) from exc
    context = PlanExecutionContext(**body.context.model_dump())
    result = await gateway.execute_plan(plan, context)
    return asdict(result)
