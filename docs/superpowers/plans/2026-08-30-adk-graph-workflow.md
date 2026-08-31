# Native ADK Graph Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make a native Google ADK 2.7 graph-based `Workflow` the production orchestration path for every bounded Margvia agent run without changing deterministic business behavior.

**Architecture:** Keep delivery identity, traces, audit finalization, Cloud Tasks, Firestore, and Tool Gateway ownership outside ADK. Introduce typed bounded workflows whose named deterministic and recorded-LLM nodes pass Pydantic frames through `Event.output`; retain `StageInvoker` inside recorded stage adapters for exact repair and accounting.

**Tech Stack:** Python 3.13, google-adk 2.7.1, Pydantic v2, FastAPI, pytest, Firestore-compatible document ports, OpenTelemetry.

**Spec:** `docs/superpowers/specs/2026-08-30-adk-graph-workflow-design.md`

## Global Constraints

- `workflow_run_id` remains the business identity and outer ADK `session_id`.
- Policy, simulation, ranking, execution, idempotency, verification, and rollback remain deterministic code.
- Policy always precedes RiskAuditor; rejected plans never reach the auditor.
- Every model response is recorded; exactly one schema repair is allowed.
- A second invalid response yields `FAILED_SCHEMA` and zero tools.
- Deferred verification and replans remain separate bounded runs and traces.
- No prompt, response, or reasoning body is persisted outside local full-content capture.
- Local and GCP modes execute the same workflow; only adapters and model backend change.
- No ADK automatic retry is attached to model or mutation nodes.
- Workflow graph concurrency remains `1` for the first implementation.

---

### Task 1: Workflow configuration, typed frames, and graph contract

**Files:**
- Create: `services/agent_runtime/margvia_agents/workflows/__init__.py`
- Create: `services/agent_runtime/margvia_agents/workflows/models.py`
- Create: `services/agent_runtime/margvia_agents/workflows/decision.py`
- Modify: `packages/platform/margvia_platform/settings.py`
- Modify: `.env.example`
- Test: `services/agent_runtime/tests/test_workflow_graph.py`
- Test: `packages/platform/tests/test_settings.py`

**Interfaces:**
- Produces: `AgentOrchestrator = Literal["legacy", "workflow"]` setting.
- Produces: `DecisionFrame`, `RunContextSnapshot`, `WorkflowOutcome` Pydantic models.
- Produces: `dump_run_context(ctx: RunContext) -> RunContextSnapshot` and `load_run_context_snapshot(snapshot: RunContextSnapshot) -> RunContext`.
- Produces: `build_decision_workflow(nodes: DecisionNodes) -> Workflow`.

- [ ] **Step 1: Write failing settings and serialization tests**

```python
def test_orchestrator_defaults_to_legacy(monkeypatch):
    monkeypatch.delenv("MARGVIA_AGENT_ORCHESTRATOR", raising=False)
    assert Settings(_env_file=None).agent_orchestrator == "legacy"


def test_run_context_snapshot_round_trip(run_context):
    snapshot = dump_run_context(run_context)
    restored = load_run_context_snapshot(snapshot)
    assert restored.goal == run_context.goal
    assert restored.locked_entity_ids == run_context.locked_entity_ids
    assert restored.remaining_budget == run_context.remaining_budget
```

- [ ] **Step 2: Run the narrow tests and confirm they fail**

Run: `uv run pytest packages/platform/tests/test_settings.py services/agent_runtime/tests/test_workflow_graph.py -q`

Expected: failure because the setting, frame models, and graph builder do not exist.

- [ ] **Step 3: Implement setting and typed frame conversion**

```python
class RunContextSnapshot(BaseModel):
    payload: dict[str, Any]


class DecisionFrame(BaseModel):
    workflow_run_id: str
    trigger: dict[str, Any]
    run_context: RunContextSnapshot | None = None
    diagnosis: dict[str, Any] | None = None
    candidate_plans: list[dict[str, Any]] = Field(default_factory=list)
    simulations_by_plan: dict[str, dict[str, Any]] = Field(default_factory=dict)
    policies_by_plan: dict[str, dict[str, Any]] = Field(default_factory=dict)
    risk_audit: dict[str, Any] | None = None
    audit_blocked_plan_ids: list[str] = Field(default_factory=list)
    ranking: dict[str, Any] | None = None
    selected_plan_id: str | None = None
    execution: dict[str, Any] | None = None
    verification: dict[str, Any] | None = None
    terminal_status: str | None = None
    failure_detail: str | None = None
```

Use `pydantic.TypeAdapter(RunContext)` in JSON mode for the snapshot round trip.

- [ ] **Step 4: Add a graph-construction test**

Assert the installed ADK graph contains one terminal node, routing-map edges, and the exact logical node names from the design. Assert `max_concurrency == 1`.

- [ ] **Step 5: Implement the graph skeleton with routing maps**

Create `DecisionNodes` as a frozen dataclass containing every named `FunctionNode`. Build the graph with mappings such as:

```python
(nodes.planning_gate, {
    "suppressed": nodes.mark_no_action,
    "plan": nodes.commerce_director,
})
```

Every branch must converge on `FinalizeDecision`.

- [ ] **Step 6: Run tests and commit**

Run: `uv run pytest packages/platform/tests/test_settings.py services/agent_runtime/tests/test_workflow_graph.py -q`

Commit: `feat(agent-runtime): define native ADK workflow contracts`

---

### Task 2: Recorded stage adapters and outer workflow runtime

**Files:**
- Create: `services/agent_runtime/margvia_agents/workflows/stages.py`
- Create: `services/agent_runtime/margvia_agents/workflows/runtime.py`
- Modify: `services/agent_runtime/margvia_agents/graph.py`
- Modify: `services/agent_runtime/margvia_agents/recorder.py`
- Test: `services/agent_runtime/tests/test_workflow_stage_adapter.py`
- Test: `services/agent_runtime/tests/test_model_error_call.py`

**Interfaces:**
- Produces: `RecordedStageAdapter.invoke(spec, context, recorder, session_id) -> BaseModel`.
- Produces: `DecisionWorkflowRuntime.execute(trigger, recorder, loaded) -> WorkflowOutcome`.
- Produces: `RunRecorder.start_or_resume() -> None`.

- [ ] **Step 1: Write failing adapter tests**

Cover clean output, first-invalid/repair-success, double-invalid, provider error with usage, and one-record-per-response accounting.

```python
async def test_recorded_stage_adapter_repairs_once(platform, invalid_once_model):
    recorder = make_recorder(platform, run_id="run_workflow_repair")
    output = await adapter.invoke(action_planner.spec(), context, recorder, recorder.workflow_run_id)
    assert isinstance(output, CandidatePlanSet)
    assert recorder.summary.schema_repair_count == 1
    assert recorder.summary.model_call_count == 2
```

- [ ] **Step 2: Run tests and confirm failure**

Run: `uv run pytest services/agent_runtime/tests/test_workflow_stage_adapter.py services/agent_runtime/tests/test_model_error_call.py -q`

- [ ] **Step 3: Implement the recorded adapter without ADK RetryConfig**

The adapter reuses `StageSpec`, `StageInvoker`, context/repair headers, output bounds, post-validation, and `RunRecorder.record_model_call`. It must not catch and downgrade `SchemaViolationError` or `StageError`.

- [ ] **Step 4: Implement outer App/Runner execution**

Use:

```python
app = App(
    name="margvia_decision_workflow",
    root_agent=workflow,
    resumability_config=ResumabilityConfig(is_resumable=True),
)
runner = Runner(app=app, session_service=workflow_session_service)
```

Capture the root workflow invocation id from streamed events and set `recorder.summary.adk_invocation_id`. Return only the terminal `WorkflowOutcome`.

- [ ] **Step 5: Make recorder resume-aware**

On an existing `RUNNING` or retryable run, hydrate the existing summary and reconcile persisted model calls before continuing. A decided completed run remains suppressed before this method is called.

- [ ] **Step 6: Run tests and commit**

Run: `uv run pytest services/agent_runtime/tests/test_workflow_stage_adapter.py services/agent_runtime/tests/test_model_error_call.py services/agent_runtime/tests/test_run_happy_path.py -q`

Commit: `feat(agent-runtime): add recorded ADK workflow runtime`

---

### Task 3: Side-effect-free decision nodes through selection

**Files:**
- Modify: `services/agent_runtime/margvia_agents/workflows/decision.py`
- Modify: `services/agent_runtime/margvia_agents/runner.py`
- Test: `services/agent_runtime/tests/test_workflow_decision.py`
- Test: `services/agent_runtime/tests/test_no_action_and_policy.py`
- Test: `services/agent_runtime/tests/test_entity_memory.py`

**Interfaces:**
- Consumes: `DecisionFrame`, `RecordedStageAdapter`, existing context builders and deterministic helpers.
- Produces: nodes `LoadContext`, `PlanningGate`, `CommerceDirector`, `ActionPlanner`, `MaterializeCandidates`, `DeterministicSimulation`, `PolicyGate`, `PassingRouter`, `RiskAuditor`, `OutcomeMemory`, `PlanSelector`.

- [ ] **Step 1: Add failing topology and parity tests**

Run the legacy and workflow paths against isolated in-memory platforms with the same fake model and trigger. Compare diagnosis schema, candidate plan payloads, simulation results, policy results, audit flags, ranking, and selected plan id before effects.

- [ ] **Step 2: Confirm failures**

Run: `uv run pytest services/agent_runtime/tests/test_workflow_decision.py -q`

- [ ] **Step 3: Implement context, model, and candidate nodes**

`LoadContext` performs the existing projection and incident entry transition exactly once. Director and Planner use the existing context builders and `RecordedStageAdapter`. Materialization calls `_materialize_candidates` with `identity_seed=workflow_run_id`.

- [ ] **Step 4: Implement simulation, policy, audit, memory, and selection nodes**

Preserve the shared business seed, store-current prices, strict incident SKU set, passing-only auditor input, deterministic harmful-outcome guard, and ranking exclusions.

- [ ] **Step 5: Run parity and safety tests**

Run: `uv run pytest services/agent_runtime/tests/test_workflow_decision.py services/agent_runtime/tests/test_no_action_and_policy.py services/agent_runtime/tests/test_entity_memory.py services/agent_runtime/tests/test_replan_context.py -q`

- [ ] **Step 6: Commit**

Commit: `feat(agent-runtime): orchestrate decisions with ADK graph nodes`

---

### Task 4: Persistence, execution, scheduling, and coordinator cutover

**Files:**
- Modify: `services/agent_runtime/margvia_agents/workflows/decision.py`
- Modify: `services/agent_runtime/margvia_agents/runner.py`
- Modify: `services/agent_runtime/margvia_agents/app.py`
- Modify: `infra/terraform/run.tf`
- Test: `services/agent_runtime/tests/test_workflow_decision.py`
- Test: `services/agent_runtime/tests/test_redelivery_idempotency.py`
- Test: `tests/integration/test_pipeline.py`

**Interfaces:**
- Produces: nodes `PersistPlans`, `SelectionRouter`, `MarkNoAction`, `ActionExecutor`, `ExecutionRouter`, `MarkFailedExecution`, `ScheduleVerification`, `FinalizeDecision`.
- Produces: `BoundedRunEngine.run` switch between `legacy` and `workflow` using the same public return schema.

- [ ] **Step 1: Add failing effect and terminal-route tests**

Cover selected success, no action, policy blocked, failed execution, schema failure before effects, and exactly one scheduled verification.

- [ ] **Step 2: Implement persistence and outcome routers**

Call existing `_persist_plans` and preserve the deterministic distinction between `NO_ACTION` and `POLICY_BLOCKED`, including intervention requests.

- [ ] **Step 3: Implement execution and scheduling nodes**

Call existing `_execute_plan` and `_schedule_verification`; record tool counts and incident transitions exactly as legacy does. Do not configure workflow retries.

- [ ] **Step 4: Cut over through the runtime seam**

Keep `_run_decision_stages` as the legacy implementation. When `agent_orchestrator == "workflow"`, call `DecisionWorkflowRuntime.execute`. Keep run identity, duplicate suppression, trace, recorder finalization, and Morning Brief `finally` outside the workflow.

- [ ] **Step 5: Set submission infrastructure explicitly to workflow**

Add `MARGVIA_AGENT_ORCHESTRATOR = "workflow"` to the Cloud Run environment map without branching business logic on GCP mode.

- [ ] **Step 6: Run targeted integration and idempotency tests**

Run: `uv run pytest services/agent_runtime/tests/test_workflow_decision.py services/agent_runtime/tests/test_schema_repair.py services/agent_runtime/tests/test_redelivery_idempotency.py tests/integration/test_pipeline.py tests/integration/test_traceability.py -q`

- [ ] **Step 7: Commit**

Commit: `feat(agent-runtime): cut bounded runs over to native workflow`

---

### Task 5: DirectedActionWorkflow

**Files:**
- Create: `services/agent_runtime/margvia_agents/workflows/directed.py`
- Modify: `services/agent_runtime/margvia_agents/runner.py`
- Modify: `services/agent_runtime/margvia_agents/interventions.py`
- Test: `services/agent_runtime/tests/test_directed_intervention_run.py`
- Test: `services/agent_runtime/tests/test_intervention_dispatcher.py`

**Interfaces:**
- Produces: `build_directed_workflow(engine, trigger, directive, recorder) -> Workflow`.
- Produces: `DirectedWorkflowRuntime.execute(...) -> WorkflowOutcome`.

- [ ] **Step 1: Add failing graph and behavior tests**

Assert the directed graph omits Director/Planner but visits LoadContext, Simulation, Policy, RiskAuditor, OutcomeMemory, persistence, execution, and scheduling. Assert a merchant-selected unsafe price action remains blocked.

- [ ] **Step 2: Implement the graph by reusing decision node operations**

Merchant selection overrides positive-score selection only. It cannot override policy or auditor blocks.

- [ ] **Step 3: Route `run_directed` through the seam and preserve legacy fallback**

Do not change instruction leases, status transitions, or `operation_workflow_run_id` selection.

- [ ] **Step 4: Run tests and commit**

Run: `uv run pytest services/agent_runtime/tests/test_directed_intervention_run.py services/agent_runtime/tests/test_intervention_dispatcher.py tests/e2e/test_merchant_intervention.py -q`

Commit: `feat(agent-runtime): add directed ADK action workflow`

---

### Task 6: VerificationWorkflow and bounded replan routing

**Files:**
- Create: `services/agent_runtime/margvia_agents/workflows/verification.py`
- Modify: `services/agent_runtime/margvia_agents/verifier.py`
- Modify: `services/agent_runtime/margvia_agents/app.py`
- Test: `services/agent_runtime/tests/test_verifier.py`
- Test: `services/agent_runtime/tests/test_post_rollback_attribution.py`
- Test: `tests/integration/test_verification.py`

**Interfaces:**
- Produces: `VerificationFrame` and `build_verification_workflow(engine) -> Workflow`.
- Produces routes for normal verification and model-free post-rollback attribution.

- [ ] **Step 1: Add failing topology and outcome-matrix tests**

Assert normal verification visits metric read, deterministic outcome, summary, persistence, and next-decision nodes. Assert post-rollback route contains no model node and no next-decision node.

- [ ] **Step 2: Implement normal verification nodes**

Reuse `read_metric`, `decide_outcome`, `_summarize`, persisted seed, goal-version stamping, and existing `_apply_next_decision` semantics.

- [ ] **Step 3: Implement post-rollback route**

Reuse attribution logic and enforce no outcome, rollback, replan, or incident transition.

- [ ] **Step 4: Keep replans as detached DecisionWorkflow invocations**

Preserve OpenTelemetry context detachment and the incident-wide cap of two.

- [ ] **Step 5: Run tests and commit**

Run: `uv run pytest services/agent_runtime/tests/test_verifier.py services/agent_runtime/tests/test_post_rollback_attribution.py services/agent_runtime/tests/test_verification_window.py tests/integration/test_verification.py -q`

Commit: `feat(agent-runtime): route verification through ADK workflow`

---

### Task 7: Compilation and Morning Brief workflows

**Files:**
- Create: `services/agent_runtime/margvia_agents/workflows/compilation.py`
- Create: `services/agent_runtime/margvia_agents/workflows/morning_brief.py`
- Modify: `services/agent_runtime/margvia_agents/runner.py`
- Modify: `services/agent_runtime/margvia_agents/interventions.py`
- Test: `services/agent_runtime/tests/test_compile.py`
- Test: `services/agent_runtime/tests/test_morning_brief.py`
- Test: `services/agent_runtime/tests/test_intervention_endpoints.py`

**Interfaces:**
- Produces one-stage native workflow wrappers for ObjectiveCompiler, IncidentDirectiveCompiler, and MorningBriefWriter.

- [ ] **Step 1: Add failing single-stage workflow tests**

Assert each path emits a native workflow invocation, preserves the logical stage and call count, and retains current post-validation behavior.

- [ ] **Step 2: Implement compilation workflow wrappers**

Keep goal persistence/business-clock processing and directive validation/dispatch outside the model node.

- [ ] **Step 3: Implement Morning Brief workflow and keep outer finally**

Preserve create-only daily identity, trigger-derived business date, mention subset validation, and failure isolation.

- [ ] **Step 4: Run tests and commit**

Run: `uv run pytest services/agent_runtime/tests/test_compile.py services/agent_runtime/tests/test_morning_brief.py services/agent_runtime/tests/test_intervention_endpoints.py services/agent_runtime/tests/test_intervention_dispatcher.py tests/integration/test_daily_review_route.py -q`

Commit: `feat(agent-runtime): wrap auxiliary stages in ADK workflows`

---

### Task 8: Production eval path, documentation, and full gates

**Files:**
- Modify: `evals/runner.py`
- Modify: `evals/README.md`
- Modify: `Margvia_PRD_v4.0.md`
- Modify: `docs/architecture.md`
- Modify: `docs/reference.md`
- Modify: `docs/prd-index.md`
- Modify: `docs/gcp-connection.md`
- Modify: `README.md`
- Modify: `CLAUDE.md`
- Test: `tests/test_evals_runner.py`
- Test: `tests/test_registry_sync.py`

**Interfaces:**
- Evals execute production workflow entry points instead of duplicating stage choreography.
- Documentation names the architecture `ADK 2 graph-based bounded workflows` and states exact session/resume limits.

- [ ] **Step 1: Add failing eval-entry test**

Assert the eval runner resolves and invokes the production workflow runtime for diagnosis/planning/tool-trajectory cases while continuing to use isolated stores and no live commerce effects.

- [ ] **Step 2: Refactor eval runner and run fake evals**

Run: `uv run python evals/runner.py`

Expected: every suite green; policy remains model-free.

- [ ] **Step 3: Update active documentation and diagrams**

Document the root Workflow, named nodes, recorded stage adapter, root vs model invocation ids, bounded verification/replan traces, in-memory session limitation, and Firestore recovery authority. Do not rewrite archived PRDs or historical plans.

- [ ] **Step 4: Run registry and focused graph gates**

Run: `uv run pytest tests/test_registry_sync.py tests/test_evals_runner.py services/agent_runtime/tests -q`

- [ ] **Step 5: Run full Definition of Done**

Run with Shopify disabled only for the process if the copied local `.env` lacks its optional location id:

```powershell
$env:MARGVIA_SHOPIFY_ENABLED='false'
uv run python scripts/check.py
```

Then run:

```powershell
terraform -chdir=infra/terraform fmt -check
terraform -chdir=infra/terraform validate
```

Build `infra/deploy/Dockerfile.agent_runtime` when Docker is available. If Docker or GCP credentials are unavailable, report those gates as not run rather than passing.

- [ ] **Step 6: Final commit**

Commit: `docs(agents): document native ADK workflow architecture`
