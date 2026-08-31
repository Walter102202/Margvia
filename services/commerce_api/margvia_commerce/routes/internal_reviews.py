"""Internal daily-review trigger endpoint (PRD section 9.3; deploy.md gap 4).

Cloud Scheduler (or an operator) POSTs here once per business day. The route
emits the ``goal.daily_review_due`` root event through the exact emission path
the Scenario Lab's ``advance_day`` entries use
(:meth:`EventService.emit_daily_review_due`), so the event lands in the
immutable ledger, flows over the bus to the signal worker, and the
deterministic ``daily_review_gate`` (PRD 9.3) decides whether the agent runs —
identical to local playback. ``occurred_at`` follows the business clock
(identity when no scenario run exists, i.e. production).

With no active goal the route is a documented no-op: it answers 200 with
``status = "skipped"`` and emits nothing, because a daily review only exists
to steer a goal while production crons fire regardless.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from margvia_domain.business_clock import business_now
from margvia_platform.ports import Platform

from ..deps import get_event_service, get_platform
from ..domain.event_service import EventService
from ..security import require_daily_review

router = APIRouter(
    prefix="/internal", tags=["internal"], dependencies=[Depends(require_daily_review)]
)


@router.post("/reviews/daily-due")
async def internal_daily_review_due(
    platform: Annotated[Platform, Depends(get_platform)],
    events: Annotated[EventService, Depends(get_event_service)],
) -> dict:
    occurred_at = await business_now(
        platform.store, platform.settings.store_id, platform.clock.now()
    )
    event = await events.emit_daily_review_due(
        occurred_at=occurred_at, source="scheduler", require_active_goal=True
    )
    if event is None:
        return {
            "status": "skipped",
            "reason": "no_active_goal",
            "event_id": None,
            "goal_id": None,
        }
    return {
        "status": "emitted",
        "event_id": event.event_id,
        "goal_id": event.payload.get("goal_id"),
        "occurred_at": event.occurred_at.isoformat(),
    }
