"""Incident list/detail and the ordered PRD 22.3 business-trace timeline."""

import pytest
from margvia_domain.incident import Incident
from margvia_domain.summaries import BusinessSignal, DetectorRun

from .conftest import STORE_ID

CORR = "corr_trace"
ROOT_EVT = "evt_root_trace"
INC = "inc_trace"


def _t(minute: int) -> str:
    return f"2026-08-19T10:{minute:02d}:00+00:00"


def _event(event_id: str, event_type: str, occurred_at: str, causation=None) -> dict:
    return {
        "event_id": event_id,
        "event_type": event_type,
        "store_id": STORE_ID,
        "entity_ids": ["SKU-1"],
        "occurred_at": occurred_at,
        "source": "storefront",
        "source_context": {},
        "correlation_id": CORR,
        "root_trigger_id": ROOT_EVT,
        "causation_ref": causation,
        "trace_context": {"trace_id": "trace-evt", "span_id": "span-evt"},
        "producer": {"service": "commerce-api", "version": "test"},
        "schema_version": 1,
        "payload": {},
    }


@pytest.fixture
async def trace_fixture(platform):
    store = platform.store

    await store.put("events", ROOT_EVT, _event(ROOT_EVT, "order.created", _t(0)))

    detector_run = DetectorRun(
        detector_run_id="detector_1",
        detector_name="inventory_plan_at_risk",
        store_id=STORE_ID,
        goal_id="goal_1",
        correlation_id=CORR,
        root_trigger_id=ROOT_EVT,
        input_event_ids=[ROOT_EVT],
        input_state_version=7,
        observed_value=0.8,
        threshold_value=0.65,
        estimated_impact=450.0,
        eligible_actions_count=3,
        decision="TRIGGERED",
        reason_code="THRESHOLD_EXCEEDED",
        evaluated_at=_t(1),
    )
    await store.put(
        "detector_runs", "detector_1", detector_run.model_dump(mode="json")
    )

    signal = BusinessSignal(
        signal_id="sig_1",
        store_id=STORE_ID,
        goal_id="goal_1",
        type="inventory_plan_at_risk",
        severity="high",
        entity_ids=["SKU-1"],
        detected_at=_t(2),
        detector_run_id="detector_1",
        correlation_id=CORR,
        root_trigger_id=ROOT_EVT,
        input_state_version=7,
        evidence={"stockout_probability": 0.8},
        goal_impact={"estimated_revenue_at_risk": 450.0, "constraint_at_risk": False},
        goal_relevance={
            "relationship": "direct",
            "objective_or_constraint": (
                "risk_constraints.maximum_stockout_probability_after_action"
            ),
            "explanation": (
                "Projected availability exceeds the goal's accepted stockout-risk limit."
            ),
            "estimated_goal_impact": 450.0,
            "impact_calculation": {
                "estimated_revenue_at_risk": 450.0,
                "constraint_at_risk": False,
            },
            "action_authorized": True,
        },
        eligible_actions=["update_product_price"],
        materiality_score=450.0,
        deduplication_key="inventory_plan_at_risk:SKU-1",
        verification_policy={"window_type": "hours", "window_value": 6},
        incident_id=INC,
    )
    await store.put("signals", "sig_1", signal.model_dump(mode="json"))

    incident = Incident(
        incident_id=INC,
        store_id=STORE_ID,
        goal_id="goal_1",
        signal_id="sig_1",
        signal_type="inventory_plan_at_risk",
        severity="high",
        status="RESOLVED",
        priority=2,
        deduplication_key="inventory_plan_at_risk:SKU-1",
        entity_ids=["SKU-1"],
        correlation_id=CORR,
        root_trigger_id=ROOT_EVT,
        opened_at=_t(3),
        resolved_at=_t(11),
        workflow_run_ids=["run_1"],
    )
    await store.put("incidents", INC, incident.model_dump(mode="json"))

    await store.put(
        "agent_runs",
        "run_1",
        {
            "workflow_run_id": "run_1",
            "store_id": STORE_ID,
            "goal_id": "goal_1",
            "incident_id": INC,
            "trigger_type": "signal",
            "trigger_ref": "sig_1",
            "started_at": _t(4),
            "completed_at": _t(6),
            "status": "COMPLETED",
            "selected_plan_id": "plan_1",
            "model_call_count": 1,
            "trace_id": "trace-run",
        },
    )
    await store.put(
        "model_calls",
        "llm_1",
        {
            "model_call_id": "llm_1",
            "store_id": STORE_ID,
            "workflow_run_id": "run_1",
            "goal_id": "goal_1",
            "incident_id": INC,
            "agent_stage": "ActionPlanner",
            "model": "fake-gemini",
            "started_at": _t(4),
            "latency_ms": 100,
            "status": "SUCCESS",
            "estimated_cost_usd": "0.001",
            "trace_id": "trace-run",
        },
    )
    await store.put(
        "plans",
        "plan_1",
        {
            "plan_id": "plan_1",
            "incident_id": INC,
            "store_id": STORE_ID,
            "hypothesis": "Raise the price to slow demand.",
            "steps": [
                {"step": 1, "tool": "update_product_price", "parameters": {"sku": "SKU-1"}}
            ],
            "created_at": _t(5),
            "simulation": {"expected_incremental_revenue": 120.0, "confidence": 0.8},
            "policy": {"allowed": True, "reason_codes": []},
            "selected": True,
        },
    )
    await store.put(
        "actions",
        "act_1",
        {
            "action_id": "act_1",
            "plan_id": "plan_1",
            "goal_id": "goal_1",
            "incident_id": INC,
            "workflow_run_id": "run_1",
            "correlation_id": CORR,
            "root_trigger_id": ROOT_EVT,
            "tool": "update_product_price",
            "status": "SUCCESS",
            "started_at": _t(7),
            "generated_event_ids": ["evt_gen_1"],
            "trace_id": "trace-act",
            "span_id": "span-act",
            "store_id": STORE_ID,
            "idempotency_key": "k1",
        },
    )
    await store.put(
        "events",
        "evt_gen_1",
        _event(
            "evt_gen_1",
            "product.price_changed",
            _t(8),
            causation={"artifact_type": "action", "artifact_id": "act_1"},
        ),
    )
    await store.put(
        "verifications",
        "ver_1",
        {
            "verification_run_id": "ver_1",
            "store_id": STORE_ID,
            "goal_id": "goal_1",
            "incident_id": INC,
            "plan_id": "plan_1",
            "action_id": "act_1",
            "correlation_id": CORR,
            "root_trigger_id": ROOT_EVT,
            "primary_metric": "net_revenue",
            "expected_direction": "increase",
            "scheduled_for": _t(9),
            "evaluated_at": _t(10),
            "outcome": "SUCCESS",
            "next_decision": "RESOLVE",
            "baseline_value": 100.0,
            "observed_value": 130.0,
            "trace_id": "trace-ver",
        },
    )
    return platform


EXPECTED_STAGES = [
    "raw_event",
    "state_updated",
    "detector_run",
    "signal",
    "incident_opened",
    "agent_run",
    "plans_generated",
    "plan_simulated",
    "policy_evaluated",
    "plan_selected",
    "tool_executed",
    "event_generated",
    "verification_scheduled",
    "verification_result",
    "terminal_decision",
]


async def test_trace_returns_complete_ordered_chain(client, trace_fixture):
    response = await client.get(f"/v1/incidents/{INC}/trace")
    assert response.status_code == 200
    body = response.json()

    stages = [entry["stage"] for entry in body["timeline"]]
    assert stages == EXPECTED_STAGES

    assert body["incident_id"] == INC
    assert body["correlation_id"] == CORR
    assert body["root_trigger_id"] == ROOT_EVT
    assert body["goal_id"] == "goal_1"


async def test_trace_artifact_sections_are_complete(client, trace_fixture):
    body = (await client.get(f"/v1/incidents/{INC}/trace")).json()
    artifacts = body["artifacts"]
    assert [e["event_id"] for e in artifacts["events"]] == [ROOT_EVT]
    assert artifacts["detector_runs"][0]["detector_run_id"] == "detector_1"
    assert artifacts["signals"][0]["signal_id"] == "sig_1"
    assert artifacts["agent_runs"][0]["workflow_run_id"] == "run_1"
    assert artifacts["model_calls"][0]["model_call_id"] == "llm_1"
    assert artifacts["plans"][0]["plan_id"] == "plan_1"
    assert artifacts["actions"][0]["action_id"] == "act_1"
    assert [e["event_id"] for e in artifacts["generated_events"]] == ["evt_gen_1"]
    assert artifacts["verifications"][0]["verification_run_id"] == "ver_1"


async def test_trace_entries_carry_trace_refs(client, trace_fixture):
    body = (await client.get(f"/v1/incidents/{INC}/trace")).json()

    by_stage = {entry["stage"]: entry for entry in body["timeline"]}
    assert by_stage["tool_executed"]["trace_id"] == "trace-act"
    assert by_stage["agent_run"]["trace_id"] == "trace-run"
    assert by_stage["raw_event"]["trace_id"] == "trace-evt"
    # Model calls hang off their agent run in the timeline entry.
    assert by_stage["agent_run"]["data"]["model_calls"][0]["model_call_id"] == "llm_1"

    trace_ids = {ref["trace_id"] for ref in body["trace_refs"]}
    assert {"trace-evt", "trace-run", "trace-act", "trace-ver"} <= trace_ids


async def test_trace_terminal_decision_reflects_verification(client, trace_fixture):
    body = (await client.get(f"/v1/incidents/{INC}/trace")).json()
    terminal = body["timeline"][-1]
    assert terminal["stage"] == "terminal_decision"
    assert terminal["data"]["status"] == "RESOLVED"
    assert terminal["data"]["next_decision"] == "RESOLVE"


async def test_timeline_prefers_business_time_display_stamps(client, trace_fixture):
    """Agent-side stages show the merchant the business (virtual) instant when
    the artifact carries one; the real-clock fields stay untouched underneath."""
    store = trace_fixture.store

    def b(minute: int) -> str:
        return f"2026-08-26T09:{minute:02d}:00+00:00"

    await store.patch("agent_runs", "run_1", {"business_started_at": b(0)})
    await store.patch("plans", "plan_1", {"business_created_at": b(1)})
    await store.patch("actions", "act_1", {"business_started_at": b(2)})
    await store.patch(
        "verifications",
        "ver_1",
        {"business_scheduled_for": b(3), "business_evaluated_at": b(4)},
    )
    await store.patch("incidents", INC, {"business_resolved_at": b(5)})

    body = (await client.get(f"/v1/incidents/{INC}/trace")).json()
    by_stage = {entry["stage"]: entry for entry in body["timeline"]}
    assert by_stage["agent_run"]["occurred_at"] == b(0)
    for stage in ("plans_generated", "plan_simulated", "policy_evaluated", "plan_selected"):
        assert by_stage[stage]["occurred_at"] == b(1)
    assert by_stage["tool_executed"]["occurred_at"] == b(2)
    assert by_stage["verification_scheduled"]["occurred_at"] == b(3)
    assert by_stage["verification_result"]["occurred_at"] == b(4)
    assert by_stage["terminal_decision"]["occurred_at"] == b(5)


async def test_timeline_falls_back_to_real_stamps_without_business_ones(
    client, trace_fixture
):
    from datetime import datetime

    body = (await client.get(f"/v1/incidents/{INC}/trace")).json()
    by_stage = {entry["stage"]: entry for entry in body["timeline"]}
    assert by_stage["agent_run"]["occurred_at"] == _t(4)
    assert by_stage["tool_executed"]["occurred_at"] == _t(7)
    assert by_stage["verification_result"]["occurred_at"] == _t(10)
    assert datetime.fromisoformat(
        by_stage["terminal_decision"]["occurred_at"]
    ) == datetime.fromisoformat(_t(11))


async def _put_post_rollback_read(store, *, evaluated: bool) -> None:
    await store.put(
        "verifications",
        "ver_1:post_rollback",
        {
            "verification_run_id": "ver_1:post_rollback",
            "kind": "post_rollback",
            "source_verification_id": "ver_1",
            "store_id": STORE_ID,
            "goal_id": "goal_1",
            "incident_id": INC,
            "plan_id": "plan_1",
            "action_id": "act_1",
            "action_ids": ["act_1"],
            "correlation_id": CORR,
            "root_trigger_id": ROOT_EVT,
            "primary_metric": "net_revenue",
            "expected_direction": "increase",
            "baseline_value": 100.0,
            "observed_value": 99.0 if evaluated else None,
            "outcome": None,
            "next_decision": None,
            "attribution": "action" if evaluated else "pending",
            "scheduled_for": _t(11),
            "evaluated_at": _t(12) if evaluated else None,
            "trace_id": "trace-post",
        },
    )


async def test_post_rollback_read_renders_its_attribution_and_never_closes_the_timeline(
    client, trace_fixture
):
    """The read (PRD 9.5 natural experiment) has no outcome and no next decision."""
    store = trace_fixture.store
    await store.patch(
        "verifications",
        "ver_1",
        {"outcome": "HARMFUL", "next_decision": "ROLLBACK_AND_REPLAN", "observed_value": 80.0},
    )
    await store.patch("incidents", INC, {"status": "MONITORING", "resolved_at": None})
    await _put_post_rollback_read(store, evaluated=True)

    body = (await client.get(f"/v1/incidents/{INC}/trace")).json()
    results = [e for e in body["timeline"] if e["stage"] == "verification_result"]
    assert [e["artifact_id"] for e in results] == ["ver_1", "ver_1:post_rollback"]
    read = results[1]
    assert read["data"] == {
        "kind": "post_rollback",
        "source_verification_id": "ver_1",
        "primary_metric": "net_revenue",
        "attribution": "action",
        "observed_value": 99.0,
        "baseline_value": 100.0,
    }
    assert read["occurred_at"] == _t(12)
    assert read["trace_id"] == "trace-post"
    scheduled = [e for e in body["timeline"] if e["stage"] == "verification_scheduled"]
    assert [e["artifact_id"] for e in scheduled] == ["ver_1", "ver_1:post_rollback"]
    # The next decision on record is the HARMFUL verdict's, not the read's (None).
    terminal = body["timeline"][-1]
    assert terminal["stage"] == "terminal_decision"
    assert terminal["data"]["next_decision"] == "ROLLBACK_AND_REPLAN"
    # The terminal stamp falls back to the VERDICT's evaluation, not the read's.
    assert terminal["occurred_at"] == _t(10)
    assert "trace-post" in {ref["trace_id"] for ref in body["trace_refs"]}


async def test_an_unevaluated_post_rollback_read_is_only_scheduled(client, trace_fixture):
    await _put_post_rollback_read(trace_fixture.store, evaluated=False)
    body = (await client.get(f"/v1/incidents/{INC}/trace")).json()
    results = [e["artifact_id"] for e in body["timeline"] if e["stage"] == "verification_result"]
    assert results == ["ver_1"]
    scheduled = [e["artifact_id"] for e in body["timeline"] if e["stage"] == "verification_scheduled"]
    assert scheduled == ["ver_1", "ver_1:post_rollback"]


async def test_trace_unknown_incident_404(client):
    response = await client.get("/v1/incidents/inc_missing/trace")
    assert response.status_code == 404


async def test_incident_list_and_detail(client, trace_fixture):
    listing = await client.get("/v1/incidents")
    assert listing.status_code == 200
    assert listing.json()["count"] == 1

    filtered = await client.get("/v1/incidents", params={"status": "OPEN"})
    assert filtered.json()["count"] == 0

    detail = await client.get(f"/v1/incidents/{INC}")
    assert detail.status_code == 200
    assert detail.json()["incident_id"] == INC

    missing = await client.get("/v1/incidents/inc_missing")
    assert missing.status_code == 404


async def test_trace_excludes_sub_artifacts_not_owned_by_the_store(client, trace_fixture):
    store = trace_fixture.store
    await store.put(
        "plans",
        "plan_foreign",
        {
            "plan_id": "plan_foreign",
            "incident_id": INC,
            "store_id": "other_store",
            "hypothesis": "Foreign-store plan that must never surface.",
            "steps": [],
            "created_at": _t(5),
        },
    )
    await store.put(
        "plans",
        "plan_unscoped",
        {
            "plan_id": "plan_unscoped",
            "incident_id": INC,
            "hypothesis": "Unscoped plan without a store_id.",
            "steps": [],
            "created_at": _t(5),
        },
    )

    body = (await client.get(f"/v1/incidents/{INC}/trace")).json()

    assert [plan["plan_id"] for plan in body["artifacts"]["plans"]] == ["plan_1"]


@pytest.mark.parametrize(
    "path",
    [
        "/v1/incidents/inc_foreign",
        "/v1/incidents/inc_foreign/trace",
    ],
)
async def test_incident_reads_do_not_expose_another_store(client, platform, path):
    await platform.store.put(
        "incidents",
        "inc_foreign",
        {
            "incident_id": "inc_foreign",
            "store_id": "other_store",
            "status": "OPEN",
            "opened_at": _t(0),
        },
    )

    response = await client.get(path)

    assert response.status_code == 404


async def test_timeline_shows_each_outbound_notification(client, platform, trace_fixture):
    """A decision that left the product (Telegram / console thread) is a trace
    entry of its own, placed where its cause sits: an ACTION_EXECUTED notice
    after the verification was scheduled (the merchant was told once the
    action was live), a ROLLED_BACK notice after the verification result
    that caused the rollback (PRD 22.3: the timeline never inverts cause and
    effect)."""
    await platform.store.patch(
        "incidents",
        INC,
        {
            "notifications": [
                {
                    "channel": "telegram",
                    "status": "SENT",
                    "external_ref": "4242",
                    "kind": "ACTION_EXECUTED",
                    "at": _t(9),
                },
                {
                    "channel": "telegram",
                    "status": "FAILED",
                    "external_ref": None,
                    "kind": "ROLLED_BACK",
                    "error": "HTTP 502",
                    "at": _t(12),
                },
            ]
        },
    )
    body = (await client.get(f"/v1/incidents/{INC}/trace")).json()
    stages = [entry["stage"] for entry in body["timeline"]]
    assert stages.count("notification_sent") == 2
    executed_at = stages.index("notification_sent")
    rolled_back_at = len(stages) - 1 - stages[::-1].index("notification_sent")
    assert stages.index("verification_scheduled") < executed_at < stages.index("verification_result")
    assert stages.index("verification_result") < rolled_back_at < stages.index("terminal_decision")
    sent = [entry for entry in body["timeline"] if entry["stage"] == "notification_sent"]
    assert sent[0]["occurred_at"] == _t(9)
    assert sent[0]["artifact_type"] == "notification"
    assert sent[0]["artifact_id"] == "4242"
    assert sent[0]["data"]["kind"] == "ACTION_EXECUTED"
    assert sent[1]["data"]["status"] == "FAILED"
    assert sent[1]["data"]["error"] == "HTTP 502"
