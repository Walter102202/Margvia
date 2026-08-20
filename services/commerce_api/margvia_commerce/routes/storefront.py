"""Aggregate storefront read for the shop UI (PRD section 22.5).

PRD section 21 defines no merchant-facing read for products/bundles/layout,
but section 22.5 requires the storefront to visibly reflect every persisted
tool mutation. This endpoint is the documented addition that closes that gap;
its response contract mirrors ``StorefrontView`` in ``apps/web/src/lib/types.ts``.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from margvia_platform.ports import Platform
from margvia_tools.tools.common import load_store_doc

from ..deps import get_platform

router = APIRouter(prefix="/v1", tags=["storefront"])


@router.get("/storefront")
async def storefront_view(platform: Annotated[Platform, Depends(get_platform)]) -> dict:
    store_id = platform.settings.store_id
    store_doc = await load_store_doc(platform.store, store_id)
    products = await platform.store.query(
        "products", [("store_id", "==", store_id)], order_by="product_id"
    )
    bundles = await platform.store.query(
        "bundles", [("store_id", "==", store_id)], order_by="bundle_id"
    )
    return {
        "store_id": store_id,
        "storefront": store_doc["storefront"],
        "products": products,
        "bundles": bundles,
        "as_of": platform.clock.now().isoformat(),
    }
