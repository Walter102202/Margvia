# Native ADK Graph Workflow Design

**Date:** 2026-08-30

**Status:** Proposed for implementation

**Scope:** `services/agent_runtime` orchestration

**Decision:** Replace the in-process choreography inside each bounded Margvia run with a
native Google ADK 2.7 graph-based `Workflow`, while preserving the existing distributed
lifecycle, deterministic controls, audit records, and idempotency boundaries.

## 1. Context

Margvia already uses Google ADK for every model stage. `StageInvoker` builds an `LlmAgent`,
runs it through a real ADK `Runner`, validates its structured output, records usage and cost,
and performs the single allowed schema-repair turn. The business sequence around those
stages is currently controlled by `BoundedRunEngine` in ordinary Python.

This is operationally sound, but it understates the system's agent architecture. The
hackathon's Taskmaster track explicitly rewards an event-driven workflow with autonomous
routing. ADK 2.7 provides a graph workflow engine that can represent Margvia's actual
combination of model reasoning and deterministic business nodes without giving the model
authority over policy or execution.

The migration therefore changes the in-process orchestrator, not the product's business
logic or distributed topology.

## 2. Goals

1. Make a native ADK `Workflow` the real orchestration path for each bounded agent run.
2. Represent model and deterministic stages as named, typed nodes with explicit routes.
3. Preserve the principle **the LLM proposes; code controls**.
4. Preserve every current business artifact, status, causal identifier, and read-model
   contract.
5. Preserve exactly one explicit schema-repair turn and fail closed before tools.
6. Preserve per-response token, cost, latency, model, template, and ADK identity accounting.
7. Keep verification, replan, rollback, and merchant-directed actions bounded and auditable.
8. Introduce the native workflow behind a reversible runtime seam and prove behavioral
   parity before enabling it for the submission deployment.
9. Produce a graph and Cloud Trace shape that a judge can understand without reading the
   orchestration implementation.

## 3. Non-goals

- Do not turn the entire multi-day goal horizon into one long-lived ADK invocation.
- Do not move Pub/Sub delivery claims, Cloud Tasks scheduling, or Firestore business state
  into ADK session state.
- Do not expose policy, simulation, ranking, execution, rollback, or verification as tools
  the model may choose to skip or reorder.
- Do not change prompts, output schemas, model selection, simulation equations, policy
  rules, ranking weights, tool payloads, or verification outcomes as part of this migration.
- Do not introduce parallel candidate processing in the first implementation.
- Do not claim cross-process ADK checkpoint recovery while using
  `InMemorySessionService`.
- Do not remove the legacy orchestrator until the native path has passed local, Vertex, and
  deployed canary gates.

## 4. Constraints that remain authoritative

The following contracts are unchanged:

- `workflow_run_id` is derived from business delivery identity before entering ADK.
- The outer ADK `session_id` equals `workflow_run_id`.
- A raw commerce event can never invoke a model directly.
- Director and Planner have no commerce tools.
- Policy runs before RiskAuditor, and the auditor sees only policy-passing plans.
- The auditor and outcome-memory guard may remove a plan but cannot resurrect one.
- Candidate ordering, plan ids, simulation seed, ranking tie-breaks, and verification seed
  remain deterministic.
- Every model response, including a provider error or schema-invalid response, produces one
  `ModelCallSummary`.
- One invalid response causes one repair turn. A second invalid response causes
  `FAILED_SCHEMA` and zero operational tool calls.
- Every candidate plan is persisted, whether selected, rejected, or unselected.
- Commerce writes remain owned by `commerce_api` and the Tool Gateway.
- A replan is a new bounded run with a new trace and the incident's shared replan cap.
- A deferred verification is a new bounded run and trace linked by persisted causal ids.
- Morning Brief failure never changes a decision, action, verification, or run status.
- Telemetry remains best-effort; the business audit write remains mandatory.

## 5. Chosen ADK architecture

### 5.1 Why graph-based Workflow

The per-run topology is stable and has explicit conditional branches. ADK's graph-based
`Workflow` is therefore a better fit than the alternatives:

- `SequentialAgent` cannot express the branches and is deprecated in ADK 2.7.1.
- A dynamic workflow would hide a mostly static topology inside programmatic control flow.
- A custom root `BaseAgent` would recreate graph routing, replay, and event mechanics.
- Model-driven delegation would weaken deterministic control and is intentionally excluded.

### 5.2 Unit of execution

One current **bounded run** becomes one ADK graph execution. The distributed lifecycle
continues to be coordinated by persisted documents and cloud events:

```text
Pub/Sub or HTTP
    -> delivery claim and business run identity
    -> bounded ADK Workflow invocation
    -> persisted decision and scheduled verification
    -> Cloud Tasks callback
    -> separate bounded VerificationWorkflow invocation
    -> optional separate replan invocation
```

There is no ADK graph edge that waits for a multi-hour or multi-day observation window.

### 5.3 Outer coordinator boundary

`BoundedRunEngine` remains temporarily as a compatibility facade and is reduced to a thin
`RunCoordinator`. It owns only:

1. delivery-derived `workflow_run_id` and duplicate lookup;
2. log context and OpenTelemetry trace boundaries;
3. `RunRecorder` construction, start, resume, and finalization;
4. construction or selection of the native workflow runtime;
5. one outer ADK `Runner.run_async` call;
6. translation of workflow failures into existing run statuses;
7. the Daily Review Morning Brief `finally`;
8. dispatch of a replan as a new bounded invocation.

HTTP response schemas and endpoint behavior do not change.

### 5.4 ADK App and Runner

The native path uses the recommended `App` constructor:

```python
workflow_app = App(
    name="margvia_decision_workflow",
    root_agent=decision_workflow,
    resumability_config=ResumabilityConfig(is_resumable=True),
)
workflow_runner = Runner(
    app=workflow_app,
    session_service=workflow_session_service,
)
```

The outer workflow uses an application namespace distinct from the existing stage-runner
namespace (`margvia_agents`). Both may use the same business session id without mixing
events in the same `(app_name, user_id, session_id)` tuple.

`AgentRunSummary.adk_invocation_id` is populated with the root Workflow invocation id.
Individual `ModelCallSummary` records keep the invocation and event ids produced by the
stage-level ADK runner. The change in identity semantics is documented explicitly rather
than inferred from model calls.

## 6. Typed workflow data

### 6.1 DecisionFrame

Nodes pass a Pydantic `DecisionFrame` through `Event.output`. It is JSON-serializable and
contains no clients, adapters, recorders, or model instances.

Conceptual fields:

```text
DecisionFrame
  workflow_run_id
  trigger
  run_context_snapshot
  diagnosis
  candidate_plans
  simulations_by_plan
  policies_by_plan
  risk_audit
  audit_blocked_plan_ids
  ranking
  selected_plan_id
  execution
  verification
  terminal_status
  failure_detail
```

`RunContext` is currently a dataclass containing sets, `Decimal`, and domain models. A
`RunContextSnapshot` Pydantic model provides explicit dump/reconstruct helpers. `LoadContext`
creates it once. No downstream node reloads current store state opportunistically.

The model continues to receive only the existing purpose-built structured projections
(`director_context`, `planner_context`, and `auditor_context`), never the whole frame or raw
event history.

### 6.2 State discipline

- Business truth remains in Firestore/document-store records.
- Node-to-node payload travels through `Event.output`.
- ADK session state is limited to workflow mechanics and temporary metadata.
- No prompt or response body is added to persisted business records or span attributes.
- `MARGVIA_FULL_CONTENT_CAPTURE=false` remains enforced outside local mode.

## 7. DecisionWorkflow topology

The first production graph is:

```text
START
  -> LoadContext
  -> PlanningGate
       suppressed -> MarkNoAction ------------------------------+
       plan -> CommerceDirector -> ActionPlanner                |
               -> MaterializeCandidates                         |
               -> DeterministicSimulation                       |
               -> PolicyGate -> PassingRouter                   |
                    audit -> RiskAuditor -> OutcomeMemory --+   |
                    skip_audit -----------------------------+   |
                                                             v  |
                                                       PlanSelector
                                                             |
                                                       PersistPlans
                                                             |
                                                      SelectionRouter
                                             no_action /     \ execute
                                                      /       \
                                          MarkNoAction     ActionExecutor
                                                               |
                                                        ExecutionRouter
                                                   failed /     \ success
                                                         /       \
                                             MarkFailed     ScheduleVerification
                                                         \       /
                                                          \     /
                                                       FinalizeDecision
```

### 7.1 Node responsibilities

| Node | Type | Responsibility |
| --- | --- | --- |
| `LoadContext` | deterministic | Load one immutable decision context, project signal evidence, initialize incident/run fields. |
| `PlanningGate` | deterministic router | End a suppressed Daily Review after context load or route to planning. |
| `CommerceDirector` | recorded LLM stage | Produce `Diagnosis`; no tools. |
| `ActionPlanner` | recorded LLM stage | Produce two to four typed candidates including `NO_ACTION`. |
| `MaterializeCandidates` | deterministic | Mint stable plan ids and strict `CandidatePlan` objects. |
| `DeterministicSimulation` | deterministic | Simulate candidates sequentially with one business-identity seed. |
| `PolicyGate` | deterministic | Apply all hard constraints before qualitative audit. |
| `PassingRouter` | deterministic router | Invoke RiskAuditor only when at least one eligible plan remains. |
| `RiskAuditor` | recorded LLM stage | Review only surviving plans; may block, never restore. |
| `OutcomeMemory` | deterministic | Block repeated harmful calls and merge flags into audit. |
| `PlanSelector` | deterministic | Rank eligible non-blocked plans and select the positive winner or none. |
| `PersistPlans` | deterministic side effect | Persist every candidate with simulation, policy, audit, rank, and status. |
| `SelectionRouter` | deterministic router | Route to no-action outcome or execution. |
| `ActionExecutor` | deterministic side effect | Call the existing Commerce API Tool Gateway with existing idempotency keys. |
| `ExecutionRouter` | deterministic router | Route failed execution or verification scheduling. |
| `ScheduleVerification` | deterministic side effect | Capture baseline, persist verification, and enqueue Cloud Tasks/local task. |
| `MarkNoAction` | deterministic side effect | Preserve `NO_ACTION` vs `POLICY_BLOCKED` incident semantics and intervention request. |
| `MarkFailedExecution` | deterministic side effect | Preserve execution error and incident transitions. |
| `FinalizeDecision` | deterministic terminal | Emit one typed workflow outcome for the outer coordinator. |

### 7.2 ADK graph construction rules

- Routes use the ADK 2.7 routing-map form:

  ```python
  (planning_gate, {
      "suppressed": mark_no_action,
      "plan": commerce_director,
  })
  ```

- Three-element route tuples are not used; the installed parser treats tuple forms as
  chains and rejects the legacy-looking triple.
- Every path converges on one terminal node. ADK rejects multiple terminal outputs.
- `max_concurrency=1` preserves deterministic event and recorder ordering.
- Per-candidate simulation and policy loops remain sequential inside their nodes.
- No ADK `RetryConfig` is attached to a mutation node or recorded model stage.

## 8. Recorded LLM stage nodes

### 8.1 Initial implementation

Each logical model stage is represented in the outer graph as a named, typed FunctionNode
adapter called a `RecordedStageNode`. It delegates the model turn to the existing
`StageInvoker` and returns the validated Pydantic result in the updated frame.

```text
ADK Workflow node: CommerceDirector
    -> existing StageInvoker
        -> schema-constrained ADK LlmAgent
        -> ADK Runner events
        -> response recording
        -> contextual validation
        -> at most one error-fed repair
```

This keeps the current model boundary intact while making the ordering and routing native
to ADK Workflow.

### 8.2 Why direct LlmAgent graph nodes are deferred

ADK 2.7's direct workflow wrapper validates the complete model text against
`output_schema` before exposing a downstream node output. Margvia's current contract is
stronger and observability-aware:

- it can find the last top-level JSON object after reasoning text;
- it records a billed invalid response before validation fails;
- it feeds the exact validation error into one explicit repair prompt;
- it applies contextual `post_validate` rules that depend on the run input.

Replacing `StageInvoker` immediately would either lose these guarantees or require a new
custom ADK node that reimplements raw-response capture, event accounting, and retry limits.
That is a separate optimization, not required for the graph migration.

### 8.3 Stage contracts

`StageSpec`, prompt template ids, versions, hashes, temperature, output token bounds,
markers, context header, repair header, JSON extraction, and `post_validate` callbacks
remain authoritative.

Logical stage visit and model-call counts remain:

- normal planning with passing plans: 3 calls;
- triggered Daily Review: planning calls plus 1 Morning Brief call;
- suppressed Daily Review: 1 Morning Brief call;
- verification: 1 VerifierSummary call;
- objective compilation: 1 call;
- directive compilation: 1 call;
- post-rollback read: 0 calls;
- each schema repair adds exactly 1 recorded call.

## 9. Additional bounded workflows

### 9.1 DirectedActionWorkflow

Merchant direction bypasses Director and Planner, not safety controls:

```text
START -> LoadContext -> MaterializeDirectedPlan
      -> DeterministicSimulation -> PolicyGate
      -> PassingRouter -> RiskAuditor -> OutcomeMemory
      -> PlanSelectorOverride -> PersistPlans
      -> ActionExecutor -> ScheduleVerification -> FinalizeDirected
```

The selector override means a merchant-selected safe plan need not beat `NO_ACTION` on
score. Policy and auditor rejection remain terminal.

### 9.2 VerificationWorkflow

Verification remains a separate Cloud Tasks-triggered bounded workflow:

```text
START -> LoadVerificationContext -> VerificationKindRouter
  normal -> MetricRead -> DecideOutcome -> VerifierSummary
         -> PersistVerdict -> OutcomeRouter -> ApplyNextDecision -> Finalize
  post_rollback -> PostRollbackMetricRead -> AttributeHarm
                -> PersistAttribution -> Finalize
```

Outcome routes preserve:

- `SUCCESS`: resolve;
- `UNDERPERFORMING`: transition and invoke a new DecisionWorkflow replan;
- `HARMFUL`: rollback in reverse order, best-effort post-rollback read scheduling, then a
  new DecisionWorkflow replan within the cap;
- first `INCONCLUSIVE`: extend the same verification once;
- second `INCONCLUSIVE`: terminal inconclusive handling;
- `POLICY_BREACH`: rollback and fail critical.

A post-rollback read remains model-free and can never replan, roll back, or transition the
incident.

### 9.3 Compilation workflows

`GoalCompilationWorkflow` and `DirectiveCompilationWorkflow` are separate one-stage native
workflows. Goal persistence, merchant-edited-field preservation, instruction leases,
version validation, allowlists, entity validation, dispatch, and amendment confirmation
remain deterministic operations outside their model node.

### 9.4 MorningBriefWorkflow

The brief is a one-stage native workflow invoked by the outer coordinator's `finally` after
`LoadContext` succeeded on a Daily Review. It does not become a normal terminal edge of
DecisionWorkflow because that would weaken the guarantee that it runs despite a decision
failure and cannot alter the decision.

Its `(goal_id, business_date)` create-only identity and mention post-validation remain
unchanged.

## 10. Error and outcome semantics

| Failure | Required behavior |
| --- | --- |
| Missing active goal or required context | `FAILED_PRECONDITION`; no model or tools after failure. |
| Provider error with usage metadata | Persist failed `ModelCallSummary`; run `FAILED`; allow transport redelivery under same business run id. |
| First schema/context validation failure | Persist `SCHEMA_INVALID`; increment repair count; run one repair turn. |
| Second schema/context validation failure | Raise `SchemaViolationError`; finalize `FAILED_SCHEMA`; zero tools; preserve recoverable incident intervention behavior. |
| No plan selected | Preserve deterministic distinction between `NO_ACTION` and `POLICY_BLOCKED`. |
| Tool execution failure | Persist partial/compensation results; finalize `FAILED_EXECUTION`; preserve incident transitions. |
| Verification summary failure | Do not patch or apply the deterministic outcome; finalize verification run failure as today. |
| Morning Brief failure | Persist failed brief when possible; never change decision status or side effects. |
| Telemetry export failure | Log and continue; never change business behavior. |
| Mandatory audit finalization failure | Surface failure; do not falsely report a completed decision. |

All workflow exceptions cross one translation boundary in the outer coordinator. Nodes do
not invent new externally visible status vocabulary.

## 11. Retry, resume, and idempotency

### 11.1 ADK resumability

`ResumabilityConfig(is_resumable=True)` enables workflow node checkpoint events. Completed
nodes can be fast-forwarded when the same session is resumed. Function adapters use
`rerun_on_resume=True` so an incomplete node may be re-entered.

This is an at-least-once mechanism. Mutation nodes therefore retain deterministic ids and
must remain idempotent.

### 11.2 Cross-process recovery

`InMemorySessionService` is not durable. If Cloud Run restarts, the outer ADK session is
lost. Cross-process recovery continues through:

- Pub/Sub/Cloud Tasks redelivery;
- delivery leases;
- the same derived `workflow_run_id`;
- persisted plans, actions, verifications, and run summaries;
- Tool Gateway idempotency keys;
- optimistic resource versions.

The implementation and submission must not claim durable ADK session recovery until a
persistent session service is deliberately added and tested.

### 11.3 Resume-aware recorder

`RunRecorder` must not reset aggregates when an unfinished or retryable run is resumed.
`start_or_resume()` loads an existing `RUNNING`/retryable summary and reconciles persisted
model calls before continuing. A resumed run's final totals must equal the full set of
persisted calls, including those made before interruption.

Completed decided runs are still returned by duplicate suppression before ADK executes.

## 12. Observability

The native workflow must make the architecture visible without changing the audit source
of truth.

Required evidence:

- one root ADK Workflow invocation per bounded run;
- named node paths for model and deterministic stages;
- existing custom spans for context, simulation, policy, selection, execution, and
  scheduling nested under the bounded-run trace;
- per-model-call ADK event/invocation ids, usage, latency, and cost;
- a new trace for deferred verification and each replan;
- causal links through persisted ids, not one artificially long trace;
- no prompts, responses, or chain-of-thought in Firestore records or span attributes.

The Console continues to read Firestore-derived run summaries and trace links. It does not
depend on a synchronous Cloud Trace query.

## 13. Runtime selection and rollback

Add a configuration seam:

```text
MARGVIA_AGENT_ORCHESTRATOR=legacy | workflow
```

Rollout behavior:

1. `legacy` remains the initial local default while characterization tests are added.
2. `workflow` runs the native ADK graph and becomes the explicit submission/GCP value.
3. After local parity, `workflow` becomes the default.
4. The legacy path remains available through canary and demo recording.
5. It is removed only in a later cleanup after the submission path is stable.

The two orchestrators are never executed against the same real store for the same trigger.
Shadow comparison is permitted only with the deterministic fake model, isolated stores,
and a disabled/sink executor.

Rollback is a configuration flip or prior immutable Cloud Run revision, never an
infrastructure teardown. A revision change must allow live delivery leases to finish or
expire before switching the orchestrator.

## 14. Migration slices

### Slice 0: Characterization and seam

- Introduce the orchestrator setting and runtime interface.
- Capture exact current sequences, model calls, artifacts, and statuses.
- Add graph-construction tests against installed ADK 2.7.1.

### Slice 1: Side-effect-free DecisionWorkflow

- Implement through `PlanSelector` using an isolated store and sink executor.
- Compare legacy and workflow outputs with FakeGemini.
- Make eval paths invoke the production workflow rather than duplicate orchestration.

### Slice 2: Persistence, execution, and scheduling

- Add `PersistPlans`, `ActionExecutor`, terminal routers, and `ScheduleVerification`.
- Prove failure and idempotent redelivery paths before enabling by default.

### Slice 3: DirectedActionWorkflow

- Reuse simulation, policy, audit, memory, execution, and verification nodes.
- Preserve merchant-selection override and policy authority.

### Slice 4: VerificationWorkflow

- Move deterministic metric/outcome routing into its separate native workflow.
- Keep replans as new invocations and post-rollback reads model-free.

### Slice 5: Compilers and Morning Brief

- Move the remaining single-stage paths after decision and verification parity.
- Preserve the Morning Brief outer-finalizer contract.

### Slice 6: Vertex and deployed canary

- Run the same graph on FakeGemini and Gemini 3.7 Flash through Vertex AI.
- Deploy an immutable image tag to one synthetic store.
- Complete a reactive scenario and `weekly_autopilot` with Cloud Trace evidence.

## 15. Verification strategy

### 15.1 Topology gates

- Construct the graph using routing maps and assert expected node/edge names.
- Assert one terminal output node.
- Assert exact visit order on happy path.
- Assert RiskAuditor is absent when no plan passes policy.
- Assert suppressed Daily Review visits only `LoadContext` in DecisionWorkflow and then the
  outer Morning Brief workflow.
- Assert no executor or scheduler node follows any schema failure.

### 15.2 Safety and accounting gates

- Director, Planner, and Auditor each get first-invalid/repair-success and double-invalid
  cases.
- Every ADK model response maps to exactly one `ModelCallSummary`.
- Failed billable calls are included in run totals.
- Run totals equal persisted call totals exactly, including resume.
- No prompt, response, or reasoning text appears in persisted artifacts or spans.
- Summary finalization occurs on all terminal and exceptional paths.

### 15.3 Delivery gates

- Same Pub/Sub `messageId` redelivery.
- New transport message id for the same business trigger.
- Envelope without message id.
- Concurrent duplicate while a delivery lease is live.
- Failed delivery retry under the same run id.
- Stable plan ids and Tool Gateway idempotency keys across retries.

### 15.4 Lifecycle gates

- Directed action remains subject to policy and audit.
- All verification outcomes preserve incident transitions.
- Replan cap remains two across autonomous and merchant-triggered replans.
- Harmful rollback restores before-state, schedules exactly one post-rollback read, and
  replans differently when allowed.
- Morning Brief failure leaves decision and tools unchanged.

### 15.5 Full local and deployment gates

- Focused workflow/agent-runtime tests.
- Existing integration, traceability, intervention, verifier, and scenario suites.
- Fake eval report remains fully green.
- `uv run python scripts/check.py`.
- Terraform format/validate and agent-runtime image build.
- Vertex evals meet the documented live-model threshold.
- Cloud Run canary proves Pub/Sub, Cloud Tasks, Scheduler, Firestore, Vertex, and Cloud
  Trace on the native workflow path.

## 16. Primary file impact

New modules:

```text
services/agent_runtime/margvia_agents/workflows/
  __init__.py
  runtime.py
  models.py
  stages.py
  decision.py
  directed.py
  verification.py
  compilation.py
  morning_brief.py
```

Primary modifications:

- `margvia_agents/runner.py`: retain coordinator/facade and deterministic operations;
  delegate internal topology to workflow runtime.
- `margvia_agents/graph.py`: expose recorded stage adapters while retaining all current
  stage contracts and error types.
- `margvia_agents/recorder.py`: root invocation id and resume-aware reconciliation.
- `margvia_agents/verifier.py`: expose deterministic operations as verification nodes while
  retaining its compatibility facade.
- `margvia_agents/interventions.py`: direct operational dispatch through the directed
  workflow runtime.
- `margvia_agents/app.py`: construct workflow runtime and select orchestrator; routes remain
  unchanged.
- `margvia_platform/settings.py`: orchestrator setting and validation.
- `evals/runner.py`: use production workflow entry points instead of reproducing stage
  ordering.
- Terraform/`.env.example`: explicit submission setting after parity.

No changes are required to the public Commerce API, detector pipeline, domain enums, tool
schemas, Firestore collection ownership, or external route contracts.

## 17. Documentation and judging evidence

After implementation, update the active PRD, architecture, reference, README, eval, and GCP
runbook documents. Archived PRDs and historical plans remain unchanged.

The submission evidence should include:

1. a rendered graph with model nodes visually distinct from deterministic nodes;
2. the native `Workflow` construction in the repository;
3. Cloud Trace showing ADK node spans interleaved with deterministic business spans;
4. a replayed trigger returning the same run id and producing no second action;
5. a fail-closed test showing two recorded invalid calls, `FAILED_SCHEMA`, and zero tools;
6. the Console's context projection, rejected alternatives, policy evidence, action ledger,
   verification/rollback, tokens, cost, and trace link;
7. Fake/Vertex parity results and a real Vertex usage record;
8. an honest statement that durable lifecycle state is Firestore-based, while each ADK
   execution remains intentionally bounded.

## 18. Acceptance criteria

The design is implemented when all of the following are true:

- the submission configuration executes a native ADK graph-based Workflow;
- the legacy and native paths produce equivalent business outcomes under FakeGemini;
- all deterministic ordering and fail-closed invariants remain enforced structurally;
- every current artifact and read model remains compatible without backfill;
- exact model-call accounting and run totals remain correct;
- duplicate/redelivery behavior remains idempotent;
- directed action, verification, replan, rollback, post-rollback attribution, compilation,
  and Morning Brief behavior retain their contracts;
- the same workflow runs with Gemini 3.7 Flash on Vertex AI;
- the deployed Cloud Trace visibly represents the workflow and its distributed boundaries;
- the complete repository and deployment gates pass without weakening existing assertions.

## 19. Resolved design decisions

- **Static graph vs dynamic workflow:** static graph.
- **One graph for the whole goal vs bounded workflows:** bounded workflows.
- **Model-controlled tools vs deterministic nodes:** deterministic nodes.
- **Direct LlmAgent graph wrapper vs recorded adapter:** recorded adapter initially.
- **State transfer:** typed `Event.output`, not business truth in session state.
- **Candidate parallelism:** sequential initially.
- **Morning Brief location:** outer finalizer invoking its own workflow.
- **Replan representation:** new bounded invocation, not a graph cycle.
- **Production resume authority:** Firestore identities and idempotency; ADK session resume is
  an additional in-process capability only.
- **Migration strategy:** reversible slices with no real dual execution.

## 20. References

- [ADK graph-based agent workflows](https://adk.dev/graphs/)
- [ADK dynamic agent workflows](https://adk.dev/graphs/dynamic/)
- [ADK workflows overview](https://adk.dev/workflows/)
- [All Things Agentic Hackathon requirements and judging criteria](https://allthingsagentichackathon.devpost.com/)
- [Hackathon Taskmaster and ADK resources](https://allthingsagentichackathon.devpost.com/resources)
