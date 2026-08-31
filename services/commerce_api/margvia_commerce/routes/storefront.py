"""Aggregate storefront read for the shop UI (PRD section 22.5).

PRD section 21 defines no merchant-facing read for products/bundles/layout,
but section 22.5 requires the storefront to visibly reflect every persisted
tool mutation. This endpoint is the documented addition that closes that gap;
its response contract mirrors ``StorefrontView`` in ``apps/web/src/lib/types.ts``.
"""

import asyncio
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from margvia_domain import InventoryItem, project_inventory
from margvia_domain.business_clock import business_now
from margvia_platform.ports import Platform
from margvia_tools.tools.common import load_store_doc
from pydantic import ValidationError

from ..deps import get_platform, get_storefront_purchase_service
from ..domain.storefront_purchase_service import (
    StorefrontPurchaseError,
    StorefrontPurchaseIn,
    StorefrontPurchaseResult,
    StorefrontPurchaseService,
)
from ..security import require_operator

router = APIRouter(prefix="/v1", tags=["storefront"])


@router.get("/storefront")
async def storefront_view(platform: Annotated[Platform, Depends(get_platform)]) -> dict:
    store_id = platform.settings.store_id
    store_doc, products, bundles, inventory_docs, as_of = await asyncio.gather(
        load_store_doc(platform.store, store_id),
        platform.store.query(
            "products", [("store_id", "==", store_id)], order_by="product_id"
        ),
        platform.store.query(
            "bundles", [("store_id", "==", store_id)], order_by="bundle_id"
        ),
        platform.store.query("inventory", [("store_id", "==", store_id)]),
        business_now(platform.store, store_id, platform.clock.now()),
    )
    inventory_by_doc = {str(doc.get("sku")): doc for doc in inventory_docs}
    authority = "shopify" if platform.settings.shopify_enabled else "simulated"
    inventory_by_sku: dict[str, dict[str, str | int]] = {}
    for product in products:
        sku = str(product.get("sku", ""))
        available = 0
        inventory_doc = inventory_by_doc.get(sku)
        if inventory_doc is not None:
            allowed = InventoryItem.model_fields.keys()
            try:
                item = InventoryItem.model_validate(
                    {
                        key: value
                        for key, value in inventory_doc.items()
                        if key in allowed
                    }
                )
                available = project_inventory(
                    item,
                    as_of,
                    authority=authority,
                ).available
            except ValidationError:
                available = 0
        inventory_by_sku[sku] = {
            "available": available,
            "status": "in_stock" if available > 0 else "out_of_stock",
        }
    return {
        "store_id": store_id,
        "storefront": store_doc["storefront"],
        "products": products,
        "bundles": bundles,
        "inventory_by_sku": inventory_by_sku,
        "purchases_enabled": not platform.settings.shopify_enabled,
        "as_of": as_of.isoformat(),
    }


Purchases = Annotated[
    StorefrontPurchaseService,
    Depends(get_storefront_purchase_service),
]


@router.post(
    "/storefront/purchases",
    response_model=StorefrontPurchaseResult,
    status_code=201,
    dependencies=[Depends(require_operator)],
)
async def create_storefront_purchase(
    body: StorefrontPurchaseIn,
    response: Response,
    background_tasks: BackgroundTasks,
    service: Purchases,
) -> StorefrontPurchaseResult:
    try:
        prepared = await service.purchase(body)
    except StorefrontPurchaseError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.as_detail(),
        ) from exc
    response.status_code = 200 if prepared.result.deduplicated else 201
    if prepared.should_dispatch:
        background_tasks.add_task(
            service.dispatch,
            prepared.event,
            prepared.publish_attributes,
        )
    return prepared.result
