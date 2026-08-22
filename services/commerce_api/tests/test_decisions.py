"""Merchant narrative read endpoints for Overview and Decisions."""

from collections import Counter

from .test_narrative_service import (
    INCIDENT_ID,
    _seed_inventory_story,
    _seed_simple_story,
)


async def test_operating_summary_uses_the_highest_priority_active_story(client, platform):
    await _seed_inventory_story(platform, status="MONITORING")

    response = await client.get("/v1/operating-summary")

    assert response.status_code == 200
    body = response.json()
    assert body["active_story_count"] == 1
    assert body["primary_story_id"] == INCIDENT_ID
    assert body["primary_headline"] == "Herbal Shampoo may sell out before the goal ends"
    assert body["sentence"] == (
        "Your revenue goal is on track; Margvia is handling one situation: "
        "Herbal Shampoo may sell out before the goal ends."
    )


async def test_decision_list_and_detail_share_the_same_story(client, platform):
    await _seed_inventory_story(platform, status="MONITORING")

    listing = await client.get("/v1/decisions")
    detail = await client.get(f"/v1/decisions/{INCIDENT_ID}")

    assert listing.status_code == 200
    assert listing.json()["count"] == 1
    listed = listing.json()["decisions"][0]
    assert listed["decision_id"] == INCIDENT_ID
    assert detail.status_code == 200
    assert detail.json()["headline"] == listed["headline"]
    assert detail.json()["business_impact"] == listed["business_impact"]
    assert "technical_evidence" not in listed
    assert detail.json()["technical_evidence"]["incident_id"] == INCIDENT_ID


async def test_list_batches_artifact_reads_and_summary_reuses_the_snapshot(
    client, platform, monkeypatch
):
    await _seed_inventory_story(platform, status="MONITORING")
    await _seed_simple_story(
        platform,
        incident_id="inc_conversion",
        signal_type="conversion_drop_detected",
        entity_ids=[],
        evidence={
            "sessions": 200,
            "conversion_rate": 0.03,
            "baseline_conversion_rate": 0.06,
            "relative_drop": 0.5,
            "estimated_lost_revenue": 240.0,
        },
        impact=240.0,
    )
    calls: Counter[str] = Counter()
    original_query = platform.store.query

    async def counting_query(collection, *args, **kwargs):
        calls[collection] += 1
        return await original_query(collection, *args, **kwargs)

    monkeypatch.setattr(platform.store, "query", counting_query)

    listing = await client.get("/v1/decisions")
    action_queries_after_list = calls["actions"]
    summary = await client.get("/v1/operating-summary")

    assert listing.status_code == 200
    assert listing.json()["count"] == 2
    assert all("technical_evidence" not in row for row in listing.json()["decisions"])
    assert action_queries_after_list == 1
    assert summary.status_code == 200
    assert calls["actions"] == action_queries_after_list


async def test_decision_limit_never_hides_an_older_unresolved_situation(client, platform):
    for index in range(26):
        incident_id = f"inc_resolved_{index:02d}"
        await platform.store.put(
            "incidents",
            incident_id,
            {
                "incident_id": incident_id,
                "store_id": "demo_store",
                "signal_type": "conversion_drop_detected",
                "status": "RESOLVED",
                "opened_at": f"2026-08-25T12:{index:02d}:00+00:00",
            },
        )
    await platform.store.put(
        "incidents",
        "inc_old_active",
        {
            "incident_id": "inc_old_active",
            "store_id": "demo_store",
            "signal_type": "conversion_drop_detected",
            "status": "MONITORING",
            "opened_at": "2026-08-20T08:00:00+00:00",
        },
    )

    listing = await client.get("/v1/decisions", params={"limit": 25})
    summary = await client.get("/v1/operating-summary")

    assert listing.status_code == 200
    assert listing.json()["count"] == 25
    assert "inc_old_active" in {
        row["decision_id"] for row in listing.json()["decisions"]
    }
    assert summary.json()["active_story_count"] == 1
    assert summary.json()["primary_story_id"] == "inc_old_active"


async def test_decisions_are_scoped_to_the_current_store(client, platform):
    await _seed_inventory_story(platform, status="MONITORING")
    await platform.store.put(
        "incidents",
        "inc_foreign",
        {
            "incident_id": "inc_foreign",
            "store_id": "other_store",
            "signal_type": "conversion_drop_detected",
            "status": "OPEN",
            "opened_at": "2026-08-25T11:00:00+00:00",
        },
    )

    response = await client.get("/v1/decisions")

    assert response.status_code == 200
    assert [row["decision_id"] for row in response.json()["decisions"]] == [INCIDENT_ID]


async def test_decision_detail_does_not_expose_another_store(client, platform):
    await platform.store.put(
        "incidents",
        "inc_foreign",
        {
            "incident_id": "inc_foreign",
            "store_id": "other_store",
            "signal_type": "conversion_drop_detected",
            "status": "OPEN",
            "opened_at": "2026-08-25T11:00:00+00:00",
        },
    )

    response = await client.get("/v1/decisions/inc_foreign")

    assert response.status_code == 404
    assert response.json()["detail"] == "decision 'inc_foreign' does not exist"


async def test_operating_summary_does_not_present_blocked_work_as_handled(client, platform):
    await _seed_inventory_story(platform, status="POLICY_BLOCKED")

    response = await client.get("/v1/operating-summary")

    assert response.status_code == 200
    body = response.json()
    assert body["active_story_count"] == 0
    assert "is handling" not in body["sentence"]
    assert body["sentence"] == (
        "Your revenue goal is at risk. One situation needs your review: "
        "Herbal Shampoo may sell out before the goal ends."
    )

    listing = await client.get("/v1/decisions")
    assert listing.json()["decisions"][0]["status"] == "Blocked — needs your review"


async def test_operating_summary_speaks_week_complete_after_the_horizon(client, platform):
    goal = await _seed_inventory_story(platform, status="FAILED")
    await platform.store.patch(
        "goals",
        goal["goal_id"],
        {
            "horizon": {
                "start_at": "2026-08-13T00:00:00+00:00",
                "end_at": "2026-08-20T00:00:00+00:00",
                "timezone": "UTC",
            }
        },
    )

    response = await client.get("/v1/operating-summary")

    assert response.status_code == 200
    body = response.json()
    assert body["sentence"] == (
        "Your goal week is complete. One situation still needs your review: "
        "Herbal Shampoo may sell out before the goal ends."
    )
    assert body["active_story_count"] == 0


async def test_operating_summary_without_a_goal_is_safe(client):
    response = await client.get("/v1/operating-summary")

    assert response.status_code == 200
    assert response.json()["sentence"] == (
        "No goal is active. Margvia is monitoring business activity but will not make "
        "autonomous changes."
    )


async def test_unknown_decision_returns_404(client):
    response = await client.get("/v1/decisions/inc_missing")

    assert response.status_code == 404
    assert response.json()["detail"] == "decision 'inc_missing' does not exist"
