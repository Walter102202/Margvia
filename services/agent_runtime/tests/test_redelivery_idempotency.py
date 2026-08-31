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
from margvia_agents.recorder import RunRecorder
from margvia_agents.runner import (
    BoundedRunEngine,
    TriggerPayload,
    derive_verification_id,
    derive_workflow_run_id,
    persisted_tool_call_count,
    verification_task_name,
)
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


def test_verification_and_task_identity_are_stable_per_run_plan_attempt() -> None:
    verification_id = derive_verification_id("run_retry000001", "plan_retry00001")

    assert verification_id == derive_verification_id(
        "run_retry000001", "plan_retry00001"
    )
    assert verification_task_name(verification_id, 0) == verification_task_name(
        verification_id, 0
    )
    assert verification_task_name(verification_id, 1) != verification_task_name(
        verification_id, 0
    )
    assert ":" not in verification_task_name("ver_x:post_rollback", 0)


def test_idempotent_gateway_replay_does_not_increment_tool_count() -> None:
    execution = {
        "step_results": [
            {"status": "SKIPPED_IDEMPOTENT"},
            {"status": "SUCCESS"},
        ],
        "compensation_results": [{"status": "FAILED"}],
    }

    assert persisted_tool_call_count(execution) == 2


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
    engine._settings.agent_orchestrator = "workflow"
    original = engine._run_stages
    original_invoke = engine.stage_invoker.invoke
    calls: list[int] = []
    failed_planner_once = False

    async def flaky(trigger, recorder):
        calls.append(1)
        return await original(trigger, recorder)

    async def fail_after_one_billed_call(spec, *args, **kwargs):
        nonlocal failed_planner_once
        if spec.name == "ActionPlanner" and not failed_planner_once:
            failed_planner_once = True
            raise RuntimeError("firestore unavailable")
        return await original_invoke(spec, *args, **kwargs)

    monkeypatch.setattr(engine, "_run_stages", flaky)
    monkeypatch.setattr(engine.stage_invoker, "invoke", fail_after_one_billed_call)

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
    model_calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", retry.json()["workflow_run_id"])]
    )
    assert retry.json()["model_call_count"] == len(model_calls) == 4
    for key in retry.json()["token_totals"]:
        assert retry.json()["token_totals"][key] == sum(
            (call.get("usage") or {}).get(key, 0) for call in model_calls
        )
    assert retry.json()["retry_count"] >= 1

    # ... and once decided, the next redelivery is a no-op.
    replay = await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)
    assert replay.json()["duplicate"] is True
    assert len(calls) == 2


async def test_retry_after_scheduling_reuses_one_verification_task(
    client: httpx.AsyncClient, platform: Platform, agent_app, monkeypatch
) -> None:
    """A crash after scheduling must not mint a second verification on retry."""
    engine: BoundedRunEngine = agent_app.state.engine
    engine._settings.agent_orchestrator = "workflow"
    original = engine._run_stages
    crashed = False

    async def crash_after_scheduling(trigger, recorder):
        nonlocal crashed
        status = await original(trigger, recorder)
        if not crashed:
            crashed = True
            raise RuntimeError("lost final summary write")
        return status

    monkeypatch.setattr(engine, "_run_stages", crash_after_scheduling)

    with pytest.raises(RuntimeError, match="lost final summary write"):
        await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)
    first_verifications = await platform.store.query("verifications")
    assert len(first_verifications) == 1
    first_id = first_verifications[0]["verification_run_id"]
    assert len(platform.tasks.tasks) == 1
    first_run_id = derive_workflow_run_id(_trigger(), replan_count=0)
    assert first_run_id is not None
    first_run = await platform.store.get("agent_runs", first_run_id)
    assert first_run is not None
    first_model_calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", first_run["workflow_run_id"])]
    )
    first_actions = await platform.store.query(
        "actions", [("workflow_run_id", "==", first_run["workflow_run_id"])]
    )
    first_incident = await platform.store.get("incidents", INCIDENT_ID)
    assert first_incident is not None
    first_notifications = list(first_incident.get("notifications") or [])

    # Model a fresh Cloud Run process: ADK's in-memory session/checkpoints are gone,
    # while Firestore, Cloud Tasks and the stable business run id survive.
    from margvia_agents.workflows.runtime import DecisionWorkflowRuntime

    engine.workflow_runtime = DecisionWorkflowRuntime(engine)

    retry = await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)

    assert retry.status_code == 200, retry.text
    assert retry.json()["status"] == "SUCCESS"
    verifications = await platform.store.query("verifications")
    assert [row["verification_run_id"] for row in verifications] == [first_id]
    assert len(platform.tasks.tasks) == 1
    actions = await platform.store.query(
        "actions", [("workflow_run_id", "==", retry.json()["workflow_run_id"])]
    )
    assert retry.json()["tool_call_count"] == len(actions) == 1
    assert actions == first_actions
    model_calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", retry.json()["workflow_run_id"])]
    )
    assert model_calls == first_model_calls
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident is not None
    assert incident["status"] == "MONITORING"
    assert incident.get("notifications") == first_notifications


async def test_fresh_retry_resumes_successful_execution_before_verification(
    client: httpx.AsyncClient, platform: Platform, agent_app, monkeypatch
) -> None:
    """A committed action must resume at verification, without another plan."""
    engine: BoundedRunEngine = agent_app.state.engine
    engine._settings.agent_orchestrator = "workflow"
    original_schedule = engine._schedule_verification
    crashed = False

    async def crash_before_verification(*args, **kwargs):
        nonlocal crashed
        if not crashed:
            crashed = True
            raise RuntimeError("process died before verification scheduling")
        return await original_schedule(*args, **kwargs)

    monkeypatch.setattr(engine, "_schedule_verification", crash_before_verification)

    with pytest.raises(RuntimeError, match="before verification scheduling"):
        await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)

    run_id = derive_workflow_run_id(_trigger(), replan_count=0)
    assert run_id is not None
    selected = await platform.store.query(
        "plans", [("workflow_run_id", "==", run_id), ("selected", "==", True)]
    )
    assert len(selected) == 1
    assert selected[0]["execution"]["status"] == "SUCCESS"
    first_calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", run_id)]
    )
    first_actions = await platform.store.query(
        "actions", [("workflow_run_id", "==", run_id)]
    )
    assert first_calls and first_actions
    assert await platform.store.query(
        "verifications", [("workflow_run_id", "==", run_id)]
    ) == []

    from margvia_agents.workflows.runtime import DecisionWorkflowRuntime

    engine.workflow_runtime = DecisionWorkflowRuntime(engine)
    retry = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )

    assert retry.status_code == 200, retry.text
    assert retry.json()["status"] == "SUCCESS"
    assert await platform.store.query(
        "model_calls", [("workflow_run_id", "==", run_id)]
    ) == first_calls
    assert await platform.store.query(
        "actions", [("workflow_run_id", "==", run_id)]
    ) == first_actions
    assert len(await platform.store.query("verifications")) == 1
    assert len(platform.tasks.tasks) == 1


async def test_fresh_retry_finalizes_persisted_failed_execution_without_replaying(
    client: httpx.AsyncClient, platform: Platform, agent_app, monkeypatch
) -> None:
    """A persisted failed execution is terminal work, not a new planning input."""
    from margvia_agents.workflows.decision import DecisionExecution

    engine: BoundedRunEngine = agent_app.state.engine
    engine._settings.agent_orchestrator = "workflow"
    await platform.store.patch("products", "p_soap", {"active": False})
    original_terminal = DecisionExecution.mark_failed_execution
    crashed = False

    async def crash_before_failed_terminal(self, node_input):
        nonlocal crashed
        if not crashed:
            crashed = True
            raise RuntimeError("process died before failed terminal node")
        return await original_terminal(self, node_input)

    monkeypatch.setattr(
        DecisionExecution, "mark_failed_execution", crash_before_failed_terminal
    )

    with pytest.raises(RuntimeError, match="before failed terminal node"):
        await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)

    run_id = derive_workflow_run_id(_trigger(), replan_count=0)
    assert run_id is not None
    selected = await platform.store.query(
        "plans", [("workflow_run_id", "==", run_id), ("selected", "==", True)]
    )
    assert len(selected) == 1
    assert selected[0]["execution"]["status"].startswith("FAILED")
    first_calls = await platform.store.query(
        "model_calls", [("workflow_run_id", "==", run_id)]
    )
    first_actions = await platform.store.query(
        "actions", [("workflow_run_id", "==", run_id)]
    )
    assert first_calls and first_actions

    from margvia_agents.workflows.runtime import DecisionWorkflowRuntime

    engine.workflow_runtime = DecisionWorkflowRuntime(engine)
    retry = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )

    assert retry.status_code == 200, retry.text
    assert retry.json()["status"] == "FAILED_EXECUTION"
    assert await platform.store.query(
        "model_calls", [("workflow_run_id", "==", run_id)]
    ) == first_calls
    assert await platform.store.query(
        "actions", [("workflow_run_id", "==", run_id)]
    ) == first_actions
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident is not None
    assert incident["status"] == "FAILED"


async def test_fresh_retry_announces_once_after_task_persisted_before_notice(
    client: httpx.AsyncClient, platform: Platform, agent_app, monkeypatch
) -> None:
    """A task id alone is not a completed decision until its notice is audited."""
    engine: BoundedRunEngine = agent_app.state.engine
    engine._settings.agent_orchestrator = "workflow"
    original_announce = engine._announce_action
    crashed = False

    async def crash_before_announce(*args, **kwargs):
        nonlocal crashed
        if not crashed:
            crashed = True
            raise RuntimeError("process died before action notice")
        return await original_announce(*args, **kwargs)

    monkeypatch.setattr(engine, "_announce_action", crash_before_announce)

    with pytest.raises(RuntimeError, match="before action notice"):
        await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)
    assert len(platform.tasks.tasks) == 1
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident is not None
    assert [
        item
        for item in incident.get("notifications") or []
        if item.get("kind") == "ACTION_EXECUTED"
    ] == []

    from margvia_agents.workflows.runtime import DecisionWorkflowRuntime

    engine.workflow_runtime = DecisionWorkflowRuntime(engine)
    retry = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )

    assert retry.status_code == 200, retry.text
    assert retry.json()["status"] == "SUCCESS"
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident is not None
    action_notices = [
        item
        for item in incident.get("notifications") or []
        if item.get("kind") == "ACTION_EXECUTED"
    ]
    assert len(action_notices) == 1
    assert len(platform.tasks.tasks) == 1


async def test_hard_crash_recovery_rebuilds_stages_and_outer_invocation_id(
    client: httpx.AsyncClient, platform: Platform, agent_app, monkeypatch
) -> None:
    """Lost final summary data must be reconstructed from durable workflow artifacts."""
    engine: BoundedRunEngine = agent_app.state.engine
    engine._settings.agent_orchestrator = "workflow"
    original_finalize = RunRecorder.finalize
    crashed = False
    first_invocation_id: str | None = None

    async def lose_first_finalize(self, status):
        nonlocal crashed, first_invocation_id
        if not crashed:
            crashed = True
            first_invocation_id = self.summary.adk_invocation_id
            raise RuntimeError("process died before final summary persisted")
        return await original_finalize(self, status)

    monkeypatch.setattr(RunRecorder, "finalize", lose_first_finalize)

    with pytest.raises(RuntimeError, match="before final summary persisted"):
        await client.post("/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH)
    assert first_invocation_id is not None

    run_id = derive_workflow_run_id(_trigger(), replan_count=0)
    assert run_id is not None
    stale = await platform.store.get("agent_runs", run_id)
    assert stale is not None
    assert stale["status"] == "RUNNING"
    assert stale.get("adk_invocation_id") == first_invocation_id

    from margvia_agents.workflows.runtime import DecisionWorkflowRuntime

    engine.workflow_runtime = DecisionWorkflowRuntime(engine)
    retry = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )

    assert retry.status_code == 200, retry.text
    assert (
        retry.json()["agents_visited"],
        retry.json()["adk_invocation_id"],
    ) == (
        [
            "LoadContext",
            "CommerceDirector",
            "ActionPlanner",
            "DeterministicSimulation",
            "PolicyGate",
            "RiskAuditor",
            "PlanSelector",
            "ActionExecutor",
            "ScheduleVerification",
        ],
        first_invocation_id,
    )


async def test_uninterrupted_execution_uses_the_persisted_verification_intent(
    client: httpx.AsyncClient, platform: Platform, agent_app, monkeypatch
) -> None:
    """Normal and recovered scheduling must consume the same pre-action intent."""
    engine: BoundedRunEngine = agent_app.state.engine
    engine._settings.agent_orchestrator = "workflow"
    original_prepare = engine._prepare_verification_intent
    prepared: list[dict] = []

    async def record_prepare(*args, **kwargs):
        intent = await original_prepare(*args, **kwargs)
        prepared.append(intent)
        return intent

    monkeypatch.setattr(engine, "_prepare_verification_intent", record_prepare)

    response = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )

    assert response.status_code == 200, response.text
    assert len(prepared) == 1
    plan = await platform.store.get("plans", response.json()["selected_plan_id"])
    verifications = await platform.store.query("verifications")
    assert plan is not None and len(verifications) == 1
    assert plan["verification_intent"] == prepared[0]
    assert verifications[0]["baseline_value"] == prepared[0]["baseline_value"]
    assert (
        verifications[0]["business_scheduled_for"]
        == prepared[0]["business_scheduled_for"]
    )


async def test_retry_recovers_a_notice_claimed_before_process_death(
    client: httpx.AsyncClient, platform: Platform, agent_app, monkeypatch
) -> None:
    """A crash after claiming the notice must not turn the audit into a permanent gap."""
    engine: BoundedRunEngine = agent_app.state.engine
    engine._settings.agent_orchestrator = "workflow"
    original_patch = platform.store.patch
    crashed = False

    async def crash_after_claim(collection, document_id, fields, **kwargs):
        nonlocal crashed
        version = await original_patch(collection, document_id, fields, **kwargs)
        notice_claim = fields.get("action_notice") if isinstance(fields, dict) else None
        claimed = fields.get("action_notice_attempted") is True or (
            isinstance(notice_claim, dict) and notice_claim.get("status") == "IN_PROGRESS"
        )
        if not crashed and collection == "verifications" and claimed:
            crashed = True
            raise RuntimeError("process died after action notice claim")
        return version

    monkeypatch.setattr(platform.store, "patch", crash_after_claim)

    with pytest.raises(RuntimeError, match="after action notice claim"):
        await client.post(
            "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
        )

    from margvia_agents.workflows.runtime import DecisionWorkflowRuntime

    engine.workflow_runtime = DecisionWorkflowRuntime(engine)
    retry = await client.post(
        "/internal/agent-runs", json=signal_trigger_payload(), headers=AUTH
    )

    assert retry.status_code == 200, retry.text
    incident = await platform.store.get("incidents", INCIDENT_ID)
    assert incident is not None
    assert [
        item
        for item in incident.get("notifications") or []
        if item.get("kind") == "ACTION_EXECUTED"
    ]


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
