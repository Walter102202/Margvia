"""Merchant dashboard endpoint (PRD section 22.2)."""

from typing import Annotated

from fastapi import APIRouter, Depends
from margvia_platform.ports import Platform

from ..deps import get_goal_service, get_platform
from ..domain.dashboard_service import build_dashboard
from ..domain.goal_service import GoalService

router = APIRouter(prefix="/v1", tags=["dashboard"])


@router.get("/dashboard")
async def dashboard(
    platform: Annotated[Platform, Depends(get_platform)],
    goals: Annotated[GoalService, Depends(get_goal_service)],
) -> dict:
    goal = await goals.current()
    return await build_dashboard(platform, goal)
