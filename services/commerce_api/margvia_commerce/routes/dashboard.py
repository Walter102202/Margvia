"""Merchant dashboard endpoints (PRD section 22.2)."""

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from margvia_domain.business_clock import business_day_date, latest_scenario_run
from margvia_platform.ports import Platform

from ..deps import get_goal_service, get_platform
from ..domain.dashboard_service import (
    MAX_SALES_RANGE_DAYS,
    SNAPSHOTS,
    build_daily_sales,
    build_dashboard,
    build_today_pulse,
    business_as_of,
)
from ..domain.goal_service import GoalService

router = APIRouter(prefix="/v1", tags=["dashboard"])


@router.get("/dashboard")
async def dashboard(
    platform: Annotated[Platform, Depends(get_platform)],
    goals: Annotated[GoalService, Depends(get_goal_service)],
) -> dict:
    goal = await goals.current()
    return await build_dashboard(platform, goal)


@router.get("/dashboard/today")
async def dashboard_today(
    platform: Annotated[Platform, Depends(get_platform)],
) -> dict:
    """Today's trading so far next to the same weekday last week (Overview pulse)."""
    return await build_today_pulse(platform)


@router.get("/dashboard/sales")
async def dashboard_sales(
    platform: Annotated[Platform, Depends(get_platform)],
    days: Annotated[int, Query()] = 7,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
) -> dict:
    if days not in (7, 30):
        raise HTTPException(status_code=422, detail="days must be either 7 or 30")
    if (start_date is None) != (end_date is None):
        raise HTTPException(
            status_code=422,
            detail="start_date and end_date are both required for a custom range",
        )
    if start_date is not None and end_date is not None:
        if start_date > end_date:
            raise HTTPException(
                status_code=422,
                detail="start_date must be on or before end_date",
            )
        range_days = (end_date - start_date).days + 1
        if range_days > MAX_SALES_RANGE_DAYS or end_date == date.max:
            raise HTTPException(
                status_code=422,
                detail=f"custom range must contain at most {MAX_SALES_RANGE_DAYS} days",
            )
        range_start, range_end = start_date, end_date
    else:
        snapshot = await platform.store.get(
            SNAPSHOTS, f"current_{platform.settings.store_id}"
        ) or {}
        # "Today" is the business day containing the clock, not its calendar
        # date: at 01:00 of a run day the chart must still end on that day.
        run = await latest_scenario_run(platform.store, platform.settings.store_id)
        range_end = date.fromisoformat(
            business_day_date(run, business_as_of(snapshot, platform.clock.now()))
        )
        range_start = range_end - timedelta(days=days - 1)
    return await build_daily_sales(platform, range_start, range_end)
