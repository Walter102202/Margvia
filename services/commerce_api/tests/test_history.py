"""Internal history import: the store's past, never its present.

``/internal/history/*`` states what already happened so the detectors have a
baseline on a store connected this morning. None of it moves inventory — the
stock those orders consumed is already absent from what the catalog sync read —
and ``bootstrap-configuration`` loads only what Shopify has no opinion about.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from margvia_commerce.app import create_app
from margvia_commerce.domain.scenario_engine import SCENARIOS_DIR_ENV
from margvia_platform.settings import Settings

from .conftest import INTERNAL_TOKEN, STORE_ID, FixedClock, seed_commerce

HEADERS = {"X-Margvia-Internal": INTERNAL_TOKEN}
ROUTES = (
    "/internal/history/bootstrap-configuration",
    "/internal/history/import",
    "/internal/history/import-shopify-orders",
)


@pytest.fixture
async def seeded(platform):
    await seed_commerce(platform.store)
    return platform


async def test_history_routes_are_internal_only(client):
    for path in ROUTES:
        response = await client.post(path, json={})
        assert response.status_code == 401, path


# --- bootstrap-configuration ----------------------------------------------------------------------


async def test_bootstrap_configuration_loads_only_what_shopify_does_not_hold(
    client, platform, scenario_files, monkeypatch, tmp_path
):
    # The route reads the seed the app was built with, never the environment:
    # a MARGVIA_SCENARIOS_DIR exported in the shell must not change the outcome.
    monkeypatch.setenv(SCENARIOS_DIR_ENV, str(tmp_path / "elsewhere"))

    response = await client.post("/internal/history/bootstrap-configuration", headers=HEADERS)
    assert response.status_code == 200, response.text
    counts = response.json()["counts"]
    assert counts["segments"] == 1
    # The store's own facts arrive by catalog sync, webhook and history import;
    # the demo campaigns target demo products no real store lists.
    assert {
        "products", "inventory", "campaigns", "orders", "sessions", "checkouts"
    }.isdisjoint(counts)

    store_doc = await platform.store.get("stores", STORE_ID)
    assert store_doc["segments"][0]["segment_id"] == "seg_loyal"
    for key in ("storefront", "detector_config", "simulation_config"):
        assert key in store_doc, key
    # The storefront keeps Margvia's configuration but no demo product ids:
    # the model is shown the current storefront, and a real store never
    # listed a demo product.
    storefront = store_doc["storefront"]
    assert storefront["free_shipping_threshold"] == 50.0
    assert (storefront["featured_ids"], storefront["product_order"]) == ([], [])
    assert storefront["featured_product_id"] is None
    for collection in ("products", "inventory", "campaigns", "orders", "sessions", "checkouts"):
        assert await platform.store.query(collection, [("store_id", "==", STORE_ID)]) == []


# --- batch import ---------------------------------------------------------------------------------


BATCH_BODY = {
    "orders": [
        {
            "event_id": "evt_h_o1",
            "occurred_at": "2026-08-01T10:00:00Z",
            "order_id": "ord_h1",
            "items": [{"sku": "SKU-1", "quantity": 3, "unit_price": 20.0, "unit_cost": 8.0}],
        }
    ],
    "sessions": [
        {
            "event_id": "evt_h_s1",
            "occurred_at": "2026-08-01T09:55:00Z",
            "session_id": "ses_h1",
            "viewed_product_ids": ["p_shampoo"],
            "converted": True,
            "order_id": "ord_h1",
        }
    ],
    "checkouts": [
        {
            "event_id": "evt_h_c1",
            "occurred_at": "2026-08-01T09:58:00Z",
            "checkout_id": "chk_h1",
            "session_id": "ses_h1",
            "status": "completed",
            "cart_value": 60.0,
            "order_id": "ord_h1",
        }
    ],
}


async def test_batch_import_states_the_past_without_moving_stock(client, seeded):
    response = await client.post("/internal/history/import", json=BATCH_BODY, headers=HEADERS)
    assert response.status_code == 200, response.text
    assert response.json()["counts"] == {"orders": 1, "sessions": 1, "checkouts": 1, "already_imported": 0}

    order = await seeded.store.get("orders", "ord_h1")
    assert order["items"][0]["quantity"] == 3
    assert await seeded.store.get("sessions", "ses_h1") is not None
    assert await seeded.store.get("checkouts", "chk_h1") is not None
    inventory = await seeded.store.get("inventory", "SKU-1")
    assert (inventory["on_hand"], inventory["reserved"]) == (50, 5)  # untouched


async def test_batch_import_does_not_count_history_it_already_holds(client, seeded):
    """The same batch posted twice (a retry) is stated once: the ingest
    deduplicates every event the log already holds, and the counts say so."""
    await client.post("/internal/history/import", json=BATCH_BODY, headers=HEADERS)
    response = await client.post("/internal/history/import", json=BATCH_BODY, headers=HEADERS)
    assert response.status_code == 200, response.text
    assert response.json()["counts"] == {
        "orders": 0,
        "sessions": 0,
        "checkouts": 0,
        "already_imported": 3,
    }


async def test_batch_import_never_reaches_the_live_bus(client, seeded):
    """The past is recorded, never announced.

    A published ``order.created`` wakes the signal worker: detectors, incidents
    and agent runs would fire on a store's history — against a real store, with
    real tool calls. The events join the immutable log with their causal
    envelope (the detectors read the collections, as they do for the seed), and
    the bus stays silent; the live route keeps publishing.
    """
    response = await client.post("/internal/history/import", json=BATCH_BODY, headers=HEADERS)
    assert response.status_code == 200, response.text
    assert seeded.bus.published == []

    for event_id, event_type in (
        ("evt_h_o1", "order.created"),
        ("evt_h_s1", "session.completed"),
        ("evt_h_c1", "checkout.completed"),
    ):
        event = await seeded.store.get("events", event_id)
        assert event is not None, event_id
        assert event["event_type"] == event_type
        assert event["root_trigger_id"] == event_id
        assert event["correlation_id"]
        assert event["occurred_at"].startswith("2026-08-01T")

    live = await client.post("/v1/orders", json={"items": [{"sku": "SKU-1", "quantity": 1}]})
    assert live.status_code == 200, live.text
    assert [payload["event_type"] for _, payload, _ in seeded.bus.published] == ["order.created"]


async def test_batch_import_refuses_fields_it_does_not_know(client, seeded):
    response = await client.post(
        "/internal/history/import", json={"orders": [], "surprise": 1}, headers=HEADERS
    )
    assert response.status_code == 422


# --- Shopify order import -------------------------------------------------------------------------


def real_store_settings() -> Settings:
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
        shopify_webhook_secret="shpss_test",
        shopify_location_id="gid://shopify/Location/42",
    )


def order_node(
    numeric: int,
    *,
    status: str = "PAID",
    sku: str | None = "SKU-1",
    quantity: int = 2,
    unit: str = "20.00",
    discounted: str | None = None,
) -> dict[str, Any]:
    gross = f"{float(unit) * quantity:.2f}"
    return {
        "id": f"gid://shopify/Order/{numeric}",
        "name": f"#{1000 + numeric}",
        "createdAt": f"2026-08-0{numeric}T12:00:00Z",
        "displayFinancialStatus": status,
        "currentTotalPriceSet": {"shopMoney": {"amount": discounted or gross}},
        "lineItems": {
            "nodes": [
                {
                    "quantity": quantity,
                    "sku": sku,
                    "variant": {"id": f"gid://shopify/ProductVariant/{numeric}", "sku": sku},
                    "discountedTotalSet": {"shopMoney": {"amount": discounted or gross}},
                    "originalUnitPriceSet": {"shopMoney": {"amount": unit}},
                }
            ]
        },
    }


class FakeOrdersClient:
    """Answers the order-history query one page per call, like the Admin API.

    ``end_cursors`` overrides the cursor a page hands back (by page index) to
    shape a broken pageInfo: ``None`` or a repeat of the cursor just used.
    """

    def __init__(
        self,
        pages: list[list[dict[str, Any]]],
        *,
        end_cursors: dict[int, str | None] | None = None,
    ) -> None:
        self.pages = pages
        self.end_cursors = end_cursors or {}
        self.calls: list[dict[str, Any]] = []

    async def graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        self.calls.append(dict(variables or {}))
        index = len(self.calls) - 1
        return {
            "orders": {
                "pageInfo": {
                    "hasNextPage": index + 1 < len(self.pages),
                    "endCursor": self.end_cursors.get(index, f"cursor-{index + 1}"),
                },
                "nodes": self.pages[index],
            }
        }


@pytest.fixture
async def real_store(platform):
    """The commerce app with the real-store flag on, the store seeded and the clock pinned."""
    await seed_commerce(platform.store)
    platform.settings = real_store_settings()
    platform.clock = FixedClock(datetime(2026, 8, 22, 12, 0, tzinfo=UTC))
    app = create_app(platform)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://commerce") as client:
        yield app, client


async def test_shopify_import_is_refused_with_the_flag_off(client, seeded):
    response = await client.post("/internal/history/import-shopify-orders", headers=HEADERS)
    assert response.status_code == 409


async def test_shopify_import_needs_the_client_the_app_holds(real_store):
    app, client = real_store
    app.state.shopify_client = None
    response = await client.post("/internal/history/import-shopify-orders", headers=HEADERS)
    assert response.status_code == 503


async def test_shopify_import_reads_paid_orders_across_pages_without_moving_stock(
    real_store, platform
):
    app, client = real_store
    fake = FakeOrdersClient(
        [
            [
                order_node(1, discounted="36.00"),  # 2 x 20.00 with 4.00 off
                order_node(2, status="PENDING"),
            ],
            [
                order_node(3, sku=None),  # a line Margvia cannot attribute
                order_node(4, sku="SKU-2", quantity=1, unit="6.00"),
            ],
        ]
    )
    app.state.shopify_client = fake

    response = await client.post(
        "/internal/history/import-shopify-orders?days=30", headers=HEADERS
    )
    assert response.status_code == 200, response.text
    assert response.json()["counts"] == {
        "orders": 2,
        "already_imported": 0,
        "skipped_unpaid": 1,
        "skipped_unlinked": 1,
        "skipped_malformed": 0,
        "line_items": 2,
    }

    # paging: the second call continues from the first page's cursor
    assert [call["after"] for call in fake.calls] == [None, "cursor-1"]
    assert fake.calls[0]["first"] == 50
    # ?days=30 reaches the query: thirty days before the pinned 2026-08-22
    assert fake.calls[0]["query"] == "created_at:>=2026-07-23 financial_status:paid"

    imported = await platform.store.get("orders", "ord_shop_1")
    assert imported["items"][0]["quantity"] == 2
    assert imported["items"][0]["item_discount"] == 4.0
    assert await platform.store.get("orders", "ord_shop_2") is None
    assert await platform.store.get("orders", "ord_shop_3") is None
    assert await platform.store.get("orders", "ord_shop_4") is not None
    # the stock those orders consumed is already absent from the synced quantity
    for sku, on_hand in (("SKU-1", 50), ("SKU-2", 80)):
        assert (await platform.store.get("inventory", sku))["on_hand"] == on_hand


async def test_shopify_import_never_reaches_the_live_bus(real_store, platform):
    """Back-dated real orders land in the log with their causal fields; none is published."""
    app, client = real_store
    app.state.shopify_client = FakeOrdersClient([[order_node(1), order_node(2)]])

    response = await client.post("/internal/history/import-shopify-orders", headers=HEADERS)
    assert response.status_code == 200, response.text
    assert response.json()["counts"]["orders"] == 2
    assert platform.bus.published == []

    for numeric in (1, 2):
        event = await platform.store.get("events", f"evt_shop_history_{numeric}")
        assert event is not None, numeric
        assert event["event_type"] == "order.created"
        assert event["source"] == "shopify_history"
        assert event["root_trigger_id"] == f"evt_shop_history_{numeric}"
        assert event["correlation_id"]
        assert event["entity_ids"] == [f"ord_shop_{numeric}", "SKU-1"]
        assert event["occurred_at"].startswith(f"2026-08-0{numeric}T12:00:00")


async def test_shopify_import_does_not_count_an_order_it_already_holds(real_store, platform):
    """Run twice — a retry, a wider window — the import states what it added,
    not what Shopify answered: an order the log already holds is a replay the
    ingest deduplicates, and the counts say so instead of calling it imported."""
    app, client = real_store
    app.state.shopify_client = FakeOrdersClient([[order_node(1), order_node(2)]])
    first = await client.post("/internal/history/import-shopify-orders", headers=HEADERS)
    assert first.json()["counts"]["orders"] == 2

    app.state.shopify_client = FakeOrdersClient(
        [[order_node(1), order_node(2), order_node(3, sku="SKU-2", quantity=1, unit="6.00")]]
    )
    second = await client.post("/internal/history/import-shopify-orders", headers=HEADERS)
    assert second.status_code == 200, second.text
    assert second.json()["counts"] == {
        "orders": 1,
        "already_imported": 2,
        "skipped_unpaid": 0,
        "skipped_unlinked": 0,
        "skipped_malformed": 0,
        "line_items": 1,
    }
    assert len(await platform.store.query("orders")) == 3


@pytest.mark.parametrize(
    ("end_cursors", "calls"),
    [
        pytest.param({0: None}, 1, id="no-cursor"),
        pytest.param({1: "cursor-1"}, 2, id="repeated-cursor"),
    ],
)
async def test_shopify_import_stops_on_a_page_that_cannot_be_followed(
    real_store, platform, end_cursors, calls
):
    """``hasNextPage`` with no usable ``endCursor`` must not loop forever.

    The same guard the catalog sync has: a falsy cursor, or one that repeats
    the cursor just used, would re-request the same page until the process
    dies. The pages read so far stay imported; the loop raises instead.
    """
    app, client = real_store
    fake = FakeOrdersClient(
        [[order_node(1)], [order_node(2)], [order_node(3)]], end_cursors=end_cursors
    )
    app.state.shopify_client = fake

    with pytest.raises(ValueError, match="endCursor"):
        await client.post("/internal/history/import-shopify-orders", headers=HEADERS)

    assert len(fake.calls) == calls
    assert await platform.store.get("orders", "ord_shop_1") is not None


async def test_shopify_import_counts_a_malformed_node_instead_of_aborting_the_page(
    real_store, platform
):
    """One node Margvia cannot read must not take the rest of the page with it."""
    app, client = real_store
    no_created_at = {**order_node(1), "createdAt": None}
    no_id = {**order_node(2), "id": None}
    zero_quantity = order_node(3, quantity=0)
    app.state.shopify_client = FakeOrdersClient(
        [[no_created_at, no_id, zero_quantity, order_node(4)]]
    )

    response = await client.post("/internal/history/import-shopify-orders", headers=HEADERS)
    assert response.status_code == 200, response.text
    assert response.json()["counts"] == {
        "orders": 1,
        "already_imported": 0,
        "skipped_unpaid": 0,
        "skipped_unlinked": 0,
        "skipped_malformed": 3,
        "line_items": 1,
    }
    assert await platform.store.get("orders", "ord_shop_4") is not None
    assert len(await platform.store.query("orders", [("store_id", "==", STORE_ID)])) == 1


async def test_shopify_import_skips_an_order_for_a_sku_the_catalog_does_not_hold(
    real_store, platform
):
    """A product archived since the sale is not in the synced catalog.

    Its SKU cannot be priced at cost, so the order is unlinked — counted and
    skipped, like a line without a SKU — rather than a 422 that aborts the
    whole import.
    """
    app, client = real_store
    app.state.shopify_client = FakeOrdersClient(
        [[order_node(1, sku="RS-ARCHIVED"), order_node(2, sku="SKU-2", unit="6.00")]]
    )

    response = await client.post("/internal/history/import-shopify-orders", headers=HEADERS)
    assert response.status_code == 200, response.text
    assert response.json()["counts"] == {
        "orders": 1,
        "already_imported": 0,
        "skipped_unpaid": 0,
        "skipped_unlinked": 1,
        "skipped_malformed": 0,
        "line_items": 1,
    }
    assert await platform.store.get("orders", "ord_shop_1") is None
    assert await platform.store.get("orders", "ord_shop_2") is not None
