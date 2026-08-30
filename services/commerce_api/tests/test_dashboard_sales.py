"""Daily sales history exposed to the Merchant Console."""

from datetime import date

from margvia_commerce.domain.dashboard_service import build_daily_sales

from .conftest import FixedClock


async def _seed_sales(platform) -> None:
    products = [
        ("prod_hair", "HAIR-1", "hair"),
        ("prod_skin", "SKIN-1", "skin"),
        ("prod_body", "BODY-1", "body"),
    ]
    for product_id, sku, category in products:
        await platform.store.put(
            "products",
            product_id,
            {
                "product_id": product_id,
                "store_id": platform.settings.store_id,
                "sku": sku,
                "category": category,
            },
        )

    await platform.store.put(
        "orders",
        "order_aug_18",
        {
            "order_id": "order_aug_18",
            "store_id": platform.settings.store_id,
            "status": "created",
            "occurred_at": "2026-08-18T16:30:00+00:00",
            "items": [
                {
                    "sku": "HAIR-1",
                    "quantity": 2,
                    "unit_price": 18.0,
                    "unit_cost": 6.5,
                    "item_discount": 2.0,
                },
                {
                    "sku": "SKIN-1",
                    "quantity": 1,
                    "unit_price": 42.0,
                    "unit_cost": 16.0,
                    "item_discount": 0.0,
                },
            ],
        },
    )
    await platform.store.put(
        "orders",
        "order_aug_19",
        {
            "order_id": "order_aug_19",
            "store_id": platform.settings.store_id,
            "status": "created",
            "occurred_at": "2026-08-19T10:00:00+00:00",
            "items": [
                {
                    "sku": "BODY-1",
                    "quantity": 3,
                    "unit_price": 11.0,
                    "unit_cost": 5.5,
                    "item_discount": 0.0,
                }
            ],
        },
    )
    await platform.store.put(
        "orders",
        "order_cancelled",
        {
            "order_id": "order_cancelled",
            "store_id": platform.settings.store_id,
            "status": "cancelled",
            "occurred_at": "2026-08-19T11:00:00+00:00",
            "items": [
                {
                    "sku": "HAIR-1",
                    "quantity": 50,
                    "unit_price": 18.0,
                    "unit_cost": 6.5,
                    "item_discount": 0.0,
                }
            ],
        },
    )


async def test_custom_sales_range_aggregates_revenue_by_category(platform, client):
    """Catches category joins, discount math, cancelled orders and missing zero days."""
    await _seed_sales(platform)

    response = await client.get(
        "/v1/dashboard/sales",
        params={"start_date": "2026-08-18", "end_date": "2026-08-20"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "currency": "USD",
        "start_date": "2026-08-18",
        "end_date": "2026-08-20",
        "categories": ["hair", "skin", "body"],
        "days": [
            {
                "date": "2026-08-18",
                "total_cents": 7600,
                "by_category_cents": {"hair": 3400, "skin": 4200, "body": 0},
            },
            {
                "date": "2026-08-19",
                "total_cents": 3300,
                "by_category_cents": {"hair": 0, "skin": 0, "body": 3300},
            },
            {
                "date": "2026-08-20",
                "total_cents": 0,
                "by_category_cents": {"hair": 0, "skin": 0, "body": 0},
            },
        ],
    }


async def test_sales_default_is_seven_calendar_days_ending_today(platform, client):
    """Catches an off-by-one default window or a range anchored to stale orders."""
    platform.clock = FixedClock()

    response = await client.get("/v1/dashboard/sales")

    assert response.status_code == 200
    body = response.json()
    assert body["start_date"] == "2026-08-16"
    assert body["end_date"] == "2026-08-22"
    assert [row["date"] for row in body["days"]] == [
        "2026-08-16",
        "2026-08-17",
        "2026-08-18",
        "2026-08-19",
        "2026-08-20",
        "2026-08-21",
        "2026-08-22",
    ]


async def test_sales_default_ends_on_the_snapshot_business_day(platform, client):
    """Catches presets drifting behind Scenario Lab's simulated business date."""
    platform.clock = FixedClock()
    await platform.store.put(
        "business_snapshots",
        f"current_{platform.settings.store_id}",
        {
            "store_id": platform.settings.store_id,
            "as_of": "2026-08-27T08:19:00+00:00",
        },
    )

    response = await client.get("/v1/dashboard/sales")

    assert response.status_code == 200
    body = response.json()
    assert body["start_date"] == "2026-08-21"
    assert body["end_date"] == "2026-08-27"
    assert body["days"][-1]["date"] == "2026-08-27"


async def test_invalid_snapshot_business_day_falls_back_consistently(platform, client):
    """Catches the chart and visible AS OF falling back to different dates."""
    platform.clock = FixedClock()
    await platform.store.put(
        "business_snapshots",
        f"current_{platform.settings.store_id}",
        {
            "store_id": platform.settings.store_id,
            "as_of": "9999-12-31T00:00:00+00:00",
        },
    )

    dashboard_response = await client.get("/v1/dashboard")
    sales_response = await client.get("/v1/dashboard/sales")

    assert dashboard_response.status_code == 200
    assert dashboard_response.json()["as_of"] == "2026-08-22T12:00:00+00:00"
    assert sales_response.status_code == 200
    assert sales_response.json()["end_date"] == "2026-08-22"


async def test_sales_accepts_the_thirty_day_query_sent_by_the_console(platform, client):
    """Catches strict literal parsing that rejects normal HTTP query strings."""
    platform.clock = FixedClock()

    response = await client.get("/v1/dashboard/sales", params={"days": 30})

    assert response.status_code == 200
    body = response.json()
    assert body["start_date"] == "2026-07-24"
    assert body["end_date"] == "2026-08-22"
    assert len(body["days"]) == 30


async def test_sales_custom_range_requires_both_dates(client):
    """Catches silently applying a partial custom range with surprising dates."""
    response = await client.get(
        "/v1/dashboard/sales", params={"start_date": "2026-08-18"}
    )

    assert response.status_code == 422


async def test_sales_custom_range_rejects_reversed_dates(client):
    """Catches negative ranges that would otherwise return a misleading empty chart."""
    response = await client.get(
        "/v1/dashboard/sales",
        params={"start_date": "2026-08-20", "end_date": "2026-08-18"},
    )

    assert response.status_code == 422


async def test_sales_custom_range_rejects_more_than_one_year(client):
    """Catches custom ranges large enough to exhaust the daily bucket builder."""
    response = await client.get(
        "/v1/dashboard/sales",
        params={"start_date": "2025-01-01", "end_date": "2026-01-02"},
    )

    assert response.status_code == 422


async def test_sales_custom_range_rejects_the_maximum_date(client):
    """Catches date.max overflow when the service computes an exclusive upper bound."""
    response = await client.get(
        "/v1/dashboard/sales",
        params={"start_date": "9999-12-31", "end_date": "9999-12-31"},
    )

    assert response.status_code == 422


async def test_sales_order_query_is_store_scoped_and_uses_deployed_index(platform):
    """Catches cross-tenant reads and ordering that misses the Firestore composite index."""

    class RecordingStore:
        def __init__(self, inner) -> None:
            self.inner = inner
            self.queries: list[dict] = []

        async def query(
            self,
            collection,
            filters=(),
            *,
            order_by=None,
            descending=False,
            limit=None,
        ):
            self.queries.append(
                {
                    "collection": collection,
                    "filters": list(filters),
                    "order_by": order_by,
                    "descending": descending,
                }
            )
            return await self.inner.query(
                collection,
                filters,
                order_by=order_by,
                descending=descending,
                limit=limit,
            )

    recording = RecordingStore(platform.store)
    platform.store = recording

    await build_daily_sales(platform, date(2026, 8, 16), date(2026, 8, 22))

    orders_query = next(
        query for query in recording.queries if query["collection"] == "orders"
    )
    assert orders_query == {
        "collection": "orders",
        "filters": [
            ("store_id", "==", platform.settings.store_id),
            ("occurred_at", ">=", "2026-08-16T00:00:00+00:00"),
            ("occurred_at", "<", "2026-08-23T00:00:00+00:00"),
        ],
        "order_by": "occurred_at",
        "descending": True,
    }


async def test_sales_total_cents_equals_the_sum_of_fractional_category_lines(
    platform, client
):
    """Catches independent rounding that makes stacked segments disagree with totals."""
    for product_id, sku, category in (
        ("prod_fraction_hair", "FRACTION-HAIR", "hair"),
        ("prod_fraction_skin", "FRACTION-SKIN", "skin"),
    ):
        await platform.store.put(
            "products",
            product_id,
            {
                "product_id": product_id,
                "store_id": platform.settings.store_id,
                "sku": sku,
                "category": category,
            },
        )
    await platform.store.put(
        "orders",
        "order_fractional_cents",
        {
            "order_id": "order_fractional_cents",
            "store_id": platform.settings.store_id,
            "status": "created",
            "occurred_at": "2026-08-18T12:00:00+00:00",
            "items": [
                {
                    "sku": "FRACTION-HAIR",
                    "quantity": 1,
                    "unit_price": "0.005",
                    "unit_cost": 0,
                    "item_discount": 0,
                },
                {
                    "sku": "FRACTION-SKIN",
                    "quantity": 1,
                    "unit_price": "0.005",
                    "unit_cost": 0,
                    "item_discount": 0,
                },
            ],
        },
    )

    response = await client.get(
        "/v1/dashboard/sales",
        params={"start_date": "2026-08-18", "end_date": "2026-08-18"},
    )

    assert response.status_code == 200
    day = response.json()["days"][0]
    assert day["by_category_cents"] == {"hair": 1, "skin": 1}
    assert day["total_cents"] == 2
    assert day["total_cents"] == sum(day["by_category_cents"].values())


async def test_sales_days_are_cut_where_the_run_cuts_them(platform):
    """A run anchored at 08:00 makes 01:00 orders part of the previous trading day —
    the same day the Lab's cards and the morning brief count them in."""
    store_id = platform.settings.store_id
    await platform.store.put(
        "scenario_runs",
        "scn_open",
        {
            "scenario_run_id": "scn_open",
            "store_id": store_id,
            "status": "running",
            "virtual_start": "2026-08-19T08:00:00+00:00",
        },
    )
    for order_id, occurred_at in (
        ("ord_morning", "2026-08-19T09:00:00+00:00"),
        ("ord_after_midnight", "2026-08-20T01:00:00+00:00"),
        ("ord_next_day", "2026-08-20T08:30:00+00:00"),
    ):
        await platform.store.put(
            "orders",
            order_id,
            {
                "order_id": order_id,
                "store_id": store_id,
                "status": "created",
                "occurred_at": occurred_at,
                "items": [{"sku": "X", "quantity": 1, "unit_price": 10.0, "item_discount": 0.0}],
            },
        )

    sales = await build_daily_sales(platform, date(2026, 8, 19), date(2026, 8, 20))

    totals = {row["date"]: row["total_cents"] for row in sales["days"]}
    assert totals == {"2026-08-19": 2000, "2026-08-20": 1000}
