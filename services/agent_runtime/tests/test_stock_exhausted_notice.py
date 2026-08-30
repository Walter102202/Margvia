"""STOCK_EXHAUSTED owner notice: a deterministic projection over persisted documents.

Fired by code when a storefront purchase takes a SKU's available stock to 0,
never by the model, never altering a decision: the notice only reads the
exhausting ``order.created`` event, the open inventory incident for the SKU
and the ledger row of the restock the agent already requested.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from margvia_agents.channels import ChannelDelivery
from margvia_agents.notices import announce_stock_exhausted, render_notice
from margvia_agents.runner import TriggerPayload
from margvia_domain import DecisionNotice
from margvia_platform.ports import Platform

from .conftest import GOAL_ID, STORE_ID

CONSOLE_URL = "https://console.example"
EVENT_ID = "evt_purchase00001"
ORDER_ID = "ord_storefront001"
INVENTORY_INCIDENT_ID = "inc_inv000000001"
OVERSTOCK_INCIDENT_ID = "inc_over00000001"
OPENED_AT = datetime(2026, 8, 19, 9, 30, tzinfo=UTC)


class RecordingChannel:
    def __init__(self) -> None:
        self.notices: list[DecisionNotice] = []

    async def notify(self, request: Any) -> Any:  # pragma: no cover - not exercised
        raise AssertionError("notify must not be called")

    async def announce(self, notice: DecisionNotice) -> ChannelDelivery:
        self.notices.append(notice)
        return ChannelDelivery(channel="console", status="AVAILABLE_IN_THREAD")


def _trigger(root_trigger_id: str = EVENT_ID) -> TriggerPayload:
    return TriggerPayload(
        trigger_type="stock_exhausted",
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        correlation_id="corr_purchase0001",
        root_trigger_id=root_trigger_id,
        occurred_at="2026-08-19T12:00:00+00:00",
    )


async def _seed_purchase_event(platform: Platform, *, available_after: int = 0) -> None:
    await platform.store.put(
        "events",
        EVENT_ID,
        {
            "event_id": EVENT_ID,
            "event_type": "order.created",
            "store_id": STORE_ID,
            "occurred_at": "2026-08-19T12:00:00+00:00",
            "entity_ids": [ORDER_ID, "SKU-SHAMPOO"],
            "correlation_id": "corr_purchase0001",
            "root_trigger_id": EVENT_ID,
            "payload": {
                "order_id": ORDER_ID,
                "inventory_available_after": available_after,
                "items": [{"sku": "SKU-SHAMPOO", "quantity": 1, "unit_price": 15.0}],
            },
        },
    )


async def _seed_inventory_incident(
    platform: Platform,
    *,
    status: str = "MONITORING",
    incident_id: str = INVENTORY_INCIDENT_ID,
    signal_type: str = "inventory_plan_at_risk",
    opened_at: datetime = OPENED_AT,
) -> None:
    await platform.store.put(
        "incidents",
        incident_id,
        {
            "incident_id": incident_id,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "signal_id": "sig_inv000000001",
            "signal_type": signal_type,
            "severity": "high",
            "status": status,
            "priority": 1,
            "deduplication_key": f"{signal_type}:SKU-SHAMPOO",
            "entity_ids": ["SKU-SHAMPOO"],
            "locked_entity_ids": ["SKU-SHAMPOO"],
            "replan_count": 0,
            "workflow_run_ids": ["run_inv000000001"],
            "correlation_id": "corr_inv00000001",
            "root_trigger_id": "evt_inv000000001",
            "causation_ref": {"artifact_type": "signal", "artifact_id": "sig_inv000000001"},
            "evidence": {},
            "opened_at": opened_at.isoformat(),
            "resolved_at": None,
            "schema_version": 1,
        },
    )


async def _seed_restock_action(platform: Platform) -> None:
    await platform.store.put(
        "actions",
        "act_restock00001",
        {
            "action_id": "act_restock00001",
            "plan_id": "plan_inv00000001",
            "goal_id": GOAL_ID,
            "goal_version": 1,
            "incident_id": INVENTORY_INCIDENT_ID,
            "workflow_run_id": "run_inv000000001",
            "correlation_id": "corr_inv00000001",
            "root_trigger_id": "evt_inv000000001",
            "tool": "request_restock",
            "parameters": {"sku": "SKU-SHAMPOO", "units": 10, "lead_time_days": 3},
            "before_state": {"inbound": []},
            "after_state": {"inbound": [{"eta": "2026-08-22", "quantity": 10}]},
            "idempotency_key": "idem_restock0001",
            "status": "SUCCESS",
            "started_at": "2026-08-19T10:00:00+00:00",
            "completed_at": "2026-08-19T10:00:01+00:00",
            "store_id": STORE_ID,
            "schema_version": 1,
        },
    )


async def test_exhausting_purchase_tells_the_owner_once(platform: Platform) -> None:
    await _seed_purchase_event(platform)
    await _seed_inventory_incident(platform)
    await _seed_restock_action(platform)
    channel = RecordingChannel()

    entry = await announce_stock_exhausted(platform, channel, _trigger(), CONSOLE_URL)

    assert entry is not None
    assert entry["kind"] == "STOCK_EXHAUSTED"
    assert len(channel.notices) == 1
    notice = channel.notices[0]
    assert notice.kind == "STOCK_EXHAUSTED"
    assert notice.incident_id == INVENTORY_INCIDENT_ID
    assert notice.goal_id == GOAL_ID
    assert notice.correlation_id == "corr_purchase0001"
    text = render_notice(notice)
    assert "Herbal Shampoo is sold out" in text
    assert f"0 units left after order {ORDER_ID}." in text
    assert OPENED_AT.isoformat() in text
    assert "MONITORING" in text
    assert "restock of 10 units is already requested, arriving 2026-08-22." in text
    assert text.rstrip().endswith(f"{CONSOLE_URL}/console/decisions/{INVENTORY_INCIDENT_ID}")

    incident = await platform.store.get("incidents", INVENTORY_INCIDENT_ID)
    assert [item["kind"] for item in incident["notifications"]] == ["STOCK_EXHAUSTED"]

    # Second delivery (publisher retry, replayed trigger): no second message.
    again = await announce_stock_exhausted(platform, channel, _trigger(), CONSOLE_URL)
    assert again is None
    assert len(channel.notices) == 1
    incident = await platform.store.get("incidents", INVENTORY_INCIDENT_ID)
    assert [item["kind"] for item in incident["notifications"]] == ["STOCK_EXHAUSTED"]


async def test_no_restock_means_no_restock_line(platform: Platform) -> None:
    await _seed_purchase_event(platform)
    await _seed_inventory_incident(platform)
    channel = RecordingChannel()

    await announce_stock_exhausted(platform, channel, _trigger(), CONSOLE_URL)

    assert len(channel.notices) == 1
    assert "restock" not in render_notice(channel.notices[0])


async def test_no_open_inventory_incident_sends_nothing(platform: Platform) -> None:
    """Only a resolved inventory incident and the seeded conversion incident
    (another entity) exist: nothing is invented, nothing is persisted
    (accepted subset, documented as debt)."""
    await _seed_purchase_event(platform)
    await _seed_inventory_incident(platform, status="RESOLVED")
    channel = RecordingChannel()

    assert await announce_stock_exhausted(platform, channel, _trigger(), CONSOLE_URL) is None
    assert channel.notices == []
    for doc in await platform.store.query("incidents", [("store_id", "==", STORE_ID)]):
        assert not doc.get("notifications")


async def test_event_that_left_stock_sends_nothing(platform: Platform) -> None:
    await _seed_purchase_event(platform, available_after=3)
    await _seed_inventory_incident(platform)
    channel = RecordingChannel()
    assert await announce_stock_exhausted(platform, channel, _trigger(), CONSOLE_URL) is None
    assert channel.notices == []


async def test_missing_event_sends_nothing(platform: Platform) -> None:
    channel = RecordingChannel()
    result = await announce_stock_exhausted(
        platform, channel, _trigger("evt_never_persisted"), CONSOLE_URL
    )
    assert result is None
    assert channel.notices == []


async def test_only_an_inventory_incident_backs_the_notice(platform: Platform) -> None:
    """An overstock incident names the same SKU in ``entity_ids``, and this one
    was opened later — but the notice says Margvia flagged the *stockout* risk
    and is handling it, which only an ``inventory_plan_at_risk`` incident makes
    true, and only it is the right document to hang the notice on."""
    await _seed_purchase_event(platform)
    await _seed_inventory_incident(
        platform,
        incident_id=OVERSTOCK_INCIDENT_ID,
        signal_type="overstock_risk_detected",
        opened_at=OPENED_AT + timedelta(hours=1),
    )
    channel = RecordingChannel()

    assert await announce_stock_exhausted(platform, channel, _trigger(), CONSOLE_URL) is None
    assert channel.notices == []

    await _seed_inventory_incident(platform)
    entry = await announce_stock_exhausted(platform, channel, _trigger(), CONSOLE_URL)

    assert entry is not None
    assert [notice.incident_id for notice in channel.notices] == [INVENTORY_INCIDENT_ID]
    overstock = await platform.store.get("incidents", OVERSTOCK_INCIDENT_ID)
    assert overstock is not None
    assert not overstock.get("notifications")
