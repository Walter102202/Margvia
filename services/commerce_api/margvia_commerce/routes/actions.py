"""Action detail and manual (merchant) rollback (PRD sections 18, 21, 22.4)."""

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from margvia_obs import bind_log_context, business_span
from margvia_platform.ports import Platform
from margvia_tools.executor import ToolGateway

from ..deps import get_gateway, get_platform
from ..security import require_operator

router = APIRouter(prefix="/v1/actions", tags=["actions"])

ACTIONS = "actions"
INCIDENTS = "incidents"


@router.get("/{action_id}")
async def get_action(
    action_id: str, platform: Annotated[Platform, Depends(get_platform)]
) -> dict:
    doc = await platform.store.get(ACTIONS, action_id)
    if doc is None:
        raise HTTPException(status_code=404, detail=f"action {action_id!r} does not exist")
    return doc


@router.post("/{action_id}/rollback", dependencies=[Depends(require_operator)])
async def rollback_action(
    action_id: str,
    platform: Annotated[Platform, Depends(get_platform)],
    gateway: Annotated[ToolGateway, Depends(get_gateway)],
) -> dict:
    """Merchant-requested rollback; recorded as a human intervention (PRD 9.6)."""
    action = await platform.store.get(ACTIONS, action_id)
    if action is None:
        raise HTTPException(status_code=404, detail=f"action {action_id!r} does not exist")

    with business_span(
        "action.manual_rollback",
        {"action_id": action_id, "incident_id": str(action.get("incident_id", ""))},
    ):
        bind_log_context(
            action_id=action_id,
            incident_id=action.get("incident_id"),
            correlation_id=action.get("correlation_id"),
        )
        result = await gateway.rollback_action(action_id, requested_by="merchant")

        incident_id = action.get("incident_id")
        incident = await platform.store.get(INCIDENTS, str(incident_id)) if incident_id else None
        if incident is not None:
            interventions = list(incident.get("human_interventions", []))
            interventions.append(
                {
                    "type": "manual_rollback",
                    "action_id": action_id,
                    "requested_by": "merchant",
                    "status": result.status,
                    "at": platform.clock.now().isoformat(),
                }
            )
            await platform.store.patch(
                INCIDENTS, str(incident_id), {"human_interventions": interventions}
            )

    return asdict(result)
