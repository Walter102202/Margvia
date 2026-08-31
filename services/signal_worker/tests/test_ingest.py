"""Ingestion tests: idempotency, detector persistence, incident dedup, publishing."""

from __future__ import annotations

from datetime import timedelta

import pytest
from margvia_detectors import DetectorConfig, MaterialityConfig
from margvia_signals.ingest import MARKER_FIELD, handle
from margvia_signals.state import (
    load_cooldowns,
    load_detector_config,
    pointer_doc_id,
)

from .conftest import (
    NOW,
    STORE_ID,
    campaign_doc,
    inventory_doc,
    line,
    make_event,
    make_goal,
    order_doc,
    product_doc,
    seed,
)

MARGIN_KEY = f"margin_floor_at_risk:{STORE_ID}"


async def seed_low_margin(platform, *, with_goal: bool = True) -> None:
    """Rolling margin 0.20 vs a 0.30 floor: only margin_floor triggers.

    40 units of sku_a sold at $50 with $40 unit cost yesterday:
    revenue 2000, COGS 1600, margin 0.20; velocity 40/7 -> adjusted 4.0 ->
    projected weekly revenue 1400 -> impact (0.31 - 0.20) x 1400 = 154 >= 100.
    """
    store = platform.store
    await seed(store, "products", [product_doc("sku_a", price=50.0, unit_cost=30.0)], "product_id")
    await seed(
        store,
        "orders",
        [order_doc([line("sku_a", 40, 50.0, 40.0)], occurred_at=NOW - timedelta(days=1))],
        "order_id",
    )
    if with_goal:
        goal = make_goal()
        await store.put("goals", goal.goal_id, goal.model_dump(mode="json"))


async def test_process_persists_snapshot_history_and_pointer(platform):
    result = await handle(platform, make_event("cart.updated"))
    assert result.status == "PROCESSED"
    assert result.state_version == 1
    pointer = await platform.store.get("business_snapshots", pointer_doc_id(STORE_ID))
    assert pointer is not None
    assert pointer["state_version"] == 1
    assert pointer["snapshot_id"] == result.snapshot_id
    history = await platform.store.get("business_snapshots", result.snapshot_id)
    assert history is not None
    assert history["snapshot_id"].startswith("snap_")


async def test_shopify_authoritative_setting_does_not_credit_local_inbound(platform):
    platform.settings = platform.settings.model_copy(
        update={"shopify_authoritative": True}
    )
    await seed(
        platform.store,
        "inventory",
        [
            inventory_doc(
                "sku_a",
                on_hand=10,
                inbound=[{"eta": NOW.date(), "quantity": 5}],
            )
        ],
        "sku",
    )

    await handle(platform, make_event("cart.updated"))

    pointer = await platform.store.get("business_snapshots", pointer_doc_id(STORE_ID))
    assert pointer["stock"]["sku_a"]["available"] == 10


async def test_state_version_increments_across_events(platform):
    first = await handle(platform, make_event("cart.updated"))
    second = await handle(platform, make_event("cart.updated", occurred_at=NOW + timedelta(hours=1)))
    assert (first.state_version, second.state_version) == (1, 2)
    pointer = await platform.store.get("business_snapshots", pointer_doc_id(STORE_ID))
    assert pointer["state_version"] == 2


async def test_replay_is_idempotent(platform):
    await seed_low_margin(platform)
    event = make_event("order.created")
    first = await handle(platform, event)
    assert first.status == "PROCESSED"
    runs_after_first = await platform.store.query("detector_runs")
    signals_after_first = await platform.store.query("signals")

    second = await handle(platform, event)
    assert second.status == "DUPLICATE"
    assert second.state_version == first.state_version
    assert len(await platform.store.query("detector_runs")) == len(runs_after_first)
    assert len(await platform.store.query("signals")) == len(signals_after_first)
    pointer = await platform.store.get("business_snapshots", pointer_doc_id(STORE_ID))
    assert pointer["state_version"] == first.state_version
    # No second publish either.
    assert len(platform.bus.published) == len(signals_after_first)


async def test_marker_patched_when_event_doc_preexists(platform):
    event = make_event("cart.updated")
    # commerce_api persisted the raw event before publishing (normal flow).
    await platform.store.put("events", event.event_id, event.model_dump(mode="json"))
    result = await handle(platform, event)
    assert result.status == "PROCESSED"
    doc = await platform.store.get("events", event.event_id)
    assert doc[MARKER_FIELD]["state_version"] == 1
    assert doc["event_type"] == "cart.updated"  # original envelope untouched
    replay = await handle(platform, event)
    assert replay.status == "DUPLICATE"


async def test_marker_created_when_event_doc_missing(platform):
    event = make_event("cart.updated")
    await handle(platform, event)
    doc = await platform.store.get("events", event.event_id)
    assert doc is not None
    assert doc["event_id"] == event.event_id
    assert MARKER_FIELD in doc


async def test_detector_runs_persisted_for_every_detector(platform):
    result = await handle(platform, make_event("cart.updated"))
    runs = await platform.store.query("detector_runs")
    assert len(runs) == 7
    assert {run["detector_name"] for run in runs} == {
        "inventory_plan_at_risk",
        "conversion_drop_detected",
        "margin_floor_at_risk",
        "campaign_underperforming",
        "bundle_opportunity_detected",
        "overstock_risk_detected",
        "checkout_friction_detected",
    }
    assert sorted(result.detector_run_ids) == sorted(run["detector_run_id"] for run in runs)
    # Causal envelope on every run (PRD 13.3).
    for run in runs:
        assert run["input_event_ids"] == [result.event_id]
        assert run["input_state_version"] == 1
        assert run["reason_code"]


async def test_triggered_signal_persists_signal_and_incident(platform):
    await seed_low_margin(platform)
    result = await handle(platform, make_event("order.created"))
    assert len(result.signal_ids) == 1
    assert len(result.incident_ids) == 1

    signal = await platform.store.get("signals", result.signal_ids[0])
    assert signal["type"] == "margin_floor_at_risk"
    assert signal["incident_id"] == result.incident_ids[0]
    assert signal["deduplication_key"] == MARGIN_KEY
    assert signal["cooldown_until"] is not None
    assert signal["goal_id"] == "goal_001"

    incident = await platform.store.get("incidents", result.incident_ids[0])
    assert incident["status"] == "OPEN"
    assert incident["severity"] == "critical"  # margin 0.20 < 0.30 minimum
    # Active hard-constraint breach ranks first (PRD section 18).
    assert incident["priority"] == 1
    assert incident["deduplication_key"] == MARGIN_KEY
    assert incident["locked_entity_ids"] == [STORE_ID]
    assert incident["causation_ref"] == {
        "artifact_type": "signal",
        "artifact_id": result.signal_ids[0],
    }


async def test_publish_payload_matches_locked_contract(platform):
    await seed_low_margin(platform)
    event = make_event("order.created")
    result = await handle(platform, event)
    assert result.published_trigger_types == ["signal"]

    assert len(platform.bus.published) == 1
    topic, payload, attributes = platform.bus.published[0]
    assert topic == "business-signals"
    assert payload == {
        "trigger_type": "signal",
        "store_id": STORE_ID,
            "goal_id": "goal_001",
            "goal_version": 1,
        "signal_id": result.signal_ids[0],
        "incident_id": result.incident_ids[0],
        "correlation_id": event.correlation_id,
        "root_trigger_id": event.root_trigger_id,
        "occurred_at": NOW.isoformat(),
    }
    assert attributes["trigger_type"] == "signal"
    assert attributes["event_type"] == "margin_floor_at_risk"
    assert attributes["correlation_id"] == event.correlation_id
    assert attributes["root_trigger_id"] == event.root_trigger_id
    assert attributes["signal_id"] == result.signal_ids[0]


async def test_duplicate_incident_suppressed_under_cooldown(platform):
    await seed_low_margin(platform)
    await handle(platform, make_event("order.created"))
    # One hour later: same severity, cooldown (6h) still active.
    second = await handle(platform, make_event("order.created", occurred_at=NOW + timedelta(hours=1)))
    assert second.signal_ids == []
    assert len(await platform.store.query("incidents")) == 1
    assert len(await platform.store.query("signals")) == 1
    margin_runs = await platform.store.query(
        "detector_runs", [("detector_name", "==", "margin_floor_at_risk")]
    )
    latest = max(margin_runs, key=lambda run: run["evaluated_at"])
    assert latest["decision"] == "SUPPRESSED"
    assert latest["reason_code"] == "SEVERITY_NOT_INCREASED"
    assert latest["cooldown_status"] == "ACTIVE"


async def test_duplicate_incident_after_cooldown_expiry(platform):
    await seed_low_margin(platform)
    await handle(platform, make_event("order.created"))
    # Seven hours later the 6h reactive cooldown expired but the incident is still open.
    second = await handle(platform, make_event("order.created", occurred_at=NOW + timedelta(hours=7)))
    assert second.signal_ids == []
    margin_runs = await platform.store.query(
        "detector_runs", [("detector_name", "==", "margin_floor_at_risk")]
    )
    latest = max(margin_runs, key=lambda run: run["evaluated_at"])
    assert latest["decision"] == "SUPPRESSED"
    assert latest["reason_code"] == "DUPLICATE_INCIDENT"
    assert latest["cooldown_status"] == "CLEAR"


async def test_severity_increase_updates_existing_incident(platform):
    store = platform.store
    # Lower the materiality gate so a HIGH (buffer-zone) margin signal emits.
    config = DetectorConfig(
        materiality=MaterialityConfig(min_impact_usd=1.0, projected_weekly_revenue_fraction=0.0001)
    )
    await store.put(
        "stores",
        STORE_ID,
        {"store_id": STORE_ID, "detector_config": config.model_dump(mode="json")},
    )
    goal = make_goal()
    await store.put("goals", goal.goal_id, goal.model_dump(mode="json"))
    await seed(store, "products", [product_doc("sku_a", price=100.0, unit_cost=69.7)], "product_id")
    # Margin (1000 - 697) / 1000 = 0.303: inside the buffer -> HIGH severity.
    await seed(
        store,
        "orders",
        [order_doc([line("sku_a", 10, 100.0, 69.7)], occurred_at=NOW - timedelta(days=1))],
        "order_id",
    )
    first = await handle(platform, make_event("order.created"))
    assert len(first.incident_ids) == 1
    incident_id = first.incident_ids[0]
    incident = await store.get("incidents", incident_id)
    assert incident["severity"] == "high"
    assert incident["priority"] == 3  # margin risk (not yet an active breach)

    # A worse order drops the rolling margin to 0.20 -> CRITICAL; severity
    # increase bypasses the active cooldown and updates the SAME incident.
    await seed(
        store,
        "orders",
        [order_doc([line("sku_a", 10, 100.0, 90.3)], occurred_at=NOW)],
        "order_id",
    )
    second = await handle(platform, make_event("order.created", occurred_at=NOW + timedelta(hours=1)))
    assert second.incident_ids == [incident_id]
    assert len(await store.query("incidents")) == 1
    assert len(await store.query("signals")) == 2

    updated = await store.get("incidents", incident_id)
    assert updated["severity"] == "critical"
    assert updated["priority"] == 1  # escalated to active hard-constraint breach
    assert updated["signal_id"] == second.signal_ids[0]

    margin_runs = await store.query(
        "detector_runs", [("detector_name", "==", "margin_floor_at_risk")]
    )
    latest = max(margin_runs, key=lambda run: run["evaluated_at"])
    assert latest["decision"] == "UPDATED_EXISTING_INCIDENT"
    assert latest["cooldown_status"] == "BYPASSED"

    second_signal = await store.get("signals", second.signal_ids[0])
    assert second_signal["incident_id"] == incident_id


async def test_goal_activated_freezes_the_no_action_baseline_on_the_goal(platform):
    """Ingesting goal.activated stamps the freshly recomputed projection on the goal."""
    await seed_low_margin(platform)  # projected weekly revenue 1400 (see docstring)
    goal_id = "goal_001"
    event = make_event("goal.activated", payload={"goal_id": goal_id}, entity_ids=(goal_id,))

    await handle(platform, event)

    pointer = await platform.store.get("business_snapshots", pointer_doc_id(STORE_ID))
    stored = await platform.store.get("goals", goal_id)
    assert stored["baseline_weekly_revenue"] == pointer["projected_weekly_revenue"]
    assert stored["baseline_weekly_revenue"] == pytest.approx(1400.0)


async def test_goal_activated_freezes_the_per_campaign_marketing_baseline(platform):
    """Every campaign present at activation is frozen, ended ones included.

    The frozen figure is what the goal must NOT be charged: the store's
    lifetime spend stops being the goal's spend (marketing_ledger).
    """
    await seed_low_margin(platform)
    await seed(
        platform.store,
        "campaigns",
        [
            campaign_doc("cmp_ended", status="ended", spend=45.0),
            campaign_doc("cmp_running", status="active", spend=18.0),
        ],
        "campaign_id",
    )

    await handle(
        platform,
        make_event("goal.activated", payload={"goal_id": "goal_001"}, entity_ids=("goal_001",)),
    )

    stored = await platform.store.get("goals", "goal_001")
    assert stored["marketing_spend_baseline"] == {"cmp_ended": 45.0, "cmp_running": 18.0}


async def test_goal_activated_never_overwrites_the_marketing_baseline(platform):
    await seed_low_margin(platform)
    await seed(
        platform.store, "campaigns", [campaign_doc("cmp_running", spend=18.0)], "campaign_id"
    )
    goal_doc = await platform.store.get("goals", "goal_001")
    goal_doc["marketing_spend_baseline"] = {"cmp_running": 5.0}
    await platform.store.put("goals", "goal_001", goal_doc)

    await handle(
        platform,
        make_event("goal.activated", payload={"goal_id": "goal_001"}, entity_ids=("goal_001",)),
    )

    stored = await platform.store.get("goals", "goal_001")
    assert stored["marketing_spend_baseline"] == {"cmp_running": 5.0}


async def test_goal_activated_freezes_an_empty_baseline_when_no_campaign_exists(platform):
    """The field is written even with no campaigns: absence means "legacy goal"."""
    await seed_low_margin(platform)

    await handle(
        platform,
        make_event("goal.activated", payload={"goal_id": "goal_001"}, entity_ids=("goal_001",)),
    )

    stored = await platform.store.get("goals", "goal_001")
    assert stored["marketing_spend_baseline"] == {}


async def test_goal_activated_never_overwrites_an_existing_baseline(platform):
    await seed_low_margin(platform)
    goal_doc = await platform.store.get("goals", "goal_001")
    goal_doc["baseline_weekly_revenue"] = 999.0
    await platform.store.put("goals", "goal_001", goal_doc)

    await handle(
        platform,
        make_event("goal.activated", payload={"goal_id": "goal_001"}, entity_ids=("goal_001",)),
    )

    stored = await platform.store.get("goals", "goal_001")
    assert stored["baseline_weekly_revenue"] == 999.0


async def test_goal_activated_publishes_trigger_without_detectors(platform):
    goal = make_goal()
    await platform.store.put("goals", goal.goal_id, goal.model_dump(mode="json"))
    event = make_event("goal.activated", payload={"goal_id": goal.goal_id}, entity_ids=(goal.goal_id,))
    result = await handle(platform, event)
    assert result.detector_run_ids == []
    assert result.published_trigger_types == ["goal_activated"]
    topic, payload, attributes = platform.bus.published[0]
    assert topic == "business-signals"
    assert payload["trigger_type"] == "goal_activated"
    assert payload["goal_id"] == goal.goal_id
    assert payload["signal_id"] is None
    assert payload["incident_id"] is None
    assert attributes["goal_id"] == goal.goal_id


async def test_no_publish_when_goal_missing(platform):
    await seed_low_margin(platform, with_goal=False)
    result = await handle(platform, make_event("order.created"))
    assert result.signal_ids == []
    assert platform.bus.published == []
    margin_runs = await platform.store.query(
        "detector_runs", [("detector_name", "==", "margin_floor_at_risk")]
    )
    assert margin_runs[0]["decision"] == "SUPPRESSED"
    assert margin_runs[0]["reason_code"] == "GOAL_NOT_AFFECTED"


async def test_load_cooldowns_reads_signal_docs(platform):
    await seed_low_margin(platform)
    await handle(platform, make_event("order.created"))
    cooldowns = await load_cooldowns(platform.store, STORE_ID)
    assert MARGIN_KEY in cooldowns
    assert cooldowns[MARGIN_KEY] == NOW + timedelta(hours=6)  # reactive default (PRD 13.4)


async def test_detector_config_loaded_from_store_doc(platform):
    default = await load_detector_config(platform.store, STORE_ID)
    assert default == DetectorConfig()
    custom = DetectorConfig(materiality=MaterialityConfig(min_impact_usd=7.5))
    await platform.store.put(
        "stores",
        STORE_ID,
        {"store_id": STORE_ID, "detector_config": custom.model_dump(mode="json")},
    )
    loaded = await load_detector_config(platform.store, STORE_ID)
    assert loaded.materiality.min_impact_usd == pytest.approx(7.5)


# --- stock_exhausted owner notice (storefront purchase takes available stock to 0) -------------


def _purchase_event(available_after: int):
    return make_event(
        "order.created",
        entity_ids=("ord_storefront_1", "sku_a"),
        payload={
            "order_id": "ord_storefront_1",
            "session_id": None,
            "campaign_id": None,
            "net_revenue": 50.0,
            "inventory_available_after": available_after,
            "items": [
                {
                    "sku": "sku_a",
                    "quantity": 1,
                    "unit_price": 50.0,
                    "unit_cost": 30.0,
                    "item_discount": 0.0,
                }
            ],
        },
    )


def _stock_exhausted_publishes(platform) -> list[tuple[dict, dict]]:
    return [
        (payload, attributes)
        for _topic, payload, attributes in platform.bus.published
        if payload.get("trigger_type") == "stock_exhausted"
    ]


async def test_exhausting_purchase_publishes_a_stock_exhausted_trigger(platform):
    await seed_low_margin(platform)
    event = _purchase_event(0)
    result = await handle(platform, event)
    assert result.status == "PROCESSED"
    assert "stock_exhausted" in result.published_trigger_types

    published = _stock_exhausted_publishes(platform)
    assert len(published) == 1
    payload, attributes = published[0]
    assert payload["root_trigger_id"] == event.event_id
    assert payload["correlation_id"] == event.correlation_id
    assert payload["signal_id"] is None
    assert payload["incident_id"] is None
    assert payload["goal_id"] == "goal_001"
    assert payload["store_id"] == STORE_ID
    assert attributes["trigger_type"] == "stock_exhausted"
    assert attributes["event_type"] == "order.created"

    # A replay of the same event never publishes a second owner notice.
    replay = await handle(platform, event)
    assert replay.status == "DUPLICATE"
    assert len(_stock_exhausted_publishes(platform)) == 1


async def test_purchase_leaving_stock_does_not_publish_stock_exhausted(platform):
    await handle(platform, _purchase_event(3))
    assert _stock_exhausted_publishes(platform) == []


async def test_scenario_order_without_inventory_field_does_not_publish_stock_exhausted(platform):
    await handle(platform, make_event("order.created", payload={"order_id": "ord_scn_1"}))
    assert _stock_exhausted_publishes(platform) == []
