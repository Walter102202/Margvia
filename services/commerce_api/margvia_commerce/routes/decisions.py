"""Merchant-first operating summary and decision narratives."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from margvia_platform.ports import Platform

from ..deps import get_goal_service, get_platform
from ..domain.goal_service import GoalService
from ..domain.narrative_service import (
    build_decision_list,
    build_operating_summary,
    project_business_story,
)

router = APIRouter(prefix="/v1", tags=["merchant-narrative"])

PlatformDep = Annotated[Platform, Depends(get_platform)]
GoalServiceDep = Annotated[GoalService, Depends(get_goal_service)]
LimitDep = Annotated[int, Query(ge=1, le=100)]


@router.get("/operating-summary")
async def operating_summary(platform: PlatformDep, goals: GoalServiceDep) -> dict:
    return await build_operating_summary(platform, await goals.current())


@router.get("/decisions")
async def decisions(
    platform: PlatformDep,
    goals: GoalServiceDep,
    limit: LimitDep = 25,
) -> dict:
    rows = await build_decision_list(platform, await goals.current(), limit=limit)
    return {"decisions": rows, "count": len(rows)}


@router.get("/decisions/{decision_id}")
async def decision(
    decision_id: str,
    platform: PlatformDep,
    goals: GoalServiceDep,
) -> dict:
    story = await project_business_story(platform, decision_id, await goals.current())
    if story is None:
        raise HTTPException(
            status_code=404,
            detail=f"decision {decision_id!r} does not exist",
        )
    return story
