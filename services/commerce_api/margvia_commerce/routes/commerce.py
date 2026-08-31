"""Commerce-event POST endpoints (PRD section 21 "Commerce events").

Every endpoint validates the payload, applies the domain mutation, persists
the raw event with its causal envelope and publishes it on the commerce
topic — see :mod:`margvia_commerce.domain.event_service`.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from margvia_platform.ports import Platform

from ..deps import get_event_service, get_platform
from ..domain.event_service import (
    CampaignMetricsIn,
    CheckoutIn,
    CostChangeIn,
    EventIngestError,
    EventService,
    InventoryAdjustmentIn,
    InventoryInboundIn,
    OrderIn,
    SessionIn,
)
from ..security import require_operator
from .authority import require_simulated_store

router = APIRouter(prefix="/v1", tags=["commerce-events"])

Events = Annotated[EventService, Depends(get_event_service)]
PlatformDep = Annotated[Platform, Depends(get_platform)]


def _http(exc: EventIngestError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.post("/orders", dependencies=[Depends(require_operator)])
async def post_order(body: OrderIn, events: Events, platform: PlatformDep) -> dict:
    require_simulated_store(platform)
    try:
        return await events.ingest_order(body)
    except EventIngestError as exc:
        raise _http(exc) from exc


@router.post("/inventory/adjustments", dependencies=[Depends(require_operator)])
async def post_inventory_adjustment(
    body: InventoryAdjustmentIn,
    events: Events,
    platform: PlatformDep,
) -> dict:
    require_simulated_store(platform)
    try:
        return await events.ingest_inventory_adjustment(body)
    except EventIngestError as exc:
        raise _http(exc) from exc


@router.post("/inventory/inbound", dependencies=[Depends(require_operator)])
async def post_inventory_inbound(
    body: InventoryInboundIn,
    events: Events,
    platform: PlatformDep,
) -> dict:
    require_simulated_store(platform)
    try:
        return await events.ingest_inventory_inbound(body)
    except EventIngestError as exc:
        raise _http(exc) from exc


@router.post("/products/{product_id}/cost", dependencies=[Depends(require_operator)])
async def post_product_cost(product_id: str, body: CostChangeIn, events: Events) -> dict:
    try:
        return await events.ingest_cost_change(product_id, body)
    except EventIngestError as exc:
        raise _http(exc) from exc


@router.post("/sessions", dependencies=[Depends(require_operator)])
async def post_session(body: SessionIn, events: Events) -> dict:
    try:
        return await events.ingest_session(body)
    except EventIngestError as exc:
        raise _http(exc) from exc


@router.post("/checkouts", dependencies=[Depends(require_operator)])
async def post_checkout(body: CheckoutIn, events: Events) -> dict:
    try:
        return await events.ingest_checkout(body)
    except EventIngestError as exc:
        raise _http(exc) from exc


@router.post("/campaigns/{campaign_id}/metrics", dependencies=[Depends(require_operator)])
async def post_campaign_metrics(
    campaign_id: str, body: CampaignMetricsIn, events: Events
) -> dict:
    try:
        return await events.ingest_campaign_metrics(campaign_id, body)
    except EventIngestError as exc:
        raise _http(exc) from exc
