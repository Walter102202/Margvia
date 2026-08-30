"""Causal feed for a Scenario Lab run: GET /v1/scenarios/runs/{id}/causal-feed (PRD 23).

Seeds synthetic audit docs straight into the in-memory store (the commerce API
never runs the signal worker in these tests) and asserts the frozen response
contract literally — field names included. The decision-value trap these tests
exist to catch: there are FOUR detector decisions (TRIGGERED,
UPDATED_EXISTING_INCIDENT, SUPPRESSED, NO_MATERIAL_CHANGE) and the quiet
aggregation must swallow NO_MATERIAL_CHANGE, not just SUPPRESSED.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from .conftest import STORE_ID

T0 = datetime(2026, 8, 19, 0, 0, 0, tzinfo=UTC)
RUN_ID = "scn_feed"
GOAL_ID = "goal_1"


def _iso(moment: datetime) -> str:
    return moment.isoformat()


def _run_doc(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "scenario_run_id": RUN_ID,
        "scenario_id": "weekly_autopilot",
        "store_id": STORE_ID,
        "status": "running",
        "current_index": 3,
        "injected_events": [],
        "virtual_start": _iso(T0),
        "virtual_now": _iso(T0 + timedelta(hours=6)),
        "next_virtual_at": _iso(T0 + timedelta(days=1)),
        "virtual_end_at": _iso(T0 + timedelta(days=7)),
        "clock_anchor_at": _iso(T0),
        "total_virtual_days": 7,
        "time_scale": 1000,
    }
    doc.update(overrides)
    return doc


def _event(
    event_id: str,
    correlation_id: str,
    occurred_at: datetime,
    *,
    event_type: str = "order.created",
    source: str = "commerce_api",
    source_context: dict | None = None,
    entity_ids: list[str] | None = None,
    payload: dict | None = None,
    root_trigger_id: str | None = None,
    store_id: str = STORE_ID,
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "event_type": event_type,
        "store_id": store_id,
        "entity_ids": entity_ids or [],
        "occurred_at": _iso(occurred_at),
        "source": source,
        "source_context": source_context or {},
        "correlation_id": correlation_id,
        "root_trigger_id": root_trigger_id or event_id,
        "causation_ref": None,
        "producer": {"service": "test", "version": "0"},
        "payload": payload or {},
        "schema_version": 1,
    }


def _detector_run(
    detector_run_id: str,
    correlation_id: str,
    root_trigger_id: str,
    detector_name: str,
    decision: str,
    reason_code: str,
    evaluated_at: datetime,
    *,
    goal_id: str | None = GOAL_ID,
    observed_value: float | None = None,
    threshold_value: float | None = None,
    estimated_impact: float | None = None,
    extra: dict | None = None,
) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "detector_run_id": detector_run_id,
        "detector_name": detector_name,
        "store_id": STORE_ID,
        "goal_id": goal_id,
        "correlation_id": correlation_id,
        "root_trigger_id": root_trigger_id,
        "causation_ref": None,
        "input_event_ids": [root_trigger_id],
        "input_state_version": 1,
        "observed_value": observed_value,
        "threshold_value": threshold_value,
        "estimated_impact": estimated_impact,
        "eligible_actions_count": 1,
        "cooldown_status": "CLEAR",
        "decision": decision,
        "reason_code": reason_code,
        "evaluated_at": _iso(evaluated_at),
        "schema_version": 1,
    }
    doc.update(extra or {})
    return doc


async def _feed(client) -> dict:
    response = await client.get(f"/v1/scenarios/runs/{RUN_ID}/causal-feed")
    assert response.status_code == 200, response.text
    return response.json()


# --- 404 -----------------------------------------------------------------------------------------


async def test_unknown_run_404(client):
    response = await client.get("/v1/scenarios/runs/scn_missing/causal-feed")
    assert response.status_code == 404
    assert "scn_missing" in response.json()["detail"]


async def test_foreign_store_run_404(client, platform):
    await platform.store.put(
        "scenario_runs", RUN_ID, _run_doc(store_id="other_store")
    )
    response = await client.get(f"/v1/scenarios/runs/{RUN_ID}/causal-feed")
    assert response.status_code == 404


# --- empty run -----------------------------------------------------------------------------------


async def test_ready_run_with_no_activity(client, platform):
    await platform.store.put("scenario_runs", RUN_ID, _run_doc(status="ready"))

    body = await _feed(client)

    # Contract field names, literally.
    assert set(body) == {
        "run_id",
        "scenario_id",
        "status",
        "virtual_start",
        "total_days",
        "business_clock",
        "totals",
        "days",
    }
    assert body["run_id"] == RUN_ID
    assert body["scenario_id"] == "weekly_autopilot"
    assert body["status"] == "ready"
    assert body["virtual_start"] == _iso(T0)
    assert body["total_days"] == 7
    assert body["business_clock"]["mode"] == "ready"
    assert body["totals"] == {
        "events": 0,
        "detector_runs": 0,
        "cycles": 0,
        "material_cycles": 0,
        "merchant_caused_events": 0,
    }
    assert body["days"] == []


# --- one full mixed day --------------------------------------------------------------------------


async def test_full_mixed_day(client, platform):
    store = platform.store
    await store.put("scenario_runs", RUN_ID, _run_doc())

    # Material cycle c1: trigger event, 1 TRIGGERED + 2 NO_MATERIAL_CHANGE runs,
    # incident, action and verification all joined by correlation_id.
    trigger_at = T0 + timedelta(hours=1)
    await store.put(
        "events",
        "e1",
        _event(
            "e1",
            "c1",
            trigger_at,
            entity_ids=["SKU-1"],
            payload={"order_id": "ord_1"},
        ),
    )
    await store.put(
        "detector_runs",
        "dr1",
        _detector_run(
            "dr1",
            "c1",
            "e1",
            "inventory_plan_at_risk",
            "TRIGGERED",
            "THRESHOLD_EXCEEDED",
            trigger_at,
            observed_value=0.72,
            threshold_value=0.65,
            estimated_impact=240.0,
        ),
    )
    await store.put(
        "detector_runs",
        "dr2",
        _detector_run(
            "dr2",
            "c1",
            "e1",
            "margin_floor_at_risk",
            "NO_MATERIAL_CHANGE",
            "BELOW_THRESHOLD",
            trigger_at,
        ),
    )
    await store.put(
        "detector_runs",
        "dr3",
        _detector_run(
            "dr3",
            "c1",
            "e1",
            "conversion_drop_detected",
            "NO_MATERIAL_CHANGE",
            "GOAL_NOT_AFFECTED",
            trigger_at,
        ),
    )
    await store.put(
        "incidents",
        "inc_1",
        {
            "incident_id": "inc_1",
            "store_id": STORE_ID,
            "correlation_id": "c1",
            "root_trigger_id": "e1",
            "status": "RESOLVED",
            "severity": "HIGH",
            "signal_type": "inventory_plan_at_risk",
            "opened_at": _iso(trigger_at),
            "resolved_at": "2026-08-22T09:00:00+00:00",  # real clock; display prefers business
            "business_resolved_at": _iso(T0 + timedelta(hours=5)),
        },
    )
    await store.put(
        "actions",
        "act_1",
        {
            "action_id": "act_1",
            "store_id": STORE_ID,
            "correlation_id": "c1",
            "tool": "update_product_price",
            "status": "SUCCESS",
            "started_at": "2026-08-22T08:00:00+00:00",
            "business_started_at": _iso(T0 + timedelta(hours=1, minutes=30)),
        },
    )
    await store.put(
        "verifications",
        "ver_1",
        {
            "verification_run_id": "ver_1",
            "store_id": STORE_ID,
            "correlation_id": "c1",
            "primary_metric": "stockout_probability",
            "baseline_value": 0.72,
            "observed_value": 0.05,
            "outcome": "SUCCESS",
            "scheduled_for": "2026-08-22T08:30:00+00:00",
            "evaluated_at": "2026-08-22T08:40:00+00:00",
            "business_scheduled_for": _iso(T0 + timedelta(hours=6)),
            "business_evaluated_at": _iso(T0 + timedelta(hours=7)),
        },
    )

    # Quiet cycles c2 and c3 the same day: NO_MATERIAL_CHANGE everywhere (the
    # SUPPRESSED-only trap) plus one genuinely SUPPRESSED run.
    await store.put("events", "e2", _event("e2", "c2", T0 + timedelta(hours=2)))
    await store.put("events", "e3", _event("e3", "c3", T0 + timedelta(hours=3)))
    for run_id, correlation, root, name, decision, reason in (
        ("dr4", "c2", "e2", "overstock_risk_detected", "NO_MATERIAL_CHANGE", "GOAL_NOT_AFFECTED"),
        ("dr5", "c2", "e2", "checkout_friction_detected", "NO_MATERIAL_CHANGE", "GOAL_NOT_AFFECTED"),
        ("dr6", "c3", "e3", "bundle_opportunity_detected", "NO_MATERIAL_CHANGE", "GOAL_NOT_AFFECTED"),
        ("dr7", "c3", "e3", "campaign_underperforming", "SUPPRESSED", "COOLDOWN_ACTIVE"),
    ):
        await store.put(
            "detector_runs",
            run_id,
            _detector_run(
                run_id,
                correlation,
                root,
                name,
                decision,
                reason,
                T0 + timedelta(hours=4),
            ),
        )

    body = await _feed(client)

    assert body["totals"] == {
        "events": 3,
        "detector_runs": 7,
        "cycles": 3,
        "material_cycles": 1,
        "merchant_caused_events": 0,
    }
    assert len(body["days"]) == 1
    day = body["days"][0]
    assert day["day"] == 1
    assert day["date"] == _iso(T0)
    assert day["daily_review"] is None

    assert len(day["cycles"]) == 1
    cycle = day["cycles"][0]
    assert cycle["correlation_id"] == "c1"
    assert cycle["root_trigger_id"] == "e1"
    assert cycle["business_at"] == _iso(trigger_at)
    assert cycle["merchant_caused"] is False
    assert cycle["sandbox"] is None
    assert cycle["trigger"] == {
        "event_id": "e1",
        "event_type": "order.created",
        "entity_ids": ["SKU-1"],
        "payload": {"order_id": "ord_1"},
    }
    assert cycle["detection"]["evaluated_count"] == 3
    assert cycle["detection"]["suppressed_reasons"] == {
        "BELOW_THRESHOLD": 1,
        "GOAL_NOT_AFFECTED": 1,
    }
    assert cycle["detection"]["triggered"] == [
        {
            "detector_name": "inventory_plan_at_risk",
            "decision": "TRIGGERED",
            "reason_code": "THRESHOLD_EXCEEDED",
            "observed_value": 0.72,
            "threshold_value": 0.65,
            "estimated_impact": 240.0,
            "goal_relevance": {
                "relationship": "direct",
                "objective_or_constraint": (
                    "risk_constraints.maximum_stockout_probability_after_action"
                ),
                "explanation": (
                    "Projected availability exceeds the goal's accepted stockout-risk limit."
                ),
            },
        }
    ]
    assert cycle["incident"] == {
        "incident_id": "inc_1",
        "status": "RESOLVED",
        "severity": "HIGH",
        "signal_type": "inventory_plan_at_risk",
    }
    assert cycle["decision_id"] == "inc_1"
    assert cycle["actions"] == [
        {
            "tool_name": "update_product_price",
            "status": "SUCCESS",
            "business_at": _iso(T0 + timedelta(hours=1, minutes=30)),
        }
    ]
    assert cycle["verification"] == {
        "metric": "stockout_probability",
        "baseline_value": 0.72,
        "observed_value": 0.05,
        "outcome": "SUCCESS",
        "business_at": _iso(T0 + timedelta(hours=7)),
    }
    # A post-rollback read (PRD 9.5 natural experiment) of the same cycle,
    # evaluated LATER than the verdict, must never become the cycle's verdict.
    await store.put(
        "verifications",
        "ver_1:post_rollback",
        {
            "verification_run_id": "ver_1:post_rollback",
            "kind": "post_rollback",
            "source_verification_id": "ver_1",
            "store_id": STORE_ID,
            "correlation_id": "c1",
            "primary_metric": "stockout_probability",
            "baseline_value": 0.72,
            "observed_value": 0.70,
            "outcome": None,
            "attribution": "action",
            "scheduled_for": "2026-08-22T09:00:00+00:00",
            "evaluated_at": "2026-08-22T15:00:00+00:00",
            "business_scheduled_for": _iso(T0 + timedelta(hours=8)),
            "business_evaluated_at": _iso(T0 + timedelta(hours=14)),
        },
    )
    again = await _feed(client)
    cycle_again = next(
        c for d in again["days"] for c in d["cycles"] if c["correlation_id"] == "c1"
    )
    assert cycle_again["verification"] == cycle["verification"]
    assert again["totals"]["cycles"] == 3, "the read adds no cycle of its own"
    assert cycle["resolved_at"] == _iso(T0 + timedelta(hours=5))

    # NO_MATERIAL_CHANGE cycles collapse into the day's quiet aggregate.
    assert day["quiet"] == {
        "cycles": 2,
        "events": 2,
        "detector_runs": 4,
        "merchant_caused_events": 0,
        "suppressed_reasons": {"GOAL_NOT_AFFECTED": 3, "COOLDOWN_ACTIVE": 1},
    }


# --- UPDATED_EXISTING_INCIDENT cycles ------------------------------------------------------------


async def test_updated_incident_cycle_is_material_and_resolves_its_incident(client, platform):
    """The other half of the four-decision trap: a cycle whose ONLY material run
    is UPDATED_EXISTING_INCIDENT must land in day.cycles (never the quiet
    aggregate), and its incident — minted under an EARLIER correlation — is
    recovered through the cycle's persisted signal (apply_signal fills
    ``incident_id`` on the signal carrying the CYCLE's correlation_id)."""
    store = platform.store
    await store.put("scenario_runs", RUN_ID, _run_doc())

    # The incident was opened by an earlier correlation the feed never sees.
    await store.put(
        "incidents",
        "inc_old",
        {
            "incident_id": "inc_old",
            "store_id": STORE_ID,
            "correlation_id": "c_old",
            "root_trigger_id": "e_old",
            "status": "MONITORING",
            "severity": "HIGH",
            "signal_type": "margin_floor_at_risk",
            "opened_at": _iso(T0 + timedelta(hours=1)),
        },
    )
    # A later cycle re-fires the detector against that incident (severity bypass).
    update_at = T0 + timedelta(hours=9)
    await store.put("events", "e_upd", _event("e_upd", "c_upd", update_at))
    await store.put(
        "detector_runs",
        "dr_upd",
        _detector_run(
            "dr_upd",
            "c_upd",
            "e_upd",
            "margin_floor_at_risk",
            "UPDATED_EXISTING_INCIDENT",
            "THRESHOLD_EXCEEDED",
            update_at,
            observed_value=0.24,
            threshold_value=0.30,
        ),
    )
    await store.put(
        "signals",
        "sig_upd",
        {
            "signal_id": "sig_upd",
            "store_id": STORE_ID,
            "type": "margin_floor_at_risk",
            "correlation_id": "c_upd",
            "root_trigger_id": "e_upd",
            "incident_id": "inc_old",
            "detected_at": _iso(update_at),
        },
    )

    body = await _feed(client)

    # Material, not quiet — a regression narrowing materiality to TRIGGERED
    # alone would silently demote this cycle to the quiet aggregate.
    assert body["totals"]["material_cycles"] == 1
    assert len(body["days"]) == 1
    day = body["days"][0]
    assert day["quiet"] is None
    assert len(day["cycles"]) == 1
    cycle = day["cycles"][0]
    assert cycle["correlation_id"] == "c_upd"
    assert cycle["detection"]["triggered"] == [
        {
            "detector_name": "margin_floor_at_risk",
            "decision": "UPDATED_EXISTING_INCIDENT",
            "reason_code": "THRESHOLD_EXCEEDED",
            "observed_value": 0.24,
            "threshold_value": 0.30,
            "estimated_impact": None,
            "goal_relevance": {
                "relationship": "direct",
                "objective_or_constraint": "hard_constraints.minimum_gross_margin_pct",
                "explanation": "Projected gross margin is below the goal's minimum.",
            },
        }
    ]
    # The join resolves through the signal: the incident's own correlation_id
    # is c_old, which this cycle never carries.
    assert cycle["incident"] == {
        "incident_id": "inc_old",
        "status": "MONITORING",
        "severity": "HIGH",
        "signal_type": "margin_floor_at_risk",
    }
    assert cycle["decision_id"] == "inc_old"


# --- sandbox ("Poke the business") labeling ------------------------------------------------------


async def test_sandbox_cycles_are_labeled_merchant_caused(client, platform):
    store = platform.store
    await store.put("scenario_runs", RUN_ID, _run_doc())
    sandbox_context = {"sandbox": True, "recipe_id": "demand_spike", "intensity": "medium"}

    # Material sandbox cycle (run without a goal: goal_relevance must be null).
    await store.put(
        "events",
        "es1",
        _event(
            "es1", "cs1", T0 + timedelta(hours=4),
            source="sandbox", source_context=sandbox_context,
        ),
    )
    await store.put(
        "detector_runs",
        "drs1",
        _detector_run(
            "drs1",
            "cs1",
            "es1",
            "conversion_drop_detected",
            "TRIGGERED",
            "THRESHOLD_EXCEEDED",
            T0 + timedelta(hours=4),
            goal_id=None,
        ),
    )
    # Quiet sandbox cycle.
    await store.put(
        "events",
        "es2",
        _event(
            "es2", "cs2", T0 + timedelta(hours=5),
            source="sandbox", source_context=sandbox_context,
        ),
    )
    await store.put(
        "detector_runs",
        "drs2",
        _detector_run(
            "drs2",
            "cs2",
            "es2",
            "conversion_drop_detected",
            "NO_MATERIAL_CHANGE",
            "BELOW_THRESHOLD",
            T0 + timedelta(hours=5),
        ),
    )

    body = await _feed(client)

    day = body["days"][0]
    cycle = day["cycles"][0]
    assert cycle["merchant_caused"] is True
    assert cycle["sandbox"] == {"recipe_id": "demand_spike", "intensity": "medium"}
    assert cycle["detection"]["triggered"][0]["goal_relevance"] is None
    assert cycle["incident"] is None
    assert cycle["decision_id"] is None
    assert cycle["actions"] == []
    assert cycle["verification"] is None
    assert day["quiet"]["merchant_caused_events"] == 1
    assert body["totals"]["merchant_caused_events"] == 2


# --- daily review day assignment -----------------------------------------------------------------


async def test_daily_review_lands_on_the_reviewed_day(client, platform):
    store = platform.store
    await store.put("scenario_runs", RUN_ID, _run_doc())
    # The review fires at day 2's 00:00 boundary but reviews day 1 (virtual_day).
    review_at = T0 + timedelta(days=1)
    await store.put(
        "events",
        "erev",
        _event(
            "erev",
            "crev",
            review_at,
            event_type="goal.daily_review_due",
            source="scenario_lab",
            entity_ids=[GOAL_ID],
            payload={"goal_id": GOAL_ID, "virtual_day": 1},
        ),
    )
    gate = {"elapsed_days": 1.0, "underperforming": False, "target_pace": 120.0}
    await store.put(
        "detector_runs",
        "drg1",
        _detector_run(
            "drg1",
            "crev",
            "erev",
            "daily_review_gate",
            "SUPPRESSED",
            "BELOW_THRESHOLD",
            review_at,
            extra={"gate": gate},
        ),
    )

    body = await _feed(client)

    assert len(body["days"]) == 1
    day = body["days"][0]
    assert day["day"] == 1  # payload.virtual_day, never occurred_at bucketing
    assert day["daily_review"] == {
        "decision": "SUPPRESSED",
        "reason_code": "BELOW_THRESHOLD",
        "gate": gate,
    }
    assert day["cycles"] == []
    assert day["quiet"] is None
    # goal.* events and daily_review_gate rows never count.
    assert body["totals"] == {
        "events": 0,
        "detector_runs": 0,
        "cycles": 0,
        "material_cycles": 0,
        "merchant_caused_events": 0,
    }


async def test_triggered_daily_review_also_makes_a_material_cycle(client, platform):
    store = platform.store
    await store.put("scenario_runs", RUN_ID, _run_doc())
    review_at = T0 + timedelta(days=2)
    await store.put(
        "events",
        "erev2",
        _event(
            "erev2",
            "crev2",
            review_at,
            event_type="goal.daily_review_due",
            source="scenario_lab",
            entity_ids=[GOAL_ID],
            payload={"goal_id": GOAL_ID, "virtual_day": 2},
        ),
    )
    gate = {"elapsed_days": 2.0, "underperforming": True, "target_pace": 240.0}
    await store.put(
        "detector_runs",
        "drg2",
        _detector_run(
            "drg2",
            "crev2",
            "erev2",
            "daily_review_gate",
            "TRIGGERED",
            "THRESHOLD_EXCEEDED",
            review_at,
            observed_value=180.0,
            threshold_value=240.0,
            estimated_impact=60.0,
            extra={"gate": gate},
        ),
    )

    body = await _feed(client)

    assert len(body["days"]) == 1
    day = body["days"][0]
    assert day["day"] == 2
    assert day["daily_review"]["decision"] == "TRIGGERED"

    assert len(day["cycles"]) == 1
    cycle = day["cycles"][0]
    assert cycle["trigger"]["event_type"] == "goal.daily_review_due"
    assert cycle["merchant_caused"] is False
    assert cycle["detection"]["evaluated_count"] == 0  # gate rows are not detector sweeps
    assert cycle["detection"]["suppressed_reasons"] == {}
    triggered = cycle["detection"]["triggered"]
    assert len(triggered) == 1
    assert triggered[0]["detector_name"] == "daily_review_gate"
    assert triggered[0]["decision"] == "TRIGGERED"
    assert triggered[0]["observed_value"] == 180.0
    assert triggered[0]["goal_relevance"] is None
    assert body["totals"] == {
        "events": 0,
        "detector_runs": 0,
        "cycles": 1,
        "material_cycles": 1,
        "merchant_caused_events": 0,
    }


# --- authored scenario-day attribution -----------------------------------------------------------


async def test_post_midnight_timeline_cycle_keeps_its_authored_scenario_day(
    client, platform
):
    store = platform.store
    await store.put("scenario_runs", RUN_ID, _run_doc())
    occurred = T0 + timedelta(days=1, hours=1)
    await store.put(
        "events",
        "e_late",
        _event(
            "e_late",
            "c_late",
            occurred,
            source_context={"scenario": True, "scenario_day": 1},
        ),
    )
    await store.put(
        "detector_runs",
        "dr_late",
        _detector_run(
            "dr_late",
            "c_late",
            "e_late",
            "inventory_plan_at_risk",
            "SUPPRESSED",
            "BELOW_THRESHOLD",
            occurred,
        ),
    )

    body = await _feed(client)

    assert [day["day"] for day in body["days"]] == [1]


# --- no virtual_start ----------------------------------------------------------------------------


async def test_run_without_virtual_start_puts_everything_on_day_one(client, platform):
    store = platform.store
    await store.put(
        "scenario_runs",
        RUN_ID,
        _run_doc(
            status="ready",
            virtual_start=None,
            virtual_now=None,
            next_virtual_at=None,
            virtual_end_at=None,
            total_virtual_days=None,
        ),
    )
    await store.put("events", "e9", _event("e9", "c9", T0 + timedelta(days=3)))
    await store.put(
        "detector_runs",
        "dr9",
        _detector_run(
            "dr9",
            "c9",
            "e9",
            "checkout_friction_detected",
            "TRIGGERED",
            "THRESHOLD_EXCEEDED",
            T0 + timedelta(days=3),
        ),
    )

    body = await _feed(client)

    assert body["virtual_start"] is None
    assert body["total_days"] is None
    assert len(body["days"]) == 1
    assert body["days"][0]["day"] == 1
    assert body["days"][0]["date"] is None


# --- /events now also returns sandbox injections -------------------------------------------------


async def test_run_events_merges_sandbox_events(client, platform):
    store = platform.store
    await store.put(
        "scenario_runs", RUN_ID, _run_doc(injected_events=["e_a", "e_sand1"])
    )
    # Playback-injected events (one of them a sandbox event already tracked).
    await store.put("events", "e_a", _event("e_a", "ca", T0 + timedelta(hours=2)))
    await store.put(
        "events",
        "e_sand1",
        _event(
            "e_sand1", "cs1", T0 + timedelta(hours=3),
            source="sandbox",
            source_context={"sandbox": True, "recipe_id": "campaign_burn", "intensity": "small"},
        ),
    )
    # Sandbox injection NOT on the run doc: must be merged in by the read path.
    await store.put(
        "events",
        "e_sand2",
        _event(
            "e_sand2", "cs2", T0 + timedelta(hours=1),
            source="sandbox",
            source_context={"sandbox": True, "recipe_id": "demand_spike", "intensity": "large"},
        ),
    )
    # Foreign-store sandbox event: never exposed.
    await store.put(
        "events",
        "e_sand3",
        _event(
            "e_sand3", "cs3", T0 + timedelta(hours=1),
            source="sandbox", store_id="other_store",
        ),
    )

    response = await client.get(f"/v1/scenarios/runs/{RUN_ID}/events")

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 3
    # Deduplicated and ascending by occurred_at.
    assert [event["event_id"] for event in body["events"]] == ["e_sand2", "e_a", "e_sand1"]
