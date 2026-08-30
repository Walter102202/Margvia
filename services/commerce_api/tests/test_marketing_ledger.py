"""`GET /v1/goals/{id}/marketing-ledger`: the audit behind the budget card."""

from .conftest import STORE_ID, make_contract

GOAL_ID = "goal_ledger_test"


async def seed_ledger(platform) -> None:
    store = platform.store
    goal = make_contract(status="active")
    goal["goal_id"] = GOAL_ID
    goal["marketing_spend_baseline"] = {
        "cmp_hist_spring_glow": 45.0,
        "cmp_hist_summer_hair": 30.0,
        "cmp_active_skin_ritual": 18.0,
    }
    await store.put("goals", GOAL_ID, goal)

    store_doc = await store.get("stores", STORE_ID) or {"store_id": STORE_ID}
    store_doc["segments"] = [
        {
            "segment_id": "seg_vip",
            "name": "VIP repeat buyers",
            "allowlisted": True,
        }
    ]
    await store.put("stores", STORE_ID, store_doc)
    await store.put(
        "products",
        "prod_skin_serum",
        {
            "product_id": "prod_skin_serum",
            "store_id": STORE_ID,
            "sku": "SKIN-SERUM-30",
            "name": "Vitamin C Serum",
            "active": True,
        },
    )

    for campaign_id, name, status, spend, offer in (
        ("cmp_hist_spring_glow", "Spring Glow Skincare Push", "ended", 45.0, {}),
        ("cmp_hist_summer_hair", "Summer Hair Repair Week", "ended", 30.0, {}),
        (
            "cmp_active_skin_ritual",
            "Skin Ritual VIP Preview",
            "active",
            60.0,
            {
                "channel": "meta_ads",
                "simulated": True,
                "product_or_bundle_id": "prod_skin_serum",
                "offer_pct": 0.10,
                "daily_budget": 25.0,
            },
        ),
    ):
        await store.put(
            "campaigns",
            campaign_id,
            {
                "campaign_id": campaign_id,
                "store_id": STORE_ID,
                "name": name,
                "segment_id": "seg_vip",
                "status": status,
                "budget": 150.0,
                "spend": spend,
                "offer": offer,
            },
        )

    await store.put(
        "agent_runs",
        "run_activation01",
        {
            "workflow_run_id": "run_activation01",
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "trigger_type": "goal_activated",
            "trigger_ref": "evt_activation1",
            "started_at": "2026-08-22T00:00:00+00:00",
            "status": "SUCCESS",
        },
    )


async def test_ledger_shows_the_goal_scoped_spend_and_its_attribution(client, platform):
    await seed_ledger(platform)

    response = await client.get(f"/v1/goals/{GOAL_ID}/marketing-ledger")

    assert response.status_code == 200
    body = response.json()
    assert body["goal_id"] == GOAL_ID
    assert body["baseline_missing"] is False
    assert body["maximum_marketing_spend"] == 300.0
    assert body["spent"] == 42.0
    assert body["remaining"] == 258.0
    assert [line["campaign_id"] for line in body["lines"]] == [
        "cmp_active_skin_ritual",
        "cmp_hist_spring_glow",
        "cmp_hist_summer_hair",
    ]
    running = body["lines"][0]
    assert running["name"] == "Skin Ritual VIP Preview"
    assert running["origin"] == "inherited"
    assert running["spend_at_activation"] == 18.0
    assert running["spend_since_activation"] == 42.0
    assert running["channel"] == "meta_ads"
    assert running["simulated"] is True
    assert running["target_id"] == "prod_skin_serum"
    assert running["target_name"] == "Vitamin C Serum"
    assert running["segment_id"] == "seg_vip"
    assert running["segment_name"] == "VIP repeat buyers"
    assert running["offer_pct"] == 0.10
    assert running["decision"] == {
        "kind": "kept_at_activation",
        "action_id": None,
        "workflow_run_id": "run_activation01",
        "incident_id": None,
    }
    # The two campaigns that ended before the goal started contribute nothing.
    assert [line["spend_since_activation"] for line in body["lines"][1:]] == [0.0, 0.0]


async def test_ledger_attributes_a_campaign_margvia_paused(client, platform):
    await seed_ledger(platform)
    paused = await platform.store.get("campaigns", "cmp_active_skin_ritual")
    paused["status"] = "paused"
    await platform.store.put("campaigns", "cmp_active_skin_ritual", paused)
    await platform.store.put(
        "actions",
        "act_pause000001",
        {
            "action_id": "act_pause000001",
            "goal_id": GOAL_ID,
            "incident_id": "inc_campaign0001",
            "workflow_run_id": "run_campaign0001",
            "tool": "pause_campaign",
            "status": "SUCCESS",
            "started_at": "2026-08-23T00:00:00+00:00",
            "parameters": {"campaign_id": "cmp_active_skin_ritual"},
        },
    )

    body = (await client.get(f"/v1/goals/{GOAL_ID}/marketing-ledger")).json()

    line = next(row for row in body["lines"] if row["campaign_id"] == "cmp_active_skin_ritual")
    assert line["status"] == "paused"
    assert line["decision"]["kind"] == "paused"
    assert line["decision"]["action_id"] == "act_pause000001"
    assert line["decision"]["incident_id"] == "inc_campaign0001"


async def test_ledger_404s_on_an_unknown_goal(client):
    response = await client.get("/v1/goals/goal_missing/marketing-ledger")

    assert response.status_code == 404
    assert "goal_missing" in response.json()["detail"]


async def test_ledger_flags_a_goal_activated_before_the_freeze_existed(client, platform):
    await seed_ledger(platform)
    goal = await platform.store.get("goals", GOAL_ID)
    del goal["marketing_spend_baseline"]
    await platform.store.put("goals", GOAL_ID, goal)

    body = (await client.get(f"/v1/goals/{GOAL_ID}/marketing-ledger")).json()

    assert body["baseline_missing"] is True
    assert body["spent"] == 135.0
