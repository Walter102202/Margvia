"""Dashboard math per PRD 22.2: snapshot pointer + goal + incidents + cost aggregates."""

import pytest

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
            "baseline_weekly_revenue": 1400.0,
            "projected_gross_margin_pct": 0.40,
        },
        "schema_version": 1,
    }
    await platform.store.put("business_snapshots", f"current_{STORE_ID}", snapshot)

    goal_response = await client.post("/v1/goals", json=make_contract())
    goal = goal_response.json()
    await client.post(f"/v1/goals/{goal['goal_id']}/activate")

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
    assert body["marketing_spend"] == 120.0
    assert body["remaining_budget"] == pytest.approx(180.0)  # 300 budget − 120 spent


async def test_dashboard_stockout_and_incidents(client, dashboard_fixture):
    body = (await client.get("/v1/dashboard")).json()

    risk = body["stockout_risk"]
    at_risk_skus = {row["sku"] for row in risk["skus"]}
    assert "SKU-1" in at_risk_skus  # available 5 <= safety 10 and ~1.25 days of supply
    assert "SKU-2" not in at_risk_skus
    assert risk["at_risk_count"] == 1

    assert body["active_incident_count"] == 1
    assert body["active_incidents"][0]["incident_id"] == "inc_open"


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


async def test_next_daily_review_follows_the_business_clock(client, platform):
    from datetime import UTC, datetime, timedelta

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
            "virtual_start": (virtual_now - timedelta(days=4)).isoformat(),
            "virtual_now": virtual_now.isoformat(),
        },
    )
    await platform.store.put(
        "goals",
        "goal_clock",
        {
            "goal_id": "goal_clock",
            "store_id": STORE_ID,
            "status": "active",
            "source_text": "Maximize revenue this week.",
            "autonomy_mode": "autonomous_within_policy",
            "horizon": {
                "start_at": (virtual_now - timedelta(days=4)).isoformat(),
                "end_at": (virtual_now + timedelta(days=3)).isoformat(),
                "timezone": "UTC",
            },
        },
    )

    body = (await client.get("/v1/dashboard")).json()
    # The next review is the next VIRTUAL midnight, not tonight's real one.
    assert body["next_daily_review"] == "2026-08-27T00:00:00+00:00"
