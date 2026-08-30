"""Dashboard math per PRD 22.2: snapshot pointer + goal + incidents + cost aggregates."""

import pytest
from margvia_commerce.domain.dashboard_service import _stockout_risk

from .conftest import STORE_ID, make_contract


@pytest.fixture
async def dashboard_fixture(platform, client):
    snapshot = {
        "snapshot_id": "snap_1",
        "store_id": STORE_ID,
        "state_version": 42,
        "as_of": "2026-08-19T12:00:00+00:00",
        "rolling_7d_net_revenue": 1200.0,
        "rolling_7d_cogs": 700.0,
        "rolling_7d_gross_margin_pct": 0.4167,
        "projected_weekly_revenue": 1500.0,
        "marketing_spend_total": 120.0,
        "sku_velocity": {
            "SKU-1": {
                "recent_daily_velocity": 4.0,
                "same_weekday_baseline": 3.5,
                "adjusted_daily_forecast": 4.0,
            },
            "SKU-2": {
                "recent_daily_velocity": 0.5,
                "same_weekday_baseline": 0.5,
                "adjusted_daily_forecast": 0.5,
            },
        },
        "stock": {
            "SKU-1": {
                "on_hand": 8,
                "reserved": 3,
                "available": 5,
                "safety_stock": 10,
                "inbound": [],
                "age_days": 12,
            },
            "SKU-2": {
                "on_hand": 90,
                "reserved": 0,
                "available": 90,
                "safety_stock": 15,
                "inbound": [],
                "age_days": 30,
            },
        },
        "conversion": {"sessions": 200, "orders": 6},
        "checkout": {"started": 40, "completed": 30},
        "campaigns": {},
        "extras": {
            "projected_gross_margin_pct": 0.40,
        },
        "schema_version": 1,
    }
    await platform.store.put("business_snapshots", f"current_{STORE_ID}", snapshot)
    for product_id, sku, name in (
        ("prod_1", "SKU-1", "Hair Oil"),
        ("prod_2", "SKU-2", "Night Cream"),
    ):
        await platform.store.put(
            "products",
            product_id,
            {
                "product_id": product_id,
                "store_id": STORE_ID,
                "sku": sku,
                "name": name,
                "category": "skin",
                "price": 30.0,
                "unit_cost": 10.0,
                "discount_pct": 0.0,
                "elasticity": -1.5,
                "active": True,
                "schema_version": 1,
            },
        )
    # The campaign documents behind the snapshot's lifetime aggregate: the
    # dashboard reads them, not marketing_spend_total (marketing_ledger).
    await platform.store.put(
        "campaigns",
        "cmp_hist",
        {
            "campaign_id": "cmp_hist",
            "store_id": STORE_ID,
            "name": "Last month's push",
            "segment_id": "seg_all",
            "status": "ended",
            "budget": 200.0,
            "spend": 90.0,
        },
    )
    await platform.store.put(
        "campaigns",
        "cmp_running",
        {
            "campaign_id": "cmp_running",
            "store_id": STORE_ID,
            "name": "Skin Ritual VIP Preview",
            "segment_id": "seg_vip",
            "status": "active",
            "budget": 150.0,
            "spend": 30.0,
        },
    )

    goal_response = await client.post("/v1/goals", json=make_contract())
    goal = goal_response.json()
    await client.post(f"/v1/goals/{goal['goal_id']}/activate")
    # The signal worker freezes the no-action baseline on the goal when it
    # ingests goal.activated (see margvia_signals.ingest); these unit tests
    # have no worker, so stamp the frozen value directly.
    await _freeze_baseline(platform, goal["goal_id"], 1400.0)

    await platform.store.put(
        "incidents",
        "inc_open",
        {
            "incident_id": "inc_open",
            "store_id": STORE_ID,
            "signal_type": "inventory_plan_at_risk",
            "severity": "high",
            "status": "OPEN",
            "priority": 2,
            "opened_at": "2026-08-19T11:00:00+00:00",
        },
    )
    await platform.store.put(
        "incidents",
        "inc_done",
        {
            "incident_id": "inc_done",
            "store_id": STORE_ID,
            "signal_type": "conversion_drop_detected",
            "severity": "medium",
            "status": "RESOLVED",
            "priority": 4,
            "opened_at": "2026-08-18T11:00:00+00:00",
        },
    )

    await platform.store.put(
        "model_calls",
        "llm_dash_1",
        {
            "model_call_id": "llm_dash_1",
            "workflow_run_id": "run_1",
            "goal_id": goal["goal_id"],
            "incident_id": "inc_open",
            "agent_stage": "CommerceDirector",
            "model": "fake-gemini",
            "prompt_template_id": "commerce_director",
            "prompt_template_version": "v1",
            "prompt_template_hash": "beef",
            "started_at": "2026-08-19T11:30:00+00:00",
            "latency_ms": 90,
            "status": "SUCCESS",
            "usage": {"prompt_tokens": 10, "candidate_tokens": 5, "total_tokens": 15},
            "pricing_catalog_version": "pricing_v1",
            "estimated_cost_usd": "0.0005",
            "store_id": STORE_ID,
        },
    )
    return goal


async def test_dashboard_math(client, dashboard_fixture):
    response = await client.get("/v1/dashboard")
    assert response.status_code == 200
    body = response.json()

    assert body["store_id"] == STORE_ID
    assert body["state_version"] == 42
    assert body["revenue_realized"] == 1200.0
    assert body["baseline_forecast"] == 1400.0
    assert body["current_forecast"] == 1500.0
    assert body["revenue_lift"] == pytest.approx(100.0)
    assert body["gross_margin_current"] == pytest.approx(0.4167)
    assert body["gross_margin_projected"] == pytest.approx(0.40)
    # No frozen baseline on this goal (activated before the freeze existed):
    # the lifetime figure stands, $90 + $30.
    assert body["marketing_spend"] == 120.0
    assert body["remaining_budget"] == pytest.approx(180.0)  # 300 budget − 120 spent


async def test_dashboard_charges_the_goal_only_what_it_spent(client, platform, dashboard_fixture):
    """The budget card counts spend since activation, per campaign."""
    goal_id = dashboard_fixture["goal_id"]
    goal_doc = await platform.store.get("goals", goal_id)
    await platform.store.patch(
        "goals",
        goal_id,
        {"marketing_spend_baseline": {"cmp_hist": 90.0, "cmp_running": 12.0}},
        expected_version=int(goal_doc["_version"]),
    )

    body = (await client.get("/v1/dashboard")).json()

    assert body["marketing_spend"] == pytest.approx(18.0)
    assert body["remaining_budget"] == pytest.approx(282.0)


async def test_dashboard_budget_is_untouched_by_campaigns_that_ended_first(
    client, platform, dashboard_fixture
):
    goal_id = dashboard_fixture["goal_id"]
    goal_doc = await platform.store.get("goals", goal_id)
    await platform.store.patch(
        "goals",
        goal_id,
        {"marketing_spend_baseline": {"cmp_hist": 90.0, "cmp_running": 30.0}},
        expected_version=int(goal_doc["_version"]),
    )

    body = (await client.get("/v1/dashboard")).json()

    assert body["marketing_spend"] == 0.0
    assert body["remaining_budget"] == pytest.approx(300.0)


async def _freeze_baseline(platform, goal_id: str, value: float) -> None:
    goal_doc = await platform.store.get("goals", goal_id)
    await platform.store.patch(
        "goals",
        goal_id,
        {"baseline_weekly_revenue": value},
        expected_version=int(goal_doc["_version"]),
    )


async def test_lift_is_zero_when_the_projection_never_moved(client, platform):
    """No agent effect: current equals the frozen baseline and the lift is 0."""
    snapshot = {
        "snapshot_id": "snap_flat",
        "store_id": STORE_ID,
        "projected_weekly_revenue": 2000.0,
        "extras": {},
    }
    await platform.store.put("business_snapshots", f"current_{STORE_ID}", snapshot)
    goal = (await client.post("/v1/goals", json=make_contract())).json()
    await client.post(f"/v1/goals/{goal['goal_id']}/activate")
    await _freeze_baseline(platform, goal["goal_id"], 2000.0)

    body = (await client.get("/v1/dashboard")).json()
    assert body["baseline_forecast"] == 2000.0
    assert body["current_forecast"] == 2000.0
    assert body["revenue_lift"] == 0.0


async def test_lift_diverges_once_actions_move_the_live_projection(client, platform):
    """Executed actions move projected_weekly_revenue; the frozen baseline does not follow."""
    snapshot = {
        "snapshot_id": "snap_pre",
        "store_id": STORE_ID,
        "projected_weekly_revenue": 2000.0,
        "extras": {},
    }
    await platform.store.put("business_snapshots", f"current_{STORE_ID}", snapshot)
    goal = (await client.post("/v1/goals", json=make_contract())).json()
    await client.post(f"/v1/goals/{goal['goal_id']}/activate")
    await _freeze_baseline(platform, goal["goal_id"], 2000.0)

    await platform.store.put(
        "business_snapshots",
        f"current_{STORE_ID}",
        {**snapshot, "snapshot_id": "snap_post", "projected_weekly_revenue": 2150.5},
    )

    body = (await client.get("/v1/dashboard")).json()
    assert body["baseline_forecast"] == 2000.0
    assert body["current_forecast"] == 2150.5
    assert body["revenue_lift"] == pytest.approx(150.5)


async def test_dashboard_stockout_and_incidents(client, dashboard_fixture):
    body = (await client.get("/v1/dashboard")).json()

    risk = body["stockout_risk"]
    at_risk_skus = {row["sku"] for row in risk["skus"]}
    assert "SKU-1" in at_risk_skus  # available 5 <= safety 10 and ~1.25 days of supply
    assert "SKU-2" not in at_risk_skus
    assert risk["at_risk_count"] == 1
    assert risk["tracked_count"] == 2  # every SKU the store tracks, at risk or not

    assert body["active_incident_count"] == 1
    assert body["active_incidents"][0]["incident_id"] == "inc_open"


async def test_dashboard_stockout_risk_ignores_inactive_products(
    client, platform, dashboard_fixture
):
    snapshot_id = f"current_{STORE_ID}"
    snapshot = await platform.store.get("business_snapshots", snapshot_id)
    snapshot["stock"]["GIFT-10"] = {
        "on_hand": 0,
        "reserved": 0,
        "available": 0,
        "safety_stock": 0,
        "inbound": [],
        "age_days": 1,
    }
    snapshot["sku_velocity"]["GIFT-10"] = {
        "recent_daily_velocity": 0.0,
        "adjusted_daily_forecast": 0.0,
    }
    await platform.store.put("business_snapshots", snapshot_id, snapshot)
    await platform.store.put(
        "products",
        "prod_gift",
        {
            "product_id": "prod_gift",
            "store_id": STORE_ID,
            "sku": "GIFT-10",
            "name": "Gift Card",
            "category": "giftcard",
            "price": 10.0,
            "unit_cost": 6.0,
            "discount_pct": 0.0,
            "elasticity": -1.5,
            "active": False,
            "schema_version": 1,
        },
    )

    risk = (await client.get("/v1/dashboard")).json()["stockout_risk"]

    assert risk["tracked_count"] == 2
    assert risk["at_risk_count"] == 1
    assert [row["sku"] for row in risk["skus"]] == ["SKU-1"]


def test_stockout_risk_counts_every_tracked_sku_as_the_denominator():
    """"1 of N products at risk" needs N: tracked_count is the whole stock map, not the risky subset."""
    snapshot = {
        "stock": {
            "SKU-A": {"available": 2, "safety_stock": 10},
            "SKU-B": {"available": 80, "safety_stock": 5},
            "SKU-C": {"available": 60, "safety_stock": 5},
        },
        "sku_velocity": {
            "SKU-A": {"adjusted_daily_forecast": 3.0},
            "SKU-B": {"adjusted_daily_forecast": 1.0},
            "SKU-C": {"adjusted_daily_forecast": 0.5},
        },
    }

    risk = _stockout_risk(snapshot, {"SKU-A", "SKU-B", "SKU-C"})

    assert risk["tracked_count"] == 3
    assert risk["at_risk_count"] == 1
    assert [row["sku"] for row in risk["skus"]] == ["SKU-A"]


def test_stockout_risk_of_an_empty_snapshot_tracks_nothing():
    assert _stockout_risk({}, set()) == {
        "at_risk_count": 0,
        "tracked_count": 0,
        "skus": [],
    }


async def test_dashboard_projects_every_outbound_delivery_across_channels_and_outcomes(
    client, platform, dashboard_fixture
):
    incident = await platform.store.get("incidents", "inc_open")
    assert incident is not None
    await platform.store.patch(
        "incidents",
        "inc_open",
        {
            "notifications": [
                {
                    "channel": "telegram",
                    "status": "SENT",
                    "external_ref": "message-101",
                    "kind": "ACTION_EXECUTED",
                    "at": "2026-08-19T11:05:00+00:00",
                },
                {
                    "channel": "telegram",
                    "status": "FAILED",
                    "external_ref": None,
                    "kind": "ROLLED_BACK",
                    "at": "2026-08-19T11:06:00+00:00",
                },
                {
                    "channel": "telegram",
                    "status": "SENT",
                    "external_ref": "message-102",
                    "kind": "ROLLED_BACK",
                    "at": "2026-08-19T11:07:00+00:00",
                },
            ]
        },
        expected_version=int(incident["_version"]),
    )
    await platform.store.put(
        "intervention_requests",
        "ireq_telegram",
        {
            "intervention_request_id": "ireq_telegram",
            "store_id": dashboard_fixture["store_id"],
            "incident_id": "inc_open",
            "created_at": "2026-08-19T11:08:00+00:00",
            "channel_delivery": {
                "channel": "console",
                "status": "AVAILABLE_IN_THREAD",
                "external_ref": None,
            },
        },
    )

    body = (await client.get("/v1/dashboard")).json()

    assert body["outbound_notifications"] == [
        {
            "delivery_id": (
                "inc_open:POLICY_BLOCKED:2026-08-19T11:08:00+00:00"
            ),
            "incident_id": "inc_open",
            "kind": "POLICY_BLOCKED",
            "channel": "console",
            "status": "AVAILABLE_IN_THREAD",
            "sent_at": "2026-08-19T11:08:00+00:00",
        },
        {
            "delivery_id": "inc_open:ROLLED_BACK:message-102",
            "incident_id": "inc_open",
            "kind": "ROLLED_BACK",
            "channel": "telegram",
            "status": "SENT",
            "sent_at": "2026-08-19T11:07:00+00:00",
        },
        {
            "delivery_id": "inc_open:ROLLED_BACK:2026-08-19T11:06:00+00:00",
            "incident_id": "inc_open",
            "kind": "ROLLED_BACK",
            "channel": "telegram",
            "status": "FAILED",
            "sent_at": "2026-08-19T11:06:00+00:00",
        },
        {
            "delivery_id": "inc_open:ACTION_EXECUTED:message-101",
            "incident_id": "inc_open",
            "kind": "ACTION_EXECUTED",
            "channel": "telegram",
            "status": "SENT",
            "sent_at": "2026-08-19T11:05:00+00:00",
        },
    ]


async def test_dashboard_goal_autonomy_and_costs(client, dashboard_fixture):
    body = (await client.get("/v1/dashboard")).json()
    assert body["goal"]["goal_id"] == dashboard_fixture["goal_id"]
    assert body["autonomy"] == {
        "mode": "autonomous_within_policy",
        "goal_status": "active",
    }
    assert body["next_daily_review"] is not None
    assert body["model_call_count"] == 1
    assert body["estimated_model_cost_usd"] == "0.0005"


async def test_dashboard_without_snapshot_or_goal(client):
    response = await client.get("/v1/dashboard")
    assert response.status_code == 200
    body = response.json()
    assert body["revenue_realized"] == 0.0
    assert body["goal"] is None
    assert body["autonomy"] is None
    assert body["next_daily_review"] is None
    assert body["model_call_count"] == 0
    assert body["remaining_budget"] is None
    assert body["lab"] is None


async def test_dashboard_surfaces_running_lab_scenario(client, platform):
    """The console mirrors a live Scenario Lab run (PRD 22.2: live state, lab<->console)."""
    await platform.store.put(
        "scenario_runs",
        "scn_old",
        {
            "scenario_run_id": "scn_old",
            "scenario_id": "conversion_drop",
            "store_id": STORE_ID,
            "status": "completed",
            "current_index": 4,
            "total_entries": 4,
            "virtual_day": 1,
            "virtual_start": "2026-08-19T10:00:00+00:00",
        },
    )
    await platform.store.put(
        "scenario_runs",
        "scn_live",
        {
            "scenario_run_id": "scn_live",
            "scenario_id": "weekly_autopilot",
            "store_id": STORE_ID,
            "status": "running",
            "current_index": 2,
            "total_entries": 40,
            "virtual_day": 1,
            "virtual_start": "2026-08-19T12:00:00+00:00",
        },
    )

    body = (await client.get("/v1/dashboard")).json()
    assert body["lab"] == {
        "scenario_run_id": "scn_live",
        "scenario_id": "weekly_autopilot",
        "status": "running",
        "current_index": 2,
        "total_entries": 40,
        "virtual_day": 1,
    }


# --- business clock on the dashboard (margvia_domain.business_clock) ---------------------------


async def test_dashboard_exposes_the_business_clock(client, platform):
    from datetime import UTC, datetime, timedelta

    body = (await client.get("/v1/dashboard")).json()
    assert body["business_clock"]["mode"] == "real"

    virtual_now = datetime(2026, 8, 26, 9, 0, 0, tzinfo=UTC)
    await platform.store.put(
        "scenario_runs",
        "scn_clock",
        {
            "scenario_run_id": "scn_clock",
            "scenario_id": "weekly_autopilot",
            "store_id": STORE_ID,
            "status": "paused",
            "time_scale": 20000,
            "total_virtual_days": 7,
            "virtual_start": (virtual_now - timedelta(days=4)).isoformat(),
            "virtual_now": virtual_now.isoformat(),
        },
    )

    clock = (await client.get("/v1/dashboard")).json()["business_clock"]
    assert clock["mode"] == "paused"
    assert datetime.fromisoformat(clock["now"]) == virtual_now
    assert clock["day"] == 5
    assert clock["total_days"] == 7
    assert clock["speed"] == 20000


def _clock_run(virtual_now, virtual_start, *, status="paused", **overrides):
    from datetime import timedelta

    run = {
        "scenario_run_id": "scn_clock",
        "scenario_id": "weekly_autopilot",
        "store_id": STORE_ID,
        "status": status,
        "time_scale": 20000,
        "total_virtual_days": 7,
        "virtual_start": virtual_start.isoformat(),
        "virtual_now": virtual_now.isoformat(),
        "virtual_end_at": (virtual_start + timedelta(days=7)).isoformat(),
    }
    run.update(overrides)
    return run


async def _seed_active_goal(platform, start, end, goal_id="goal_clock"):
    await platform.store.put(
        "goals",
        goal_id,
        {
            "goal_id": goal_id,
            "store_id": STORE_ID,
            "status": "active",
            "source_text": "Maximize revenue this week.",
            "autonomy_mode": "autonomous_within_policy",
            "horizon": {
                "start_at": start.isoformat(),
                "end_at": end.isoformat(),
                "timezone": "UTC",
            },
        },
    )


async def test_next_daily_review_follows_the_scenario_review_grid(client, platform):
    from datetime import UTC, datetime, timedelta

    virtual_now = datetime(2026, 8, 26, 9, 0, 0, tzinfo=UTC)
    virtual_start = virtual_now - timedelta(days=4)
    await platform.store.put(
        "scenario_runs", "scn_clock", _clock_run(virtual_now, virtual_start)
    )
    await _seed_active_goal(
        platform, virtual_start, virtual_now + timedelta(days=3)
    )

    body = (await client.get("/v1/dashboard")).json()
    # Reviews fire as the timeline's advance_day entries land, at
    # virtual_start + N days — NOT at virtual midnight.
    assert body["next_daily_review"] == "2026-08-27T09:00:00+00:00"


async def test_next_daily_review_none_once_the_timeline_is_exhausted(client, platform):
    from datetime import UTC, datetime, timedelta

    virtual_start = datetime(2026, 8, 22, 9, 0, 0, tzinfo=UTC)
    end = virtual_start + timedelta(days=7)
    await _seed_active_goal(platform, virtual_start, end + timedelta(days=2))

    for status in ("completed", "extended"):
        await platform.store.put(
            "scenario_runs",
            "scn_clock",
            _clock_run(end, virtual_start, status=status, next_virtual_at=None),
        )
        body = (await client.get("/v1/dashboard")).json()
        assert body["next_daily_review"] is None, status


async def test_next_daily_review_respects_timeline_and_horizon_bounds(client, platform):
    from datetime import UTC, datetime, timedelta

    virtual_start = datetime(2026, 8, 22, 9, 0, 0, tzinfo=UTC)
    # Frozen on day 7, past the last advance_day entry: no review remains.
    virtual_now = virtual_start + timedelta(days=6, hours=20)
    await platform.store.put(
        "scenario_runs",
        "scn_clock",
        _clock_run(virtual_now, virtual_start, total_virtual_days=6),
    )
    await _seed_active_goal(platform, virtual_start, virtual_start + timedelta(days=7))
    body = (await client.get("/v1/dashboard")).json()
    assert body["next_daily_review"] is None

    # Mid-timeline but the goal horizon ends before the next entry lands.
    await platform.store.put(
        "scenario_runs",
        "scn_clock",
        _clock_run(virtual_start + timedelta(days=2, hours=3), virtual_start),
    )
    await _seed_active_goal(
        platform, virtual_start, virtual_start + timedelta(days=2, hours=12)
    )
    body = (await client.get("/v1/dashboard")).json()
    assert body["next_daily_review"] is None


async def test_next_daily_review_without_a_run_is_the_next_utc_midnight(
    client, platform
):
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    await _seed_active_goal(platform, now - timedelta(days=1), now + timedelta(days=6))

    body = (await client.get("/v1/dashboard")).json()
    expected = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    assert body["next_daily_review"] == expected.isoformat()
