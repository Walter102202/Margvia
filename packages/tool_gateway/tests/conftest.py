"""Fixtures for tool-gateway tests: in-memory platform, recording bus, seed data.

Two platforms live here. The default one is the simulated store every tool test
uses, where ``ApplyInput.shopify is None``. The ``shopify_*`` fixtures build the
same seeded world in real-store mode, with a fake Admin API recording what the
writer issues — the only way to assert that a decision reaches the merchant's
shop without a live store.
"""

from typing import Any

import pytest
from margvia_domain.ids import new_id
from margvia_platform.local.clock import SystemClock
from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.ports import Platform
from margvia_platform.settings import Settings
from margvia_tools.executor import ToolCallRequest, ToolGateway
from margvia_tools.shopify.operations import OPERATIONS

STORE_ID = "demo_store"
PRODUCER_VERSION = "test-0.1.0"
SHOPIFY_LOCATION_GID = "gid://shopify/Location/42"
SHOPIFY_DISCOUNT_GID = "gid://shopify/DiscountAutomaticNode/1"


class RecordingBus:
    """EventBus fake that records every publish instead of delivering it."""

    def __init__(self) -> None:
        self.published: list[tuple[str, dict, dict[str, str]]] = []

    async def publish(self, topic: str, payload: dict, attributes: dict[str, str]) -> None:
        self.published.append((topic, payload, dict(attributes)))


class NullTaskQueue:
    """TaskQueue fake; the gateway never enqueues tasks."""

    async def enqueue(
        self,
        queue: str,
        target_url: str,
        payload: dict,
        delay_seconds: float,
        headers: dict[str, str],
    ) -> str:
        raise AssertionError("the tool gateway must not enqueue tasks")


def seed_documents() -> dict[str, dict[str, dict[str, Any]]]:
    """Deterministic seed: products, inventory, a bundle, a campaign, the store doc."""
    products = {
        "p_shampoo": {
            "product_id": "p_shampoo",
            "store_id": STORE_ID,
            "sku": "SKU-SHAMPOO",
            "name": "Herbal Shampoo",
            "category": "hair",
            "unit_cost": 6.0,
            "price": 15.0,
            "discount_pct": 0.0,
            "elasticity": -1.4,
            "active": True,
            "schema_version": 1,
        },
        "p_conditioner": {
            "product_id": "p_conditioner",
            "store_id": STORE_ID,
            "sku": "SKU-COND",
            "name": "Silk Conditioner",
            "category": "hair",
            "unit_cost": 5.0,
            "price": 14.0,
            "discount_pct": 0.1,
            "elasticity": -1.2,
            "active": True,
            "schema_version": 1,
        },
        "p_soap": {
            "product_id": "p_soap",
            "store_id": STORE_ID,
            "sku": "SKU-SOAP",
            "name": "Charcoal Soap",
            "category": "body",
            "unit_cost": 2.0,
            "price": 6.0,
            "discount_pct": 0.0,
            "elasticity": -1.8,
            "active": True,
            "schema_version": 1,
        },
        "p_retired": {
            "product_id": "p_retired",
            "store_id": STORE_ID,
            "sku": "SKU-RETIRED",
            "name": "Discontinued Balm",
            "category": "skin",
            "unit_cost": 3.0,
            "price": 9.0,
            "discount_pct": 0.0,
            "elasticity": -1.0,
            "active": False,
            "schema_version": 1,
        },
    }
    inventory = {
        "SKU-SHAMPOO": {
            "sku": "SKU-SHAMPOO",
            "store_id": STORE_ID,
            "on_hand": 40,
            "reserved": 5,
            "safety_stock": 5,
            "inbound": [],
            "stocked_at": None,
            "schema_version": 1,
        },
        "SKU-COND": {
            "sku": "SKU-COND",
            "store_id": STORE_ID,
            "on_hand": 30,
            "reserved": 0,
            "safety_stock": 5,
            "inbound": [],
            "stocked_at": None,
            "schema_version": 1,
        },
        "SKU-SOAP": {
            "sku": "SKU-SOAP",
            "store_id": STORE_ID,
            "on_hand": 0,
            "reserved": 0,
            "safety_stock": 0,
            "inbound": [],
            "stocked_at": None,
            "schema_version": 1,
        },
    }
    bundles = {
        "bnd_hairduo": {
            "bundle_id": "bnd_hairduo",
            "store_id": STORE_ID,
            "name": "Hair Duo",
            "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
            "bundle_price": 25.0,
            "status": "active",
            "created_at": None,
            "schema_version": 1,
        },
        "bnd_paused": {
            "bundle_id": "bnd_paused",
            "store_id": STORE_ID,
            "name": "Retired Set",
            "product_skus": ["SKU-SHAMPOO", "SKU-SOAP"],
            "bundle_price": 18.0,
            "status": "paused",
            "created_at": None,
            "schema_version": 1,
        },
    }
    campaigns = {
        "cmp_loyal": {
            "campaign_id": "cmp_loyal",
            "store_id": STORE_ID,
            "name": "Loyalty push",
            "segment_id": "seg_loyal",
            "status": "active",
            "budget": 50.0,
            "spend": 12.0,
            "attributable_revenue": 80.0,
            "recipients": 200,
            "conversions": 9,
            "started_at": None,
            "paused_at": None,
            "offer": {},
            "schema_version": 1,
        },
    }
    stores = {
        STORE_ID: {
            "store_id": STORE_ID,
            "storefront": {
                "featured_ids": ["p_shampoo"],
                "product_order": ["p_shampoo", "p_conditioner", "p_soap"],
                "featured_product_id": "p_shampoo",
                "free_shipping_threshold": 50.0,
                "checkout_message": "",
                "checkout_message_template_id": None,
            },
            "shipping_threshold_range": {"min": 10.0, "max": 100.0},
            "approved_checkout_templates": ["free_shipping_nudge", "reassurance"],
            "segments": [
                {"segment_id": "seg_loyal", "name": "Loyal", "allowlisted": True, "size": 500},
                {"segment_id": "seg_cold", "name": "Cold", "allowlisted": False, "size": 900},
            ],
            "schema_version": 1,
        },
    }
    return {
        "products": products,
        "inventory": inventory,
        "bundles": bundles,
        "campaigns": campaigns,
        "stores": stores,
    }


def shopify_link_documents() -> dict[str, dict[str, Any]]:
    """One catalog link per seeded SKU: the identity the writer joins through."""
    return {
        sku: {
            "store_id": STORE_ID,
            "sku": sku,
            "product_gid": f"gid://shopify/Product/{index}",
            "variant_gid": f"gid://shopify/ProductVariant/{index}",
            "inventory_item_gid": f"gid://shopify/InventoryItem/{index}",
            "location_gid": SHOPIFY_LOCATION_GID,
            "active": True,
        }
        for index, sku in enumerate(("SKU-SHAMPOO", "SKU-COND", "SKU-SOAP"), start=1)
    }


class RecordingShopify:
    """Admin API fake that records every operation the writer issues.

    Every mutation is answered with the discount node the discount operations
    read their created id back from; no other payload field is inspected by the
    tools these fixtures drive.
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def graphql(
        self, query: str, variables: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        operation = next(op for op in OPERATIONS.values() if op.mutation == query)
        self.calls.append((operation.name, dict(variables or {})))
        return {
            operation.payload_key: {
                "automaticDiscountNode": {"id": SHOPIFY_DISCOUNT_GID},
                "userErrors": [],
            }
        }

    def only_call(self, operation: str) -> dict[str, Any]:
        """Variables of the one call to ``operation``, asserting it happened once."""
        matches = [variables for name, variables in self.calls if name == operation]
        assert len(matches) == 1, f"expected one {operation} call, got {len(matches)}"
        return matches[0]


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, store_id=STORE_ID)


@pytest.fixture
def shopify_settings() -> Settings:
    """Settings that put the gateway in real-store mode."""
    return Settings(
        _env_file=None,
        store_id=STORE_ID,
        shopify_enabled=True,
        shopify_shop_domain="margvia-dev.myshopify.com",
        shopify_admin_token="test-token",
        shopify_webhook_secret="test-secret",
        shopify_location_id=SHOPIFY_LOCATION_GID,
    )


@pytest.fixture
def bus() -> RecordingBus:
    return RecordingBus()


@pytest.fixture
async def platform(settings: Settings, bus: RecordingBus) -> Platform:
    store = InMemoryDocumentStore()
    for collection, docs in seed_documents().items():
        for doc_id, doc in docs.items():
            await store.put(collection, doc_id, doc)
    return Platform(
        settings=settings, store=store, bus=bus, tasks=NullTaskQueue(), clock=SystemClock()
    )


@pytest.fixture
def gateway(platform: Platform) -> ToolGateway:
    return ToolGateway(platform, PRODUCER_VERSION)


@pytest.fixture
def shopify_api() -> RecordingShopify:
    return RecordingShopify()


@pytest.fixture
async def shopify_platform(shopify_settings: Settings, bus: RecordingBus) -> Platform:
    store = InMemoryDocumentStore()
    documents = {**seed_documents(), "shopify_links": shopify_link_documents()}
    for collection, docs in documents.items():
        for doc_id, doc in docs.items():
            await store.put(collection, doc_id, doc)
    return Platform(
        settings=shopify_settings,
        store=store,
        bus=bus,
        tasks=NullTaskQueue(),
        clock=SystemClock(),
    )


@pytest.fixture
def shopify_gateway(shopify_platform: Platform, shopify_api: RecordingShopify) -> ToolGateway:
    return ToolGateway(shopify_platform, PRODUCER_VERSION, shopify_api)


def make_request(tool: str, parameters: dict, **overrides: Any) -> ToolCallRequest:
    """Build a fully-populated ToolCallRequest with fresh ids."""
    fields: dict[str, Any] = {
        "tool": tool,
        "parameters": parameters,
        "action_id": new_id("act"),
        "plan_id": "plan_test0000001",
        "goal_id": "goal_test0000001",
        "incident_id": "inc_test00000001",
        "signal_id": "sig_test00000001",
        "workflow_run_id": "run_test00000001",
        "tool_call_id": new_id("tc"),
        "correlation_id": "corr_test0000001",
        "root_trigger_id": "evt_root00000001",
        "idempotency_key": new_id("tc"),
        "expected_resource_version": None,
    }
    fields.update(overrides)
    return ToolCallRequest(**fields)
