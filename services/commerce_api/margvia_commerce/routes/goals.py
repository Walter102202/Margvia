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


@router.post("/compile")
async def compile_goal(
    body: CompileIn, service: Annotated[GoalService, Depends(get_goal_service)]
) -> JSONResponse:
    request = body.model_dump(mode="json", exclude_defaults=True, exclude_none=True)
    status_code, payload = await service.compile(request)
    return JSONResponse(status_code=status_code, content=payload)


@router.post("", status_code=201)
async def create_goal(
    contract: dict[str, Any],
    service: Annotated[GoalService, Depends(get_goal_service)],
) -> dict:
    try:
        return await service.create(contract)
    except Exception as exc:  # noqa: BLE001 - mapped to HTTP below
        _raise_for(exc)
        raise  # unreachable


@router.post("/{goal_id}/activate")
async def activate_goal(
    goal_id: str, service: Annotated[GoalService, Depends(get_goal_service)]
) -> dict:
    try:
        return await service.activate(goal_id)
    except Exception as exc:  # noqa: BLE001
        _raise_for(exc)
        raise


@router.post("/{goal_id}/pause")
async def pause_goal(
    goal_id: str, service: Annotated[GoalService, Depends(get_goal_service)]
) -> dict:
    try:
        return await service.pause(goal_id)
    except Exception as exc:  # noqa: BLE001
        _raise_for(exc)
        raise


@router.post("/{goal_id}/resume")
async def resume_goal(
    goal_id: str, service: Annotated[GoalService, Depends(get_goal_service)]
) -> dict:
    try:
        return await service.resume(goal_id)
    except Exception as exc:  # noqa: BLE001
        _raise_for(exc)
        raise


@router.post("/{goal_id}/cancel")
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
