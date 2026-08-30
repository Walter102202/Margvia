"""Verification loop: deterministic metric reads and every PRD 9.5 outcome path."""

from typing import Any

import httpx
import pytest
from margvia_platform.ports import Platform

from .conftest import (
    AUTH,
    GOAL_ID,
    STORE_ID,
    RecordingTaskQueue,
    iso,
    now,
)

VER_ID = "ver_test00000001"
VER_INCIDENT = "inc_ver000000001"


async def seed_monitoring_incident(platform: Platform, *, replan_count: int = 0) -> None:
    await platform.store.put(
        "incidents",
        VER_INCIDENT,
        {
            "incident_id": VER_INCIDENT,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "signal_id": None,
            "signal_type": "conversion_drop_detected",
            "severity": "high",
            "status": "MONITORING",
            "priority": 4,
            "deduplication_key": "conversion_drop_detected:ver",
            "entity_ids": ["p_shampoo"],
            "locked_entity_ids": [],
            "replan_count": replan_count,
            "workflow_run_ids": ["run_original0001"],
            "correlation_id": "corr_ver00000001",
            "root_trigger_id": "evt_ver000000001",
            "evidence": {},
            "opened_at": iso(now()),
            "schema_version": 1,
        },
    )


async def seed_verification(
    platform: Platform,
    *,
    metric: str = "conversion_rate",
    direction: str = "increase",
    threshold: float = 0.033,
    baseline: float = 0.03,
    action_ids: list[str] | None = None,
    extension_count: int = 0,
    incident_id: str = VER_INCIDENT,
    entity_ids: list[str] | None = None,
) -> None:
    await platform.store.put(
        "verifications",
        VER_ID,
        {
            "verification_run_id": VER_ID,
            "store_id": STORE_ID,
            "goal_id": GOAL_ID,
            "incident_id": incident_id,
            "plan_id": "plan_ver00000001",
            "action_id": (action_ids or [None])[0],
            "workflow_run_id": "run_original0001",
            "correlation_id": "corr_ver00000001",
            "root_trigger_id": "evt_ver000000001",
            "primary_metric": metric,
            "expected_direction": direction,
            "success_threshold": threshold,
            "baseline_value": baseline,
            "observed_value": None,
            "window_type": "hours",
            "window_value": 6,
            "scheduled_for": iso(now()),
            "evaluated_at": None,
            "outcome": None,
            "next_decision": None,
            "extension_count": extension_count,
            "trace_id": None,
            "span_id": None,
            "schema_version": 1,
            "entity_ids": entity_ids if entity_ids is not None else ["p_shampoo"],
            "action_ids": action_ids or [],
        },
    )


async def starve_soap(platform: Platform, *, velocity: float) -> None:
    """SKU-SOAP below its safety buffer: 3 available against a 5-unit reserve.

    With any positive demand the Monte Carlo reports a certain stockout for it
    (usable stock is already negative on day zero).
    """
    snapshot = await platform.store.get("business_snapshots", f"current_{STORE_ID}")
    assert snapshot is not None
    stock = dict(snapshot["stock"])
    stock["SKU-SOAP"] = {
        "on_hand": 3,
        "reserved": 0,
        "available": 3,
        "safety_stock": 5,
        "inbound": [],
        "age_days": 30,
    }
    velocities = dict(snapshot["sku_velocity"])
    velocities["SKU-SOAP"] = {
        "recent_daily_velocity": velocity,
        "same_weekday_baseline": velocity,
    }
    await platform.store.patch(
        "business_snapshots",
        f"current_{STORE_ID}",
        {"stock": stock, "sku_velocity": velocities},
    )


async def patch_conversion(platform: Platform, rate: float) -> None:
    await platform.store.patch(
        "business_snapshots",
        f"current_{STORE_ID}",
        {
            "conversion": {
                "sessions": 500,
                "orders": int(500 * rate),
                "conversion_rate": rate,
                "baseline_conversion_rate": 0.045,
            }
        },
    )


async def run_verification(client: httpx.AsyncClient, *, attempt: int = 0) -> dict[str, Any]:
    response = await client.post(
        f"/internal/verifications/{VER_ID}/run", json={"attempt": attempt}, headers=AUTH
    )
    assert response.status_code == 200, response.text
    return response.json()


async def execute_price_action(client_factory, platform: Platform) -> str:
    """Execute a real one-step price plan through the commerce stub; returns action_id."""
    plan = {
        "plan_id": "plan_ver00000001",
        "incident_id": VER_INCIDENT,
        "hypothesis": "test action for rollback",
        "steps": [
            {
                "step": 1,
                "tool": "update_product_price",
                "parameters": {"sku": "SKU-SHAMPOO", "new_price": 16.0},
            }
        ],
        "verification": {
            "primary_metric": "conversion_rate",
            "expected_direction": "increase",
            "success_threshold": 0.033,
            "window_type": "hours",
            "window_value": 6,
        },
    }
    context = {
        "goal_id": GOAL_ID,
        "workflow_run_id": "run_original0001",
        "correlation_id": "corr_ver00000001",
        "root_trigger_id": "evt_ver000000001",
        "signal_id": None,
        "actor": "agent",
        "model_version": "fake-gemini",
        "expected_effect": {},
    }
    async with client_factory() as http_client:
        response = await http_client.post(
            f"{platform.settings.commerce_api_url}/internal/plans/execute",
            json={"plan": plan, "context": context},
            headers=AUTH,
        )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "SUCCESS"
    return result["action_ids"][0]


@pytest.fixture
def client_factory(transport, agent_app):
    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport)

    return factory


async def test_success_resolves_incident(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await seed_monitoring_incident(platform)
    await seed_verification(platform)
    await patch_conversion(platform, 0.05)  # observed 0.05 >= threshold 0.033

    result = await run_verification(client)
    assert result["outcome"] == "SUCCESS"

    incident = await platform.store.get("incidents", VER_INCIDENT)
    assert incident["status"] == "RESOLVED"
    assert incident["resolved_at"] is not None

    doc = await platform.store.get("verifications", VER_ID)
    assert doc["outcome"] == "SUCCESS"
    assert doc["next_decision"] == "RESOLVE"
    assert doc["observed_value"] == pytest.approx(0.05)
    assert doc["evaluated_at"] is not None
    assert doc["summary"], "the VerifierSummary stage wrote a one-sentence summary"


async def test_verification_is_its_own_bounded_run_with_model_call(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await seed_monitoring_incident(platform)
    await seed_verification(platform)
    await patch_conversion(platform, 0.05)

    result = await run_verification(client)
    # New bounded run, linked by ids (PRD 24.3), distinct from the original run.
    assert result["workflow_run_id"] != "run_original0001"
    run_doc = await platform.store.get("agent_runs", result["workflow_run_id"])
    assert run_doc is not None
    assert run_doc["trigger_type"] == "verification"
    assert run_doc["trigger_ref"] == VER_ID
    assert run_doc["goal_id"] == GOAL_ID
    assert run_doc["incident_id"] == VER_INCIDENT
    assert run_doc["completed_at"] is not None

    calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", result["workflow_run_id"])]
    )
    assert len(calls) == 1
    assert calls[0]["agent_stage"] == "VerifierSummary"
    # The doc now references the verification run, not the originating run.
    doc = await platform.store.get("verifications", VER_ID)
    assert doc["workflow_run_id"] == result["workflow_run_id"]


async def test_underperforming_triggers_bounded_replan(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await seed_monitoring_incident(platform)
    await seed_verification(platform)
    # Below threshold (0.033) but not harmful (>= baseline - tolerance).
    await patch_conversion(platform, 0.031)

    result = await run_verification(client)
    assert result["outcome"] == "UNDERPERFORMING"

    incident = await platform.store.get("incidents", VER_INCIDENT)
    assert incident["replan_count"] == 1
    # The replan run planned and executed a corrective plan (conversion trails
    # baseline), moving the incident back to MONITORING.
    assert incident["status"] == "MONITORING"

    replan_runs = await platform.store.query(
        "agent_runs", [("incident_id", "==", VER_INCIDENT), ("trigger_type", "==", "verification")]
    )
    replan = [run for run in replan_runs if run["trigger_ref"] == VER_ID]
    assert any(run["selected_plan_id"] for run in replan)


async def test_underperforming_without_incident_skips_replan(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """No incident -> no replan budget: the engine records the skip instead of
    looping (PRD section 8 bounds replans per incident)."""
    await seed_verification(platform, incident_id="")
    await patch_conversion(platform, 0.031)

    result = await run_verification(client)
    assert result["outcome"] == "UNDERPERFORMING"

    runs = await platform.store.query("agent_runs", [("trigger_ref", "==", VER_ID)])
    assert len(runs) == 1, "no replan run was spawned"
    assert runs[0]["status"] == "UNDERPERFORMING"
    assert "ReplanSkippedNoIncident" in runs[0]["agents_visited"]
    doc = await platform.store.get("verifications", VER_ID)
    assert doc["next_decision"] == "REPLAN"


async def test_replan_cap_of_two_fails_the_incident(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await seed_monitoring_incident(platform, replan_count=2)
    await seed_verification(platform)
    await patch_conversion(platform, 0.031)

    result = await run_verification(client)
    assert result["outcome"] == "UNDERPERFORMING"
    incident = await platform.store.get("incidents", VER_INCIDENT)
    assert incident["status"] == "FAILED"
    assert incident["replan_count"] == 2


async def test_harmful_rolls_back_then_replans(
    client: httpx.AsyncClient, platform: Platform, client_factory
) -> None:
    action_id = await execute_price_action(client_factory, platform)
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 16.0

    await seed_monitoring_incident(platform)
    await seed_verification(platform, action_ids=[action_id])
    # Harmful: expected increase, observed well below baseline - tolerance
    # (tolerance = max(0.05 * 0.03, 0.01) = 0.01 -> harmful below 0.02).
    await patch_conversion(platform, 0.015)

    result = await run_verification(client)
    assert result["outcome"] == "HARMFUL"

    # The rollback restored the captured before-state (PRD 17).
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0
    rollbacks = await platform.store.query("actions", [("tool", "==", "rollback_action")])
    assert any(action["parameters"]["action_id"] == action_id for action in rollbacks)

    incident = await platform.store.get("incidents", VER_INCIDENT)
    assert incident["replan_count"] == 1
    # Rollback -> replan executed a corrective plan -> MONITORING again.
    assert incident["status"] == "MONITORING"


async def test_policy_breach_rolls_back_and_fails_critical(
    client: httpx.AsyncClient, platform: Platform, client_factory
) -> None:
    action_id = await execute_price_action(client_factory, platform)
    await seed_monitoring_incident(platform)
    await seed_verification(platform, action_ids=[action_id])
    # Hard-constraint breach: observed margin below the goal minimum (0.30).
    await platform.store.patch(
        "business_snapshots", f"current_{STORE_ID}", {"rolling_7d_gross_margin_pct": 0.22}
    )

    result = await run_verification(client)
    assert result["outcome"] == "POLICY_BREACH"

    incident = await platform.store.get("incidents", VER_INCIDENT)
    assert incident["status"] == "FAILED"
    assert incident["severity"] == "critical"
    assert incident["critical"] is True

    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0, "the harmful action was rolled back"
    doc = await platform.store.get("verifications", VER_ID)
    assert doc["next_decision"] == "ROLLBACK_AND_MARK_CRITICAL"


async def test_lifetime_campaign_spend_is_not_this_goals_budget_breach(
    client: httpx.AsyncClient, platform: Platform, client_factory
) -> None:
    """The PRD 9.5 read is the GOAL's marketing spend, not the store's lifetime one.

    Guards the call site, not just ``_hard_constraint_breached``: the store has
    burned $900 on campaigns over its life and the snapshot aggregate says so,
    but every dollar predates this goal's activation baseline.
    """
    action_id = await execute_price_action(client_factory, platform)
    await seed_monitoring_incident(platform)
    await seed_verification(platform, action_ids=[action_id])
    await platform.store.patch("campaigns", "cmp_loyal", {"spend": 900.0})
    await platform.store.patch(
        "business_snapshots", f"current_{STORE_ID}", {"marketing_spend_total": 900.0}
    )
    await platform.store.patch("goals", GOAL_ID, {"marketing_spend_baseline": {"cmp_loyal": 900.0}})

    result = await run_verification(client)

    assert result["outcome"] != "POLICY_BREACH"


async def test_spend_the_goal_itself_incurred_still_breaches_the_budget(
    client: httpx.AsyncClient, platform: Platform, client_factory
) -> None:
    """The inverse: the snapshot aggregate is untouched, so only the goal-scoped read can fire."""
    action_id = await execute_price_action(client_factory, platform)
    await seed_monitoring_incident(platform)
    await seed_verification(platform, action_ids=[action_id])
    # $40 at activation, $400 now: $360 against a $300 cap.
    await platform.store.patch("campaigns", "cmp_loyal", {"spend": 400.0})
    await platform.store.patch(
        "business_snapshots", f"current_{STORE_ID}", {"marketing_spend_total": 40.0}
    )
    await platform.store.patch("goals", GOAL_ID, {"marketing_spend_baseline": {"cmp_loyal": 40.0}})

    result = await run_verification(client)

    assert result["outcome"] == "POLICY_BREACH"


async def test_inconclusive_extends_window_exactly_once(
    client: httpx.AsyncClient, platform: Platform, task_queue: RecordingTaskQueue
) -> None:
    await seed_monitoring_incident(platform)
    # A metric the deterministic reader cannot observe -> INCONCLUSIVE.
    await seed_verification(platform, metric="unsupported_metric")

    result = await run_verification(client)
    assert result["outcome"] == "INCONCLUSIVE"

    doc = await platform.store.get("verifications", VER_ID)
    assert doc["extension_count"] == 1
    assert doc["extended"] is True
    assert doc["next_decision"] == "EXTEND_WINDOW"
    re_enqueued = [
        task
        for task in task_queue.tasks
        if task["target_url"].endswith(f"/internal/verifications/{VER_ID}/run")
    ]
    assert len(re_enqueued) == 1
    assert re_enqueued[0]["delay_seconds"] == pytest.approx(6 * 3600.0)
    assert re_enqueued[0]["payload"]["attempt"] == 1
    # Incident keeps monitoring during the extension.
    incident = await platform.store.get("incidents", VER_INCIDENT)
    assert incident["status"] == "MONITORING"


async def test_second_inconclusive_read_fails_the_incident(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    await seed_monitoring_incident(platform)
    await seed_verification(platform, metric="unsupported_metric", extension_count=1)

    result = await run_verification(client)
    assert result["outcome"] == "INCONCLUSIVE"
    incident = await platform.store.get("incidents", VER_INCIDENT)
    assert incident["status"] == "FAILED"


async def test_duplicate_verification_delivery_is_suppressed(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """Cloud Tasks is at-least-once: a duplicate of one delivery must not
    re-measure the outcome or re-apply the next decision (PRD 26)."""
    await seed_monitoring_incident(platform)
    await seed_verification(platform)
    await patch_conversion(platform, rate=0.05)

    first = await run_verification(client)
    runs_after_first = len(await platform.store.query("agent_runs"))

    duplicate = await run_verification(client)
    assert duplicate["duplicate"] is True
    assert duplicate["outcome"] == first["outcome"]
    assert duplicate["workflow_run_id"] == first["workflow_run_id"]
    assert len(await platform.store.query("agent_runs")) == runs_after_first


async def test_extension_delivery_is_not_mistaken_for_a_duplicate(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """The single allowed INCONCLUSIVE extension re-delivers the SAME
    verification_id; its attempt number keeps it distinct from a duplicate."""
    await seed_monitoring_incident(platform)
    await seed_verification(platform, metric="unsupported_metric")

    first = await run_verification(client)
    assert first["outcome"] == "INCONCLUSIVE"

    second = await run_verification(client, attempt=1)
    assert "duplicate" not in second
    assert second["outcome"] == "INCONCLUSIVE"
    incident = await platform.store.get("incidents", VER_INCIDENT)
    assert incident["status"] == "FAILED"


async def test_stockout_probability_metric_is_recomputed_deterministically(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """The verifier recomputes stockout probability via the seeded Monte Carlo."""
    await seed_monitoring_incident(platform)
    await seed_verification(
        platform,
        metric="stockout_probability",
        direction="decrease",
        threshold=0.40,
        baseline=0.78,
    )
    # Healthy stock (95 available vs ~3.5/day demand) -> probability ~0 -> SUCCESS.
    # entity p_shampoo resolves through the sim state's SKU economics.
    result = await run_verification(client)
    assert result["outcome"] == "SUCCESS"
    doc = await platform.store.get("verifications", VER_ID)
    assert doc["observed_value"] is not None
    assert doc["observed_value"] <= 0.40


async def test_rollback_ledger_row_is_filed_under_the_requesting_run(
    client: httpx.AsyncClient, platform: Platform, client_factory
) -> None:
    """PRD 27: per-run tool-call count matches the action-ledger records.

    The verification run counts the compensating call on its own summary, so the
    ledger row must carry the verification run's ``workflow_run_id`` — not the
    planning run's, whose summary was finalized before the rollback existed.
    """
    action_id = await execute_price_action(client_factory, platform)
    await seed_monitoring_incident(platform)
    await seed_verification(platform, action_ids=[action_id])
    await patch_conversion(platform, 0.015)

    result = await run_verification(client)
    assert result["outcome"] == "HARMFUL"

    # Every agent run's counter matches the ledger rows filed under it.
    runs = await platform.store.query("agent_runs")
    assert runs
    for candidate in runs:
        candidate_rows = await platform.store.query(
            "actions", [("workflow_run_id", "==", candidate["workflow_run_id"])]
        )
        assert candidate["tool_call_count"] == len(candidate_rows), candidate[
            "workflow_run_id"
        ]

    run = next(r for r in runs if "Rollback" in r["agents_visited"])
    assert run["tool_call_count"] == 1
    rows = await platform.store.query(
        "actions", [("workflow_run_id", "==", run["workflow_run_id"])]
    )
    assert [row["tool"] for row in rows] == ["rollback_action"]

    # The planning run keeps exactly the rows its own summary counted.
    planning_rows = await platform.store.query(
        "actions", [("workflow_run_id", "==", "run_original0001")]
    )
    assert [row["tool"] for row in planning_rows] == ["update_product_price"]

    # Causality is untouched: the rollback still hangs off the original chain.
    assert rows[0]["incident_id"] == VER_INCIDENT
    assert rows[0]["plan_id"] == "plan_ver00000001"
    assert rows[0]["correlation_id"] == "corr_ver00000001"
    assert rows[0]["root_trigger_id"] == "evt_ver000000001"


async def test_a_paused_product_reads_no_stockout_risk(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """``products.active`` is False: nobody can buy it, so it cannot stock out.

    The velocity window still shows the sales from before the pause (up to
    seven days of them), and the SKU sits below its safety buffer — exactly
    what the store looks like right after ``update_product_status`` took it off
    sale for a stockout incident. Read literally that is a certain stockout,
    and the pause that removed the risk could never verify as SUCCESS.
    """
    await platform.store.patch("products", "p_soap", {"active": False})
    await starve_soap(platform, velocity=3.0)
    await seed_monitoring_incident(platform)
    await seed_verification(
        platform,
        metric="stockout_probability",
        direction="decrease",
        threshold=0.40,
        baseline=1.0,
        entity_ids=["SKU-SOAP"],
    )

    result = await run_verification(client)

    assert result["outcome"] == "SUCCESS"
    doc = await platform.store.get("verifications", VER_ID)
    assert doc["observed_value"] == 0.0
    incident = await platform.store.get("incidents", VER_INCIDENT)
    assert incident["status"] == "RESOLVED"


async def test_an_active_product_nobody_buys_reads_no_stockout_risk(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """The simulator's zero-demand guard, mirrored on the verifier's read: a
    listed SKU with no forecast demand below its safety buffer is not a
    stockout, whatever the Monte Carlo says about its day-zero buffer."""
    await starve_soap(platform, velocity=0.0)
    await seed_monitoring_incident(platform)
    await seed_verification(
        platform,
        metric="stockout_probability",
        direction="decrease",
        threshold=0.40,
        baseline=1.0,
        entity_ids=["SKU-SOAP"],
    )

    result = await run_verification(client)

    assert result["outcome"] == "SUCCESS"
    doc = await platform.store.get("verifications", VER_ID)
    assert doc["observed_value"] == 0.0


async def test_a_paused_product_still_sells_through_an_active_bundle(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """Pausing a SKU does not pause the bundles that contain it (that is
    ``pause_bundle``'s decision), so the bundle's draw on the SKU keeps its
    stockout risk alive — the same rule the simulator applies within a plan."""
    await platform.store.patch("products", "p_shampoo", {"active": False})
    snapshot = await platform.store.get("business_snapshots", f"current_{STORE_ID}")
    stock = dict(snapshot["stock"])
    stock["SKU-SHAMPOO"] = {**stock["SKU-SHAMPOO"], "on_hand": 3, "available": 3}
    await platform.store.patch("business_snapshots", f"current_{STORE_ID}", {"stock": stock})
    await seed_monitoring_incident(platform)
    await seed_verification(
        platform,
        metric="stockout_probability",
        direction="decrease",
        threshold=0.40,
        baseline=1.0,
        entity_ids=["SKU-SHAMPOO"],
    )

    result = await run_verification(client)

    # bnd_hairduo (active, 1.5 units/day) still draws SKU-SHAMPOO: 3 available
    # against a 5-unit reserve is a certain stockout on that channel.
    assert result["outcome"] == "UNDERPERFORMING"
    doc = await platform.store.get("verifications", VER_ID)
    assert doc["observed_value"] == 1.0
