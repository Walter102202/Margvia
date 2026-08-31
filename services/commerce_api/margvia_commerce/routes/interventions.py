"""Public incident-scoped merchant-intervention endpoints."""

from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException

from ..deps import get_goal_amendment_service, get_intervention_service
from ..domain.goal_amendment_service import (
    ConfirmGoalAmendment,
    DeclineGoalAmendment,
    GoalAmendmentConflictError,
    GoalAmendmentNotFoundError,
    GoalAmendmentService,
    ProposeGoalAmendment,
)
from ..domain.intervention_service import (
    IncidentThread,
    InterventionConflictError,
    InterventionNotFoundError,
    InterventionQueueError,
    InterventionService,
    MerchantMessageCommand,
)
from ..security import require_internal, require_operator

router = APIRouter(prefix="/v1/incidents", tags=["merchant-intervention"])
goal_router = APIRouter(prefix="/v1/goals", tags=["goal-amendments"])
internal_router = APIRouter(
    prefix="/internal/goals",
    tags=["internal"],
    dependencies=[Depends(require_internal)],
)
Interventions = Annotated[InterventionService, Depends(get_intervention_service)]
GoalAmendments = Annotated[
    GoalAmendmentService, Depends(get_goal_amendment_service)
]


@router.post(
    "/{incident_id}/messages",
    status_code=202,
    dependencies=[Depends(require_operator)],
)
async def submit_message(
    incident_id: str, body: MerchantMessageCommand, service: Interventions
) -> dict:
    try:
        instruction = await service.submit_message(incident_id, body)
    except InterventionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InterventionConflictError as exc:
        raise HTTPException(
            status_code=409, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    except InterventionQueueError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "QUEUE_FAILED",
                "merchant_instruction_id": exc.instruction_id,
            },
        ) from exc
    return instruction.model_dump(mode="json")


@router.get("/{incident_id}/thread", response_model=IncidentThread)
async def get_thread(incident_id: str, service: Interventions) -> IncidentThread:
    try:
        return await service.get_thread(incident_id)
    except InterventionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _raise_amendment_error(exc: Exception) -> NoReturn:
    if isinstance(exc, GoalAmendmentNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, GoalAmendmentConflictError):
        raise HTTPException(
            status_code=409, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    raise exc


@internal_router.post("/{goal_id}/amendments")
async def propose_goal_amendment(
    goal_id: str, body: ProposeGoalAmendment, service: GoalAmendments
) -> dict:
    try:
        return await service.propose(goal_id, body)
    except (GoalAmendmentNotFoundError, GoalAmendmentConflictError) as exc:
        _raise_amendment_error(exc)


@goal_router.post(
    "/{goal_id}/amendments/{amendment_id}/confirm",
    dependencies=[Depends(require_operator)],
)
async def confirm_goal_amendment(
    goal_id: str,
    amendment_id: str,
    body: ConfirmGoalAmendment,
    service: GoalAmendments,
) -> dict:
    try:
        result = await service.confirm(goal_id, amendment_id, body)
        return result.model_dump(mode="json")
    except (GoalAmendmentNotFoundError, GoalAmendmentConflictError) as exc:
        _raise_amendment_error(exc)


@goal_router.post(
    "/{goal_id}/amendments/{amendment_id}/decline",
    dependencies=[Depends(require_operator)],
)
async def decline_goal_amendment(
    goal_id: str,
    amendment_id: str,
    body: DeclineGoalAmendment,
    service: GoalAmendments,
) -> dict:
    try:
        return await service.decline(goal_id, amendment_id, body)
    except (GoalAmendmentNotFoundError, GoalAmendmentConflictError) as exc:
        _raise_amendment_error(exc)
