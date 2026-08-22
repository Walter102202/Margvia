# PRD section index

A one-line map of every section of [`Margvia_PRD_v2.0.md`](../Margvia_PRD_v2.0.md) (2,492
lines), so a citation like "PRD section 16.3" can be resolved without opening the whole
spec. Sub-entries list only the subsections the codebase cites most.

The codebase cites the PRD as `PRD section N` (an older minority of comments writes
`PRD §N` or bare `PRD N` — all three are findable by grepping for `PRD`). If PRD sections
are ever added or renumbered, update this index in the same change.

- **§1 — Executive summary** — What Margvia is: the 11-step autonomous goal→verify loop and the questions every decision must answer.
- **§2 — Product thesis** — Why the closed control loop exists; the core promise and the meaning of the name.
- **§3 — Hackathon fit and mandatory constraints** — Non-negotiable contest rules (Gemini 3.7, ADK, GCP, new code) and judging weights.
- **§4 — Target user and product scope** — Who the merchant is, the 12-product seeded demo store, and cold-start exclusion.
- **§5 — MVP goals** — Nine product goals plus the measurable success bar for the seeded integrated-week demo.
- **§6 — Non-goals for the MVP** — Explicit out-of-scope list; check here before adding integrations, BigQuery or multitenancy.
- **§7 — Product principles** — The twelve invariants (no LLM per event, LLM proposes/code controls, telemetry never blocks business).
- **§8 — Locked MVP decisions** — Decision table: model, framework, limits (3 steps, 2 replans, 7 signals), audit source of truth.
- **§9 — Core user experience** — The four operating loops end to end, from goal creation to goal completion.
  - §9.1 Goal creation and activation — Compile, edit, confirm; after activation no per-action approval.
  - §9.2 Initial planning — The 11-step strategic run fired by `goal.activated`.
  - §9.3 Daily strategic loop — Deterministic metrics computed daily; when the agent is actually invoked.
  - §9.4 Reactive loop — The five conditions a signal must satisfy to invoke the agent.
  - §9.5 Verification loop — The five verification outcomes (SUCCESS/UNDERPERFORMING/HARMFUL/INCONCLUSIVE/POLICY_BREACH).
  - §9.6 Goal completion — Contents of the end-of-horizon summary, including model cost.
- **§10 — GoalContract** — The operating contract: supported scope, JSON schema and validation before activation.
  - §10.2 Schema — Canonical GoalContract JSON: objective, horizon, hard/risk constraints, allowed actions.
  - §10.3 Validation rules — Deterministic rejection rules the contract validator must enforce.
- **§11 — Business definitions and formulas** — All deterministic Python formulas: revenue, margin, forecast, stockout, conversion, affinity.
  - Revenue and margin — `net_revenue`, COGS, `gross_margin_pct`; marketing spend excluded from margin.
  - Demand forecast — 0.70 velocity + 0.30 weekday baseline, then promo/price/placement/seasonality factors.
  - Stockout probability — Seeded Monte Carlo, 500 Poisson draws over the goal horizon.
  - Bundle affinity — support / confidence / lift definitions used by the bundle detector.
  - Days of supply and campaign incremental profit — Inputs for overstock and campaign detectors.
- **§12 — Event model** — RawEvent envelope, the 20 event types and the causal identity rules for every artifact.
  - §12.1 RawEvent schema — Required causal envelope fields plus trace context and producer version.
  - §12.3 Causal identity model — Exact meaning of correlation_id, root_trigger_id, causation_ref, workflow_run_id.
  - §12.4 Event processing guarantees — Idempotency, immutable event log, replay safety.
  - §12.5 Tool-generated events — Every tool-emitted event must point back at its causing action.
- **§13 — Signal engine** — How raw state becomes (or does not become) a business signal, deterministically.
  - §13.1 BusinessSignal schema — Signal JSON v2: evidence, goal impact, mandatory goal_relevance (with v1 backfill), eligible actions, dedup key, cooldown.
  - §13.2 Materiality gate — The five-clause AND that gates every emission, including the max($100, 2%) threshold.
  - §13.3 DetectorRun — Persisted evaluation record: 4 decisions and 8 deterministic reason codes.
  - §13.4 Deduplication, cooldown and hysteresis — 6h/24h cooldowns, one incident per key, asymmetric resolve threshold.
- **§14 — Seven end-to-end signal workflows** — Per-detector spec: purpose, raw inputs, numeric trigger, eligible actions, verification.
  - §14.1–14.7 — inventory_plan_at_risk, conversion_drop, margin_floor, campaign_underperforming, bundle_opportunity, overstock, checkout_friction.
- **§15 — Agentic decision workflow** — The ADK graph, per-agent responsibilities, model config and context policy.
  - §15.1 ADK graph — Node order from LoadContext to ScheduleVerification; where custom spans are added.
  - §15.2 Agent responsibilities — Boundaries of Objective Compiler, Commerce Director, Action Planner, Risk Auditor, Verifier.
  - §15.3 Model configuration — Thinking level per node; one schema-repair retry then FAILED_SCHEMA.
  - §15.4 Context policy — Exactly what the agent may see; never the raw event history.
  - §15.5 Agent execution records — Structured outputs persisted as artifacts; run not complete without AgentRunSummary.
- **§16 — Candidate plan and simulation** — Plan shape, simulator output, the policy gate and how the winner is chosen.
  - §16.1 CandidatePlan schema — Steps (max 3) with typed tool parameters plus the verification policy block.
  - §16.2 Simulation output — Fields the deterministic simulator must return per candidate.
  - §16.3 Policy gate — The nine deterministic rejection conditions; each rejection persists a reason code.
  - §16.4 Plan ranking — `risk_adjusted_score` formula; score ≤ 0 means NO_ACTION.
- **§17 — Tool gateway and action catalog** — The 12 allowlisted tools, required call/response fields, multi-step compensation.
  - Tool call requirements — Mandatory IDs, idempotency key, expected resource version and trace context on every call.
  - Multi-step execution — Sequential steps, reverse-order compensation, FAILED_PARTIAL semantics.
- **§18 — Incident and action lifecycle** — Incident state machine, 7-level priority with resource locks, immutable action ledger fields.
- **§19 — Technical architecture** — The four deployables, GCP services, topics/queues, trace propagation and the layering rule.
  - §19.1 Deployables — margvia-web, commerce-api, signal-worker, agent-runtime and their responsibilities.
  - §19.3–19.4 Pub/Sub topics and Cloud Tasks queues — Exact topic and queue names.
  - §19.6 Trace propagation — traceparent over HTTP, Pub/Sub attributes, Cloud Tasks headers; no week-long trace.
  - §19.7 Key architectural rule — Who decides, who allows, who executes, who verifies, who explains.
- **§20 — Firestore data model** — All collection paths, the eight required composite indexes and concurrency rules.
- **§21 — API surface** — Every HTTP route, grouped by audience; the contract between web and services.
  - Merchant-facing — Goal lifecycle, dashboard, operating summary, decisions, incidents, incident trace, action rollback, goal costs.
  - Commerce events — Ingestion endpoints for orders, inventory, sessions, checkouts, campaign metrics.
  - Scenario Lab — reset / run / step / pause plus run inspection and the run event log.
  - Internal — Service-to-service signal processing, agent runs, tool execution, verification.
- **§22 — Merchant Console requirements** — What each console screen must display, field by field.
  - §22.3 Decisions — The canonical merchant workspace: scannable decision rail, five-part business story per decision.
  - §22.4 Technical details — The collapsed disclosure preserving the complete proof: evidence, alternatives, policy checks, actions, model calls, Cloud Trace deep link.
  - §22.5 Storefront — State changes the storefront must visibly reflect after tool execution.
- **§23 — Scenario Lab** — Reproducible demo harness: raw-event-only rule, controls and the business clock, reset semantics, the sandbox perturbation palette, the eight scenarios.
  - Core rule — Buttons inject raw events, never signals; the full chain must run.
  - Reset semantics and the goal precondition — Reset wipes the goal; run/step return 409 NO_ACTIVE_GOAL without one.
  - Integrated week scenario — The nine requirements of `weekly_autopilot`, the primary demo story.
- **§24 — End-to-end traceability and model cost observability** — Three observability layers, bounded traces, run summaries and versioned cost accounting.
  - §24.2 Three-layer observability architecture — Firestore vs ADK/OTel/Cloud Trace vs Logging/Monitoring, and who owns what.
  - §24.3 Bounded traces — The seven operations that each start their own trace.
  - §24.4 Required audit artifacts — Traceability content mandated for each of the nine artifact types.
  - §24.5 ModelCallSummary — Exact per-call record: ADK IDs, prompt version/hash, usage metadata, cost, span.
  - §24.6 AgentRunSummary — Per-run rollup that the Console reads instead of querying Cloud Trace.
  - §24.7 Model cost ledger — Cost aggregation at four levels from usage_metadata plus a versioned pricing catalog.
  - §24.8 Prompt and reasoning-content policy — What may be persisted; no full bodies, no chain-of-thought in public.
  - §24.9 Trace completeness rule — Bidirectional navigation requirement; no orphan records.
  - §24.10 Deterministic merchant narrative — Merchant copy is a deterministic projection over persisted artifacts; no extra LLM call, no invented values, one shared contract.
- **§25 — Functional acceptance criteria** — Pass/fail checks per area, ending with the 23-step definition of done for all seven workflows.
  - Seven workflows — The 23-step definition of done every scenario must satisfy end to end.
- **§26 — Non-functional requirements** — Reliability, performance budgets, cost caps, security, observability, explainability, reproducibility.
- **§27 — Testing and evaluations** — Required unit, integration, eval and cost/trace tests plus numeric target metrics.
- **§28 — Structured logging and run telemetry** — The 15 structured log event names and the required log dimensions.
- **§29 — Repository structure** — Canonical monorepo tree: apps, services, packages, scenarios, evals, docs, infra.
- **§30 — Implementation sequence** — Epics 0–9 with per-epic deliverables and the build priority rule before bonus work.
- **§31 — Risks and mitigations** — Known failure modes (agent over-invocation, duplicate delivery, telemetry latency) and their designed defenses.
- **§32 — Hackathon submission checklist** — Required submission artifacts and the optional stand-out items.
- **§33 — Definition of Ready for coding** — The 21 accepted implementation contract points; the tie-breaker when a detail is ambiguous.
