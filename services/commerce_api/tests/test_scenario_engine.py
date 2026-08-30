"""Scenario Lab engine: reset/run/step/pause, seed loading and virtual time (PRD 23)."""

from datetime import UTC, datetime, timedelta

import pytest
from margvia_commerce.domain.scenario_engine import (
    SCENARIOS_DIR_ENV,
    ActionObserver,
    ScenarioEngine,
    ScenarioError,
    SeedLoader,
    default_scenarios_dir,
)
from margvia_domain.business_clock import OPEN_HOUR, business_day_open, business_now_from_run

from .conftest import SCENARIO_ID, STORE_ID, make_contract, write_json


async def _reset(client) -> dict:
    response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/reset")
    assert response.status_code == 200, response.text
    return response.json()


async def _activate_goal(client) -> dict:
    goal = (await client.post("/v1/goals", json=make_contract())).json()
    response = await client.post(f"/v1/goals/{goal['goal_id']}/activate")
    assert response.status_code == 200, response.text
    return response.json()


# --- discovery ---------------------------------------------------------------------------------


async def test_list_scenarios(client, scenario_files):
    response = await client.get("/v1/scenarios")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    scenario = body["scenarios"][0]
    assert scenario["scenario_id"] == SCENARIO_ID
    assert scenario["title"] == "Demo Flow"
    assert scenario["timeline_entries"] == 4
    assert scenario["time_scale"] == 100000


async def test_configured_acceleration_governs_playback_and_the_run(
    client, platform, scenario_files, monkeypatch
):
    """One knob paces playback AND the task queues, so they cannot disagree.

    Both task-queue adapters divide their delays by ``settings.time_scale``.
    When playback ran at the scenario's own declared pace instead, a
    "verify in 6 hours" landed at the wrong VIRTUAL instant — and no single
    setting could ever match every scenario, since the detector scenarios
    declare 4000 and weekly_autopilot declares 20000.
    """
    monkeypatch.setattr(platform.settings, "time_scale", 4.0)

    listed = (await client.get("/v1/scenarios")).json()["scenarios"][0]
    assert listed["time_scale"] == 4.0, "the Lab must show the pace it will really run at"

    run = (await client.post(f"/v1/scenarios/{SCENARIO_ID}/reset")).json()
    # Persisted: the business clock interpolates virtual "now" from this value.
    assert run["time_scale"] == 4.0


async def test_unconfigured_scale_leaves_the_scenario_its_declared_pace(
    client, platform, scenario_files
):
    """1.0 is the settings default and reads as "no acceleration configured"."""
    assert platform.settings.time_scale == 1.0
    run = (await client.post(f"/v1/scenarios/{SCENARIO_ID}/reset")).json()
    assert run["time_scale"] == 100000


async def test_reset_unknown_scenario_404(client, scenario_files):
    response = await client.post("/v1/scenarios/nope/reset")
    assert response.status_code == 404


def test_default_scenarios_dir_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv(SCENARIOS_DIR_ENV, str(tmp_path / "custom"))
    assert default_scenarios_dir() == tmp_path / "custom"
    monkeypatch.delenv(SCENARIOS_DIR_ENV)
    assert default_scenarios_dir().name == "scenarios"


# --- reset / seed -------------------------------------------------------------------------------


async def test_reset_clears_and_seeds_store(client, platform, scenario_files):
    # Pre-existing junk must be wiped by reset.
    await platform.store.put("orders", "ord_junk", {"order_id": "ord_junk"})

    run = await _reset(client)
    assert run["status"] == "ready"
    assert run["current_index"] == 0
    assert run["total_entries"] == 4
    assert run["scenario_run_id"].startswith("scn_")

    assert await platform.store.get("orders", "ord_junk") is None
    product = await platform.store.get("products", "p_s1")
    assert product["sku"] == "SKU-1"
    inventory = await platform.store.get("inventory", "SKU-1")
    assert inventory["on_hand"] == 40

    store_doc = await platform.store.get("stores", STORE_ID)
    assert store_doc["detector_config"] == {"average_order_value": 42.0}
    assert store_doc["simulation_config"] == {"seed": 20260819}
    assert store_doc["storefront"]["featured_product_id"] == "p_s1"
    assert store_doc["segments"][0]["segment_id"] == "seg_loyal"

    # History loads as documents AND immutable log events (not published).
    assert await platform.store.get("orders", "ord_hist_1") is not None
    assert await platform.store.get("sessions", "ses_hist_1") is not None
    assert await platform.store.get("checkouts", "chk_hist_1") is not None
    seed_events = await platform.store.query("events", [("source", "==", "seed_store")])
    assert {event["event_type"] for event in seed_events} == {
        "order.created",
        "session.completed",
        "checkout.completed",
    }
    assert platform.bus.published == []  # seeding never publishes

    assert run["seed_counts"] == {
        "products": 1,
        "inventory": 1,
        "campaigns": 1,
        "segments": 1,
        "orders": 1,
        "sessions": 1,
        "checkouts": 1,
    }


async def test_reset_with_missing_seed_dir_gives_clear_error(app, platform, tmp_path):
    engine = ScenarioEngine(
        platform,
        app.state.event_service,
        "test",
        base_dir=tmp_path / "scenarios",  # scenario exists via app fixture? no seed here
    )
    # Write only the scenario definition, without seed_store/data.
    write_json(
        tmp_path / "scenarios" / "lonely" / "scenario.json",
        {"scenario_id": "lonely", "title": "Lonely", "timeline": [], "time_scale": 1},
    )
    with pytest.raises(ScenarioError) as excinfo:
        await engine.reset("lonely")
    assert excinfo.value.status_code == 500
    assert "seed data directory not found" in excinfo.value.detail


# --- goal guardrail (PRD 13.2 / 25: playback without an active goal only suppresses) -----------


async def test_run_without_active_goal_409(client, scenario_files):
    await _reset(client)
    response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/run")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Prepare this scenario before playback. Margvia needs an active goal to decide "
        "whether and how it may act."
    )


async def test_step_without_active_goal_409(client, scenario_files):
    await _reset(client)
    response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Prepare this scenario before playback. Margvia needs an active goal to decide "
        "whether and how it may act."
    )


async def test_run_without_goal_explicit_override(app, client, scenario_files):
    run = await _reset(client)
    response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/run?allow_without_goal=true")
    assert response.status_code == 200
    await app.state.scenario_engine.wait(run["scenario_run_id"])
    final = (await client.get(f"/v1/scenarios/runs/{run['scenario_run_id']}")).json()
    assert final["status"] == "completed"


async def test_paused_goal_does_not_satisfy_the_guardrail(client, scenario_files):
    await _reset(client)
    goal = await _activate_goal(client)
    await client.post(f"/v1/goals/{goal['goal_id']}/pause")
    response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/run")
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Prepare this scenario before playback. Margvia needs an active goal to decide "
        "whether and how it may act."
    )


async def test_reset_reports_the_goal_it_wiped(client, scenario_files):
    await _reset(client)
    goal = await _activate_goal(client)

    run = await _reset(client)
    assert run["wiped_goal"] == {
        "goal_id": goal["goal_id"],
        "status": "active",
        "source_text": goal["source_text"],
    }
    # The goal is really gone, and the wipe report is response-only metadata.
    assert (await client.get("/v1/goals/current")).status_code == 404
    stored = (await client.get(f"/v1/scenarios/runs/{run['scenario_run_id']}")).json()
    assert "wiped_goal" not in stored

    # A reset over a goal-less store reports nothing wiped (stable shape).
    assert (await _reset(client))["wiped_goal"] is None


# --- step ---------------------------------------------------------------------------------------


async def test_step_injects_event_through_normal_path(client, platform, scenario_files):
    run = await _reset(client)
    await _activate_goal(client)
    virtual_start = datetime.fromisoformat(run["virtual_start"])

    response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")
    assert response.status_code == 200
    stepped = response.json()
    assert stepped["current_index"] == 1
    assert len(stepped["injected_events"]) == 1
    assert stepped["errors"] == []

    # Normal ingestion path: order doc + inventory mutation + published event.
    order = await platform.store.get("orders", "ord_s1")
    assert order is not None
    inventory = await platform.store.get("inventory", "SKU-1")
    assert inventory["on_hand"] == 38
    event = await platform.store.get("events", stepped["injected_events"][0])
    assert event["event_type"] == "order.created"
    published_types = [attrs["event_type"] for _, _, attrs in platform.bus.published]
    assert "order.created" in published_types

    # The entry is stamped with the virtual occurred_at (offset 0 from start).
    occurred = datetime.fromisoformat(event["occurred_at"])
    assert abs((occurred - virtual_start.astimezone(UTC)).total_seconds()) < 1


async def test_step_stamps_virtual_offset(client, platform, scenario_files):
    run = await _reset(client)
    await _activate_goal(client)
    virtual_start = datetime.fromisoformat(run["virtual_start"]).astimezone(UTC)

    await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")
    stepped = (await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")).json()
    event = await platform.store.get("events", stepped["injected_events"][1])
    assert event["event_type"] == "inventory.adjusted"
    occurred = datetime.fromisoformat(event["occurred_at"])
    assert occurred == virtual_start + timedelta(seconds=5)


async def test_action_observer_turns_a_created_campaign_into_purchase_and_metrics(
    client, platform, scenario_files
):
    write_json(
        scenario_files / SCENARIO_ID / "scenario.json",
        {
            "scenario_id": SCENARIO_ID,
            "title": "Observed campaign",
            "goal_text": "Maximize revenue this week.",
            "time_scale": 100000,
            "timeline": [
                {
                    "kind": "event",
                    "at_offset_s": 10,
                    "endpoint": "/v1/orders",
                    "action_observer": {
                        "kind": "promotion_purchase",
                        "lookback_hours": 24,
                        "quantity": 1,
                    },
                    "payload": {"order_id": "ord_observed_campaign"},
                },
                {
                    "kind": "event",
                    "at_offset_s": 20,
                    "endpoint": "/v1/campaigns/{observed_campaign_id}/metrics",
                    "action_observer": {
                        "kind": "campaign_metrics",
                        "lookback_hours": 24,
                        "spend_days": 2,
                        "recipients": 100,
                    },
                    "payload": {"event_id": "evt_observed_campaign_metrics"},
                },
            ],
        },
    )
    run = await _reset(client)
    goal = await _activate_goal(client)
    virtual_start = datetime.fromisoformat(run["virtual_start"])
    campaign = {
        "campaign_id": "cmp_observed",
        "store_id": STORE_ID,
        "name": "Loyal offer",
        "segment_id": "seg_loyal",
        "status": "active",
        "budget": 5.0,
        "spend": 0.0,
        "attributable_revenue": 0.0,
        "recipients": 0,
        "conversions": 0,
        "offer": {
            "product_or_bundle_id": "p_s1",
            "offer_pct": 0.10,
            "daily_budget": 5.0,
        },
    }
    await platform.store.put("campaigns", "cmp_observed", campaign)
    await platform.store.put(
        "actions",
        "act_observed_campaign",
        {
            "action_id": "act_observed_campaign",
            "goal_id": goal["goal_id"],
            "workflow_run_id": "run_observed_campaign",
            "incident_id": "inc_campaign_failure",
            "store_id": STORE_ID,
            "tool": "create_campaign",
            "status": "SUCCESS",
            "business_started_at": virtual_start.isoformat(),
            "parameters": {
                "campaign_id": "cmp_observed",
                "segment_id": "seg_loyal",
                "product_or_bundle_id": "p_s1",
                "offer_pct": 0.10,
                "daily_budget": 5.0,
            },
            "after_state": campaign,
        },
    )

    purchase_step = (await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")).json()
    assert purchase_step["errors"] == []
    order = await platform.store.get("orders", "ord_observed_campaign")
    assert order["campaign_id"] == "cmp_observed"
    assert order["items"] == [
        {
            "sku": "SKU-1",
            "quantity": 1,
            "unit_price": 20.0,
            "unit_cost": 8.0,
            "item_discount": 2.0,
        }
    ]
    purchase_event = await platform.store.get("events", purchase_step["injected_events"][0])
    assert purchase_event["source_context"]["promotion_action_id"] == (
        "act_observed_campaign"
    )
    assert purchase_event["source_context"]["promotion_tool"] == "create_campaign"

    metrics_step = (await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")).json()
    assert metrics_step["errors"] == []
    updated_campaign = await platform.store.get("campaigns", "cmp_observed")
    assert updated_campaign["spend"] == 10.0
    assert updated_campaign["attributable_revenue"] == 18.0
    assert updated_campaign["recipients"] == 100
    assert updated_campaign["conversions"] == 1


async def test_action_observer_skips_instead_of_inventing_a_promotion(
    client, platform, scenario_files
):
    write_json(
        scenario_files / SCENARIO_ID / "scenario.json",
        {
            "scenario_id": SCENARIO_ID,
            "title": "No observed promotion",
            "goal_text": "Maximize revenue this week.",
            "time_scale": 100000,
            "timeline": [
                {
                    "kind": "event",
                    "at_offset_s": 10,
                    "endpoint": "/v1/orders",
                    "action_observer": {"kind": "promotion_purchase"},
                    "payload": {"order_id": "ord_must_not_exist"},
                }
            ],
        },
    )
    await _reset(client)
    await _activate_goal(client)

    stepped = (await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")).json()

    assert stepped["status"] == "completed"
    assert stepped["errors"] == []
    assert stepped["injected_events"] == []
    assert await platform.store.get("orders", "ord_must_not_exist") is None


@pytest.mark.parametrize("blocker", ["paused_goal", "rolled_back", "paused_campaign"])
async def test_action_observer_ignores_inactive_or_reversed_campaigns(
    blocker, client, platform, scenario_files
):
    write_json(
        scenario_files / SCENARIO_ID / "scenario.json",
        {
            "scenario_id": SCENARIO_ID,
            "title": "Inactive observed campaign",
            "goal_text": "Maximize revenue this week.",
            "timeline": [
                {
                    "kind": "event",
                    "at_offset_s": 10,
                    "endpoint": "/v1/orders",
                    "action_observer": {"kind": "promotion_purchase"},
                    "payload": {"order_id": "ord_inactive_campaign"},
                },
                {
                    "kind": "event",
                    "at_offset_s": 20,
                    "endpoint": "/v1/campaigns/{observed_campaign_id}/metrics",
                    "action_observer": {"kind": "campaign_metrics"},
                    "payload": {"event_id": "evt_inactive_campaign"},
                },
            ],
        },
    )
    run = await _reset(client)
    goal = await _activate_goal(client)
    virtual_start = datetime.fromisoformat(run["virtual_start"])
    campaign = {
        "campaign_id": "cmp_inactive",
        "store_id": STORE_ID,
        "status": "active",
        "offer": {
            "product_or_bundle_id": "p_s1",
            "offer_pct": 0.10,
            "daily_budget": 5.0,
        },
    }
    await platform.store.put("campaigns", "cmp_inactive", campaign)
    await platform.store.put(
        "actions",
        "act_inactive_campaign",
        {
            "action_id": "act_inactive_campaign",
            "goal_id": goal["goal_id"],
            "store_id": STORE_ID,
            "tool": "create_campaign",
            "status": "SUCCESS",
            "business_started_at": virtual_start.isoformat(),
            "parameters": {
                "product_or_bundle_id": "p_s1",
                "offer_pct": 0.10,
                "daily_budget": 5.0,
            },
            "after_state": campaign,
        },
    )
    if blocker == "paused_goal":
        await platform.store.patch("goals", goal["goal_id"], {"status": "paused"})
    elif blocker == "rolled_back":
        await platform.store.put(
            "actions",
            "act_rollback_campaign",
            {
                "action_id": "act_rollback_campaign",
                "goal_id": goal["goal_id"],
                "store_id": STORE_ID,
                "tool": "rollback_action",
                "status": "SUCCESS",
                "business_started_at": (virtual_start + timedelta(seconds=5)).isoformat(),
                "parameters": {"action_id": "act_inactive_campaign"},
            },
        )
    else:
        await platform.store.patch("campaigns", "cmp_inactive", {"status": "paused"})

    suffix = "?allow_without_goal=true" if blocker == "paused_goal" else ""
    for _ in range(2):
        response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/step{suffix}")
        assert response.status_code == 200, response.text

    stepped = response.json()
    assert stepped["errors"] == []
    assert stepped["injected_events"] == []
    assert await platform.store.get("orders", "ord_inactive_campaign") is None
    stored_campaign = await platform.store.get("campaigns", "cmp_inactive")
    assert stored_campaign.get("spend") is None


@pytest.mark.parametrize("field", ["lookback_hours", "spend_days"])
def test_action_observer_rejects_non_finite_windows(field):
    with pytest.raises(ValueError):
        ActionObserver.model_validate({"kind": "campaign_metrics", field: float("inf")})


async def test_late_timeline_event_persists_its_authored_scenario_day(
    app, client, monkeypatch, platform, scenario_files
):
    write_json(
        scenario_files / SCENARIO_ID / "scenario.json",
        {
            "scenario_id": SCENARIO_ID,
            "title": "Late flow",
            "goal_text": "Maximize revenue this week.",
            "time_scale": 100000,
            "timeline": [
                {
                    "kind": "event",
                    "day": 0,
                    "at_offset_s": 25 * 3600,
                    "endpoint": "/v1/orders",
                    "payload": {
                        "order_id": "ord_late",
                        "items": [{"sku": "SKU-1", "quantity": 1}],
                        "source_context": {"scenario_day": 99, "kept": "yes"},
                    },
                }
            ],
        },
    )
    run = await _reset(client)
    await _activate_goal(client)
    observed_business_time: list[datetime] = []
    original_ingest = app.state.event_service.ingest_order

    async def ingest_while_observing_clock(body):
        run_doc = await platform.store.get("scenario_runs", run["scenario_run_id"])
        observed_business_time.append(business_now_from_run(run_doc, platform.clock.now()))
        return await original_ingest(body)

    monkeypatch.setattr(app.state.event_service, "ingest_order", ingest_while_observing_clock)

    stepped = (await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")).json()
    event = await platform.store.get("events", stepped["injected_events"][0])

    assert datetime.fromisoformat(event["occurred_at"]) == (
        datetime.fromisoformat(run["virtual_start"]) + timedelta(hours=25)
    )
    assert observed_business_time == [datetime.fromisoformat(event["occurred_at"])]
    assert event["source_context"] == {
        "kept": "yes",
        "scenario": True,
        "scenario_id": SCENARIO_ID,
        "scenario_run_id": run["scenario_run_id"],
        "scenario_day": 1,
    }


async def test_advance_day_emits_daily_review_root_event(client, platform, scenario_files):
    await _reset(client)
    # Activate a goal after the reset so the review references it.
    goal = (await client.post("/v1/goals", json=make_contract())).json()
    await client.post(f"/v1/goals/{goal['goal_id']}/activate")

    await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")  # order
    await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")  # adjustment
    stepped = (await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")).json()  # advance_day

    assert stepped["virtual_day"] == 1
    reviews = await platform.store.query(
        "events", [("event_type", "==", "goal.daily_review_due")]
    )
    assert len(reviews) == 1
    review = reviews[0]
    assert review["root_trigger_id"] == review["event_id"]  # root event
    assert review["entity_ids"] == [goal["goal_id"]]
    assert review["payload"]["virtual_day"] == 1
    published_types = [attrs["event_type"] for _, _, attrs in platform.bus.published]
    assert "goal.daily_review_due" in published_types


async def test_step_completes_and_refuses_past_the_end(client, scenario_files):
    await _reset(client)
    await _activate_goal(client)
    for _ in range(4):
        response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")
        assert response.status_code == 200
    final = response.json()
    assert final["status"] == "completed"
    assert final["notes"][0]["note"] == "inventory signal expected"

    past_end = await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")
    assert past_end.status_code == 409


# --- run / pause -----------------------------------------------------------------------------


async def test_run_plays_full_timeline(app, client, platform, scenario_files):
    run = await _reset(client)
    await _activate_goal(client)
    response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/run")
    assert response.status_code == 200

    engine = app.state.scenario_engine
    await engine.wait(run["scenario_run_id"])

    final = (await client.get(f"/v1/scenarios/runs/{run['scenario_run_id']}")).json()
    assert final["status"] == "completed"
    assert final["current_index"] == 4
    # 2 raw events + 1 daily-review event were injected.
    assert len(final["injected_events"]) == 3
    assert final["errors"] == []


async def test_run_without_reset_409(client, scenario_files):
    response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/run")
    assert response.status_code == 409


async def test_pause_then_resume_run(client, app, scenario_files):
    run = await _reset(client)
    await _activate_goal(client)
    paused = await client.post(f"/v1/scenarios/{SCENARIO_ID}/pause")
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"

    # A paused run can still be stepped manually...
    stepped = await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")
    assert stepped.status_code == 200
    assert stepped.json()["current_index"] == 1

    # ...and resumed automatically to completion.
    resumed = await client.post(f"/v1/scenarios/{SCENARIO_ID}/run")
    assert resumed.status_code == 200
    await app.state.scenario_engine.wait(run["scenario_run_id"])
    final = (await client.get(f"/v1/scenarios/runs/{run['scenario_run_id']}")).json()
    assert final["status"] == "completed"


async def test_get_unknown_run_404(client, scenario_files):
    response = await client.get("/v1/scenarios/runs/scn_missing")
    assert response.status_code == 404


async def test_run_events_returns_every_injected_raw_event(client, scenario_files):
    run = await _reset(client)
    await _activate_goal(client)
    stepped = (await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")).json()

    response = await client.get(
        f"/v1/scenarios/runs/{run['scenario_run_id']}/events"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1
    assert body["events"][0]["event_id"] == stepped["injected_events"][0]
    assert body["events"][0]["event_type"] == "order.created"


async def test_run_events_include_product_detail_purchase_without_sandbox_label(
    client, scenario_files
):
    run = await _reset(client)
    purchase = await client.post(
        "/v1/storefront/purchases",
        json={
            "purchase_id": "9664b9e4-2a85-4c66-a1eb-3427146b0564",
            "product_id": "p_s1",
            "quantity": 1,
        },
    )
    assert purchase.status_code == 201

    response = await client.get(
        f"/v1/scenarios/runs/{run['scenario_run_id']}/events"
    )

    assert response.status_code == 200
    events = response.json()["events"]
    clicked = next(event for event in events if event["event_id"] == purchase.json()["event_id"])
    assert clicked["source"] == "storefront"
    assert clicked["source_context"]["surface"] == "product_detail"
    assert clicked["source_context"].get("sandbox") is not True


async def test_run_events_include_a_live_api_order_at_04_00(
    client, platform, scenario_files
):
    run = await _reset(client)
    start = datetime.fromisoformat(run["virtual_start"])
    four_am = start + timedelta(hours=4)
    await platform.store.patch(
        "scenario_runs",
        run["scenario_run_id"],
        {
            "status": "running",
            "virtual_now": four_am.isoformat(),
            "next_virtual_at": (four_am + timedelta(hours=1)).isoformat(),
            "clock_anchor_at": platform.clock.now().isoformat(),
            "time_scale": 1.0,
        },
    )
    order = await client.post(
        "/v1/orders",
        json={"order_id": "ord_live_04", "items": [{"sku": "SKU-1", "quantity": 1}]},
    )
    assert order.status_code == 200

    response = await client.get(f"/v1/scenarios/runs/{run['scenario_run_id']}/events")

    assert response.status_code == 200
    events = response.json()["events"]
    live = next(event for event in events if event["event_id"] == order.json()["event_id"])
    assert live["source"] == "storefront"
    assert abs((datetime.fromisoformat(live["occurred_at"]) - four_am).total_seconds()) < 2
    assert all(event["source"] != "seed_store" for event in events)


async def test_running_scenario_accepts_a_live_purchase_at_04_00_business_time(
    client, platform, scenario_files
):
    run = await _reset(client)
    start = datetime.fromisoformat(run["virtual_start"])
    four_am = start + timedelta(hours=4)
    await platform.store.patch(
        "scenario_runs",
        run["scenario_run_id"],
        {
            "status": "running",
            "virtual_now": four_am.isoformat(),
            "next_virtual_at": (four_am + timedelta(hours=1)).isoformat(),
            "clock_anchor_at": platform.clock.now().isoformat(),
            "time_scale": 1.0,
        },
    )

    purchase = await client.post(
        "/v1/storefront/purchases",
        json={
            "purchase_id": "9664b9e4-2a85-4c66-a1eb-3427146b0565",
            "product_id": "p_s1",
            "quantity": 1,
        },
    )

    assert purchase.status_code == 201
    event = await platform.store.get("events", purchase.json()["event_id"])
    occurred = datetime.fromisoformat(event["occurred_at"])
    assert abs((occurred - four_am).total_seconds()) < 2
    assert event["source_context"]["surface"] == "product_detail"
    assert "scenario_day" not in event["source_context"]
    assert "arrival_profile" not in event["source_context"]
    inventory = await platform.store.get("inventory", "SKU-1")
    assert inventory["on_hand"] == 39


async def test_unknown_run_events_404(client, scenario_files):
    response = await client.get("/v1/scenarios/runs/scn_missing/events")
    assert response.status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/v1/scenarios/runs/scn_foreign",
        "/v1/scenarios/runs/scn_foreign/events",
    ],
)
async def test_scenario_run_reads_do_not_expose_another_store(client, platform, path):
    await platform.store.put(
        "scenario_runs",
        "scn_foreign",
        {
            "scenario_run_id": "scn_foreign",
            "scenario_id": SCENARIO_ID,
            "store_id": "other_store",
            "injected_events": [],
        },
    )

    response = await client.get(path)

    assert response.status_code == 404


async def test_run_after_completion_409(client, app, scenario_files):
    run = await _reset(client)
    await _activate_goal(client)
    await client.post(f"/v1/scenarios/{SCENARIO_ID}/run")
    await app.state.scenario_engine.wait(run["scenario_run_id"])
    response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/run")
    assert response.status_code == 409


# --- business clock (margvia_domain.business_clock; PRD 23 continue control) -----------------


async def _complete(client, app, run: dict) -> None:
    await client.post(f"/v1/scenarios/{SCENARIO_ID}/run")
    await app.state.scenario_engine.wait(run["scenario_run_id"])


async def test_reset_persists_clock_bookkeeping(client, scenario_files):
    run = await _reset(client)
    start = datetime.fromisoformat(run["virtual_start"])
    assert datetime.fromisoformat(run["virtual_now"]) == start
    # The demo timeline's first entry sits at offset 0, its last at day 1.
    assert datetime.fromisoformat(run["next_virtual_at"]) == start
    assert datetime.fromisoformat(run["virtual_end_at"]) == start + timedelta(days=1)
    assert run["total_virtual_days"] == 1
    assert datetime.fromisoformat(run["clock_anchor_at"]) == start


async def test_reset_anchors_day_zero_at_the_opening_hour(client, scenario_files):
    """Timeline offsets count from opening: a reset at 15:37 must put the
    scenario's first minute at 08:00 on the console, not at 23:37 — and every
    day boundary at 08:00, so a 01:00 order stays on its trading day."""
    before = business_day_open(datetime.now(UTC))
    run = await _reset(client)
    after = business_day_open(datetime.now(UTC))
    start = datetime.fromisoformat(run["virtual_start"])
    assert start in (before, after)  # equal unless the test straddles midnight
    assert (start.hour, start.minute, start.second) == (OPEN_HOUR, 0, 0)


async def test_ready_clock_and_goal_activation_sit_at_day_zero(client, platform, scenario_files):
    """Before play the business clock is frozen at virtual_start, so the goal the
    merchant activates starts where the timeline starts — never hours after the
    morning's events."""
    run = await _reset(client)
    start = datetime.fromisoformat(run["virtual_start"])
    clock = (await client.get(f"/v1/scenarios/runs/{run['scenario_run_id']}")).json()
    assert clock["business_clock"]["mode"] == "ready"
    assert datetime.fromisoformat(clock["business_clock"]["now"]) == start

    activated = await _activate_goal(client)
    event = await platform.store.get("events", activated["activation_event_id"])
    assert datetime.fromisoformat(event["occurred_at"]) == start


async def test_step_advances_the_clock_bookkeeping(client, scenario_files):
    initial = await _reset(client)
    await _activate_goal(client)
    start = datetime.fromisoformat(initial["virtual_start"])

    first = (await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")).json()
    assert datetime.fromisoformat(first["virtual_now"]) == start
    assert datetime.fromisoformat(first["next_virtual_at"]) == start + timedelta(seconds=5)

    second = (await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")).json()
    assert datetime.fromisoformat(second["virtual_now"]) == start + timedelta(seconds=5)
    assert datetime.fromisoformat(second["next_virtual_at"]) == start + timedelta(days=1)
    read = (await client.get(f"/v1/scenarios/runs/{initial['scenario_run_id']}")).json()
    assert datetime.fromisoformat(read["business_clock"]["now"]) == start + timedelta(seconds=5)


async def test_run_reads_include_the_business_clock(client, scenario_files):
    run = await _reset(client)
    got = (await client.get(f"/v1/scenarios/runs/{run['scenario_run_id']}")).json()
    clock = got["business_clock"]
    assert clock["mode"] == "ready"
    assert clock["scenario_run_id"] == run["scenario_run_id"]
    assert clock["speed"] == 100000


async def test_continue_without_any_run_409(client, scenario_files):
    response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/continue")
    assert response.status_code == 409


async def test_continue_requires_a_completed_run(client, scenario_files):
    await _reset(client)
    response = await client.post(f"/v1/scenarios/{SCENARIO_ID}/continue")
    assert response.status_code == 409


async def test_continue_extends_time_past_the_completed_week(client, app, scenario_files):
    run = await _reset(client)
    await _activate_goal(client)
    await _complete(client, app, run)

    extended = await client.post(f"/v1/scenarios/{SCENARIO_ID}/continue")
    assert extended.status_code == 200
    body = extended.json()
    assert body["status"] == "extended"
    assert body["business_clock"]["mode"] == "extended"

    # Continuing an extension is an idempotent no-op...
    again = await client.post(f"/v1/scenarios/{SCENARIO_ID}/continue")
    assert again.status_code == 200
    assert again.json()["status"] == "extended"

    # ...and the plain run control never restarts a finished timeline.
    rerun = await client.post(f"/v1/scenarios/{SCENARIO_ID}/run")
    assert rerun.status_code == 200
    assert rerun.json()["status"] == "extended"


async def test_pausing_an_extension_freezes_the_clock_again(client, app, scenario_files):
    run = await _reset(client)
    await _activate_goal(client)
    await _complete(client, app, run)
    await client.post(f"/v1/scenarios/{SCENARIO_ID}/continue")

    # Stepping has no timeline left to advance and must not demote the run.
    step = await client.post(f"/v1/scenarios/{SCENARIO_ID}/step")
    assert step.status_code == 409

    paused = await client.post(f"/v1/scenarios/{SCENARIO_ID}/pause")
    assert paused.status_code == 200
    body = paused.json()
    # Frozen again where the extension got to; play (continue) can pick it back up.
    assert body["status"] == "completed"
    end = datetime.fromisoformat(body["virtual_end_at"])
    assert datetime.fromisoformat(body["virtual_now"]) >= end
    assert body["business_clock"]["mode"] == "completed"


async def test_resume_waits_only_the_remaining_offset(client, app, scenario_files):
    """Resuming a paused run must not re-wait the full elapsed virtual offset."""
    write_json(
        scenario_files / "resume_flow" / "scenario.json",
        {
            "scenario_id": "resume_flow",
            "title": "Resume Flow",
            "goal_text": "Maximize revenue this week.",
            "time_scale": 86400,
            "timeline": [
                {
                    "kind": "event",
                    "at_offset_s": 86390,
                    "endpoint": "/v1/orders",
                    "payload": {
                        "order_id": "ord_r1",
                        "items": [{"sku": "SKU-1", "quantity": 1}],
                    },
                },
                {
                    "kind": "event",
                    "at_offset_s": 86400,
                    "endpoint": "/v1/orders",
                    "payload": {
                        "order_id": "ord_r2",
                        "items": [{"sku": "SKU-1", "quantity": 1}],
                    },
                },
            ],
            "expected": {},
        },
    )
    reset = await client.post("/v1/scenarios/resume_flow/reset")
    run = reset.json()
    await _activate_goal(client)
    stepped = await client.post("/v1/scenarios/resume_flow/step")
    assert stepped.json()["current_index"] == 1

    import time

    started = time.monotonic()
    await client.post("/v1/scenarios/resume_flow/run")
    await app.state.scenario_engine.wait(run["scenario_run_id"])
    elapsed = time.monotonic() - started

    final = (await client.get(f"/v1/scenarios/runs/{run['scenario_run_id']}")).json()
    assert final["status"] == "completed"
    # Remaining offset is 10 virtual seconds at x86400 (~instant); the old bug
    # re-waited the full 86400s offset (a whole real second at this scale).
    assert elapsed < 0.9


async def test_total_virtual_days_counts_advance_days_not_boundary_spill(client, scenario_files):
    """A closing entry seconds past the last midnight must not add a phantom day."""
    write_json(
        scenario_files / "spill_flow" / "scenario.json",
        {
            "scenario_id": "spill_flow",
            "title": "Spill Flow",
            "goal_text": "Maximize revenue this week.",
            "time_scale": 100000,
            "timeline": [
                {
                    "kind": "event",
                    "at_offset_s": 0,
                    "endpoint": "/v1/orders",
                    "payload": {
                        "order_id": "ord_sp1",
                        "items": [{"sku": "SKU-1", "quantity": 1}],
                    },
                },
                {"kind": "advance_day", "day": 1},
                {"kind": "advance_day", "day": 2},
                # Closing note 60s after the final midnight (mirrors weekly_autopilot).
                {"kind": "expect", "day": 2, "at_offset_s": 60, "note": "final report"},
            ],
            "expected": {},
        },
    )
    run = (await client.post("/v1/scenarios/spill_flow/reset")).json()
    assert run["total_virtual_days"] == 2


async def test_seed_loader_configuration_only_leaves_the_store_facts_to_shopify(
    platform, scenario_files
):
    """Real-store bootstrap: Margvia's own configuration is loaded, and nothing
    the connected store owns — a demo product in a real-store world would be
    a product the merchant never listed, and a demo campaign whose offer
    targets one would be projected into what the model is shown."""
    loader = SeedLoader(scenario_files / "seed_store" / "data")
    counts = await loader.load(platform, "test", configuration_only=True)

    assert "segments" in counts
    assert {
        "products", "inventory", "campaigns", "orders", "sessions", "checkouts"
    }.isdisjoint(counts)
    store_doc = await platform.store.get("stores", STORE_ID)
    assert store_doc["segments"][0]["segment_id"] == "seg_loyal"
    # The storefront's configuration is Margvia's (threshold, checkout copy);
    # its product references are demo ids no real store lists, and the model
    # is shown the current storefront — so they arrive blank.
    storefront = store_doc["storefront"]
    assert storefront["free_shipping_threshold"] == 50.0
    assert storefront["checkout_message"] == "Welcome"
    assert storefront["checkout_message_template_id"] == "default"
    assert storefront["featured_ids"] == []
    assert storefront["featured_product_id"] is None
    assert storefront["product_order"] == []
    for collection in ("products", "inventory", "campaigns"):
        assert await platform.store.query(collection, [("store_id", "==", STORE_ID)]) == []
