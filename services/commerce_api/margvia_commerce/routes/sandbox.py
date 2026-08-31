"""Sandbox palette endpoints: perturb a live Scenario Lab run (PRD section 23)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from margvia_platform.ports import Platform

from ..deps import get_platform, get_sandbox_service
from ..domain.event_service import EventIngestError
from ..domain.sandbox_service import InjectPerturbationIn, SandboxError, SandboxService
from ..security import require_operator
from .authority import require_simulated_store

router = APIRouter(prefix="/v1/sandbox", tags=["sandbox"])

Sandbox = Annotated[SandboxService, Depends(get_sandbox_service)]
PlatformDep = Annotated[Platform, Depends(get_platform)]


@router.get("/perturbations")
async def list_perturbations(sandbox: Sandbox) -> dict:
    """The palette catalog: recipes, server-composed targets and intensity options."""
    return await sandbox.catalog()


@router.post("/perturbations/{recipe_id}", dependencies=[Depends(require_operator)])
async def inject_perturbation(
    recipe_id: str,
    body: InjectPerturbationIn,
    sandbox: Sandbox,
    platform: PlatformDep,
) -> dict:
    """Synthesize the recipe's raw events through the ordinary ingestion path."""
    require_simulated_store(platform)
    try:
        return await sandbox.inject(recipe_id, body)
    except SandboxError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except EventIngestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
