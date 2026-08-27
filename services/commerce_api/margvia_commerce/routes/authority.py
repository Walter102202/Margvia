"""Shared mode boundary for public simulated mutation routes."""

from fastapi import HTTPException
from margvia_platform.ports import Platform


def require_simulated_store(platform: Platform) -> None:
    """Reject simulated writes while Shopify owns commerce and inventory facts."""
    if platform.settings.shopify_enabled:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "SHOPIFY_AUTHORITATIVE_MODE",
                "message": "Shopify owns commerce and inventory mutations in this mode.",
            },
        )
