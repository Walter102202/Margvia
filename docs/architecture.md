# Margvia architecture

Margvia is built hexagonally (ports & adapters): every Google Cloud dependency sits behind a typed port in `packages/platform`, and the **same business code path** runs against local adapters (default) or GCP adapters, selected purely by environment variables. This document covers the service topology, the event flow, the ADK agent graph (PRD §15.1) and the three-layer observability architecture (PRD §24.2).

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

    subgraph LOCAL["Local adapters (default)"]
        L1["In-memory store<br/>(_version optimistic concurrency)"]
        L2["Local bus: Pub/Sub-push envelope<br/>over HTTP to localhost"]
        L3["asyncio task queue<br/>(delay ÷ time_scale)"]
        L4["FakeGeminiLlm<br/>(deterministic BaseLlm)"]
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

Each bounded execution gets a unique `workflow_run_id`, mapped to the native ADK `session_id`/`invocation_id`, and runs inside its own OpenTelemetry trace. Deterministic stages (context load, simulation, policy, execution, scheduling) are code, not model calls.

```mermaid
flowchart TD
    LC["LoadContext<br/>(deterministic: goal, snapshot,<br/>evidence, eligible actions)"]
    CD["CommerceDirector (LLM)<br/>diagnosis + urgency"]
    AP["ActionPlanner (LLM)<br/>2–4 candidate plans, ≤3 steps,<br/>NO_ACTION included"]
    SIM["DeterministicSimulation<br/>(per candidate, seeded)"]
    PG["PolicyGate (deterministic)<br/>9 hard-constraint rules"]
    RA["RiskAuditor (LLM)<br/>surviving plans only —<br/>cannot resurrect failures"]
    PS["PlanSelector (deterministic)<br/>risk-adjusted ranking"]
    AE["ActionExecutor<br/>Tool Gateway via commerce_api"]
    SV["ScheduleVerification<br/>Cloud Tasks / local queue"]
    E["End<br/>(AgentRunSummary finalized)"]

    LC --> CD --> AP --> SIM --> PG --> RA --> PS --> AE --> SV --> E
```

Structured output is enforced with strict schemas: an invalid model output gets exactly one repair retry; a second failure marks the run `FAILED_SCHEMA` and **no tools execute**. Every model response produces a `ModelCallSummary` (tokens from `usage_metadata`, cost from the versioned pricing catalog — never an extra LLM call), and a run cannot complete until its `AgentRunSummary` is finalized.

### State & memory — the ledger is the memory

The model is **stateless by design**. Every bounded run is one fresh ADK session (`session_id = workflow_run_id`), each stage is an `LlmAgent` with `include_contents="none"`, and the only thing a stage ever sees is the structured `MARGVIA_CONTEXT_JSON` block LoadContext assembles from the document store (PRD §15.4). Nothing carries over between calls except what code chose to write to the audit collections — which is exactly what makes every decision reconstructible from persisted artifacts (PRD §7.11) instead of from hidden model state.

The memory the agent does have is the business audit trail, projected deterministically:

- **Entity-scoped prior outcomes (PRD §15.4).** LoadContext joins the goal's `actions` with their `verifications` and `rollback_action` records into `prior_outcomes` — the goal's most recent 25 calls, each with the entity ids it acted on, a typed parameter summary, its change direction, the verification verdict (`SUCCESS` / `UNDERPERFORMING` / `HARMFUL` / `INCONCLUSIVE` / `POLICY_BREACH`, `null` while pending), the observed metric delta and whether it was rolled back. All three LLM stages read it (`margvia_agents.memory`).
- **Code controls the memory too.** The planner is told not to re-propose, and the auditor to flag with `REPEATS_HARMFUL_ACTION`, any call whose `(tool, entity, direction)` already verified HARMFUL or was rolled back within the goal (the opposite direction is a different call). Independently of the model, a deterministic guard in the runner removes such a plan after the policy gate and persists it as `REJECTED_AUDIT` with that flag — the same "can remove, never resurrect" position the RiskAuditor holds. Day 6 cannot repeat day 5's harmful price cut on the same product, from whichever incident it arrives.
- **The rollback is a natural experiment.** A `HARMFUL` verdict is a before/after comparison with no counterfactual: it cannot tell "the change hurt" from "the change did not stop an ongoing decline". Undoing the change is the "off" switch of that experiment, so every HARMFUL rollback schedules exactly one more verification document (`kind: "post_rollback"`, same metric and window, horizon-bounded the same way, and the HARMFUL verification's own `baseline_value` — the value from *before* the change, never a fresh read). When it fires, code reads the metric with the same deterministic `read_metric` and attributes the harm: `action` if the metric is back within the PRD §9.5 harm tolerance of that baseline (the change was the cause), `environment` if it stayed down (the decline outlived the change), `pending` until the read lands or when it cannot observe the metric. The read never carries an outcome and never rolls back, replans or transitions an incident. It only feeds the memory: `prior_outcomes` rows gain `attribution` and `post_rollback_delta`, and the guard bars a repeat only while the attribution is `action` or `pending` — pending stays conservative. This is the only counterfactual the ledger can supply (no holdout traffic, no A/B split exists in a single store) and it is a natural experiment, not a controlled one: whatever else changes during the read window — traffic quality, a campaign, another action — is confounded with the rollback, which is why only `environment` lifts the bar and `pending`/`action` stay conservative. Scheduling the read is best-effort: the rollback has already executed, so a failed enqueue is recorded on the run and never delays the incident's `ROLLED_BACK` transition or replan. The model still sees every row, so a planner may decline to repeat a call the environment took the blame for. In the weekly demo this is why the day-6 review may reorder the storefront again after day 5's rollback: 170 low-intent sessions, not the layout, had put conversion on the floor.
- **No cross-goal memory (MVP decision).** Memory ends with the goal: a new GoalContract starts from its own frozen baseline. Agent Engine Sessions / Memory Bank are the natural seam for a longer memory, deliberately not used now — they would put model-managed state between two runs of the same deterministic pipeline, which breaks bit-for-bit reproducibility of the fake backend and the evals, adds a second source of truth next to the Firestore audit trail (PRD §24.2), and costs tokens on every call for context the ledger already holds.
- **No learned memory.** Detector thresholds, simulator parameters and ranking weights are never tuned from outcomes. Tuning them would make a detector's decision depend on the store's history rather than on its committed config, which would break detector determinism and scenario reproducibility (every scenario must replay to the same DetectorRuns). Outcomes change what the agent *proposes*, never how the deterministic layer *measures*.

### The FakeGeminiLlm / Vertex switch — an honest note

Locally, the model backend is `margvia_agents.llm.fake.FakeGeminiLlm` — a real subclass of ADK's `BaseLlm` (`model="fake-gemini"`), so **the entire ADK execution path (LlmAgent, Runner, sessions, events, callbacks) is identical locally and on Vertex; only the model swaps**. What it is and is not:

- It routes on a `MARGVIA_STAGE:` marker embedded in each agent's instruction and returns deterministic, schema-valid JSON derived **only** from the structured context in the request — evidence is echoed or derived, never invented.
- It fabricates deterministic `usage_metadata` (prompt tokens ≈ chars/4, stage-dependent candidate/thought counts) so the full cost pipeline (ModelCallSummary → AgentRunSummary → goal cost roll-up) genuinely runs locally.
- It is **not** intelligence. It exists so the deterministic 95% of the system (detectors, simulation, policy, tools, verification, traceability) is testable and demo-able without credentials, and so agent evals have a stable baseline.
- The switch is `MARGVIA_MODEL_BACKEND=vertex` (`margvia_agents.llm.factory.get_model`): agents then receive the model string `gemini-3.7-flash` and ADK's google-genai client calls Vertex AI (via `GOOGLE_GENAI_USE_VERTEXAI=1` + project/location). Zero code changes; the real-model behavior is validated on GCP-connection day (see the runbook).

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
