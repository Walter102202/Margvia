"""Read-only Shopify activity for the Scenario Lab."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from margvia_platform.ports import Platform

from ..deps import get_platform
from ..domain.shopify_activity_service import build_shopify_activity

router = APIRouter(prefix="/v1/shopify", tags=["shopify"])
PlatformDep = Annotated[Platform, Depends(get_platform)]


@router.get("/activity")
async def shopify_activity(
    platform: PlatformDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict:
    return await build_shopify_activity(platform, limit=limit)
