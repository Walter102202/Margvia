"""Authenticated Shopify webhook and catalog-reconciliation routes."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from margvia_platform.security import SHOPIFY_HMAC_HEADER, verify_shopify_webhook
from pydantic import ValidationError

from ..deps import get_event_service, get_platform
from ..domain.event_service import EventIngestError
from ..domain.shopify_bridge import ShopifyBridgeService, ShopifyWebhookContext
from ..domain.shopify_sync import ShopifyCatalogSync
from ..security import require_internal

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/shopify", tags=["shopify"])
internal_router = APIRouter(
    prefix="/internal/shopify",
    tags=["internal"],
    dependencies=[Depends(require_internal)],
)

TOPIC_HEADER = "X-Shopify-Topic"
WEBHOOK_ID_HEADER = "X-Shopify-Webhook-Id"
SHOP_DOMAIN_HEADER = "X-Shopify-Shop-Domain"


@router.post("/webhooks")
async def shopify_webhook(request: Request) -> dict:
    platform = get_platform(request)
    settings = platform.settings
    secret = settings.shopify_webhook_secret
    assert secret is not None

    raw_body = await request.body()
    if not verify_shopify_webhook(
        raw_body,
        secret,
        request.headers.get(SHOPIFY_HMAC_HEADER),
    ):
        raise HTTPException(status_code=401, detail="invalid Shopify webhook signature")

    shop_domain = request.headers.get(SHOP_DOMAIN_HEADER, "").strip().lower()
    if shop_domain != settings.shopify_shop_domain:
        raise HTTPException(status_code=403, detail="Shopify shop domain is not configured")

    topic = request.headers.get(TOPIC_HEADER, "")
    webhook_id = request.headers.get(WEBHOOK_ID_HEADER, "")
    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        logger.warning("authenticated Shopify webhook %r has invalid JSON", topic)
        return {"applied": False, "topic": topic, "detail": "invalid payload"}
    if not isinstance(payload, dict):
        return {"applied": False, "topic": topic, "detail": "invalid payload"}

    context = ShopifyWebhookContext(
        topic=topic,
        webhook_id=webhook_id,
        shop_domain=shop_domain,
    )
    bridge = ShopifyBridgeService(platform, get_event_service(request))
    try:
        return await bridge.handle(context, payload)
    except ValidationError as exc:
        logger.warning(
            "authenticated Shopify webhook %r failed schema validation (%d errors)",
            topic,
            len(exc.errors()),
        )
        return {"applied": False, "topic": topic, "detail": "invalid payload"}
    except EventIngestError as exc:
        logger.warning("Shopify webhook %r was not applied: %s", topic, exc.detail)
        return {"applied": False, "topic": topic, "detail": exc.detail}


@internal_router.post("/sync-catalog")
async def sync_catalog(request: Request) -> dict:
    """Reconcile the configured location's complete catalog snapshot."""
    platform = get_platform(request)
    client = getattr(request.app.state, "shopify_client", None)
    if client is None:
        raise HTTPException(status_code=503, detail="Shopify client is not available")
    counts = await ShopifyCatalogSync(platform).sync(client)
    return {"status": "ok", "counts": counts}
