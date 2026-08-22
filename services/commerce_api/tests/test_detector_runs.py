"""GET /v1/detector-runs: live read of persisted DetectorRun docs (Scenario Lab live feed).

The Lab's run view previously surfaced detector evaluations only through incident
traces, so nothing was visible until the first incident opened and then the whole
correlated history arrived at once. This endpoint exposes the always-persisted
``detector_runs`` collection directly (PRD 14: every evaluation is recorded, even
suppressed) so the UI can show each daily sweep as it happens.
"""

from margvia_platform.ports import Platform

STORE_ID = "demo_store"


async def _seed_detector_runs(platform: Platform) -> None:
    base = {
        "store_id": STORE_ID,
        "detector": "inventory_plan_at_risk",
        "decision": "NO_MATERIAL_CHANGE",
        "reason_code": "BELOW_THRESHOLD",
        "schema_version": 1,
    }
    await platform.store.put(
        "detector_runs",
        "detector_old",
        {**base, "detector_run_id": "detector_old", "evaluated_at": "2026-08-22T09:00:00+00:00"},
    )
    await platform.store.put(
        "detector_runs",
        "detector_new",
        {**base, "detector_run_id": "detector_new", "evaluated_at": "2026-08-24T09:00:00+00:00"},
    )
    await platform.store.put(
        "detector_runs",
        "detector_foreign",
        {
            **base,
            "detector_run_id": "detector_foreign",
            "store_id": "other_store",
            "evaluated_at": "2026-08-25T09:00:00+00:00",
        },
    )


async def test_list_detector_runs_newest_first_scoped_to_store(client, platform):
    await _seed_detector_runs(platform)
    response = await client.get("/v1/detector-runs")
    assert response.status_code == 200
    body = response.json()
    assert [doc["detector_run_id"] for doc in body["detector_runs"]] == [
        "detector_new",
        "detector_old",
    ]
    assert body["count"] == 2


async def test_list_detector_runs_respects_limit(client, platform):
    await _seed_detector_runs(platform)
    response = await client.get("/v1/detector-runs", params={"limit": 1})
    assert response.status_code == 200
    body = response.json()
    assert [doc["detector_run_id"] for doc in body["detector_runs"]] == ["detector_new"]
    assert body["count"] == 1
