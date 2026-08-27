"""Storefront aggregate read and atomic simulated-purchase contracts."""

import asyncio

import pytest

from .conftest import STORE_ID, seed_commerce

PURCHASE_ID = "9664b9e4-2a85-4c66-a1eb-3427146b0564"


def purchase_body(**overrides):
    body = {
        "purchase_id": PURCHASE_ID,
        "product_id": "p_shampoo",
        "quantity": 2,
    }
    body.update(overrides)
    return body


async def test_storefront_returns_defaults_for_unseeded_store(client):
    response = await client.get("/v1/storefront")
    assert response.status_code == 200
    body = response.json()

    assert body["store_id"] == STORE_ID
    assert body["products"] == []
    assert body["bundles"] == []
    assert body["inventory_by_sku"] == {}
    assert body["purchases_enabled"] is True
    assert body["as_of"]
    # Defaults come from margvia_tools.tools.common.default_storefront().
    storefront = body["storefront"]
    assert storefront["featured_ids"] == []
    assert storefront["product_order"] == []
    assert "checkout_message" in storefront
    assert "free_shipping_threshold" in storefront


async def test_storefront_reflects_persisted_state(client, platform):
    await platform.store.put(
        "products",
        "prod_a",
        {
            "product_id": "prod_a",
            "store_id": STORE_ID,
            "sku": "sku_a",
            "name": "Argan Shampoo",
            "category": "hair",
            "unit_cost": 10.0,
            "price": 24.0,
            "discount_pct": 0.1,
            "elasticity": -1.5,
            "active": True,
            "schema_version": 1,
        },
    )
    await platform.store.put(
        "bundles",
        "bnd_1",
        {
            "bundle_id": "bnd_1",
            "store_id": STORE_ID,
            "name": "Hair Ritual",
            "product_skus": ["sku_a"],
            "bundle_price": 39.0,
            "status": "active",
            "created_at": None,
            "schema_version": 1,
        },
    )
    await platform.store.put(
        "stores",
        STORE_ID,
        {
            "store_id": STORE_ID,
            "storefront": {
                "featured_ids": ["prod_a"],
                "product_order": ["prod_a"],
                "featured_product_id": "prod_a",
                "free_shipping_threshold": 50.0,
                "checkout_message": "Free shipping over $50",
                "checkout_message_template_id": "tmpl_default",
            },
        },
    )

    body = (await client.get("/v1/storefront")).json()
    assert [p["sku"] for p in body["products"]] == ["sku_a"]
    assert [b["bundle_id"] for b in body["bundles"]] == ["bnd_1"]
    assert body["storefront"]["featured_product_id"] == "prod_a"
    assert body["storefront"]["free_shipping_threshold"] == 50.0


async def test_storefront_projects_exact_stock_at_business_time(client, platform):
    await seed_commerce(platform.store)
    await platform.store.patch(
        "inventory",
        "SKU-1",
        {
            "inbound": [
                {
                    "eta": platform.clock.now().date().isoformat(),
                    "quantity": 10,
                }
            ]
        },
    )

    body = (await client.get("/v1/storefront")).json()

    assert body["inventory_by_sku"] == {
        "SKU-1": {"available": 55, "status": "in_stock"},
        "SKU-2": {"available": 80, "status": "in_stock"},
    }
    assert body["purchases_enabled"] is True
    assert body["as_of"].startswith(platform.clock.now().date().isoformat())


async def test_purchase_commits_server_priced_order_inventory_and_root_event(client, platform):
    await seed_commerce(platform.store)

    response = await client.post(
        "/v1/storefront/purchases",
        json=purchase_body(product_id="p_soap", quantity=2),
    )

    assert response.status_code == 201
    assert response.json() == {
        "purchase_id": PURCHASE_ID,
        "order_id": "ord_9e6ccf7cb616",
        "event_id": "evt_9e6ccf7cb616",
        "product_id": "p_soap",
        "sku": "SKU-2",
        "quantity": 2,
        "unit_price": 5.4,
        "total": 10.8,
        "available_after": 78,
        "deduplicated": False,
    }

    order = await platform.store.get("orders", "ord_9e6ccf7cb616")
    assert order["items"] == [
        {
            "sku": "SKU-2",
            "quantity": 2,
            "unit_price": 5.4,
            "unit_cost": 2.0,
            "item_discount": 0.0,
        }
    ]
    inventory = await platform.store.get("inventory", "SKU-2")
    assert inventory["on_hand"] == 78

    event = await platform.store.get("events", "evt_9e6ccf7cb616")
    assert event["event_type"] == "order.created"
    assert event["source"] == "storefront"
    assert event["root_trigger_id"] == event["event_id"]
    assert event["causation_ref"] is None
    assert event["source_context"] == {
        "surface": "product_detail",
        "purchase_id": PURCHASE_ID,
        "product_id": "p_soap",
        "quantity": 2,
    }
    assert event["payload"]["inventory_available_after"] == 78
    assert event["payload"]["net_revenue"] == 10.8

    assert len(platform.bus.published) == 1
    topic, published, attributes = platform.bus.published[0]
    assert topic == platform.settings.topic_commerce_events
    assert published["event_id"] == "evt_9e6ccf7cb616"
    assert attributes["correlation_id"] == event["correlation_id"]


async def test_purchase_replay_is_stable_and_recovers_only_unprocessed_dispatch(client, platform):
    await seed_commerce(platform.store)
    first = await client.post("/v1/storefront/purchases", json=purchase_body())
    original = first.json()
    inventory_after_first = await platform.store.get("inventory", "SKU-1")

    replay = await client.post("/v1/storefront/purchases", json=purchase_body())

    assert replay.status_code == 200
    assert replay.json() == {**original, "deduplicated": True}
    assert (await platform.store.get("inventory", "SKU-1"))["_version"] == (
        inventory_after_first["_version"]
    )
    assert len(platform.bus.published) == 2

    await platform.store.patch(
        "events",
        original["event_id"],
        {"signal_worker": {"state_version": 1}},
    )
    processed_replay = await client.post(
        "/v1/storefront/purchases",
        json=purchase_body(),
    )
    assert processed_replay.status_code == 200
    assert len(platform.bus.published) == 2

    conflict = await client.post(
        "/v1/storefront/purchases",
        json=purchase_body(quantity=3),
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"


@pytest.mark.parametrize(
    ("payload", "status", "code"),
    [
        ({"product_id": "missing"}, 404, "PRODUCT_NOT_FOUND"),
        ({"product_id": "p_shampoo"}, 409, "PRODUCT_INACTIVE"),
    ],
)
async def test_purchase_rejects_missing_or_inactive_product(
    client, platform, payload, status, code
):
    await seed_commerce(platform.store)
    if code == "PRODUCT_INACTIVE":
        await platform.store.patch("products", "p_shampoo", {"active": False})

    response = await client.post(
        "/v1/storefront/purchases",
        json=purchase_body(**payload),
    )

    assert response.status_code == status
    assert response.json()["detail"]["code"] == code
    assert await platform.store.query("orders") == []


async def test_purchase_rejects_missing_or_insufficient_inventory_with_current_available(
    client, platform
):
    await seed_commerce(platform.store)
    await platform.store.put(
        "products",
        "p_no_inventory",
        {
            "product_id": "p_no_inventory",
            "store_id": STORE_ID,
            "sku": "SKU-NONE",
            "name": "No stock",
            "category": "body",
            "unit_cost": 1.0,
            "price": 2.0,
            "discount_pct": 0.0,
            "elasticity": -1.0,
            "active": True,
            "schema_version": 1,
        },
    )

    missing = await client.post(
        "/v1/storefront/purchases",
        json=purchase_body(product_id="p_no_inventory", quantity=1),
    )
    assert missing.status_code == 409
    assert missing.json()["detail"] == {
        "code": "INSUFFICIENT_STOCK",
        "message": "Only 0 units are available.",
        "available": 0,
    }

    await platform.store.patch("inventory", "SKU-1", {"on_hand": 6, "reserved": 5})
    insufficient = await client.post(
        "/v1/storefront/purchases",
        json=purchase_body(quantity=2),
    )
    assert insufficient.status_code == 409
    assert insufficient.json()["detail"]["available"] == 1


async def test_concurrent_last_unit_purchases_cannot_oversell(client, platform):
    await seed_commerce(platform.store)
    await platform.store.patch("inventory", "SKU-1", {"on_hand": 1, "reserved": 0})
    first_body = purchase_body(
        purchase_id="11111111-1111-4111-8111-111111111111",
        quantity=1,
    )
    second_body = purchase_body(
        purchase_id="22222222-2222-4222-8222-222222222222",
        quantity=1,
    )

    responses = await asyncio.gather(
        client.post("/v1/storefront/purchases", json=first_body),
        client.post("/v1/storefront/purchases", json=second_body),
    )

    assert sorted(response.status_code for response in responses) == [201, 409]
    assert (await platform.store.get("inventory", "SKU-1"))["on_hand"] == 0
    assert len(await platform.store.query("orders")) == 1


@pytest.mark.parametrize(
    "payload",
    [
        purchase_body(purchase_id="not-a-uuid"),
        purchase_body(quantity=0),
        purchase_body(quantity=6),
        {**purchase_body(), "unit_price": 0.01},
    ],
)
async def test_purchase_request_rejects_invalid_or_client_owned_fields(client, payload):
    response = await client.post("/v1/storefront/purchases", json=payload)
    assert response.status_code == 422
