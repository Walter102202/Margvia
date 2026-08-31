"""The rollback is a natural experiment (PRD 9.5 verification, PRD 15.4 memory).

A HARMFUL verdict is a before/after comparison with no counterfactual: it
cannot tell "the change hurt" from "the change did not stop an ongoing
decline". Undoing the change is the "off" switch of that experiment, so the
verifier schedules ONE post-rollback read of the same metric against the
HARMFUL verification's own baseline. If the metric comes back, the change was
the cause (``action``); if it stays down, the environment was (``environment``);
until the read lands it is ``pending``. Code decides all of it — no model call.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest
from margvia_agents.verifier import (
    HARM_ABSOLUTE_FLOOR,
    SECONDS_PER_HOUR,
    VerificationOutcome,
    VerificationRun,
    decide_attribution,
    post_rollback_id,
)
from margvia_platform.ports import Platform

from .conftest import AUTH, GOAL_ID, RecordingTaskQueue
from .test_business_stamps import VIRTUAL_NOW, freeze_business_clock
from .test_verifier import (
    VER_ID,
    VER_INCIDENT,
    execute_price_action,
    patch_conversion,
    run_verification,
    seed_monitoring_incident,
    seed_verification,
)

POST_ID = post_rollback_id(VER_ID)

# --- the pure decision -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("direction", "baseline", "observed", "expected"),
    [
        # increase metrics: recovered when back within the harm tolerance below baseline
        ("increase", 0.10, 0.10, "action"),
        ("increase", 0.10, 0.095, "action"),  # 5% relative = 0.005 < floor 0.01 -> tol 0.01
        ("increase", 0.10, 0.0905, "action"),  # just inside baseline - tolerance
        ("increase", 0.10, 0.089, "environment"),
        ("increase", 0.10, 0.02, "environment"),
        ("increase", 0.10, 0.15, "action"),  # overshooting the baseline is recovered too
        # decrease metrics: recovered when back within the tolerance above baseline
        ("decrease", 0.40, 0.40, "action"),
        ("decrease", 0.40, 0.42, "action"),  # tol = max(0.02, 0.01) = 0.02 -> exactly at it
        ("decrease", 0.40, 0.421, "environment"),
        ("decrease", 0.40, 0.30, "action"),
        # the absolute floor: a 0.03 baseline tolerates 0.01, not 5% (0.0015)
        ("increase", 0.03, 0.02, "action"),
        ("increase", 0.03, 0.0199, "environment"),
        # money metrics use the relative branch
        ("increase", 1000.0, 951.0, "action"),
        ("increase", 1000.0, 949.0, "environment"),
    ],
)
def test_attribution_uses_the_harm_tolerance_in_both_directions(
    direction: str, baseline: float, observed: float, expected: str
) -> None:
    assert (
        decide_attribution(
            expected_direction=direction, baseline_value=baseline, observed_value=observed
        )
        == expected
    )


def test_attribution_is_pending_when_nothing_can_be_observed() -> None:
    assert (
        decide_attribution(expected_direction="increase", baseline_value=0.1, observed_value=None)
        == "pending"
    )
    assert (
        decide_attribution(expected_direction="increase", baseline_value=None, observed_value=0.1)
        == "pending"
    )


def test_attribution_and_outcome_share_one_tolerance() -> None:
    """Whatever ``decide_outcome`` called harmful, ``decide_attribution`` calls not recovered."""
    from margvia_agents.verifier import decide_outcome

    baseline = 0.03
    for observed in (0.0, 0.01, 0.0199, 0.02, 0.025, 0.03, 0.05):
        outcome = decide_outcome(
            expected_direction="increase",
            success_threshold=None,
            baseline_value=baseline,
            observed_value=observed,
            hard_constraint_breached=False,
        )
        attribution = decide_attribution(
            expected_direction="increase", baseline_value=baseline, observed_value=observed
        )
        assert (outcome is VerificationOutcome.HARMFUL) == (attribution == "environment"), observed
    assert HARM_ABSOLUTE_FLOOR == 0.01


def test_the_post_rollback_id_is_derived_from_the_harmful_verification() -> None:
    assert post_rollback_id("ver_abc") == "ver_abc:post_rollback"


# --- scheduling: exactly one read per rollback -------------------------------------------------


@pytest.fixture
def client_factory(transport, agent_app):
    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=transport)

    return factory


async def _harmful_run(client: httpx.AsyncClient, platform: Platform, client_factory) -> str:
    """The HARMFUL path of test_verifier: a real price action, rolled back, replanned."""
    action_id = await execute_price_action(client_factory, platform)
    await seed_monitoring_incident(platform)
    await seed_verification(platform, action_ids=[action_id])
    await patch_conversion(platform, 0.015)  # harmful below 0.02 (baseline 0.03 - tol 0.01)
    result = await run_verification(client)
    assert result["outcome"] == "HARMFUL"
    return action_id


async def _post_rollback_docs(platform: Platform) -> list[dict[str, Any]]:
    docs = await platform.store.query("verifications", [("goal_id", "==", GOAL_ID)])
    return [doc for doc in docs if doc.get("kind") == "post_rollback"]


async def test_a_harmful_rollback_schedules_exactly_one_post_rollback_read(
    client: httpx.AsyncClient,
    platform: Platform,
    client_factory,
    task_queue: RecordingTaskQueue,
) -> None:
    action_id = await _harmful_run(client, platform, client_factory)

    docs = await _post_rollback_docs(platform)
    assert [doc["verification_run_id"] for doc in docs] == [POST_ID]
    doc = docs[0]
    harmful = await platform.store.get("verifications", VER_ID)
    rollbacks = await platform.store.query("actions", [("tool", "==", "rollback_action")])
    assert len(rollbacks) == 1

    # The experiment's identity and control.
    assert doc["kind"] == "post_rollback"
    assert doc["source_verification_id"] == VER_ID
    assert doc["action_ids"] == [action_id]
    assert doc["rollback_action_id"] == rollbacks[0]["action_id"]
    assert doc["rollback_action_ids"] == [rollbacks[0]["action_id"]]
    assert doc["causation_ref"] == {"artifact_type": "action", "artifact_id": rollbacks[0]["action_id"]}
    assert doc["baseline_value"] == harmful["baseline_value"] == 0.03, "the value from BEFORE the change"
    assert doc["primary_metric"] == harmful["primary_metric"]
    assert doc["expected_direction"] == harmful["expected_direction"]
    assert doc["success_threshold"] is None, "the read attributes; it has no target"
    assert doc["window_type"] == harmful["window_type"]
    assert doc["window_value"] == harmful["window_value"]
    assert doc["effective_window_seconds"] == 6 * SECONDS_PER_HOUR
    assert doc["window_shortened"] is False
    for key in ("plan_id", "incident_id", "goal_id", "store_id", "correlation_id", "root_trigger_id"):
        assert doc[key] == harmful[key], key
    assert doc["planned_goal_version"] == harmful.get("planned_goal_version", 1)

    # Pending until the read lands; never a PRD 9.5 outcome.
    assert doc["attribution"] == "pending"
    assert doc["evaluated_at"] is None
    assert doc["observed_value"] is None
    assert doc["outcome"] is None
    assert doc["next_decision"] is None
    assert doc["business_scheduled_for"]
    assert doc["business_due_at"]

    # Enqueued on the same deferred path as outcome verifications.
    deliveries = [
        task for task in task_queue.tasks if task["target_url"].endswith(f"/internal/verifications/{POST_ID}/run")
    ]
    assert len(deliveries) == 1
    assert deliveries[0]["delay_seconds"] == pytest.approx(6 * SECONDS_PER_HOUR)
    assert deliveries[0]["payload"]["attempt"] == 0
    assert deliveries[0]["payload"]["incident_id"] == VER_INCIDENT

    # The scheduling run recorded the stage; the rollback still counts once.
    runs = await platform.store.query("agent_runs", [("trigger_ref", "==", VER_ID)])
    verifier_run = next(run for run in runs if "Rollback" in run["agents_visited"])
    assert "PostRollbackReadScheduled" in verifier_run["agents_visited"]
    assert verifier_run["tool_call_count"] == 1


async def test_the_post_rollback_window_is_bounded_by_the_goal_horizon(
    client: httpx.AsyncClient, platform: Platform, client_factory
) -> None:
    await freeze_business_clock(platform)
    goal = await platform.store.get("goals", GOAL_ID)
    horizon = dict(goal["horizon"])
    horizon["start_at"] = (VIRTUAL_NOW - timedelta(days=4)).isoformat()
    horizon["end_at"] = (VIRTUAL_NOW + timedelta(hours=2)).isoformat()
    await platform.store.patch("goals", GOAL_ID, {"horizon": horizon})

    await _harmful_run(client, platform, client_factory)

    doc = (await _post_rollback_docs(platform))[0]
    assert doc["effective_window_seconds"] == 2 * SECONDS_PER_HOUR
    assert doc["window_shortened"] is True
    assert datetime.fromisoformat(doc["business_scheduled_for"]) == VIRTUAL_NOW
    assert datetime.fromisoformat(doc["business_due_at"]) == VIRTUAL_NOW + timedelta(hours=2)


async def test_a_failed_rollback_schedules_no_read(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """No "off" switch was thrown, so there is no experiment to measure."""
    await seed_monitoring_incident(platform)
    await seed_verification(platform, action_ids=["act_missing00001"])  # nothing to roll back
    await patch_conversion(platform, 0.015)
    result = await run_verification(client)
    assert result["outcome"] == "HARMFUL"
    assert await _post_rollback_docs(platform) == []
    incident = await platform.store.get("incidents", VER_INCIDENT)
    assert incident["status"] == "FAILED"


async def test_a_policy_breach_rollback_schedules_no_read(
    client: httpx.AsyncClient, platform: Platform, client_factory
) -> None:
    action_id = await execute_price_action(client_factory, platform)
    await seed_monitoring_incident(platform)
    await seed_verification(platform, action_ids=[action_id])
    await platform.store.patch(
        "business_snapshots", "current_demo_store", {"rolling_7d_gross_margin_pct": 0.22}
    )
    assert (await run_verification(client))["outcome"] == "POLICY_BREACH"
    assert await _post_rollback_docs(platform) == []


# --- the read: measure, attribute, persist once; never a next decision -------------------------


async def _deliver_post_rollback(client: httpx.AsyncClient, *, attempt: int = 0) -> dict[str, Any]:
    response = await client.post(
        f"/internal/verifications/{POST_ID}/run", json={"attempt": attempt}, headers=AUTH
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _snapshot_of_the_world(platform: Platform) -> dict[str, Any]:
    incident = await platform.store.get("incidents", VER_INCIDENT)
    product = await platform.store.get("products", "p_shampoo")
    rollbacks = await platform.store.query("actions", [("tool", "==", "rollback_action")])
    actions = await platform.store.query("actions")
    harmful = await platform.store.get("verifications", VER_ID)
    return {
        "incident_status": incident["status"],
        "replan_count": incident["replan_count"],
        "price": product["price"],
        "rollbacks": len(rollbacks),
        "actions": len(actions),
        "harmful_outcome": harmful["outcome"],
        "harmful_next_decision": harmful["next_decision"],
    }


async def test_the_read_attributes_a_recovered_metric_to_the_action(
    client: httpx.AsyncClient,
    platform: Platform,
    client_factory,
    agent_app,
    monkeypatch,
) -> None:
    await _harmful_run(client, platform, client_factory)
    before = await _snapshot_of_the_world(platform)
    runs_before = len(await platform.store.query("agent_runs"))
    await patch_conversion(platform, 0.03)  # back to the pre-change baseline
    agent_app.state.engine._settings.agent_orchestrator = "workflow"
    run_ids = iter(("run_postrollback_outer", "run_postrollback_inner"))
    monkeypatch.setattr(agent_app.state.engine, "new_run_id", lambda: next(run_ids))

    result = await _deliver_post_rollback(client)

    assert result["workflow_run_id"] == "run_postrollback_outer"
    assert result["attribution"] == "action"
    assert result["outcome"] is None
    assert result["status"] == "COMPLETED"
    doc = await platform.store.get("verifications", POST_ID)
    assert doc["attribution"] == "action"
    assert doc["observed_value"] == pytest.approx(0.03)
    assert doc["baseline_value"] == 0.03
    assert doc["evaluated_at"] is not None
    assert doc["business_evaluated_at"] is not None
    assert doc["outcome"] is None and doc["next_decision"] is None
    assert doc["workflow_run_id"] == result["workflow_run_id"]

    # Nothing else moved: no rollback, no replan, no incident transition.
    assert await _snapshot_of_the_world(platform) == before

    # Its own bounded run (PRD 24.3), with no model call at all.
    run_doc = await platform.store.get("agent_runs", result["workflow_run_id"])
    assert run_doc["trigger_type"] == "verification"
    assert run_doc["trigger_ref"] == POST_ID
    assert run_doc["status"] == "COMPLETED"
    assert run_doc["model_call_count"] == 0
    assert run_doc["tool_call_count"] == 0
    assert "PostRollbackMetricRead" in run_doc["agents_visited"]
    assert "PostRollbackAttributed:action" in run_doc["agents_visited"]
    assert run_doc["completed_at"] is not None
    assert run_doc["adk_invocation_id"]
    assert len(await platform.store.query("agent_runs")) == runs_before + 1
    calls = await platform.store.query("model_calls", [("workflow_run_id", "==", result["workflow_run_id"])])
    assert calls == []


async def test_the_read_attributes_a_metric_that_stayed_down_to_the_environment(
    client: httpx.AsyncClient, platform: Platform, client_factory
) -> None:
    await _harmful_run(client, platform, client_factory)
    before = await _snapshot_of_the_world(platform)
    # Still on the floor after the rollback: the change was not the cause.
    result = await _deliver_post_rollback(client)
    assert result["attribution"] == "environment"
    doc = await platform.store.get("verifications", POST_ID)
    assert doc["attribution"] == "environment"
    assert doc["observed_value"] == pytest.approx(0.015)
    assert doc["outcome"] is None
    assert await _snapshot_of_the_world(platform) == before


async def test_an_unobservable_read_stays_pending_but_is_stamped(
    client: httpx.AsyncClient, platform: Platform, client_factory
) -> None:
    """Documented choice: the read happened (evaluated_at set) and decided nothing."""
    await _harmful_run(client, platform, client_factory)
    await platform.store.patch("verifications", POST_ID, {"primary_metric": "unsupported_metric"})
    result = await _deliver_post_rollback(client)
    assert result["attribution"] == "pending"
    doc = await platform.store.get("verifications", POST_ID)
    assert doc["attribution"] == "pending"
    assert doc["observed_value"] is None
    assert doc["evaluated_at"] is not None
    # No extension, no retry: pending is the conservative memory answer.
    assert doc["extension_count"] == 0


async def test_a_redelivery_never_re_evaluates_the_read(
    client: httpx.AsyncClient, platform: Platform, client_factory, agent_app
) -> None:
    await _harmful_run(client, platform, client_factory)
    await patch_conversion(platform, 0.03)
    first = await _deliver_post_rollback(client)
    assert first["attribution"] == "action"
    runs_after_first = len(await platform.store.query("agent_runs"))
    first_doc = await platform.store.get("verifications", POST_ID)

    # The metric moves again; a duplicate delivery must not see it.
    await patch_conversion(platform, 0.01)
    duplicate = await _deliver_post_rollback(client)
    assert duplicate["duplicate"] is True
    assert duplicate["workflow_run_id"] == first["workflow_run_id"]
    assert len(await platform.store.query("agent_runs")) == runs_after_first
    assert await platform.store.get("verifications", POST_ID) == first_doc

    # Belt and braces: even past the delivery claim, the engine refuses to
    # re-measure a read whose evaluated_at is set.
    again = await agent_app.state.verifier.run(POST_ID)
    assert again["status"] == "ALREADY_EVALUATED"
    assert again["attribution"] == "action"
    assert len(await platform.store.query("agent_runs")) == runs_after_first
    assert await platform.store.get("verifications", POST_ID) == first_doc


async def test_the_next_decision_path_refuses_a_post_rollback_read(
    client: httpx.AsyncClient, platform: Platform, client_factory, agent_app
) -> None:
    """Structural guard: whatever outcome a caller computes, the read never acts."""
    from margvia_agents.recorder import RunRecorder
    from margvia_agents.verifier import VERIFICATIONS

    action_id = await _harmful_run(client, platform, client_factory)
    before = await _snapshot_of_the_world(platform)
    doc = await platform.store.get(VERIFICATIONS, POST_ID)
    known = set(VerificationRun.model_fields)
    verification = VerificationRun.model_validate(
        {key: value for key, value in doc.items() if key in known}
    )
    verifier = agent_app.state.verifier
    recorder = RunRecorder(
        platform,
        workflow_run_id="run_guard00000001",
        trigger_type="verification",
        trigger_ref=POST_ID,
        store_id="demo_store",
        model_name="fake-gemini",
    )
    await verifier._apply_next_decision(
        verification_id=POST_ID,
        verification=verification,
        outcome=VerificationOutcome.HARMFUL,
        observed=0.0,
        action_ids=[action_id],
        entity_ids=["p_shampoo"],
        already_extended=False,
        recorder=recorder,
    )
    assert await _snapshot_of_the_world(platform) == before
    assert recorder.summary.errors, "the refusal is on the audit trail"


# --- scheduling is best-effort: the decision never waits on the experiment ---------------------


async def test_a_failed_read_schedule_never_blocks_the_rollback_decision(
    client: httpx.AsyncClient,
    platform: Platform,
    client_factory,
    task_queue: RecordingTaskQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The rollback already executed; a queue failure must not strand the incident.

    Cloud Tasks raises synchronously on IAM/quota/network. If that happened
    between the rollback and the ROLLED_BACK transition, the incident would be
    stuck at ROLLING_BACK with its mandatory replan never issued (PRD 9.5). The
    read is best-effort: the failure is recorded on the run, the doc stays
    ``pending`` (the memory bars conservatively) and the decision proceeds.
    """
    original = task_queue.enqueue

    async def enqueue(
        queue: str,
        target_url: str,
        payload: dict,
        delay_seconds: float,
        headers: dict,
        task_name: str | None = None,
    ):
        if target_url.endswith(f"/internal/verifications/{POST_ID}/run"):
            raise RuntimeError("cloud tasks unavailable")
        return await original(queue, target_url, payload, delay_seconds, headers)

    monkeypatch.setattr(task_queue, "enqueue", enqueue)

    await _harmful_run(client, platform, client_factory)

    # The PRD 9.5 branch completed: rolled back, transitioned and replanned.
    rollbacks = await platform.store.query("actions", [("tool", "==", "rollback_action")])
    assert len(rollbacks) == 1
    incident = await platform.store.get("incidents", VER_INCIDENT)
    assert incident["replan_count"] == 1
    assert incident["status"] == "MONITORING"

    # The experiment was filed but never enqueued: pending, i.e. still a bar.
    docs = await _post_rollback_docs(platform)
    assert [doc["attribution"] for doc in docs] == ["pending"]
    assert not any(
        task["target_url"].endswith(f"/internal/verifications/{POST_ID}/run")
        for task in task_queue.tasks
    )

    # Audit trail first: the run names the failure and still completed.
    runs = await platform.store.query("agent_runs", [("trigger_ref", "==", VER_ID)])
    verifier_run = next(run for run in runs if "Rollback" in run["agents_visited"])
    assert any("post_rollback read not scheduled: RuntimeError" in e for e in verifier_run["errors"])
    assert "PostRollbackReadScheduled" not in verifier_run["agents_visited"]
