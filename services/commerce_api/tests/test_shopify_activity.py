"""Read-only Shopify activity projection for the Scenario Lab."""

from datetime import UTC, datetime

from .conftest import STORE_ID

NOW = datetime(2026, 8, 30, 15, 0, tzinfo=UTC).isoformat()


def _shopify_event() -> dict:
    return {
        "event_id": "evt_shop_order-91",
        "event_type": "order.created",
        "store_id": STORE_ID,
        "entity_ids": ["ord_shop_91", "RS-SHAMPOO-SOLID"],
        "occurred_at": NOW,
        "source": "shopify",
        "source_context": {
            "topic": "orders/paid",
            "shop_domain": "margvia-dev.myshopify.com",
            "webhook_id": "order-91",
        },
        "correlation_id": "corr_shop_91",
        "root_trigger_id": "evt_shop_order-91",
        "causation_ref": None,
        "producer": {"service": "commerce-api", "version": "test"},
        "payload": {
            "order_id": "ord_shop_91",
            "net_revenue": 33.0,
            "items": [
                {
                    "sku": "RS-SHAMPOO-SOLID",
                    "quantity": 2,
                    "unit_price": 16.5,
                    "unit_cost": 4.9,
                }
            ],
        },
        "schema_version": 1,
    }


def _detector_run(name: str, decision: str, reason: str) -> dict:
    return {
        "detector_run_id": f"detector_{name}",
        "detector_name": name,
        "store_id": STORE_ID,
        "goal_id": "goal_1",
        "correlation_id": "corr_shop_91",
        "root_trigger_id": "evt_shop_order-91",
        "causation_ref": {"artifact_type": "event", "artifact_id": "evt_shop_order-91"},
        "input_event_ids": ["evt_shop_order-91"],
        "input_state_version": 3,
        "observed_value": 0.82,
        "threshold_value": 0.65,
        "estimated_impact": 140.0,
        "eligible_actions_count": 4,
        "cooldown_status": "CLEAR",
        "decision": decision,
        "reason_code": reason,
        "evaluated_at": NOW,
        "schema_version": 1,
    }


async def test_disabled_store_returns_a_stable_empty_capability(client):
    response = await client.get("/v1/shopify/activity")

    assert response.status_code == 200
    assert response.json() == {
        "enabled": False,
        "shop_domain": None,
        "items": [],
        "count": 0,
    }


async def test_shopify_event_is_projected_with_every_detector_evaluation(
    client, platform
):
    platform.settings.shopify_enabled = True
    platform.settings.shopify_shop_domain = "margvia-dev.myshopify.com"
    await platform.store.put("events", "evt_shop_order-91", _shopify_event())
    await platform.store.put(
        "detector_runs",
        "detector_inventory_plan_at_risk",
        _detector_run("inventory_plan_at_risk", "TRIGGERED", "THRESHOLD_EXCEEDED"),
    )
    await platform.store.put(
        "detector_runs",
        "detector_margin_floor_at_risk",
        _detector_run("margin_floor_at_risk", "NO_MATERIAL_CHANGE", "BELOW_THRESHOLD"),
    )
    await platform.store.put(
        "events",
        "evt_storefront_1",
        {**_shopify_event(), "event_id": "evt_storefront_1", "source": "storefront"},
    )

    response = await client.get("/v1/shopify/activity?limit=20")

    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is True
    assert body["shop_domain"] == "margvia-dev.myshopify.com"
    assert body["count"] == 1
    assert body["items"] == [
        {
            "event_id": "evt_shop_order-91",
            "event_type": "order.created",
            "occurred_at": NOW,
            "entity_ids": ["ord_shop_91", "RS-SHAMPOO-SOLID"],
            "topic": "orders/paid",
            "provenance": "SHOPIFY_REAL",
            "payload": _shopify_event()["payload"],
            "detector_evaluations": [
                {
                    "detector_name": "inventory_plan_at_risk",
                    "decision": "TRIGGERED",
                    "reason_code": "THRESHOLD_EXCEEDED",
                    "observed_value": 0.82,
                    "threshold_value": 0.65,
                    "estimated_impact": 140.0,
                },
                {
                    "detector_name": "margin_floor_at_risk",
                    "decision": "NO_MATERIAL_CHANGE",
                    "reason_code": "BELOW_THRESHOLD",
                    "observed_value": 0.82,
                    "threshold_value": 0.65,
                    "estimated_impact": 140.0,
                },
            ],
        }
    ]


async def test_only_the_newest_events_up_to_the_limit_come_back(client, platform):
    platform.settings.shopify_enabled = True
    for minute in range(5):
        event_id = f"evt_shop_order-{minute}"
        await platform.store.put(
            "events",
            event_id,
            {
                **_shopify_event(),
                "event_id": event_id,
                "occurred_at": datetime(2026, 8, 30, 15, minute, tzinfo=UTC).isoformat(),
            },
        )

    body = (await client.get("/v1/shopify/activity?limit=2")).json()

    assert [item["event_id"] for item in body["items"]] == [
        "evt_shop_order-4",
        "evt_shop_order-3",
    ]
    assert body["count"] == 2


async def test_the_store_is_never_asked_for_a_whole_collection(client, platform):
    """The Lab polls this while it is open; an unbounded read is the defect here.

    Behaviour alone cannot catch a regression -- sorting the entire collection in
    Python returns the same twenty rows -- so this pins the question asked of the
    store, which is what Firestore bills for.
    """
    platform.settings.shopify_enabled = True
    asked: list[tuple] = []
    inner = platform.store.query

    async def spy(collection, filters=(), **kwargs):
        asked.append((collection, tuple(filters), kwargs))
        return await inner(collection, filters, **kwargs)

    platform.store.query = spy  # type: ignore[method-assign]
    try:
        # More triggers than Firestore lets a single ``in`` filter carry.
        for index in range(35):
            event_id = f"evt_shop_order-{index:02d}"
            await inner.__self__.put(  # type: ignore[attr-defined]
                "events",
                event_id,
                {
                    **_shopify_event(),
                    "event_id": event_id,
                    "occurred_at": datetime(2026, 8, 30, 15, index, tzinfo=UTC).isoformat(),
                },
            )
        body = (await client.get("/v1/shopify/activity?limit=35")).json()
    finally:
        platform.store.query = inner  # type: ignore[method-assign]

    assert body["count"] == 35
    events_calls = [call for call in asked if call[0] == "events"]
    runs_calls = [call for call in asked if call[0] == "detector_runs"]

    # The events read is bounded and narrowed in the store, not in Python.
    assert events_calls, "the projection never queried events"
    for _, filters, kwargs in events_calls:
        assert ("source", "==", "shopify") in filters
        assert kwargs.get("limit") == 35
        assert kwargs.get("order_by") == "occurred_at"

    # The runs read names the triggers it wants, chunked under Firestore's ceiling.
    assert len(runs_calls) == 2, "35 triggers must split into two `in` queries"
    for _, filters, _kwargs in runs_calls:
        in_filters = [f for f in filters if f[1] == "in"]
        assert len(in_filters) == 1
        assert len(in_filters[0][2]) <= 30
