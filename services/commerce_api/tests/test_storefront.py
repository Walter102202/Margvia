"""GET /v1/storefront — aggregate read for the shop UI (PRD section 22.5)."""

from .conftest import STORE_ID


async def test_storefront_returns_defaults_for_unseeded_store(client):
    response = await client.get("/v1/storefront")
    assert response.status_code == 200
    body = response.json()

    assert body["store_id"] == STORE_ID
    assert body["products"] == []
    assert body["bundles"] == []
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
