"""Happy path + precondition failures for the campaign tools."""

from margvia_tools.compensation import AT_ROLLBACK_TIME

from .conftest import make_request


async def test_create_campaign_happy_path(gateway, platform, bus):
    req = make_request(
        "create_campaign",
        {
            "segment_id": "seg_loyal",
            "product_or_bundle_id": "p_shampoo",
            "offer_pct": 0.15,
            "daily_budget": 20.0,
        },
    )
    result = await gateway.execute(req)

    assert result.status == "SUCCESS"
    campaign_id = result.after_state["campaign_id"]
    assert campaign_id.startswith("cmp_")
    stored = await platform.store.get("campaigns", campaign_id)
    assert stored["status"] == "active"
    assert stored["segment_id"] == "seg_loyal"
    assert stored["offer"]["offer_pct"] == 0.15
    assert stored["offer"]["daily_budget"] == 20.0

    payload = bus.published[0][1]
    assert payload["event_type"] == "campaign.started"
    assert payload["payload"]["campaign_id"] == campaign_id

    # field-scoped inverse: a pause, with paused_at stamped at rollback time
    restore = result.rollback_payload["operations"][0]["restore"]
    assert restore == {"status": "paused", "paused_at": AT_ROLLBACK_TIME}


async def test_create_campaign_targeting_bundle(gateway, platform):
    req = make_request(
        "create_campaign",
        {
            "segment_id": "seg_loyal",
            "product_or_bundle_id": "bnd_hairduo",
            "offer_pct": 0.1,
            "daily_budget": 15.0,
        },
    )
    result = await gateway.execute(req)
    assert result.status == "SUCCESS"


async def test_create_campaign_blocked_segment_fails(gateway):
    req = make_request(
        "create_campaign",
        {
            "segment_id": "seg_cold",  # not allowlisted
            "product_or_bundle_id": "p_shampoo",
            "offer_pct": 0.1,
            "daily_budget": 15.0,
        },
    )
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_create_campaign_rejects_truthy_non_boolean_allowlist(
    gateway, platform
):
    store = await platform.store.get("stores", "demo_store")
    segments = list(store["segments"])
    segments[0] = {**segments[0], "allowlisted": "false"}
    await platform.store.patch("stores", "demo_store", {"segments": segments})
    req = make_request(
        "create_campaign",
        {
            "segment_id": "seg_loyal",
            "product_or_bundle_id": "p_shampoo",
            "offer_pct": 0.1,
            "daily_budget": 15.0,
        },
    )

    result = await gateway.execute(req)

    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_create_campaign_unknown_target_fails(gateway):
    req = make_request(
        "create_campaign",
        {
            "segment_id": "seg_loyal",
            "product_or_bundle_id": "p_ghost",
            "offer_pct": 0.1,
            "daily_budget": 15.0,
        },
    )
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_pause_campaign_happy_path(gateway, platform, bus):
    req = make_request("pause_campaign", {"campaign_id": "cmp_loyal"})
    result = await gateway.execute(req)
    assert result.status == "SUCCESS"
    stored = await platform.store.get("campaigns", "cmp_loyal")
    assert stored["status"] == "paused"
    assert stored["paused_at"] is not None
    assert bus.published[0][1]["event_type"] == "campaign.paused"
    # field-scoped inverse: exactly the two fields the pause changed
    restore = result.rollback_payload["operations"][0]["restore"]
    assert restore == {"status": "active", "paused_at": None}


async def test_pause_campaign_not_active_fails(gateway, platform):
    await gateway.execute(make_request("pause_campaign", {"campaign_id": "cmp_loyal"}))
    result = await gateway.execute(
        make_request("pause_campaign", {"campaign_id": "cmp_loyal"})
    )
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_pause_campaign_unknown_fails(gateway):
    result = await gateway.execute(
        make_request("pause_campaign", {"campaign_id": "cmp_ghost"})
    )
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"
