"""Incident list, detail and the full business-trace timeline (PRD sections 21, 22.3)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from margvia_platform.ports import Platform

from ..deps import get_platform
from ..domain.trace_service import assemble_incident_trace

router = APIRouter(prefix="/v1/incidents", tags=["incidents"])

INCIDENTS = "incidents"


@router.get("")
async def list_incidents(
    platform: Annotated[Platform, Depends(get_platform)],
    status: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict:
    filters: list[tuple[str, str, object]] = [
        ("store_id", "==", platform.settings.store_id)
    ]
    if status is not None:
        filters.append(("status", "==", status))
    docs = await platform.store.query(
        INCIDENTS, filters, order_by="opened_at", descending=True, limit=limit
    )
    return {"incidents": docs, "count": len(docs)}


@router.get("/{incident_id}")
async def get_incident(
    incident_id: str, platform: Annotated[Platform, Depends(get_platform)]
) -> dict:
    doc = await platform.store.get(INCIDENTS, incident_id)
    if doc is None or doc.get("store_id") != platform.settings.store_id:
        raise HTTPException(status_code=404, detail=f"incident {incident_id!r} does not exist")
    return doc


@router.get("/{incident_id}/trace")
async def incident_trace(
    incident_id: str, platform: Annotated[Platform, Depends(get_platform)]
) -> dict:
    incident = await platform.store.get(INCIDENTS, incident_id)
    if incident is None or incident.get("store_id") != platform.settings.store_id:
        raise HTTPException(status_code=404, detail=f"incident {incident_id!r} does not exist")
    trace = await assemble_incident_trace(platform.store, incident_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"incident {incident_id!r} does not exist")
    return trace
