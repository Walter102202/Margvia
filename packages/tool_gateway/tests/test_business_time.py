"""Tool-effect events carry the business clock's instant, not the real clock's.

During a Scenario Lab run the whole event timeline lives in virtual time; if
agent actions were stamped with the real clock, every execution would snap the
merchant console (charts, "updated" stamps, rolling windows) back to today.
Without a scenario run the business clock IS the real clock, so production
behavior is unchanged (margvia_domain.business_clock).
"""

from datetime import UTC, datetime, timedelta

from margvia_tools.executor import ToolGateway

from .conftest import PRODUCER_VERSION, STORE_ID, make_request

VIRTUAL_NOW = datetime(2026, 8, 26, 9, 0, 0, tzinfo=UTC)


def _frozen_run(store_id: str = STORE_ID) -> dict:
    return {
        "scenario_run_id": "scn_clock",
        "scenario_id": "weekly_autopilot",
        "store_id": store_id,
        "status": "paused",
        "time_scale": 20000,
        "virtual_start": (VIRTUAL_NOW - timedelta(days=4)).isoformat(),
        "virtual_now": VIRTUAL_NOW.isoformat(),
        "clock_anchor_at": VIRTUAL_NOW.isoformat(),
    }


async def test_tool_events_are_stamped_with_business_time(platform):
    await platform.store.put("scenario_runs", "scn_clock", _frozen_run())
    gateway = ToolGateway(platform, PRODUCER_VERSION)

    result = await gateway.execute(
        make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    )

    assert result.status == "SUCCESS"
    assert result.emitted_event_ids
    event = await platform.store.get("events", result.emitted_event_ids[0])
    assert datetime.fromisoformat(event["occurred_at"]) == VIRTUAL_NOW


async def test_action_ledger_rows_carry_a_business_display_stamp(platform):
    """The ledger row records the same business instant as its display stamp;
    started_at / completed_at stay on the real clock (deterministic bookkeeping)."""
    await platform.store.put("scenario_runs", "scn_clock", _frozen_run())
    gateway = ToolGateway(platform, PRODUCER_VERSION)

    request = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    result = await gateway.execute(request)

    assert result.status == "SUCCESS"
    action = await platform.store.get("actions", request.action_id)
    assert datetime.fromisoformat(action["business_started_at"]) == VIRTUAL_NOW
    assert datetime.fromisoformat(action["started_at"]) != VIRTUAL_NOW


async def test_failed_calls_also_carry_the_business_display_stamp(platform):
    await platform.store.put("scenario_runs", "scn_clock", _frozen_run())
    gateway = ToolGateway(platform, PRODUCER_VERSION)

    request = make_request("update_product_price", {"sku": "SKU-MISSING", "new_price": 12.5})
    result = await gateway.execute(request)

    assert result.status == "FAILED"
    action = await platform.store.get("actions", request.action_id)
    assert datetime.fromisoformat(action["business_started_at"]) == VIRTUAL_NOW


async def test_without_a_scenario_run_tool_events_use_the_real_clock(platform, gateway):
    before = platform.clock.now()
    result = await gateway.execute(
        make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    )
    after = platform.clock.now()

    event = await platform.store.get("events", result.emitted_event_ids[0])
    occurred = datetime.fromisoformat(event["occurred_at"])
    assert before <= occurred <= after


async def test_another_stores_run_never_bends_this_stores_clock(platform):
    await platform.store.put("scenario_runs", "scn_clock", _frozen_run("other_store"))
    gateway = ToolGateway(platform, PRODUCER_VERSION)

    before = platform.clock.now()
    result = await gateway.execute(
        make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    )
    after = platform.clock.now()

    event = await platform.store.get("events", result.emitted_event_ids[0])
    occurred = datetime.fromisoformat(event["occurred_at"])
    assert before <= occurred <= after
