# Margvia architecture

Margvia is built hexagonally (ports & adapters): every Google Cloud dependency sits behind a typed port in `packages/platform`, and the **same business code path** runs against local adapters (default) or GCP adapters, selected purely by environment variables. This document covers the service topology, the event flow, the ADK agent graph (PRD §15.1) and the three-layer observability architecture (PRD §24.2).

## 0. One-page view

![Margvia architecture](architecture-diagram.svg)

Source: `diagram/build_architecture_diagram.py`. Regenerate this picture with
`uv run python docs/diagram/build_architecture_diagram.py`, which rewrites
`architecture-diagram.svg` (embedded above) and `architecture-diagram.html`.

`architecture-diagram.png` is the raster copy uploaded to Devpost, produced by screenshotting
`architecture-diagram.html` in a browser at 2x. The script deliberately does not rasterise, so the
repository needs no headless-browser dependency — after changing the source, regenerate the SVG and
re-export the PNG in the same pass, or the uploaded image drifts from the documented one.

## 1. Service topology — ports and adapters

Three Python services plus the Next.js app. Each service receives one `Platform` object (settings + store + bus + tasks + clock) built by `margvia_platform.factory.build_platform`. GCP client libraries are imported lazily, so local mode never touches `google.cloud`.

```mermaid
flowchart LR
    subgraph WEB["apps/web — Next.js :3000"]
        SF["Storefront /"]
        MC["Merchant Console /console"]
        LAB["Scenario Lab /lab"]
    end

    subgraph SVC["Python services (same code, both modes)"]
        CA["commerce_api :8001<br/>source of truth, §21 API,<br/>Tool Gateway, Scenario engine"]
        SW["signal_worker :8002<br/>state aggregates,<br/>7 detectors, incidents"]
        AR["agent_runtime :8003<br/>Google ADK graph,<br/>verifier, run summaries"]
    end

    subgraph PORTS["margvia_platform ports"]
        DS["DocumentStore"]
        EB["EventBus"]
        TQ["TaskQueue"]
        ML["Model backend"]
        TL["Telemetry"]
    end

    subgraph LOCAL["Local infrastructure adapters (default)"]
        L1["In-memory store<br/>(_version optimistic concurrency)"]
        L2["Local bus: Pub/Sub-push envelope<br/>over HTTP to localhost"]
        L3["asyncio task queue<br/>(delay ÷ time_scale)"]
        L4["LiteLLM real provider<br/>(OpenAI by default)"]
        L5["off / console / OTLP exporter"]
    end

    subgraph GCP["GCP adapters (env flip)"]
        G1["Firestore"]
        G2["Pub/Sub push subscriptions"]
        G3["Cloud Tasks (OIDC)"]
        G4["Vertex AI gemini-3.7-flash"]
        G5["Cloud Trace exporter"]
    end

    WEB -->|"NEXT_PUBLIC_API_URL"| CA
    CA <--> DS
    SW <--> DS
    AR <--> DS
    CA --> EB
    SW --> EB
    CA --> TQ
    AR --> TQ
    AR --> ML
    SVC --> TL

    DS -. "MARGVIA_STORE" .-> L1
    DS -. "MARGVIA_STORE" .-> G1
    EB -. "MARGVIA_BUS" .-> L2
    EB -. "MARGVIA_BUS" .-> G2
    TQ -. "MARGVIA_TASKS" .-> L3
    TQ -. "MARGVIA_TASKS" .-> G3
    ML -. "MARGVIA_MODEL_BACKEND" .-> L4
    ML -. "MARGVIA_MODEL_BACKEND" .-> G4
    TL -. "MARGVIA_TELEMETRY" .-> L5
    TL -. "MARGVIA_TELEMETRY" .-> G5
```

Topic/queue wiring (identical names in both modes):

| Channel | Publisher | Consumer endpoint |
| --- | --- | --- |
| `commerce-events` topic | commerce_api (every domain mutation) | `signal_worker POST /internal/events/push` |
| `business-signals` topic | signal_worker (triggered signals, reviews) | `agent_runtime POST /internal/agent-runs/push` |
| `agent-run-events` topic | reserved — no publisher in the MVP | no subscriber in the MVP (logged) |
| `verification-tasks` queue | agent_runtime | `agent_runtime POST /internal/verifications/{id}/run` |
| `merchant-instruction-tasks` queue | commerce_api / signal_worker | agent_runtime compile/dispatch; signal_worker goal reevaluation |
| `retry-tasks` queue | reserved for controlled retries | — |

Locally, the bus builds the exact Pub/Sub push envelope (`{"message": {"data": <b64 json>, "attributes": {...}}, "subscription": "local"}`) and POSTs it over real HTTP to the sibling service, so the services cannot tell the difference. The local task queue divides delays by `MARGVIA_TIME_SCALE`, which is how the Scenario Lab compresses a seven-day goal into minutes. Internal endpoints require the `X-Margvia-Internal` shared token (demo-only, local mode); on GCP, Cloud Run service-to-service identity (OIDC) is added on top — see [gcp-connection.md](gcp-connection.md).

In local development, `scripts/dev_all.py` runs all three services in **one process sharing one in-memory platform**, so cross-service state behaves exactly like a shared Firestore while the bus and queue still deliver over HTTP between the localhost ports.

## 2. Event flow — raw event to verification

The pipeline is identical in both modes. The core rule: **no raw event invokes Gemini**. Raw events update state deterministically; the model is only invoked after a detector decides a signal is material.

```mermaid
sequenceDiagram
    participant Src as Storefront / Scenario Lab
    participant CA as commerce_api
    participant Bus as EventBus
    participant SW as signal_worker
    participant AR as agent_runtime (ADK)
    participant TQ as TaskQueue

    Src->>CA: POST /v1/orders (etc.)
    CA->>CA: persist domain change + RawEvent<br/>(correlation_id, root_trigger_id, causation_ref)
    CA->>Bus: publish commerce-events (+trace attrs)
    Bus->>SW: POST /internal/events/push
    SW->>SW: idempotent state update → BusinessSnapshot
    SW->>SW: run 7 detectors → DetectorRun persisted<br/>(ALWAYS, even when suppressed, with reason code)
    alt materiality gate passes
        SW->>SW: persist Signal + open/update Incident
        SW->>Bus: publish business-signals
        Bus->>AR: POST /internal/agent-runs/push
        AR->>AR: bounded ADK run: diagnose → plan →<br/>simulate → policy gate → audit → select
        AR->>CA: POST /internal/actions/{tool} (per step)
        CA->>CA: Tool Gateway: validate, mutate, ledger,<br/>rollback payload, child events
        CA->>Bus: publish generated commerce-events
        AR->>TQ: enqueue verification (delay ÷ time_scale)
        TQ->>AR: POST /internal/verifications/{id}/run
        AR->>AR: deterministic metric check →<br/>maintain / replan (≤2) / rollback
    else suppressed
        SW->>SW: DetectorRun only (reason code, no model call)
    end
```

Every artifact along the chain carries the causal envelope (`correlation_id`, `root_trigger_id`, `causation_ref`, `producer`, `schema_version`), so the Merchant Console can reconstruct the full timeline from `GET /v1/incidents/{id}/trace` without any hidden model reasoning.

### Merchant intervention: a causal branch, not a bypass

Merchant intervention is a design extension over PRD sections 10, 12.3, 16.3,
21, and 22.3. It changes what may cause a new bounded decision after an incident;
it does not move any execution authority into the model.

```mermaid
sequenceDiagram
    participant M as Merchant Console
    participant CA as commerce_api
    participant TQ as TaskQueue
    participant AR as agent_runtime
    participant SW as signal_worker

    M->>CA: POST incident message (text + expected versions)
    CA->>CA: persist MerchantInstruction + causal envelope
    CA->>TQ: enqueue compilation
    TQ->>AR: IncidentDirectiveCompiler
    AR->>AR: strict schema + deterministic directive validation
    alt operational directive
        AR->>AR: new bounded run under current goal version
        AR->>CA: normal Tool Gateway execution (policy still controls)
    else goal amendment
        AR->>CA: persist proposal; wait for explicit confirmation
        M->>CA: confirm version N → N+1
        CA->>CA: preserve horizon + frozen baseline; write GoalRevision
        CA->>TQ: enqueue deterministic reevaluation
        TQ->>SW: rerun detectors against goal N+1
        SW->>TQ: resume the causing instruction
    end
```

`goal.version` identifies the immutable contract revision used for a decision;
the storage `_version` independently protects each document from concurrent
writes. Plans/actions/verifications stamp the goal version they evaluated, and
execution rejects a stale plan before any gateway call. `REQUEST_REPLAN` is the
lighter branch: it carries typed preferences into one next run and never versions
the goal.

## 3. ADK agent graph (PRD §15.1)

The submission runtime uses Google ADK 2's **Graph-based Workflow** API: a fixed topology is constructed as the root `Workflow` of one `App`/`Runner` invocation for each bounded decision. Its stable `workflow_run_id` is used as the session-id correlation key; the root ADK invocation id is persisted on `AgentRunSummary`. Deterministic stages (context load, simulation, policy, execution, scheduling) are graph nodes implemented in code, not tools the model can choose to skip.

```mermaid
flowchart TD
    LC["LoadContext<br/>(deterministic: goal, snapshot,<br/>evidence, eligible actions)"]
    GATE{"PlanningGate"}
    CD["CommerceDirector (LLM)<br/>diagnosis + urgency"]
    AP["ActionPlanner (LLM)<br/>2–4 candidate plans, ≤3 steps,<br/>NO_ACTION included"]
    MC["MaterializeCandidates<br/>(deterministic identities)"]
    SIM["DeterministicSimulation<br/>(per candidate, seeded)"]
    PG["PolicyGate (deterministic)<br/>9 hard-constraint rules"]
    PASS{"Any policy survivor?"}
    RA["RiskAuditor (LLM)<br/>surviving plans only —<br/>cannot resurrect failures"]
    OM["OutcomeMemory<br/>(deterministic harmful-repeat guard)"]
    PS["PlanSelector (deterministic)<br/>risk-adjusted ranking"]
    PP["PersistPlans<br/>(every candidate)"]
    SEL{"Plan selected?"}
    NA["MarkNoAction"]
    AE["ActionExecutor<br/>Tool Gateway via commerce_api"]
    EXEC{"Execution succeeded?"}
    FAIL["MarkFailedExecution"]
    SV["ScheduleVerification<br/>Cloud Tasks / local queue"]
    E["FinalizeDecision<br/>(single terminal output)"]

    LC --> GATE
    GATE -- suppressed review --> NA
    GATE -- plan --> CD --> AP --> MC --> SIM --> PG --> PASS
    PASS -- yes --> RA --> OM --> PS
    PASS -- no --> PS
    PS --> PP --> SEL
    SEL -- no --> NA --> E
    SEL -- yes --> AE --> EXEC
    EXEC -- no --> FAIL --> E
    EXEC -- yes --> SV --> E
```

Structured output is enforced with strict schemas: an invalid CommerceDirector, ActionPlanner or RiskAuditor output gets exactly one repair retry; a second failure marks the planning run `FAILED_SCHEMA` and **no tools execute**. Brief failures remain isolated after the decision, and auxiliary roots retain their documented status semantics. Every model response produces a `ModelCallSummary` (tokens from `usage_metadata`, cost from the versioned pricing catalog — never an extra LLM call), and a run cannot complete until its `AgentRunSummary` is finalized.

`RecordedStageAdapter` keeps the existing schema extraction, one-repair limit and per-response billing audit inside the three model-calling `FunctionNode` handlers; they are not direct `LlmAgent` graph nodes. The outer workflow therefore owns topology and routing while Margvia code remains the authority for side effects. `DirectedActionWorkflow` exposes simulation → policy → auditor/memory → persistence → execution → scheduling as graph nodes, and `VerificationWorkflow` has separate normal and model-free post-rollback routes. Goal/directive compilation and the morning brief are intentionally one-stage bounded roots. Deferred verification and every replan remain new runs; the multi-day lifecycle is never one long ADK invocation.

`MARGVIA_AGENT_ORCHESTRATOR=workflow` selects this path and is pinned by Terraform for Cloud Run. `legacy` is retained as a reversible migration fallback. Apps set `ResumabilityConfig(is_resumable=True)`, so ADK emits per-invocation checkpoint events, but current entrypoints always start a fresh invocation and never supply a prior invocation id to resume. Sessions are also in-memory. Durable restart/redelivery safety therefore comes from persisted run identities, delivery leases, reconciled model-call accounting, idempotent tool keys, stable verification ids and named Cloud Tasks—not from ADK checkpoint recovery.

### State & memory — the ledger is the memory

The model is **stateless by design**. Every bounded run uses `workflow_run_id` as its session-id correlation key; workflow mode creates separate outer and recorded-stage sessions with that textual id under distinct ADK application namespaces. The outer graph has one root invocation while each recorded model stage retains its own audited ADK model invocation. Every stage is an `LlmAgent` with `include_contents="none"`, and the only thing a stage ever sees is the structured `MARGVIA_CONTEXT_JSON` block LoadContext assembles from the document store (PRD §15.4). Nothing carries over between calls except what code chose to write to the audit collections — which is exactly what makes every decision reconstructible from persisted artifacts (PRD §7.11) instead of from hidden model state.

The memory the agent does have is the business audit trail, projected deterministically:

- **Entity-scoped prior outcomes (PRD §15.4).** LoadContext joins the goal's `actions` with their `verifications` and `rollback_action` records into `prior_outcomes` — the goal's most recent 25 calls, each with the entity ids it acted on, a typed parameter summary, its change direction, the verification verdict (`SUCCESS` / `UNDERPERFORMING` / `HARMFUL` / `INCONCLUSIVE` / `POLICY_BREACH`, `null` while pending), the observed metric delta and whether it was rolled back. All three LLM stages read it (`margvia_agents.memory`).
- **Code controls the memory too.** The planner is told not to re-propose, and the auditor to flag with `REPEATS_HARMFUL_ACTION`, any call whose `(tool, entity, direction)` already verified HARMFUL or was rolled back within the goal (the opposite direction is a different call). Independently of the model, a deterministic guard in the runner removes such a plan after the policy gate and persists it as `REJECTED_AUDIT` with that flag — the same "can remove, never resurrect" position the RiskAuditor holds. Day 6 cannot repeat day 5's harmful price cut on the same product, from whichever incident it arrives.
- **The rollback is a natural experiment.** A `HARMFUL` verdict is a before/after comparison with no counterfactual: it cannot tell "the change hurt" from "the change did not stop an ongoing decline". Undoing the change is the "off" switch of that experiment, so every HARMFUL rollback schedules exactly one more verification document (`kind: "post_rollback"`, same metric and window, horizon-bounded the same way, and the HARMFUL verification's own `baseline_value` — the value from *before* the change, never a fresh read). When it fires, code reads the metric with the same deterministic `read_metric` and attributes the harm: `action` if the metric is back within the PRD §9.5 harm tolerance of that baseline (the change was the cause), `environment` if it stayed down (the decline outlived the change), `pending` until the read lands or when it cannot observe the metric. The read never carries an outcome and never rolls back, replans or transitions an incident. It only feeds the memory: `prior_outcomes` rows gain `attribution` and `post_rollback_delta`, and the guard bars a repeat only while the attribution is `action` or `pending` — pending stays conservative. This is the only counterfactual the ledger can supply (no holdout traffic, no A/B split exists in a single store) and it is a natural experiment, not a controlled one: whatever else changes during the read window — traffic quality, a campaign, another action — is confounded with the rollback, which is why only `environment` lifts the bar and `pending`/`action` stay conservative. Scheduling the read is best-effort: the rollback has already executed, so a failed enqueue is recorded on the run and never delays the incident's `ROLLED_BACK` transition or replan. The model still sees every row, so a planner may decline to repeat a call the environment took the blame for. In the weekly demo this is why the day-6 review may reorder the storefront again after day 5's rollback: 170 low-intent sessions, not the layout, had put conversion on the floor.
- **No cross-goal memory (MVP decision).** Memory ends with the goal: a new GoalContract starts from its own frozen baseline. Agent Engine Sessions / Memory Bank are the natural seam for a longer memory, deliberately not used now — they would put model-managed state between two runs of the same deterministic pipeline, which breaks bit-for-bit reproducibility of the deterministic eval double, adds a second source of truth next to the Firestore audit trail (PRD §24.2), and costs tokens on every call for context the ledger already holds.
- **No learned memory.** Detector thresholds, simulator parameters and ranking weights are never tuned from outcomes. Tuning them would make a detector's decision depend on the store's history rather than on its committed config, which would break detector determinism and scenario reproducibility (every scenario must replay to the same DetectorRuns). Outcomes change what the agent *proposes*, never how the deterministic layer *measures*.

### Real runtime providers and the deterministic test double

Every executable runtime resolves a real model during app creation. Local development defaults to
`MARGVIA_MODEL_BACKEND=litellm`; the submission switches the same ADK graph to
`MARGVIA_MODEL_BACKEND=vertex`, model `gemini-3.7-flash`, with
`GOOGLE_GENAI_USE_VERTEXAI=1`. If provider configuration is absent or invalid, startup fails rather than
silently substituting deterministic behavior.

The Vertex adapter uses the `global` publisher-model endpoint independently of
the regional Cloud Run and Cloud Tasks location. It normalizes each Pydantic
contract into Vertex's native `response_schema` subset for transport,
then the graph validates the payload against the unchanged Pydantic model and
retains its single repair attempt.
Planner parameters and the incident directive union cross that provider seam as
bounded nested JSON strings to stay below Vertex's schema-complexity ceiling;
the adapter rehydrates both before ADK/Pydantic validation and audit recording.

`margvia_agents.llm.fake.FakeGeminiLlm` remains a real ADK `BaseLlm` subclass, but only as a private
test/eval double. The production factory cannot select it and `Settings` rejects `fake`. Test harnesses inject
it through the private app-assembly seam; `evals/runner.py --backend fake` constructs it directly. This keeps
the ADK stages, schemas, sessions, callbacks and cost accounting under deterministic CI coverage without
allowing a deployed or local product runtime to appear agentic while executing canned decisions.

The double routes on `MARGVIA_STAGE:`, returns schema-valid JSON from structured context, and fabricates
deterministic usage metadata. Those facts are testing guarantees only, never product behavior or a runtime
fallback.

### The placement demand model (seed-enabled simulator flags)

The legacy simulator minted demand on placement (featuring multiplied a SKU's demand; de-featuring changed nothing), which let a PRD §14.1 "reduce exposure" mitigation pass the gate while doing nothing measurable. Four seed-enabled `SimulationConfig` flags replace that with an attention economy:

- `placement_demand_reallocation` — featuring SHIFTS attention: a promoted SKU's uplift is drawn pro-rata from the other SKUs, a de-featured SKU releases the uplift its placement was holding. The current layout holders come from the live storefront doc (`load_run_context` copies them into the sim config).
- `placement_reallocation_share` (seed: 0.7) — the shifted share; the rest is net-new visibility demand that appears with a placement and evaporates with it.
- Released demand only flows to SKUs with inventory headroom — shoppers redirected toward an out-of-stock item cannot buy it.
- `inventory_capped_revenue` — a SKU's standalone channel earns at most what its available units can serve, so diverting demand an at-risk SKU could never have served stops being modeled as revenue loss. This is what makes the §14.1 mitigation *win* the ranking honestly.
- `placement_conversion_recovery_share` (seed: 0.35) — one real rotation of a stale featured block recovers part of a depressed conversion's shortfall (in baseline orders/day), consumed as it is recovered.

Rule 4 of the policy gate pairs with this: strict stockout improvement is demanded exactly for the SKUs the incident being planned is about; other SKUs only need "not worse", with a 0.01 tolerance for the 500-draw Monte Carlo estimator's noise.

### Ranking: a documented deviation from PRD §16.4

PRD §16.4 lists three score terms (revenue × confidence, weighted downside, per-step action cost). The implemented `rank_plans` (`packages/policy_engine/margvia_policy/ranking.py`) adds a fourth, deliberately asymmetric spend term:

```text
− spend_saving_weight × min(0, expected_marketing_spend)
```

`expected_marketing_spend` is the plan's *net new* committed spend over the horizon, negative when a plan frees budget (e.g. pausing a campaign). The asymmetry is the point:

- **Positive spend is not charged here.** The simulator already folds committed spend into `fixed_costs`, and `expected_downside = max(0, fixed_costs − pessimistic_effect)` therefore already bills it; charging it in the ranking too would count the same dollars twice.
- **Savings are credited here** because the `max(0, …)` clamp on the downside discards them: without this term, a purely cost-saving plan (no revenue upside, freed budget) could never score above zero and NO_ACTION would always beat it.

The plan's full positive spend still hits the **hard budget constraint** in the policy gate (`maximum_marketing_spend`), which is unaffected by this scoring choice.

## 4. Three-layer observability (PRD §24.2)

Business truth and technical telemetry are deliberately separate: the Firestore(-equivalent) audit write is **mandatory**, telemetry export is **best-effort** and can never block or alter a business decision (exporters are wrapped in never-raise guards).

```mermaid
flowchart TD
    subgraph L1["Layer 1 — Business audit (source of truth for causality)"]
        FS["Firestore / in-memory store<br/>events, detector_runs, signals, incidents,<br/>plans, actions, verifications,<br/>agent_runs, model_calls"]
    end
    subgraph L2["Layer 2 — Agent & distributed execution"]
        ADK["Google ADK OpenTelemetry<br/>+ Margvia custom business spans"]
        CT["Cloud Trace (gcp) /<br/>console / OTLP (local)"]
        ADK --> CT
    end
    subgraph L3["Layer 3 — Operations"]
        LOG["Structured one-line JSON logs<br/>→ Cloud Logging"]
        MON["Cloud Monitoring<br/>latency, errors, model calls, tokens"]
    end

    RUN["Every bounded run<br/>(activation, review, incident,<br/>replan, verification, rollback)"] --> FS
    RUN --> ADK
    RUN --> LOG
    LOG --> MON
    FS <-. "linked by stable IDs:<br/>goal_id, incident_id, correlation_id,<br/>root_trigger_id, workflow_run_id,<br/>trace_id/span_id" .-> CT
```

Key rules:

- **Bounded traces, never a week-long span.** Each bounded operation (goal activation, daily review, incident planning, replan, deferred verification, rollback) starts a new trace; the business timeline joins them via causal IDs and OpenTelemetry span links.
- **Propagation:** W3C `traceparent`/`tracestate` over HTTP, trace context + business IDs as bus message attributes and task headers/payload fields.
- **No payload leakage:** spans carry only IDs and numbers (`margvia.*` attributes); full prompt/response bodies are not persisted by default (`MARGVIA_FULL_CONTENT_CAPTURE` is refused outside local mode by a settings validator), and hidden chain-of-thought is never persisted or displayed.
- **Cost accounting:** model cost = response `usage_metadata` × versioned pricing catalog (`packages/pricing_catalog`), recorded per call and rolled up per run, incident and goal — with an explicit `USAGE_UNAVAILABLE` status when metadata is missing, and never an additional LLM call.
