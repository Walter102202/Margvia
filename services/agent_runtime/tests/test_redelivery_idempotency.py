"""A redelivered trigger must not execute its tools twice (PRD 12.4, 17, 26).

The Tool Gateway idempotency key is ``{workflow_run_id}:{plan_id}:step-N``
and the plan id is itself derived from the workflow run id, so the key only
protects anything when the workflow run id is STABLE per trigger delivery.
These tests pin that contract at the engine: the same trigger (same signal,
same incident state, same replan count) maps to the same run id and a replay
short-circuits on the already-completed run, while a legitimate replan (replan
count incremented) and a manual rollback still execute.
"""

from __future__ import annotations

import httpx
import pytest
from margvia_agents.runner import BoundedRunEngine, TriggerPayload, derive_workflow_run_id
from margvia_platform.ports import Platform

from .conftest import (
    AUTH,
    GOAL_ID,
    INCIDENT_ID,
    STORE_ID,
    signal_trigger_payload,
)


def _trigger(**overrides) -> TriggerPayload:
    return TriggerPayload.from_payload(
        {**signal_trigger_payload(), **overrides}, default_store_id=STORE_ID
    )


def test_run_id_is_a_pure_function_of_the_trigger_identity() -> None:
    first = derive_workflow_run_id(_trigger(), replan_count=0)
    again = derive_workflow_run_id(_trigger(), replan_count=0)
    assert first == again
    assert first is not None
    assert first.startswith("run_") and len(first) == len("run_") + 12
    # A replan of the same incident is a different run.
    assert derive_workflow_run_id(_trigger(), replan_count=1) != first
    # A different signal is a different run.
    assert derive_workflow_run_id(_trigger(signal_id="sig_other0000001"), replan_count=0) != first


def test_verifier_replans_are_distinct_by_replan_count_and_by_verification() -> None:
    """The verifier's replan trigger carries BOTH the incident's signal id and
    the verification ref (``verifier._replan``); the verification is the
    business ref of a replan, so two replans of one incident differ even
    when they differ only in the verification, and a redelivery of one
    replan still maps to itself."""
    signal_run = derive_workflow_run_id(_trigger(), replan_count=0)
    replan_one = _trigger(trigger_type="verification", ref_id="ver_one")
    replan_two = _trigger(trigger_type="verification", ref_id="ver_two")
    assert derive_workflow_run_id(replan_one, replan_count=1) != signal_run
    # Differ only in replan count.
    assert derive_workflow_run_id(replan_one, replan_count=1) != derive_workflow_run_id(
        replan_one, replan_count=2
    )
    # Differ only in the verification ref.
    assert derive_workflow_run_id(replan_one, replan_count=1) != derive_workflow_run_id(
        replan_two, replan_count=1
    )
    # The same replan delivered twice.
    assert derive_workflow_run_id(replan_one, replan_count=1) == derive_workflow_run_id(
        replan_one, replan_count=1
    )


def test_a_trigger_without_a_delivery_reference_gets_no_derived_id() -> None:
    """The Terraform horizon-check Scheduler job posts
    ``{trigger_type: daily_review, store_id}`` with no signal, ref, root or
    correlation id: nothing identifies ONE delivery, so nothing may be
    deduplicated against — the id must not collapse to a constant."""
    bare = TriggerPayload(trigger_type="daily_review", store_id=STORE_ID)
    assert derive_workflow_run_id(bare, replan_count=None) is None
    with_goal = TriggerPayload(trigger_type="daily_review", store_id=STORE_ID, goal_id=GOAL_ID)
    assert derive_workflow_run_id(with_goal, replan_count=None) is None
    rooted = TriggerPayload(
        trigger_type="daily_review", store_id=STORE_ID, root_trigger_id="evt_daily00000001"
    )
    assert derive_workflow_run_id(rooted, replan_count=None) is not None


def test_seed_is_a_fixed_function_of_the_run_id() -> None:
    assert BoundedRunEngine.derive_seed("run_pinnedbyeval") == 634361635


async def test_bare_scheduler_payload_runs_every_time(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """The committed Cloud Scheduler horizon check (infra/terraform/scheduler.tf)
    must run on every invocation, never be echoed as a duplicate."""
    payload = {"trigger_type": "daily_review", "store_id": STORE_ID}
    first = await client.post("/internal/agent-runs", json=payload, headers=AUTH)
    second = await client.post("/internal/agent-runs", json=payload, headers=AUTH)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["status"] not in {"FAILED", "RUNNING"}
    assert second.json()["workflow_run_id"] != first.json()["workflow_run_id"]
    assert "duplicate" not in second.json()
    assert len(await platform.store.query("agent_runs")) == 2


async def test_transient_failure_is_retried_under_the_same_run_id(
    client: httpx.AsyncClient, platform: Platform, agent_app, monkeypatch
) -> None:
    """A delivery that dies with an unexpected exception (5xx -> Pub/Sub
    redelivers) is finalized ``FAILED``, which is NOT a decision: the retry
    must run the workflow under the same id, where the gateway keys make any
    step that did apply a ``SKIPPED_IDEMPOTENT`` replay."""
    engine: BoundedRunEngine = agent_app.state.engine
    original = engine._run_stages
    calls: list[int] = []

    async def flaky(trigger, recorder):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("firestore unavailable")
        return await original(trigger, recorder)

    monkeypatch.setattr(engine, "_run_stages", flaky)

    with pytest.raises(RuntimeError):
        await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)
    runs = await platform.store.query("agent_runs")
    assert len(runs) == 1 and runs[0]["status"] == "FAILED"

    retry = await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)
    assert retry.status_code == 200, retry.text
    assert retry.json()["status"] == "SUCCESS"
    assert "duplicate" not in retry.json()
    assert retry.json()["workflow_run_id"] == runs[0]["workflow_run_id"]
    assert len(calls) == 2
    runs = await platform.store.query("agent_runs")
    assert len(runs) == 1 and runs[0]["status"] == "SUCCESS"
    assert len(await platform.store.query("actions")) == retry.json()["tool_call_count"]

    # ... and once decided, the next redelivery is a no-op.
    replay = await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)
    assert replay.json()["duplicate"] is True
    assert len(calls) == 2


async def test_direct_redelivery_executes_tools_exactly_once(
    client: httpx.AsyncClient, platform: Platform
) -> None:
    """The direct route has no transport-level marker: the engine must guard it."""
    first = await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)
    second = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["status"] == "SUCCESS"
    assert first.json()["tool_call_count"] >= 1
    assert second.json()["workflow_run_id"] == first.json()["workflow_run_id"]
    assert second.json()["status"] == first.json()["status"]
    assert second.json()["duplicate"] is True

    runs = await platform.store.query("agent_runs")
    assert len(runs) == 1
    actions = await platform.store.query("actions")
    assert len(actions) == first.json()["tool_call_count"]
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident["workflow_run_ids"] == [first.json()["workflow_run_id"]]


async def test_legitimate_replan_and_manual_rollback_still_execute(
    client: httpx.AsyncClient, platform: Platform, transport
) -> None:
    first = await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)
    assert first.json()["status"] == "SUCCESS"
    first_actions = await platform.store.query("actions")
    assert first_actions

    # The verifier's replan: same signal + incident, replan count incremented.
    await platform.store.patch(
        "incidents", INCIDENT_ID, {"status": "REPLANNING", "replan_count": 1}
    )
    replan_payload = {
        **signal_trigger_payload(),
        "trigger_type": "verification",
        "ref_id": "ver_replan000001",
    }
    replan = await client.post("/internal/agent-runs", json=replan_payload, headers=AUTH)
    assert replan.status_code == 200, replan.text
    assert replan.json()["workflow_run_id"] != first.json()["workflow_run_id"]
    assert replan.json()["status"] == "SUCCESS"
    assert "duplicate" not in replan.json()
    after_replan = await platform.store.query("actions")
    assert len(after_replan) > len(first_actions)

    # ... but a redelivery of that replan is again a no-op.
    replay = await client.post("/internal/agent-runs", json=replan_payload, headers=AUTH)
    assert replay.json()["duplicate"] is True
    assert len(await platform.store.query("actions")) == len(after_replan)

    # A manual rollback of the first action is keyed on the action, not the run.
    action_id = first_actions[0]["action_id"]
    async with httpx.AsyncClient(transport=transport) as http_client:
        response = await http_client.post(
            f"{platform.settings.commerce_api_url}/internal/actions/rollback",
            json={"action_id": action_id, "requested_by": "merchant"},
            headers=AUTH,
        )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "SUCCESS"
    rollbacks = await platform.store.query("actions", [("tool", "==", "rollback_action")])
    assert any(row["parameters"]["action_id"] == action_id for row in rollbacks)


async def test_explicit_run_id_is_never_overridden(agent_app, platform: Platform) -> None:
    """Evals pin ``workflow_run_id`` from the case id; the engine must honor it."""
    engine: BoundedRunEngine = agent_app.state.engine
    summary = await engine.run(_trigger(), workflow_run_id="run_pinnedbyeval")
    assert summary["workflow_run_id"] == "run_pinnedbyeval"
    assert await platform.store.get("agent_runs", "run_pinnedbyeval") is not None
