"""Internal history import: the store's past, not its present.

Separate from the public commerce routes on purpose. Those are guarded by
``require_simulated_store`` because a simulated order in real-store mode would
invent revenue and move stock Shopify owns. Importing history states what
already happened and never touches inventory, so it is available in both modes
— and it is internal-only, because stating a store's past is an operator
action, not something a storefront visitor can do.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from margvia_platform.ports import Platform
from pydantic import BaseModel, ConfigDict, Field

from ..deps import get_event_service, get_platform, get_scenario_engine
from ..domain.event_service import CheckoutIn, EventService, OrderIn, SessionIn
from ..domain.history_import import HistoryBatchImport, ShopifyHistoryImport
from ..domain.scenario_engine import ScenarioEngine
from ..security import require_internal

router = APIRouter(
    prefix="/internal/history",
    tags=["internal"],
    dependencies=[Depends(require_internal)],
)

Events = Annotated[EventService, Depends(get_event_service)]
PlatformDep = Annotated[Platform, Depends(get_platform)]
Engine = Annotated[ScenarioEngine, Depends(get_scenario_engine)]


class HistoryBatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    orders: list[OrderIn] = Field(default_factory=list)
    sessions: list[SessionIn] = Field(default_factory=list)
    checkouts: list[CheckoutIn] = Field(default_factory=list)


@router.post("/bootstrap-configuration")
async def bootstrap_configuration(engine: Engine) -> dict[str, Any]:
    """Load the settings a store needs that Shopify does not hold.

    Storefront layout, customer segments, detector thresholds and simulation
    constants are Margvia's own configuration: no merchant sets them in
    Shopify, and a real-store deployment still needs them before the agent can
    reason. Products, inventory, the demo campaigns and the commerce history
    are deliberately NOT loaded — the first three are the store's (they arrive
    by catalog sync and webhook; the demo campaigns advertise demo products no
    real store lists) and the history arrives by import.
    """
    counts = await engine.load_seed(configuration_only=True)
    return {"status": "ok", "counts": counts}


@router.post("/import")
async def import_history(body: HistoryBatchIn, events: Events) -> dict[str, Any]:
    """Ingest stated history — used for the facts Shopify exposes no API for."""
    counts = await HistoryBatchImport(events).ingest(
        orders=body.orders, sessions=body.sessions, checkouts=body.checkouts
    )
    return {"status": "ok", "counts": counts}


@router.post("/import-shopify-orders")
async def import_shopify_orders(
    request: Request, events: Events, platform: PlatformDep, days: int = 60
) -> dict[str, Any]:
    """Seed the baselines from the merchant's own real orders."""
    if not platform.settings.shopify_enabled:
        raise HTTPException(status_code=409, detail="real-store mode is off")
    client = getattr(request.app.state, "shopify_client", None)
    if client is None:
        raise HTTPException(status_code=503, detail="Shopify client is not available")
    counts = await ShopifyHistoryImport(platform, events).import_orders(client, days=days)
    return {"status": "ok", "counts": counts}
