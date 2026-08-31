"""Scenario Lab endpoints (PRD sections 21, 23)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from margvia_platform.ports import Platform

from ..deps import get_platform, get_scenario_engine
from ..domain.causal_feed_service import assemble_causal_feed
from ..domain.scenario_engine import ScenarioEngine, ScenarioError
from ..security import require_operator
from .authority import require_simulated_store

router = APIRouter(prefix="/v1/scenarios", tags=["scenario-lab"])

Engine = Annotated[ScenarioEngine, Depends(get_scenario_engine)]
PlatformDep = Annotated[Platform, Depends(get_platform)]


def _http(exc: ScenarioError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("")
async def list_scenarios(engine: Engine) -> dict:
    scenarios = engine.list_scenarios()
    return {"scenarios": scenarios, "count": len(scenarios)}


@router.post("/{scenario_id}/reset", dependencies=[Depends(require_operator)])
async def reset_scenario(
    scenario_id: str,
    engine: Engine,
    platform: PlatformDep,
) -> dict:
    require_simulated_store(platform)
    try:
        return engine.with_clock(await engine.reset(scenario_id))
    except ScenarioError as exc:
        raise _http(exc) from exc


@router.post("/{scenario_id}/run", dependencies=[Depends(require_operator)])
async def run_scenario(
    scenario_id: str,
    engine: Engine,
    platform: PlatformDep,
    allow_without_goal: Annotated[bool, Query()] = False,
) -> dict:
    require_simulated_store(platform)
    try:
        return engine.with_clock(
            await engine.run(scenario_id, allow_without_goal=allow_without_goal)
        )
    except ScenarioError as exc:
        raise _http(exc) from exc


@router.post("/{scenario_id}/step", dependencies=[Depends(require_operator)])
async def step_scenario(
    scenario_id: str,
    engine: Engine,
    platform: PlatformDep,
    allow_without_goal: Annotated[bool, Query()] = False,
) -> dict:
    require_simulated_store(platform)
    try:
        return engine.with_clock(
            await engine.step(scenario_id, allow_without_goal=allow_without_goal)
        )
    except ScenarioError as exc:
        raise _http(exc) from exc


@router.post("/{scenario_id}/pause", dependencies=[Depends(require_operator)])
async def pause_scenario(scenario_id: str, engine: Engine) -> dict:
    try:
        return engine.with_clock(await engine.pause(scenario_id))
    except ScenarioError as exc:
        raise _http(exc) from exc


@router.post("/{scenario_id}/continue", dependencies=[Depends(require_operator)])
async def continue_scenario(
    scenario_id: str,
    engine: Engine,
    platform: PlatformDep,
) -> dict:
    """Resume the business clock past a completed timeline (PRD 23 controls)."""
    require_simulated_store(platform)
    try:
        return engine.with_clock(await engine.continue_run(scenario_id))
    except ScenarioError as exc:
        raise _http(exc) from exc


@router.get("/runs/{run_id}")
async def get_scenario_run(run_id: str, engine: Engine) -> dict:
    run = await engine.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"scenario run {run_id!r} does not exist")
    return engine.with_clock(run)


@router.get("/runs/{run_id}/events")
async def get_scenario_run_events(run_id: str, engine: Engine) -> dict:
    events = await engine.get_run_events(run_id)
    if events is None:
        raise HTTPException(status_code=404, detail=f"scenario run {run_id!r} does not exist")
    return {"events": events, "count": len(events)}


@router.get("/runs/{run_id}/causal-feed")
async def get_scenario_run_causal_feed(
    run_id: str, engine: Engine, platform: PlatformDep
) -> dict:
    """The run's operations journal: causal cycles grouped by correlation_id (PRD 23)."""
    run = await engine.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"scenario run {run_id!r} does not exist")
    return await assemble_causal_feed(platform, run)
