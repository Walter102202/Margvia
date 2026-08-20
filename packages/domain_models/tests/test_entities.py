"""Commerce entity tests (seeded demo store shapes, PRD sections 4 and 20)."""

from datetime import UTC, datetime

import pytest
from margvia_domain.entities import (
    Bundle,
    Campaign,
    Checkout,
    CustomerSegment,
    InventoryItem,
    Order,
    OrderItem,
    Product,
    StorefrontConfig,
    WebSession,
)
from pydantic import ValidationError


def test_product_fields_and_bounds():
    product = Product(
        product_id="sku_shampoo_500",
        store_id="demo_store",
        sku="sku_shampoo_500",
        name="Hydrating Shampoo 500ml",
        category="hair",
        unit_cost=6.50,
        price=14.90,
        elasticity=-1.4,
    )
    assert product.discount_pct == 0.0
    assert product.active is True
    with pytest.raises(ValidationError):  # elasticity must be negative
        Product.model_validate(product.model_dump() | {"elasticity": 0.5})


def test_inventory_available_property():
    item = InventoryItem(
        sku="sku_shampoo_500",
        store_id="demo_store",
        on_hand=50,
        reserved=8,
        safety_stock=10,
        inbound=[{"eta": "2026-08-29", "quantity": 40}],
    )
    assert item.available == 42
    dumped = item.model_dump(mode="json")
    assert dumped["inbound"] == [{"eta": "2026-08-29", "quantity": 40}]
    assert "available" not in dumped  # derived, not persisted


def test_order_requires_items():
    with pytest.raises(ValidationError):
        Order(
            order_id="ord_1",
            store_id="demo_store",
            items=[],
            occurred_at=datetime(2026, 8, 25, 14, 32, tzinfo=UTC),
        )
    order = Order(
        order_id="ord_1",
        store_id="demo_store",
        session_id="ses_9",
        items=[
            OrderItem(
                sku="sku_shampoo_500", quantity=2, unit_price=14.90, unit_cost=6.50,
                item_discount=1.50,
            )
        ],
        occurred_at=datetime(2026, 8, 25, 14, 32, tzinfo=UTC),
    )
    assert order.status == "created"
    assert order.items[0].item_discount == 1.50


def test_checkout_states():
    checkout = Checkout(
        checkout_id="chk_1",
        store_id="demo_store",
        session_id="ses_9",
        started_at=datetime(2026, 8, 25, 14, 31, tzinfo=UTC),
        status="abandoned",
        abandon_reason="shipping_cost",
        cart_value=39.80,
    )
    assert checkout.model_dump(mode="json")["abandon_reason"] == "shipping_cost"
    with pytest.raises(ValidationError):
        Checkout.model_validate(checkout.model_dump() | {"status": "exploded"})


def test_web_session_defaults():
    session = WebSession(
        session_id="ses_9",
        store_id="demo_store",
        started_at=datetime(2026, 8, 25, 14, 30, tzinfo=UTC),
    )
    assert session.converted is False
    assert session.viewed_product_ids == []


def test_campaign_and_segment():
    campaign = Campaign(
        campaign_id="cmp_1",
        store_id="demo_store",
        name="Hair care weekend push",
        segment_id="seg_repeat_buyers",
        status="active",
        budget=120.0,
        spend=35.0,
        recipients=180,
        conversions=9,
        started_at=datetime(2026, 8, 24, 12, 0, tzinfo=UTC),
    )
    assert campaign.attributable_revenue == 0.0
    segment = CustomerSegment(
        segment_id="seg_repeat_buyers", store_id="demo_store", name="Repeat buyers", size=420
    )
    assert segment.allowlisted is True


def test_bundle_requires_two_products():
    with pytest.raises(ValidationError):
        Bundle(
            bundle_id="bnd_1",
            store_id="demo_store",
            name="Solo bundle",
            product_skus=["sku_a"],
            bundle_price=20.0,
        )
    bundle = Bundle(
        bundle_id="bnd_1",
        store_id="demo_store",
        name="Hair duo",
        product_skus=["sku_a", "sku_b"],
        bundle_price=24.90,
    )
    assert bundle.status == "active"


def test_storefront_config_defaults_and_forbid_extra():
    config = StorefrontConfig(store_id="demo_store", product_order=["sku_a", "sku_b"])
    assert config.free_shipping_threshold is None
    assert config.checkout_message == ""
    with pytest.raises(ValidationError):
        StorefrontConfig.model_validate({"store_id": "demo_store", "theme": "dark"})
