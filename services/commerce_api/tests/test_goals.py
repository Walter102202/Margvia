"""Goal lifecycle per PRD sections 10, 21, 25: compile, validate, single-active, controls."""

from .conftest import make_contract


async def _create(client, **overrides) -> dict:
    response = await client.post("/v1/goals", json=make_contract(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


# --- compile proxy ----------------------------------------------------------------------------


async def test_compile_returns_draft_contract(client):
    response = await client.post(
        "/v1/goals/compile", json={"source_text": "Maximize revenue this week"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "draft"
    assert body["source_text"] == "Maximize revenue this week"
    assert body["objective"]["metric"] == "net_revenue"


async def test_compile_unsupported_goal_passthrough(client):
    response = await client.post(
        "/v1/goals/compile", json={"source_text": "Do something unsupported please"}
    )
    assert response.status_code == 422
    body = response.json()
    assert body["error"] == "UNSUPPORTED_GOAL"
    assert body["explanation"]


async def test_guided_compile_passes_the_conversation_and_draft_to_adk(client):
    payload = {
        "source_text": "I want to sell more",
        "guided": True,
        "messages": [{"role": "user", "content": "I want to sell more"}],
        "draft": {"objective": {"metric": "net_revenue"}},
        "edited_fields": ["hard_constraints.minimum_gross_margin_pct"],
    }

    response = await client.post("/v1/goals/compile", json=payload)

    assert response.status_code == 200
    assert response.json()["request"] == {**payload, "store_id": "demo_store"}


# --- create -----------------------------------------------------------------------------------


async def test_create_valid_goal_is_draft_and_publishes_nothing(client, platform):
    goal = await _create(client)
    assert goal["status"] == "draft"
    assert goal["goal_id"].startswith("goal_")
    stored = await platform.store.get("goals", goal["goal_id"])
    assert stored["status"] == "draft"
    # PRD 25: no autonomous action before confirmation — nothing on the bus.
    assert platform.bus.published == []


async def test_create_invalid_margin_rejected_with_structured_errors(client):
    contract = make_contract()
    contract["hard_constraints"]["minimum_gross_margin_pct"] = 1.5
    response = await client.post("/v1/goals", json=contract)
    assert response.status_code == 422
    codes = {error["code"] for error in response.json()["detail"]}
    assert "INVALID_MARGIN" in codes


async def test_create_unregistered_action_rejected(client):
    response = await client.post(
        "/v1/goals", json=make_contract(allowed_actions=["update_product_price", "hack_db"])
    )
    assert response.status_code == 422
    codes = {error["code"] for error in response.json()["detail"]}
    assert "UNREGISTERED_ACTION" in codes


# --- activation --------------------------------------------------------------------------------


async def test_activate_emits_goal_activated_root_event(client, platform):
    goal = await _create(client)
    response = await client.post(f"/v1/goals/{goal['goal_id']}/activate")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "active"
    assert body["goal_id"] == goal["goal_id"]
    assert body["source_text"] == goal["source_text"]  # stored contract returned

    event = await platform.store.get("events", body["activation_event_id"])
    assert event["event_type"] == "goal.activated"
    assert event["root_trigger_id"] == event["event_id"]
    assert event["causation_ref"] is None
    assert event["entity_ids"] == [goal["goal_id"]]

    assert len(platform.bus.published) == 1
    topic, payload, attributes = platform.bus.published[0]
    assert topic == "commerce-events"
    assert attributes["event_type"] == "goal.activated"


async def test_single_active_goal_rule(client):
    first = await _create(client)
    await client.post(f"/v1/goals/{first['goal_id']}/activate")
    second = await _create(client)
    response = await client.post(f"/v1/goals/{second['goal_id']}/activate")
    assert response.status_code == 409
    assert first["goal_id"] in response.json()["detail"]


async def test_activate_requires_draft_status(client):
    goal = await _create(client)
    await client.post(f"/v1/goals/{goal['goal_id']}/activate")
    again = await client.post(f"/v1/goals/{goal['goal_id']}/activate")
    assert again.status_code == 409


async def test_activate_unknown_goal_404(client):
    response = await client.post("/v1/goals/goal_missing/activate")
    assert response.status_code == 404


# --- pause / resume / cancel --------------------------------------------------------------------


async def test_pause_and_resume(client):
    goal = await _create(client)
    await client.post(f"/v1/goals/{goal['goal_id']}/activate")

    paused = await client.post(f"/v1/goals/{goal['goal_id']}/pause")
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"

    resumed = await client.post(f"/v1/goals/{goal['goal_id']}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "active"


async def test_pause_requires_active(client):
    goal = await _create(client)
    response = await client.post(f"/v1/goals/{goal['goal_id']}/pause")
    assert response.status_code == 409


async def test_pause_does_not_touch_verification_records(client, platform):
    goal = await _create(client)
    await client.post(f"/v1/goals/{goal['goal_id']}/activate")
    verification = {
        "verification_run_id": "ver_1",
        "goal_id": goal["goal_id"],
        "incident_id": "inc_1",
        "outcome": None,
        "store_id": "demo_store",
    }
    await platform.store.put("verifications", "ver_1", verification)
    before = await platform.store.get("verifications", "ver_1")

    await client.post(f"/v1/goals/{goal['goal_id']}/pause")

    after = await platform.store.get("verifications", "ver_1")
    assert after == before  # pause prevents new plans, never corrupts verifications


async def test_cancel_from_any_live_status(client):
    goal = await _create(client)
    cancelled = await client.post(f"/v1/goals/{goal['goal_id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    # A cancelled goal cannot be activated.
    response = await client.post(f"/v1/goals/{goal['goal_id']}/activate")
    assert response.status_code == 409


async def test_resume_blocked_when_another_goal_active(client):
    first = await _create(client)
    await client.post(f"/v1/goals/{first['goal_id']}/activate")
    await client.post(f"/v1/goals/{first['goal_id']}/pause")

    second = await _create(client)
    await client.post(f"/v1/goals/{second['goal_id']}/activate")

    response = await client.post(f"/v1/goals/{first['goal_id']}/resume")
    assert response.status_code == 409


# --- current -----------------------------------------------------------------------------------


async def test_current_returns_active_goal(client):
    goal = await _create(client)
    await client.post(f"/v1/goals/{goal['goal_id']}/activate")
    response = await client.get("/v1/goals/current")
    assert response.status_code == 200
    assert response.json()["goal_id"] == goal["goal_id"]


async def test_current_falls_back_to_paused_then_404(client):
    empty = await client.get("/v1/goals/current")
    assert empty.status_code == 404

    goal = await _create(client)
    await client.post(f"/v1/goals/{goal['goal_id']}/activate")
    await client.post(f"/v1/goals/{goal['goal_id']}/pause")
    response = await client.get("/v1/goals/current")
    assert response.status_code == 200
    assert response.json()["status"] == "paused"
