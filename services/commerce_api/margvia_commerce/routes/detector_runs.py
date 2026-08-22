"""Live DetectorRun list (PRD 14: every evaluation persisted, even suppressed).

Read companion to the incident trace: the Scenario Lab polls this to show each
detector sweep as it happens instead of waiting for an incident trace to
surface the correlated history in bulk.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from margvia_platform.ports import Platform

from ..deps import get_platform

router = APIRouter(prefix="/v1/detector-runs", tags=["detector-runs"])

DETECTOR_RUNS = "detector_runs"


@router.get("")
async def list_detector_runs(
    platform: Annotated[Platform, Depends(get_platform)],
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict:
    docs = await platform.store.query(
        DETECTOR_RUNS,
        [("store_id", "==", platform.settings.store_id)],
        order_by="evaluated_at",
        descending=True,
        limit=limit,
    )
    return {"detector_runs": docs, "count": len(docs)}
