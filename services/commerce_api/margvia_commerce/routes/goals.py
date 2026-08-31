"""Merchant goal endpoints (PRD section 21): compile, CRUD/lifecycle, current, costs, summary."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from margvia_platform.ports import Platform
from pydantic import BaseModel, ConfigDict, Field

from ..deps import get_goal_service, get_platform
from ..domain.dashboard_service import aggregate_goal_costs
from ..domain.goal_service import (
    GoalNotFoundError,
    GoalService,
    GoalStateError,
    GoalValidationFailure,
)
from ..domain.goal_summary_service import materialize_goal_summary
from ..domain.marketing_ledger_service import build_goal_marketing_ledger
from ..domain.morning_brief_service import get_goal_brief, list_goal_briefs
from ..security import require_operator

router = APIRouter(prefix="/v1/goals", tags=["goals"])


class CompileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_text: str = Field(min_length=1, max_length=2_000)
    guided: bool = False
    messages: list["CompileMessage"] = Field(default_factory=list, max_length=20)
    draft: dict[str, Any] | None = None
    edited_fields: list[str] = Field(default_factory=list, max_length=16)


class CompileMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1_000)


def _raise_for(exc: Exception) -> None:
    if isinstance(exc, GoalNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, GoalValidationFailure):
        raise HTTPException(
            status_code=422,
            detail=[error.model_dump(mode="json") for error in exc.errors],
        ) from exc
    if isinstance(exc, GoalStateError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise exc


@router.post("/compile", dependencies=[Depends(require_operator)])
async def compile_goal(
    body: CompileIn, service: Annotated[GoalService, Depends(get_goal_service)]
) -> JSONResponse:
    request = body.model_dump(mode="json", exclude_defaults=True, exclude_none=True)
    status_code, payload = await service.compile(request)
    return JSONResponse(status_code=status_code, content=payload)


@router.post("", status_code=201, dependencies=[Depends(require_operator)])
async def create_goal(
    contract: dict[str, Any],
    service: Annotated[GoalService, Depends(get_goal_service)],
) -> dict:
    try:
        return await service.create(contract)
    except Exception as exc:  # noqa: BLE001 - mapped to HTTP below
        _raise_for(exc)
        raise  # unreachable


@router.post("/{goal_id}/activate", dependencies=[Depends(require_operator)])
async def activate_goal(
    goal_id: str, service: Annotated[GoalService, Depends(get_goal_service)]
) -> dict:
    try:
        return await service.activate(goal_id)
    except Exception as exc:  # noqa: BLE001
        _raise_for(exc)
        raise


@router.post("/{goal_id}/pause", dependencies=[Depends(require_operator)])
async def pause_goal(
    goal_id: str, service: Annotated[GoalService, Depends(get_goal_service)]
) -> dict:
    try:
        return await service.pause(goal_id)
    except Exception as exc:  # noqa: BLE001
        _raise_for(exc)
        raise


@router.post("/{goal_id}/resume", dependencies=[Depends(require_operator)])
async def resume_goal(
    goal_id: str, service: Annotated[GoalService, Depends(get_goal_service)]
) -> dict:
    try:
        return await service.resume(goal_id)
    except Exception as exc:  # noqa: BLE001
        _raise_for(exc)
        raise


@router.post("/{goal_id}/cancel", dependencies=[Depends(require_operator)])
async def cancel_goal(
    goal_id: str, service: Annotated[GoalService, Depends(get_goal_service)]
) -> dict:
    try:
        return await service.cancel(goal_id)
    except Exception as exc:  # noqa: BLE001
        _raise_for(exc)
        raise


@router.get("/current")
async def current_goal(
    service: Annotated[GoalService, Depends(get_goal_service)],
) -> dict:
    goal = await service.current()
    if goal is None:
        raise HTTPException(status_code=404, detail="no active goal")
    return goal


@router.get("/{goal_id}/costs")
async def goal_costs(
    goal_id: str, platform: Annotated[Platform, Depends(get_platform)]
) -> dict:
    goal = await platform.store.get("goals", goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail=f"goal {goal_id!r} does not exist")
    return await aggregate_goal_costs(platform.store, goal_id)


@router.get("/{goal_id}/summary")
async def goal_summary(
    goal_id: str, platform: Annotated[Platform, Depends(get_platform)]
) -> dict:
    """End-of-horizon summary (PRD 9.6), computed on demand and persisted.

    ``partial`` is true until business time reaches the horizon end, so the
    Scenario Lab can show "day k of 7" from the same projection.
    """
    summary = await materialize_goal_summary(platform, goal_id)
    if summary is None:
        raise HTTPException(status_code=404, detail=f"goal {goal_id!r} does not exist")
    return summary


@router.get("/{goal_id}/marketing-ledger")
async def goal_marketing_ledger(
    goal_id: str, platform: Annotated[Platform, Depends(get_platform)]
) -> dict:
    """Where the goal's marketing budget went, campaign by campaign.

    The audit surface behind the Console's budget card: goal-scoped spend
    (since activation, per campaign) attributed to the decision that caused it
    — kept at activation, paused, or created by Margvia.
    """
    ledger = await build_goal_marketing_ledger(platform, goal_id)
    if ledger is None:
        raise HTTPException(status_code=404, detail=f"goal {goal_id!r} does not exist")
    return ledger
@router.get("/{goal_id}/briefs")
async def goal_briefs(
    goal_id: str, platform: Annotated[Platform, Depends(get_platform)]
) -> dict:
    """Every morning brief written for this goal, newest business date first.

    The audit trail behind the dashboard's morning slot: the slot shows one
    brief for one morning, this shows all of them for the whole goal (design
    extension over PRD 9.3 — the gate suppresses planning, never the brief).
    """
    if await platform.store.get("goals", goal_id) is None:
        raise HTTPException(status_code=404, detail=f"goal {goal_id!r} does not exist")
    briefs = await list_goal_briefs(platform.store, goal_id)
    return {"briefs": briefs, "count": len(briefs)}


@router.get("/{goal_id}/briefs/{business_date}")
async def goal_brief(
    goal_id: str, business_date: str, platform: Annotated[Platform, Depends(get_platform)]
) -> dict:
    """One goal's morning brief for a business date (``YYYY-MM-DD``)."""
    if await platform.store.get("goals", goal_id) is None:
        raise HTTPException(status_code=404, detail=f"goal {goal_id!r} does not exist")
    brief = await get_goal_brief(platform.store, goal_id, business_date)
    if brief is None:
        raise HTTPException(
            status_code=404,
            detail=f"goal {goal_id!r} has no morning brief for {business_date!r}",
        )
    return brief
