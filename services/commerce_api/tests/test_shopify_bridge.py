"""Shopify inbound bridge + catalog sync (flag-gated real-store mode).

Exercises the full path a real dev store drives: catalog sync populates
products/inventory/links, then HMAC-signed webhooks flow through the same
EventService pipeline as the simulated storefront.
"""

import base64
import hashlib
import hmac
import json

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from margvia_commerce.app import create_app
from margvia_platform.settings import Settings

from .conftest import INTERNAL_TOKEN, STORE_ID

WEBHOOK_SECRET = "shpss_test_secret"
LOCATION_ID = "gid://shopify/Location/42"


@pytest.fixture
def settings() -> Settings:
    """Override the conftest settings: same platform, Shopify flags on."""
    return Settings(
        _env_file=None,
        mode="local",
        store="memory",
        bus="local",
        tasks="local",
        model_backend="litellm",
        telemetry="off",
        store_id=STORE_ID,
        internal_token=INTERNAL_TOKEN,
        shopify_enabled=True,
        shopify_shop_domain="margvia-dev.myshopify.com",
        shopify_admin_token="shpat_test",
        shopify_webhook_secret=WEBHOOK_SECRET,
        shopify_location_id=LOCATION_ID,
    )


class FakeShopifyClient:
    """One page of products shaped like the Admin GraphQL payload."""

    def __init__(self) -> None:
        product = {
            "id": "gid://shopify/Product/1001",
            "title": "Aloe Face Serum",
            "status": "ACTIVE",
            "productType": "Skin",
        }
        self.pages = [{
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": [
                {
                    "id": "gid://shopify/ProductVariant/2001",
                    "sku": "ALOE-SERUM-30",
                    "price": "25.00",
                    "compareAtPrice": None,
                    "product": product,
                    "inventoryItem": {
                        "id": "gid://shopify/InventoryItem/3001",
                        "unitCost": {"amount": "9.50"},
                        "inventoryLevel": {
                            "quantities": [{"name": "available", "quantity": 40}]
                        },
                    },
                },
                {
                    "id": "gid://shopify/ProductVariant/2002",
                    "sku": "",
                    "price": "30.00",
                    "compareAtPrice": None,
                    "product": product,
                    "inventoryItem": {
                        "id": "gid://shopify/InventoryItem/3002",
                        "unitCost": None,
                        "inventoryLevel": {
                            "quantities": [{"name": "available", "quantity": 5}]
                        },
                    },
                },
            ],
        }]

    async def get_variants_page(self, cursor=None, location_id=None):
        assert location_id == LOCATION_ID
        return self.pages[0]


def sign(body: bytes) -> str:
    return base64.b64encode(
        hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).digest()
    ).decode()


def webhook_headers(
    topic: str,
    webhook_id: str,
    body: bytes,
    *,
    domain: str = "margvia-dev.myshopify.com",
) -> dict[str, str]:
    return {
        "X-Shopify-Topic": topic,
        "X-Shopify-Webhook-Id": webhook_id,
        "X-Shopify-Shop-Domain": domain,
        "X-Shopify-Hmac-Sha256": sign(body),
        "Content-Type": "application/json",
    }


async def post_webhook(
    client: AsyncClient,
    topic: str,
    webhook_id: str,
    payload: dict,
    *,
    domain: str = "margvia-dev.myshopify.com",
):
    body = json.dumps(payload).encode()
    return await client.post(
        "/v1/shopify/webhooks",
        content=body,
        headers=webhook_headers(topic, webhook_id, body, domain=domain),
    )


async def run_sync(client: AsyncClient, app: FastAPI) -> dict:
    app.state.shopify_client = FakeShopifyClient()
    response = await client.post(
        "/internal/shopify/sync-catalog", headers={"X-Margvia-Internal": INTERNAL_TOKEN}
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_routes_absent_when_flag_off(platform):
    platform.settings = Settings(_env_file=None, store_id=STORE_ID, internal_token=INTERNAL_TOKEN)
    app = create_app(platform)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://commerce") as client:
        response = await client.post("/v1/shopify/webhooks", content=b"{}")
        assert response.status_code == 404


async def test_catalog_sync_writes_seedloader_shapes(client, app, platform):
    result = await run_sync(client, app)
    assert result["counts"] == {
        "variants": 2,
        "products": 2,
        "inventory": 2,
        "links": 2,
        "synthetic_skus": 1,
        "deactivated": 0,
    }

    product = await platform.store.get("products", "prod_shop_2001")
    assert product["sku"] == "ALOE-SERUM-30"
    assert product["price"] == 25.0
    assert product["unit_cost"] == 9.5
    assert product["elasticity"] < 0
    assert product["active"] is True
    inventory = await platform.store.get("inventory", "ALOE-SERUM-30")
    assert inventory["on_hand"] == 40
    link = await platform.store.get("shopify_links", "variant_2001")
    assert link["inventory_item_gid"] == "gid://shopify/InventoryItem/3001"


async def test_storefront_shows_authoritative_stock_and_disables_simulated_purchase(
    client, app, platform
):
    await run_sync(client, app)
    await platform.store.patch(
        "inventory",
        "ALOE-SERUM-30",
        {
            "reserved": 2,
            "inbound": [
                {
                    "eta": platform.clock.now().date().isoformat(),
                    "quantity": 100,
                }
            ],
        },
    )

    storefront = (await client.get("/v1/storefront")).json()
    purchase = await client.post(
        "/v1/storefront/purchases",
        json={
            "purchase_id": "9664b9e4-2a85-4c66-a1eb-3427146b0564",
            "product_id": "prod_shop_2001",
            "quantity": 1,
        },
    )

    assert storefront["inventory_by_sku"]["ALOE-SERUM-30"] == {
        "available": 38,
        "status": "in_stock",
    }
    assert storefront["purchases_enabled"] is False
    assert purchase.status_code == 409
    assert purchase.json()["detail"]["code"] == "PURCHASES_DISABLED"


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/v1/orders", {"items": [{"sku": "ALOE-SERUM-30", "quantity": 1}]}),
        ("/v1/inventory/adjustments", {"sku": "ALOE-SERUM-30", "delta": -1}),
        ("/v1/inventory/inbound", {"sku": "ALOE-SERUM-30", "quantity": 1}),
        ("/v1/scenarios/weekly_autopilot/reset", {}),
        ("/v1/scenarios/weekly_autopilot/run", {}),
        ("/v1/scenarios/weekly_autopilot/step", {}),
        ("/v1/scenarios/weekly_autopilot/continue", {}),
        ("/v1/sandbox/perturbations/inventory_shock", {"intensity": "small"}),
    ],
)
async def test_shopify_mode_rejects_public_simulated_mutations(client, path, payload):
    response = await client.post(path, json=payload)

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "SHOPIFY_AUTHORITATIVE_MODE"


async def test_sync_requires_internal_token(client):
    response = await client.post("/internal/shopify/sync-catalog")
    assert response.status_code in (401, 403)


async def test_webhook_rejects_bad_signature(client):
    body = json.dumps({"id": 1}).encode()
    headers = webhook_headers("orders/create", "wh_1", body)
    headers["X-Shopify-Hmac-Sha256"] = sign(body + b"tampered")
    response = await client.post("/v1/shopify/webhooks", content=body, headers=headers)
    assert response.status_code == 401


async def test_paid_order_maps_every_variant_without_mutating_inventory(client, app, platform):
    await run_sync(client, app)
    response = await post_webhook(
        client,
        "orders/create",
        "wh_order_1",
        {
            "id": 555001,
            "financial_status": "paid",
            "updated_at": "2026-08-23T12:00:00Z",
            "line_items": [
                {
                    "id": 1,
                    "variant_id": 2001,
                    "sku": "ALOE-SERUM-30",
                    "quantity": 2,
                    "price": "25.00",
                },
                {
                    "id": 2,
                    "variant_id": 2002,
                    "sku": "",
                    "quantity": 1,
                    "price": "10.00",
                },
            ],
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["applied"] is True and result["deduplicated"] is False

    order = await platform.store.get("orders", "ord_shop_555001")
    assert order["status"] == "created"
    assert len(order["items"]) == 2
    assert order["items"][0]["sku"] == "ALOE-SERUM-30"
    assert order["items"][0]["unit_cost"] == 9.5  # resolved from the synced product
    assert order["items"][1]["sku"] == "SHOPIFY-2002"
    inventory = await platform.store.get("inventory", "ALOE-SERUM-30")
    assert inventory["on_hand"] == 40

    event = await platform.store.get("events", result["event_id"])
    assert event["source"] == "shopify"
    assert event["source_context"]["topic"] == "orders/create"


async def test_inventory_level_webhook_emits_delta_adjustment(client, app, platform):
    await run_sync(client, app)
    response = await post_webhook(
        client,
        "inventory_levels/update",
        "wh_inv_1",
        {
            "inventory_item_id": 3001,
            "location_id": 42,
            "available": 12,
            "updated_at": "2026-08-23T12:00:00Z",
        },
    )
    result = response.json()
    assert result["applied"] is True and result["sku"] == "ALOE-SERUM-30"
    inventory = await platform.store.get("inventory", "ALOE-SERUM-30")
    assert inventory["on_hand"] == 12


async def test_checkout_webhook_and_unknown_topic(client, app):
    await run_sync(client, app)
    response = await post_webhook(
        client,
        "checkouts/create",
        "wh_chk_1",
        {"token": "checkout-token", "total_price": "50.00"},
    )
    assert response.json()["applied"] is True
    assert response.json()["checkout_id"] == "chk_shop_checkout-token"

    body = json.dumps({"id": 1}).encode()
    response = await client.post(
        "/v1/shopify/webhooks",
        content=body,
        headers=webhook_headers("products/delete", "wh_x_1", body),
    )
    assert response.json() == {
        "applied": False,
        "topic": "products/delete",
        "detail": "topic not mapped",
    }


async def test_wrong_shop_or_location_cannot_mutate(client, app, platform):
    response = await post_webhook(
        client,
        "checkouts/create",
        "wh_foreign",
        {"token": "checkout-token", "total_price": "50.00"},
        domain="foreign.myshopify.com",
    )
    assert response.status_code == 403

    await run_sync(client, app)
    response = await post_webhook(
        client,
        "inventory_levels/update",
        "wh_wrong_location",
        {
            "inventory_item_id": 3001,
            "location_id": 999,
            "available": 9,
            "updated_at": "2026-08-23T12:00:00Z",
        },
    )
    assert response.json()["applied"] is False
    assert response.json()["detail"] == "location not configured"
    assert (await platform.store.get("inventory", "ALOE-SERUM-30"))["on_hand"] == 40


async def test_pending_order_becomes_realized_only_when_paid(client, app, platform):
    await run_sync(client, app)
    pending = {
        "id": 555003,
        "financial_status": "pending",
        "updated_at": "2026-08-23T12:00:00Z",
        "line_items": [
            {
                "id": 1,
                "variant_id": 2001,
                "sku": "ALOE-SERUM-30",
                "quantity": 1,
                "price": "25.00",
            }
        ],
    }
    created = await post_webhook(client, "orders/create", "wh_pending", pending)
    assert created.json()["applied"] is False
    assert created.json()["detail"] == "payment pending"
    assert await platform.store.get("orders", "ord_shop_555003") is None

    paid = {**pending, "financial_status": "paid", "updated_at": "2026-08-23T12:01:00Z"}
    projected = await post_webhook(client, "orders/paid", "wh_paid", paid)
    redelivery = await post_webhook(client, "orders/paid", "wh_paid", paid)
    delayed_pending = await post_webhook(
        client,
        "orders/create",
        "wh_pending_late",
        pending,
    )
    assert projected.json()["applied"] is True
    assert redelivery.json()["deduplicated"] is True
    assert delayed_pending.json()["deduplicated"] is True
    assert (await platform.store.get("orders", "ord_shop_555003"))["status"] == "created"
    state = await platform.store.get("shopify_order_states", "ord_shop_555003")
    assert state["status"] == "paid"
    assert state["projection_applied"] is True
    events = await platform.store.query("events", [("event_type", "==", "order.created")])
    assert len(events) == 1


async def test_unmapped_line_rejects_entire_order(client, app, platform):
    await run_sync(client, app)
    response = await post_webhook(
        client,
        "orders/create",
        "wh_unmapped",
        {
            "id": 555004,
            "financial_status": "paid",
            "updated_at": "2026-08-23T12:00:00Z",
            "line_items": [
                {"id": 1, "variant_id": 2001, "quantity": 1, "price": "25.00"},
                {"id": 2, "variant_id": 9999, "quantity": 1, "price": "10.00"},
            ],
        },
    )
    assert response.json()["applied"] is False
    assert response.json()["detail"] == "order contains an unmapped line"
    assert await platform.store.get("orders", "ord_shop_555004") is None
    assert (await platform.store.get("inventory", "ALOE-SERUM-30"))["on_hand"] == 40


async def test_order_inventory_delivery_order_converges(client, app, platform):
    await run_sync(client, app)

    async def send_order(order_id: int, webhook_id: str):
        return await post_webhook(
            client,
            "orders/create",
            webhook_id,
            {
                "id": order_id,
                "financial_status": "paid",
                "updated_at": "2026-08-23T12:00:00Z",
                "line_items": [
                    {"id": 1, "variant_id": 2001, "quantity": 2, "price": "25.00"}
                ],
            },
        )

    await post_webhook(
        client,
        "inventory_levels/update",
        "wh_inventory_first",
        {
            "inventory_item_id": 3001,
            "location_id": 42,
            "available": 38,
            "updated_at": "2026-08-23T12:00:00Z",
        },
    )
    await send_order(555005, "wh_order_second")
    inventory_first = (await platform.store.get("inventory", "ALOE-SERUM-30"))["on_hand"]

    inventory = await platform.store.get("inventory", "ALOE-SERUM-30")
    await platform.store.patch(
        "inventory",
        "ALOE-SERUM-30",
        {"on_hand": 40},
        expected_version=int(inventory["_version"]),
    )
    await send_order(555006, "wh_order_first")
    await post_webhook(
        client,
        "inventory_levels/update",
        "wh_inventory_second",
        {
            "inventory_item_id": 3001,
            "location_id": 42,
            "available": 38,
            "updated_at": "2026-08-23T12:01:00Z",
        },
    )
    order_first = (await platform.store.get("inventory", "ALOE-SERUM-30"))["on_hand"]

    assert inventory_first == order_first == 38


async def test_cancellation_tombstone_prevents_delayed_order_resurrection(client, app, platform):
    await run_sync(client, app)
    cancel = {
        "id": 555007,
        "financial_status": "paid",
        "updated_at": "2026-08-23T12:01:00Z",
        "line_items": [],
    }
    cancelled = await post_webhook(client, "orders/cancelled", "wh_cancel_first", cancel)
    delayed = await post_webhook(
        client,
        "orders/create",
        "wh_create_late",
        {
            **cancel,
            "updated_at": "2026-08-23T12:00:00Z",
            "line_items": [
                {"id": 1, "variant_id": 2001, "quantity": 2, "price": "25.00"}
            ],
        },
    )

    assert cancelled.json()["applied"] is True
    assert delayed.json()["applied"] is False
    assert delayed.json()["detail"] == "order already cancelled"
    assert await platform.store.get("orders", "ord_shop_555007") is None
    state = await platform.store.get("shopify_order_states", "ord_shop_555007")
    assert state["status"] == "cancelled"


async def test_paid_and_cancelled_deliveries_are_each_projected_once(client, app, platform):
    await run_sync(client, app)
    paid = {
        "id": 555008,
        "financial_status": "paid",
        "updated_at": "2026-08-23T12:00:00Z",
        "line_items": [
            {"id": 1, "variant_id": 2001, "quantity": 2, "price": "25.00"}
        ],
    }
    created = await post_webhook(client, "orders/create", "wh_paid_create", paid)
    duplicate_paid = await post_webhook(client, "orders/paid", "wh_paid_topic", paid)
    cancelled = await post_webhook(
        client,
        "orders/cancelled",
        "wh_cancel_after",
        {**paid, "updated_at": "2026-08-23T12:01:00Z"},
    )
    cancel_redelivery = await post_webhook(
        client,
        "orders/cancelled",
        "wh_cancel_after",
        {**paid, "updated_at": "2026-08-23T12:01:00Z"},
    )

    assert created.json()["applied"] is True
    assert duplicate_paid.json()["deduplicated"] is True
    assert cancelled.json()["applied"] is True
    assert cancel_redelivery.json()["deduplicated"] is True
    assert (await platform.store.get("orders", "ord_shop_555008"))["status"] == "cancelled"
    assert (await platform.store.get("inventory", "ALOE-SERUM-30"))["on_hand"] == 40
    assert len(await platform.store.query("events", [("event_type", "==", "order.created")])) == 1
    assert len(await platform.store.query("events", [("event_type", "==", "order.cancelled")])) == 1
