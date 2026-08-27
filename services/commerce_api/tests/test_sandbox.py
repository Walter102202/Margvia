"""Sandbox palette routes: catalog composition, guards and event synthesis."""

from margvia_commerce.domain import sandbox_service as sandbox_module

from .conftest import STORE_ID, seed_commerce

RECIPE_IDS = [
    "demand_spike",
    "inventory_shock",
    "checkout_errors",
    "low_intent_traffic",
    "campaign_burn",
]


async def make_run(platform, status: str = "extended") -> None:
    """Persist a minimal scenario-run doc in the given status (test arrangement).

    The sandbox only reads the run's status and clock bookkeeping (the same
    ``latest_scenario_run`` read the dashboard uses); how the run reached that
    status is the scenario engine's concern, covered by its own tests.
    """
    now = platform.clock.now().isoformat()
    await platform.store.put(
        "scenario_runs",
        "scn_sandbox_test",
        {
            "scenario_run_id": "scn_sandbox_test",
            "scenario_id": "weekly_autopilot",
            "store_id": STORE_ID,
            "status": status,
            "virtual_start": now,
            "virtual_now": now,
            "clock_anchor_at": now,
            "time_scale": 1.0,
        },
    )


# --- catalog ---------------------------------------------------------------------------


async def test_catalog_lists_all_recipes_with_server_composed_targets(client, platform):
    await seed_commerce(platform.store)
    response = await client.get("/v1/sandbox/perturbations")
    assert response.status_code == 200
    catalog = response.json()

    assert [recipe["recipe_id"] for recipe in catalog["recipes"]] == RECIPE_IDS
    by_id = {recipe["recipe_id"]: recipe for recipe in catalog["recipes"]}

    spike = by_id["demand_spike"]
    assert spike["target_kind"] == "product"
    assert [target["target_id"] for target in spike["targets"]] == ["p_shampoo", "p_soap"]
    shampoo = spike["targets"][0]
    assert shampoo["label"] == "Herbal Shampoo"
    assert shampoo["detail"] == "45 in stock · $20.00"  # on_hand 50 - reserved 5

    burn = by_id["campaign_burn"]
    assert burn["target_kind"] == "campaign"
    assert [target["target_id"] for target in burn["targets"]] == ["cmp_1"]

    for untargeted in ("checkout_errors", "low_intent_traffic"):
        assert by_id[untargeted]["target_kind"] is None
        assert by_id[untargeted]["targets"] == []

    for recipe in catalog["recipes"]:
        assert {option["intensity"] for option in recipe["intensities"]} == {
            "small",
            "medium",
            "large",
        }
        assert recipe["title"] and recipe["description"] and recipe["reaction"]


async def test_catalog_reports_run_and_goal_state(client, platform):
    await seed_commerce(platform.store)
    first = (await client.get("/v1/sandbox/perturbations")).json()
    assert first["can_inject"] is False
    assert first["run_status"] is None
    assert first["goal_active"] is False
    assert first["goal_required_for_action"] is True
    assert first["goal_hint"]

    await make_run(platform, "extended")
    await platform.store.put(
        "goals", "goal_1", {"goal_id": "goal_1", "store_id": STORE_ID, "status": "active"}
    )
    second = (await client.get("/v1/sandbox/perturbations")).json()
    assert second["can_inject"] is True
    assert second["run_status"] == "extended"
    assert second["goal_active"] is True


async def test_catalog_product_targets_credit_inbound_matured_in_business_time(
    client, platform
):
    await seed_commerce(platform.store)
    await platform.store.patch(
        "inventory",
        "SKU-1",
        {
            "inbound": [
                {
                    "eta": platform.clock.now().date().isoformat(),
                    "quantity": 10,
                }
            ]
        },
    )

    catalog = (await client.get("/v1/sandbox/perturbations")).json()

    spike = next(item for item in catalog["recipes"] if item["recipe_id"] == "demand_spike")
    shampoo = next(item for item in spike["targets"] if item["target_id"] == "p_shampoo")
    assert shampoo["detail"] == "55 in stock · $20.00"


# --- guards ---------------------------------------------------------------------------


async def test_inject_requires_a_live_run(client, platform):
    await seed_commerce(platform.store)
    response = await client.post(
        "/v1/sandbox/perturbations/low_intent_traffic", json={"intensity": "small"}
    )
    assert response.status_code == 409
    assert response.json()["detail"] == sandbox_module.NOT_LIVE_DETAIL


async def test_inject_refuses_every_non_live_run_status(client, platform):
    await seed_commerce(platform.store)
    for status in ("ready", "paused", "completed", "failed"):
        await make_run(platform, status)
        response = await client.post(
            "/v1/sandbox/perturbations/low_intent_traffic", json={"intensity": "small"}
        )
        assert response.status_code == 409, status


async def test_inject_unknown_recipe_is_404(client, platform):
    await seed_commerce(platform.store)
    await make_run(platform)
    response = await client.post(
        "/v1/sandbox/perturbations/meteor_strike", json={"intensity": "medium"}
    )
    assert response.status_code == 404


async def test_inject_invalid_intensity_is_422(client, platform):
    await seed_commerce(platform.store)
    await make_run(platform)
    response = await client.post(
        "/v1/sandbox/perturbations/low_intent_traffic", json={"intensity": "apocalyptic"}
    )
    assert response.status_code == 422


async def test_product_recipe_requires_an_existing_target(client, platform):
    await seed_commerce(platform.store)
    await make_run(platform)
    missing = await client.post(
        "/v1/sandbox/perturbations/demand_spike", json={"intensity": "medium"}
    )
    assert missing.status_code == 422

    unknown = await client.post(
        "/v1/sandbox/perturbations/demand_spike",
        json={"intensity": "medium", "target_id": "p_nope"},
    )
    assert unknown.status_code == 404


async def test_campaign_recipe_requires_an_active_campaign(client, platform):
    await seed_commerce(platform.store)
    await make_run(platform)
    missing = await client.post(
        "/v1/sandbox/perturbations/campaign_burn", json={"intensity": "medium"}
    )
    assert missing.status_code == 422

    await platform.store.patch("campaigns", "cmp_1", {"status": "paused"})
    paused = await client.post(
        "/v1/sandbox/perturbations/campaign_burn",
        json={"intensity": "medium", "target_id": "cmp_1"},
    )
    assert paused.status_code == 404


# --- event synthesis -------------------------------------------------------------------


async def test_demand_spike_synthesizes_marked_orders_through_ingestion(client, platform):
    await seed_commerce(platform.store)
    await make_run(platform)
    response = await client.post(
        "/v1/sandbox/perturbations/demand_spike",
        json={"intensity": "medium", "target_id": "p_shampoo"},
    )
    assert response.status_code == 200
    body = response.json()

    # Medium buys 60% of the 45 available units -> 27 units in 6 orders of <=5.
    assert body["injected_events"] == 6
    assert len(body["event_ids"]) == 6
    assert body["business_time"]
    assert "orders" in body["summary"]

    inventory = await platform.store.get("inventory", "SKU-1")
    assert inventory["on_hand"] == 50 - 27

    for event_id in body["event_ids"]:
        event = await platform.store.get("events", event_id)
        assert event["event_type"] == "order.created"
        assert event["source"] == "sandbox"
        assert event["source_context"] == {
            "sandbox": True,
            "recipe_id": "demand_spike",
            "intensity": "medium",
        }
        # Roots of a new decision path, published on the commerce topic only.
        assert event["root_trigger_id"] == event["event_id"]
    topics = {topic for topic, _payload, _attrs in platform.bus.published}
    assert topics == {platform.settings.topic_commerce_events}


async def test_demand_spike_on_stocked_out_product_is_422(client, platform):
    await seed_commerce(platform.store)
    await make_run(platform)
    await platform.store.patch("inventory", "SKU-1", {"on_hand": 0})
    response = await client.post(
        "/v1/sandbox/perturbations/demand_spike",
        json={"intensity": "large", "target_id": "p_shampoo"},
    )
    assert response.status_code == 422
    assert "out of stock" in response.json()["detail"]


async def test_inventory_shock_books_one_recount_adjustment(client, platform):
    await seed_commerce(platform.store)
    await make_run(platform)
    response = await client.post(
        "/v1/sandbox/perturbations/inventory_shock",
        json={"intensity": "medium", "target_id": "p_shampoo"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["injected_events"] == 1

    # No sales history here -> weekly demand 0 -> medium leaves 0 sellable:
    # delta = -(available 45 - safety 10) = -35, so on_hand 50 -> 15.
    inventory = await platform.store.get("inventory", "SKU-1")
    assert inventory["on_hand"] == 15

    event = await platform.store.get("events", body["event_ids"][0])
    assert event["event_type"] == "inventory.adjusted"
    assert event["payload"]["reason"] == "warehouse_recount"
    assert event["source"] == "sandbox"
    assert event["source_context"]["recipe_id"] == "inventory_shock"


async def test_checkout_errors_wave_is_mostly_failed_payments(client, platform):
    await seed_commerce(platform.store)
    await make_run(platform)
    response = await client.post(
        "/v1/sandbox/perturbations/checkout_errors", json={"intensity": "medium"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["injected_events"] == 60

    checkouts = await platform.store.query("checkouts", [("store_id", "==", STORE_ID)])
    abandoned = [doc for doc in checkouts if doc["status"] == "abandoned"]
    completed = [doc for doc in checkouts if doc["status"] == "completed"]
    assert len(abandoned) == 55
    assert len(completed) == 5
    assert all(doc["abandon_reason"] == "payment_failed" for doc in abandoned)


async def test_low_intent_traffic_injects_non_converting_sessions(client, platform):
    await seed_commerce(platform.store)
    await make_run(platform)
    response = await client.post(
        "/v1/sandbox/perturbations/low_intent_traffic", json={"intensity": "small"}
    )
    assert response.status_code == 200
    assert response.json()["injected_events"] == 40

    sessions = await platform.store.query("sessions", [("store_id", "==", STORE_ID)])
    assert len(sessions) == 40
    assert all(doc["converted"] is False for doc in sessions)
    assert all(doc["viewed_product_ids"] in (["p_shampoo"], ["p_soap"]) for doc in sessions)


async def test_campaign_burn_raises_spend_on_top_of_current_metrics(client, platform):
    await seed_commerce(platform.store)
    await make_run(platform)
    response = await client.post(
        "/v1/sandbox/perturbations/campaign_burn",
        json={"intensity": "medium", "target_id": "cmp_1"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["injected_events"] == 1

    campaign = await platform.store.get("campaigns", "cmp_1")
    assert campaign["spend"] == 10.0 + 200.0
    assert campaign["attributable_revenue"] == 40.0 + 30.0
    assert campaign["recipients"] == 200 + 40
    assert campaign["conversions"] == 4 + 2

    event = await platform.store.get("events", body["event_ids"][0])
    assert event["event_type"] == "campaign.metrics_updated"
    assert event["source_context"]["recipe_id"] == "campaign_burn"


async def test_injection_respects_the_hard_event_cap(client, platform, monkeypatch):
    await seed_commerce(platform.store)
    await make_run(platform)
    monkeypatch.setattr(sandbox_module, "MAX_EVENTS_PER_INJECTION", 7)
    response = await client.post(
        "/v1/sandbox/perturbations/low_intent_traffic", json={"intensity": "large"}
    )
    assert response.status_code == 200
    assert response.json()["injected_events"] == 7
