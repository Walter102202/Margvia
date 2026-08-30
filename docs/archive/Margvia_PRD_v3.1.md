# Margvia — Product Requirements Document (PRD)

**Version:** 3.1
**Status:** Authoritative — describes Margvia as built on `main` (`8ea6302`, 2026-08-29) and binds further work
**Updated:** 2026-08-29
**Revision focus:** v2.0 specified a system to build. v3.0 specifies the system that exists, reframes it around what an agentic system is — it perceives, reasons and acts in a digital environment to achieve a goal on behalf of a human principal — and resolves the questions v2 left open (the stockout ceiling under an existing breach, money committed by restock, the verification window against the goal deadline, state and memory, the merchant's channel back into a running goal). v3.1 consolidates real-store mode after its outbound half, the store reversal and the review findings landed (#53–#57): the agent's decisions reach the connected store and every one it can undo, it undoes there (§35.12–§35.14, §17.8, §18.4); the live certification is stated exactly as wide as its frozen evidence (§35.10); a product off sale sells nothing everywhere Margvia looks — to the detectors, the simulator and the verifier alike (§14, §16.2, §9.5), with the reason a pause on its own is never selected stated where selection is specified (§16.4); and two rules that lived only in contributor docs move into the body — the history imports record the past without announcing it (§35.15, §12.4), and the per-stage output bounds are deployment settings sized for a thinking model (§15.3). Section numbers 1–33 are unchanged from v2.0 so that every `PRD section N` citation in the codebase keeps its meaning; §34–§35 and the appendices are new in v3.0, and v3.1 adds no section: its only new heading is Appendix A.6, the changelog of this revision.
**Product:** Margvia — The Autonomous Commerce OS
**Track:** Taskmaster — All Things Agentic Hackathon
**Primary model:** Gemini 3.7 Flash through Vertex AI
**Agent framework:** Google ADK
**Target deployment:** Google Cloud Run + Firestore + Pub/Sub + Cloud Tasks + Cloud Scheduler + Cloud Trace/Logging/Monitoring

---


# Part I — Vision and mandate

## 1. Executive summary

Margvia is a 24/7 autonomous commerce operator for small and medium online stores that are already operating and have enough recent activity to establish a baseline.

The merchant states one commercial objective and its boundaries — for example:

> "Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts."

Margvia compiles that sentence into an explicit operating contract (§10). The merchant reviews and confirms it once. From that moment, and until the horizon ends, Margvia runs the store's commercial loop without asking for another approval:

- **It perceives.** Every order, session, checkout, inventory movement, cost change and campaign metric updates a deterministic state. Seven detectors evaluate that state and persist a record of every evaluation — including the ones that decided nothing was material. No raw event ever reaches the model (§11–§14).
- **It reasons.** When a detector finds a material, goal-relevant change with at least one permitted action, one bounded agent run diagnoses the situation, proposes two to four candidate plans (doing nothing included), simulates each deterministically, rejects every plan that violates the merchant's constraints, audits the survivors and ranks them (§15–§16). The model proposes; code controls.
- **It acts.** The best feasible plan executes through typed, allowlisted, idempotent and reversible tools — prices, discounts, bundles, storefront placement, campaigns, checkout economics, restock orders — with before-state captured for every step (§17–§18). Execution is not completion: after an observation window bounded by the goal's own deadline, a deterministic verifier measures the result and Margvia maintains, replans or rolls back (§9.5).
- **It answers to a principal.** The merchant can read every decision as a business story, redirect a running situation with a natural-language directive, amend the contract's guardrails, roll back a change by hand, pause or end the goal — and hears about material changes through an outbound channel (§22, §34). None of that bypasses the gate: a merchant's directive travels the same simulation, policy and audit path as the agent's own plans.

Margvia is not a recommendation dashboard and its primary interface is not a chatbot. The human defines the destination and the boundaries; Margvia manages the operational path.

For every material decision, Margvia must be able to answer:

- What triggered the process?
- Why did the Signal Engine activate or suppress the workflow?
- What business evidence was used, and exactly what was the model shown?
- Which alternatives were generated and rejected, and by which rule?
- How many model calls were made and by which agent stage?
- Which tools were invoked and what did they change?
- How many tokens were consumed and what was the estimated model cost?
- What happened during verification, replanning or rollback — and, after a rollback, did the metric recover?
- What did the merchant say, and what did Margvia do with it?

The system records evidence and structured decisions, but it does not expose or persist hidden chain-of-thought.

---

## 2. Product thesis: an operator that perceives, reasons and acts

### 2.1 The problem

Running an online store is a continuous coordination problem rather than a single task. Merchants repeatedly inspect fragmented signals, decide what to change across pricing, inventory, merchandising, promotions and checkout, execute those changes, and return later to determine whether they worked. Dashboards surface the loop; nobody runs it.

Margvia converts that recurring work into a closed autonomous control loop:

```text
Goal
→ Establish baseline
→ Plan
→ Monitor            ┐
→ Detect             ┘ perceive
→ Diagnose           ┐
→ Generate alternatives
→ Simulate           │ reason
→ Validate constraints ┘
→ Execute            ┐
→ Measure            │ act
→ Maintain, replan or rollback ┘
```

### 2.2 What kind of system Margvia is

MIT Sloan defines agentic AI as *"autonomous software systems that perceive, reason, and act in digital environments to achieve goals on behalf of human principals, with capabilities for tool use, economic transactions, and strategic interaction."* Margvia is built to that definition, clause by clause, and this document is organised by it. The table is the map of the specification; each row names what happens, who is responsible for the decision — deterministic code or the model — where the behaviour is specified and what proves it exists.

| Clause | What Margvia does | Who decides | Specified in | Proven by |
| --- | --- | --- | --- | --- |
| **Perceive** | Ingests raw commerce events into a versioned state; computes forecasts, margins and rolling metrics; seven deterministic detectors evaluate every relevant state change and persist a `DetectorRun` for every evaluation, suppressed ones included; a material, goal-relevant change becomes a signal and an incident. Before the model is called, code assembles a bounded, persisted **context projection** — the only thing the model ever sees — including the goal's own prior outcomes per entity. | Code only. No model call anywhere in perception. | §11–§14, §15.4, §15.6 | One scenario per detector; detector unit tests; the Lab's causal feed; the Console's "What the model was shown" |
| **Reason** | One bounded ADK run per incident or review: Commerce Director (diagnosis) → Action Planner (2–4 candidate plans, `NO_ACTION` among them, ≤ 3 typed steps each) → deterministic simulation seeded from business identity → policy gate (nine rules the model cannot override) → Risk Auditor (may remove a plan, never resurrect one) → deterministic ranking. Two to three model calls per run (the auditor runs only when a plan survives the gate); invalid output gets one repair, then the run fails closed. | The model proposes; code controls. | §15–§16 | `evals/` (5 suites, 52 deterministic cases); policy-gate tests; alternatives and reason codes in every decision |
| **Act** | Executes the selected plan through the Tool Gateway: fourteen typed, allowlisted tools, each idempotent and version-checked with before/after state — the thirteen merchant-grantable tools each carry a rollback payload; the fourteenth (`rollback_action`) is the system-initiated reversal itself; sequential steps with reverse-order compensation; verification scheduled for an observation window that the goal's deadline bounds; maintain, replan (≤ 2) or roll back; after a harmful rollback, one more read attributes the harm to the change or to the environment. | Code. The model never touches the store. | §9.5, §17–§18 | Action ledger; storefront proof links; verification and post-rollback records; the integrated week (≥ 3 material changes, ≥ 1 replan, ≥ 1 rollback, 0 approvals) |
| **Digital environments** | The sandbox storefront and Commerce API (the source of truth), the Scenario Lab — a reproducible environment with one business clock, replayable weeks and a perturbation palette — and, behind a flag, one real Shopify development store that Margvia both perceives and changes. Local and GCP modes run the same code path; only adapters swap. | — | §19–§23, §35 | Scenario runs; adapter tests; the GCP runbook |
| **Goals on behalf of a human principal** | A natural-language objective compiles into a `GoalContract` — metric, horizon, hard constraints, risk constraints, allowed actions — validated deterministically and confirmed once by the merchant; the goal is the frame of every later judgement, and an end-of-horizon summary closes it. | The merchant defines; the model compiles; code validates. | §9–§10 | Contract validation tests; goal summary |
| **Tool use** | The model chooses tools and parameters from a closed catalog with typed schemas; the gateway validates, executes, records and can reverse every call. Nothing outside the catalog can run. | The model chooses; code executes. | §17 | Gateway tests; tool-trajectory evals |
| **Economic transactions** | Price and discount changes within per-action limits, campaign spend within the marketing budget, bundles, shipping economics and restock purchase orders that commit money. | The model proposes; the gate caps. | §10, §16.3, §17 | Policy tests: 100 % rejection of known violating plans |
| **Strategic interaction** | With the principal: natural-language directives on a running situation, contract amendments, manual rollback, pause/resume/cancel; outbound decision notifications (Console thread or Telegram) and a deterministic merchant narrative. Every intervention is a causal branch through the same gate, never a bypass. | The merchant directs; the model compiles the directive; code validates and dispatches. | §22, §34 | Intervention tests; `incident_directives` evals |
| **Autonomy** | After activation: an initial plan, one daily strategic review, reactive incidents, verification, replan and rollback — all scheduled and bounded by code, each run its own trace, persistent state between runs. Continuous does not mean always running. | Code schedules; the model judges only when economic judgement is required. | §9 | The integrated week runs with zero approvals after activation |

Two things the table does not claim: Margvia does not interact strategically with other agents or markets (its counterpart is the merchant, not a competitor), and it does not learn — thresholds, simulator parameters and ranking weights never change from outcomes, so that every scenario replays to the same decisions (§15.6).

### 2.3 How Margvia perceives

Perception is deterministic and persisted.

- **Raw events are the only input.** Twenty-two typed raw events — orders, sessions, checkouts, inventory adjustments and inbound lots, cost and price changes, campaign metrics, storefront layout changes, tool effects and the scheduled `goal.*` lifecycle events (§12) — enter through the Commerce API, the scenario engine, the sandbox palette or a real-store webhook, all through the same ingestion path. Each event carries its causal envelope from birth.
- **State before judgement.** The Signal Worker updates aggregates and business snapshots transactionally, then runs the seven detectors (§14) against a versioned state. Every formula they use — forecast, stockout probability, margin, conversion, affinity, days of supply, campaign profit — is deterministic code (§11).
- **Every evaluation leaves a record.** A `DetectorRun` persists the observed value, the threshold, the materiality estimate, the cooldown status and a deterministic reason code, whether the outcome was `TRIGGERED` or a suppression (§13.3). Suppressions are evidence of vigilance, not silence: the Console and the Lab show "N events evaluated, nothing needed action".
- **Materiality gates the model.** A signal is emitted only when it affects the active goal or a hard constraint, the estimated impact passes the materiality threshold, at least one permitted action exists, no equivalent incident is open and no cooldown applies (§13.2). This is why a thousand events do not cause a thousand model calls.
- **The model perceives a projection, not the world.** `LoadContext` assembles the structured context of a run — contract, snapshot, baseline, signal evidence, open incidents and locks, eligible tools, remaining budget and horizon, and the goal's prior outcomes per entity — and persists exactly what it built and what it dropped, with the reason (§15.4). The Console renders that projection under "What the model was shown".
- **Memory is the ledger.** The model is stateless between runs; what it knows about the past is a deterministic projection of the goal's own actions, verifications and rollbacks (§15.6).

### 2.4 How Margvia reasons

Reasoning is one bounded run with a fixed shape, and the model is asked only for the judgements code cannot make.

- **Diagnosis.** The Commerce Director interprets the signal or the daily review relative to the goal: what is happening, how urgent it is, what the decision context is. It calls no tools.
- **Alternatives.** The Action Planner proposes two to four candidate plans, each zero to three sequential typed steps with a hypothesis, an expected effect and a verification policy; `NO_ACTION` must be among them when acting is not clearly beneficial (§16.1).
- **Simulation.** Code simulates every candidate against the same deterministic demand model, seeded from the business identity of the situation — store, trigger, signal, entities, goal version, replan count — so that the same situation always yields the same numbers, and paired before/after estimates share their random draws (§11, §16.2).
- **The gate.** Nine deterministic rules reject any plan that breaches a hard or risk constraint, uses a tool outside the allowlist, touches a locked resource or lacks a rollback strategy (§16.3). The model cannot argue with a rejection; every rejection persists the values it evaluated and a reason code.
- **The audit.** The Risk Auditor reviews only surviving plans for unsupported assumptions, conflicting effects and side effects. It can remove a plan; it can never resurrect one, and it can never override a failed constraint. A deterministic guard applies the same rule to plans that repeat a call the goal already verified as harmful (§15.6, §16.5).
- **The choice.** A deterministic score ranks what remains; if the best score is not positive, Margvia records `NO_ACTION` with its rationale (§16.4). Doing nothing is a valid, frequent and correct outcome.
- **Fail closed.** Every model output is validated against a strict schema; one repair retry is allowed; a second failure ends the run as `FAILED_SCHEMA` and no tool executes (§15.3).

### 2.5 How Margvia acts

Action is mediated, reversible and verified.

- **Mediated.** The model never writes to the store. The selected plan runs through the Tool Gateway inside the Commerce API: fourteen allowlisted tools with typed parameters, an idempotency key, an expected resource version and the full causal envelope on every call (§17). A stale version or a repeated key has no second effect.
- **Economic.** The tools move money and price: they change prices and discounts within per-action limits, start and pause campaigns that spend the marketing budget, create and reshape bundles, change the free-shipping threshold, and — the one tool that resolves a supply constraint instead of dampening demand around it — request a restock, which commits purchasing money. Each of those has a cap the gate enforces (§16.3, §17).
- **Reversible.** Every step captures its before-state and a rollback payload; steps run sequentially and a failure compensates the completed ones in reverse order; a plan whose compensation fails stays `FAILED_PARTIAL` and is never silently marked successful.
- **Verified.** Every executed plan names a primary metric, a captured baseline, an expected direction and an observation window; the window is bounded by the goal's deadline so that no decision waits past the goal it serves. A deterministic verifier produces one of five outcomes; harmful changes are reversed immediately, underperforming ones replanned at most twice (§9.5).
- **Attributed.** A harmful verdict is a before/after comparison with no counterfactual. Undoing the change is the natural experiment the ledger can afford: one more read after the rollback attributes the harm to the change or to the environment, and only the latter frees the entity for another attempt within the goal (§9.5, §15.6).
- **Announced.** A successful execution, a rollback and a blocked situation each leave the product as a notification to the merchant — the Console thread by default, Telegram when configured — delivered best-effort and recorded either way (§34).

### 2.6 On behalf of a human principal

The merchant is the principal, and the contract is the mandate.

- **The contract comes first.** Nothing runs before a validated `GoalContract` is activated by an explicit confirmation, and nothing runs outside its allowed actions and constraints. One goal is active per store.
- **No per-action approval, full per-action accountability.** Autonomy within the contract means the merchant is not asked again; it also means every decision is a business story the merchant can read in one pass — what happened, why it matters for the goal, what Margvia decided, what changed, whether it worked — with the complete technical proof one click away (§22).
- **The merchant can steer.** A situation can be redirected in natural language: execute a specific action, replan with different preferences, accept and close, ask for an explanation, or amend the contract's guardrails. The directive is compiled by the model into a closed set of typed intents, validated by code and dispatched as a new causal branch through the same simulation, gate and audit (§34). A directive can never create a waiver, mint an identifier or bypass a rule.
- **The merchant can stop.** Pause, resume, cancel, and manual rollback of any executed action are always available. Manual rollbacks, merchant messages and confirmed amendments are each counted once as human interventions in the goal's summary (§9.6); recording pause, resume and cancel there as well is a pending v3 requirement (§34.7).

### 2.7 Autonomy without opacity

Every artifact Margvia produces — event, detector run, signal, incident, context projection, model call, plan, policy verdict, action, verification, notification, intervention — carries `correlation_id`, `root_trigger_id` and `causation_ref`, so that an incident's complete timeline is reconstructable in both directions from its root event to its terminal state (§12.3, §24). Model cost is computed from usage metadata and a versioned pricing catalog, never asked of the model. The business audit write is mandatory; telemetry export is best-effort and can never block or alter a decision.

### Core promise

**The merchant defines the outcome, permitted actions and risk boundaries once. Margvia operates continuously within that decision space so the merchant can focus on customers, relationships and growth.**

### Name meaning

**Margvia = Margin via autonomy.**

The name expresses the core operating principle: move the business toward its goal through autonomy without crossing the margin and operating boundaries set by the human.

---

## 3. Hackathon fit and mandatory constraints

Margvia is submitted to the **Taskmaster** track because it intercepts and completes a multi-step background
workflow, executes real actions, persists state across asynchronous runs, sends the right information to the
right places when a decision leaves the product, and does not require the merchant to direct each step.

The implementation must satisfy these non-negotiable contest constraints:

- Use Gemini 3.5 or newer. Margvia uses **Gemini 3.7 Flash** through Vertex AI: `gemini-3.7-flash` is the
  model string every non-development backend resolves to, and the submission configuration is
  `MARGVIA_MODEL_BACKEND=vertex` with `GOOGLE_GENAI_USE_VERTEXAI=1`.
- Use at least one Google agent framework. Margvia uses **Google ADK** (pinned 2.7.1): six `LlmAgent` stages
  in one bounded graph, each with a strict output schema, one repair retry, then fail closed (§15).
- Use at least one Google Cloud infrastructure service, demonstrably deployed. Margvia's Terraform stack
  provisions **Cloud Run** (4 services), **Firestore**, **Pub/Sub** (3 topics plus a dead-letter topic),
  **Cloud Tasks** (3 queues), **Cloud Scheduler** (2 jobs), **Secret Manager**, **Artifact Registry**,
  **Cloud Build**, **Cloud Trace/Logging/Monitoring** and a billing budget — 16 enabled APIs in total (§19).
- The project code must be newly created during the submission period. No code from prior projects is copied
  into the repository; design patterns from prior work may be re-derived and are credited in docstrings where
  that happened, never copied as source.
- The application and submission materials must support English.
- The repository must include reproducible spin-up instructions and an architecture diagram.
- The video must be no longer than four minutes and must show unedited proof of action and visible proof that
  the backend runs on Google Cloud.

### Model backends and the submission path

Three model backends exist behind one switch (`MARGVIA_MODEL_BACKEND`), and the ADK graph is identical across
all three (§15.3):

- **`vertex`** — Gemini 3.7 Flash via Vertex AI. The product and the only submission path.
- **`litellm`** — a real model over ADK's `LiteLlm` transport (default `openai/gpt-5.6-luna`). A development
  convenience that lets the full graph run against a real model with no GCP credentials. It is excluded from
  every submission claim.
- **`fake`** — `FakeGeminiLlm`, a deterministic `BaseLlm` test double (model id `fake-gemini`). The backend
  of the gates and the evals, valuable precisely because it is not intelligence: it makes the deterministic
  95 % of the system testable bit-for-bit.

Only behaviour that runs on the `vertex` path may appear in Devpost, README or video claims about the model
(§7.10).

### Judging strategy

The MVP is explicitly optimized for the three weighted judging dimensions. Two facts about how judging works
shape the build order: judges may score from the video, the text and the repository alone, and each project
can win at most one prize — so every capability that is not visible in those three artifacts is worth
nothing, and demo proof precedes infrastructure proof.

| Criterion                             | Weight | Margvia proof                                                                                                                                                                                                                                                                                                                                                              |
| ------------------------------------- | -----: | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Innovation & Operational Utility      |    40% | Goal ownership with zero approvals after activation, closed by a merchant-readable number: the end-of-horizon summary headline "N days · N decisions · 0 approvals required · gross margin · model cost" (§9.6). Seven end-to-end signal workflows; a loop that verifies, attributes every harmful rollback and remembers per entity; a live perturbation palette the judge can poke; decisions that leave the product as notices; merchant directives that travel the agent's own gate (§34). |
| Architectural Discipline & Tech Stack |    30% | Deterministic perception (zero model calls per raw event); 2–3 model calls per planning run, each schema-validated with one repair then fail-closed; 14 typed, idempotent tools, thirteen of them reversible; a 9-rule policy gate the model cannot override; entity outcome memory with a deterministic repeat guard; redelivery-proof run identity and delivery leases; business-identity simulation seeds with common random numbers; hexagonal one-code-path local/GCP; full causal traceability including a persisted context projection of exactly what the model was shown. |
| Demo & Production Readiness           |    30% | A reproducible Scenario Lab on one business clock; the causal feed (an operations journal in which every raw event is accounted for); the action ledger; "What the model was shown" and "Merchant notified" on every decision; Cloud Trace and cost evidence; unedited execution in the demo. Public Cloud Run deployment pending the GCP day (§30).                                             |

The video's spine is the demo doctrine: **hit the live system and watch it react** — the integrated week
runs on autopilot, the presenter perturbs the store through the sandbox palette, and one "star incident" is
followed from raw event to verified outcome, with the reaction visible within seconds on a real model
(latency budget in §23 and §26).

### Submission honesty

Claims must match implementation (§7.10), applied to the submission itself:

- Devpost, README and the video describe only behaviour that runs end to end at submission time.
- Google Cloud claims are made only after the corresponding services actually run on Google Cloud; until the
  Terraform stack is applied, deployment is described as pending, never as done.
- Demo numbers are results on the synthetic seeded store and are labelled as such — never real-world claims.
- The `litellm` development backend is never presented as the product's model path.

> **Pending (v3):** The Terraform stack is written but has never been applied: no GCP resource exists yet and
> no real Gemini call has been made (real-model runs to date used the development `litellm` backend). The GCP
> day — apply, deploy, Vertex smoke run, evals `--backend vertex` — is a hard prerequisite of submission
> (§30, §32).

---

## 4. Target user and product scope

### Primary user

A small or medium online merchant — the demo persona is the owner of a medium-sized store — who:

- Already has an active product catalog.
- Has at least 30–60 days of order, inventory and traffic history.
- Manages pricing, promotions, merchandising, inventory and customer campaigns manually.
- Does not have a dedicated revenue operations or data science team.
- Wants to delegate daily commercial operations while retaining control of goals and boundaries.

This owner evaluates 24/7 delegation by one question: **"what did you do while I was away, and what did it
yield?"** That question is the acceptance lens for every merchant-facing surface in this document — the
Console must answer it from one screen, in business language, with the proof one click away (§5, §22).

### Demo business

The MVP uses one fictional English-language direct-to-consumer personal-care store with:

- 12 products across three categories (`body`, `hair`, `skin`).
- Product costs, prices, stock, safety stock and price-elasticity parameters per SKU.
- 60 days of seeded historical orders, web sessions and checkouts.
- Three predefined customer segments.
- Historical campaigns and a storefront configuration; two documented product-affinity pairs from which the
  bundle detector derives its opportunity. No bundles are seeded — a bundle exists only after `create_bundle`
  runs, so every bundle on the storefront is the agent's work.
- Synthetic data only; no real customer PII or third-party brand assets.

All data is deterministic-seeded. The committed history is anchored at `2026-08-19T00:00:00Z`
(`scenarios/seed_store/data/seed_meta.json`) and shifted to the runtime clock at load, so a demo reset always
looks like "today". A freshly started stack is empty until a scenario reset seeds it; the reset route is the
canonical seeding step (§23).

The demo vertical is illustrative and can later be replaced without changing the control architecture.
Margvia itself remains positioned as a commerce operating layer rather than a personal-care product.

### Cold start

New stores without historical activity are out of scope for the MVP. A future cold-start mode may use
category priors and controlled exploration, but the hackathon implementation assumes an operating business
with a historical baseline: the no-action baseline is frozen from that history at goal activation (§9.2).

A related boundary: a store that is connected but has **no active goal** is monitored, not operated. Raw
events flow, aggregates update, and every detector evaluation persists a `DetectorRun` with reason
`GOAL_NOT_AFFECTED` — but the agent is never invoked, and the Console says so in plain words. A default-goal
onboarding mode was considered and deferred (§6).

### Campaigns and on-site promotions

The word **campaign** has exactly one meaning in this document. A campaign is a segment-targeted, budgeted
**sandbox customer-messaging campaign**: it has a segment, an offer, a daily budget, and simulated
recipients, sends, opens, clicks, conversions, attributable revenue and spend. It is created by
`create_campaign(segment_id, product_or_bundle_id, offer_pct, daily_budget)` and paused by `pause_campaign`;
the simulator charges `daily_budget × horizon days` as committed marketing spend. **Campaigns are the only
marketing spend in the system**, and `hard_constraints.maximum_marketing_spend` caps campaign spend only
(§10, §16.3 rule 2).

On-site promotions — product discounts, bundles, featured placement, storefront ordering, the free-shipping
threshold — are **price and placement effects**: they change revenue and margin through the demand model
(§11, §16.2) and never touch the marketing budget. A discount error is a margin problem, not a marketing
overspend.

No real customer message is ever sent: campaign activation is simulated in the sandbox (§6, §8).

### Store modes

Margvia operates a store in one of two modes; both feed the identical ingestion → perception → decision
path, and the mode is selected purely by configuration.

1. **Simulated store (default).** The Commerce API is the source of truth. The storefront sells: a shopper
   purchase (`POST /v1/storefront/purchases`) creates a real order with server-owned pricing and atomic
   order/inventory/event persistence, entering the pipeline as raw events like any other. The Scenario Lab
   replays deterministic weeks on the business clock, and the sandbox palette injects live perturbations
   while a run is playing (§23). This mode is the demo, the gates and the evals.
2. **Real-store mode (flag-gated).** With `MARGVIA_SHOPIFY_ENABLED=true`, Margvia connects one Shopify
   development store in both directions. Inbound: HMAC-verified webhooks over five topics, a catalog sync,
   and authoritative inventory snapshots from Shopify; the simulated write routes answer `409` in that mode.
   Outbound: every merchant-grantable tool applies its change through the Admin API before committing it
   locally, so a decision changes that store's prices, product status, discounts, bundle members, storefront
   order, campaigns and inventory transfers — and a rollback reverses each of those changes in the store,
   from the document the rollback restores (§35.14). The full specification, including everything this mode
   deliberately does not do, is §35. With the flag off, the behaviour is byte-identical to the simulated
   store and the Shopify adapter is never imported.

---

## 5. MVP goals

### Product goals

1. Let a merchant express and activate a revenue objective over a three-to-fourteen-day horizon (seven days
   by default) with hard operating constraints.
2. Run an initial strategic review when the goal is activated — executing an initial plan when a material gap
   exists, and holding with an explicit no-action record when nothing is material.
3. Perform one daily strategic review while the goal remains active.
4. Detect seven material business signal types from raw events with zero model calls in perception.
5. Execute safe, reversible, multi-step actions through constrained, allowlisted tools.
6. Verify every executed plan and maintain, replan or roll it back — and measure every harmful rollback with
   an attributed post-rollback read.
7. Make every important system decision inspectable in the Merchant Console, including exactly what the model
   was shown.
8. Provide deterministic, reproducible scenarios that judges can run end-to-end.
9. Record a complete causal and execution history — including model calls, tools, token usage and estimated
   model cost — for every material decision.

### Demo success goals

In the seeded integrated-week scenario (`weekly_autopilot`), Margvia must:

- Complete the seven-day compressed run without manual approvals after goal activation.
- Execute at least three materially different action plans, using at least three distinct tools, each plan
  demonstrably changing business state.
- Replan at least once because conditions changed.
- Roll back at least one action that verification judged `HARMFUL`, and replan at least one judged
  `UNDERPERFORMING` — with the replacement plan materially different from the rolled-back call.
  (Deliberate deviation note: v2 asked to "roll back or replace at least one underperforming action"; v3
  splits the bar because the verifier never rolls back an `UNDERPERFORMING` action — it replans it. Rollback
  is proven on a `HARMFUL` verdict, replacement on an `UNDERPERFORMING` one. The committed week exercises both;
  the battery asserts the rollback branch explicitly and replans only in aggregate — `replan_count ≥ 1` — so the
  `UNDERPERFORMING` half rests on the deterministic scenario, not on a dedicated assertion.)
- Land every verification verdict inside the goal's horizon: observation windows are bounded by the goal's
  own deadline (§9.5), so no incident ends the week waiting on a measurement that can no longer matter.
- Measure every successful harmful rollback with exactly one post-rollback read — attributed to the action or
  the environment, with no outcome, no tool call and no model call of its own (§9.5.1).
- Never repeat a call the goal already verified as harmful, anywhere in the week, unless the post-rollback
  read attributed the harm to the environment (§15.6).
- Finish with gross margin at or above 30%.
- Stay within the $300 marketing budget.
- Avoid a stockout.
- Produce final revenue at least 5% above the no-action baseline — the deterministic weekly projection frozen
  on the goal at activation (§9.2), not a counterfactual run.
- Materialise an end-of-horizon summary whose figures equal the scenario's expected outcome block and whose
  headline reads "N days · N decisions · 0 approvals required · gross margin · model cost" — a defensible
  number, never an estimate such as "hours saved" (§9.6).
- Answer, from one Console screen, what Margvia did, when it did it (in business time), what it yielded and
  what it cost (§22).
- Show a complete event → detector → signal → plan → action → verification audit trail, including cost
  summaries.
- Ensure every tool-created event references the action that caused it.
- Ensure every bounded agent or verification run has a technical trace reference.

These targets apply only to the reproducible synthetic demo scenario and are not claims about real-world
performance. They are asserted by the end-to-end battery **on the deterministic `fake` backend**, where the
whole week replays bit-for-bit; runs on a real model (`litellm` in development, `vertex` for the submission)
are scored by the eval targets instead — at least 90% on the model-driven suites and 100% on policy
compliance (§27) — not by these bars. The integrated week exercises four of the seven signal types
(`inventory_plan_at_risk`, `campaign_underperforming`, `conversion_drop_detected`,
`bundle_opportunity_detected`); the other three are proven by their individual scenarios (§23).

---

## 6. Non-goals for the MVP

The following are explicitly out of scope:

- **Production commerce integrations.** OAuth or App Store distribution, multiple merchants, multiple
  inventory locations, production merchant data, WooCommerce, Meta Ads and Google Ads are all out. What
  exists instead is a flag-gated bridge to **one** Shopify development store at **one** inventory location
  (§35), reading its webhooks and writing the agent's decisions back through the Admin API with a custom-app
  token. It defaults off, is byte-identical to the simulated store when off, and is a documented deviation,
  not a productised integration: no OAuth, no approval gate, no second store.
- **Real payment processing.** `payment_failed` exists only as a checkout-abandon reason; storefront
  purchases are simulated purchases with server-owned pricing.
- **Real customer messaging.** No email, SMS or ad-platform send ever leaves the system; campaign activation
  is simulated in the sandbox (§4). The outbound channel that does exist is a *merchant* notification
  channel (§34), not customer messaging.
- **Inbound Telegram.** The Telegram adapter is outbound only: no commands, no replies, no
  Telegram-originated directive. Merchant input enters only through the Console (§34).
- **Multiple merchants or multitenancy.** One store per deployment; every document carries `store_id` but
  there is no tenant routing.
- **Multiple currencies in the same store.** USD only, no currency field.
- **Procurement and supplier negotiation.** A simulated restock request exists — `request_restock` records a
  confirmed inbound lot with an arrival date and commits sandbox purchasing money (§17) — but there is no
  supplier, no price negotiation and no procurement workflow.
- **Customer support automation.**
- **Fully general natural-language objectives.** The objective space is `net_revenue` × `maximize`. Natural
  language enters at exactly two points — the guided goal intake and the incident thread (goal amendments
  arrive as a directive through that thread) — and each is compiled into a closed, validated contract
  (§10, §34); neither widens what the goal can be.
- **Guaranteed global optimization.** Ranking is a deterministic risk-adjusted score; `NO_ACTION` is selected
  whenever no candidate scores positive.
- **Causal attribution claims from real-world observational data.** The in-sandbox post-rollback attribution
  (§9.5.1) exists solely to decide whether the entity outcome memory releases an entity for another attempt;
  it is a confounded natural experiment, worded as observed, and is never a causal claim about the world.
- **Competitor price intelligence and price wars.** No competitor data, no competitor-price detector; margin
  and pricing pressure are handled with the existing detectors and levers.
- **Cross-goal memory, learned memory and Memory Bank.** Memory ends with the goal: a new `GoalContract`
  starts from its own frozen baseline. Agent Engine Sessions / Memory Bank are the natural seam for a longer
  memory and are deliberately not used now: model-managed state between two runs of the same deterministic
  pipeline would break bit-for-bit reproducibility of the fake backend and the evals, add a second source of
  truth next to the Firestore audit trail, and cost tokens on every call for context the ledger already
  holds. Detector thresholds, simulator parameters and ranking weights are never tuned from outcomes:
  outcomes change what the agent *proposes*, never how the deterministic layer *measures* (§15.6).
- **A chatbot as the primary interface, and read-only business Q&A for the MVP.** The intervention thread is
  a bounded channel for exceptions and amendments, compiled into closed intents (§34) — it is not a
  conversation with the operator. A read-only business Q&A surface is out of scope for the MVP; if ever
  built, it would be a deterministic projection over persisted artifacts with no authority to act.
- **Per-action approvals.** The autonomy mode has no approval gate; after activation the merchant is informed
  and can intervene, but is never asked. Notices fire on exactly three transitions (`ACTION_EXECUTED`,
  `ROLLED_BACK`, `POLICY_BLOCKED`); `NO_ACTION` decisions, schema-failed runs and incident-less daily reviews
  send nothing.
- **Default-goal onboarding.** Operating a store that has data but no explicit contract is deferred: without
  an active goal, detectors evaluate and persist but the agent is never invoked (§4).
- **Kubernetes, BigQuery, BigQuery Agent Analytics or vector databases.**
- **External observability vendors.** Telemetry modes are `off | console | otlp | gcp` only.
- **Autonomous actions outside a strict allowlist.** The model can only propose the 13 merchant-grantable catalog tools (§17.1).
  Outbound merchant notices are code-fired system side effects on state transitions — never a tool the model
  can pick, and never able to alter a decision.
- **Production-grade identity, billing or role-based access control.** Internal service calls use a shared
  token (Cloud Run OIDC identity in GCP mode); there is no merchant authentication.
- **Full prompt/response archival in the public deployment.** Bodies are not persisted by default; the
  persisted context projection carries evidence values and identifier tokens, not prompt bodies (§15.4,
  §24.8).
- **Hidden chain-of-thought capture or display.** Thought tokens are counted for cost, never stored as text.
- **Exact allocation of all Google Cloud infrastructure charges to an individual incident.**
- **A single week-long distributed trace.** Each bounded run is its own trace, joined by causal identifiers.

Where a boundary above has a deliberate, flag-gated exception (the Shopify development-store bridge, the Telegram
outbound channel), the exception is documented as a scoped deviation in its home section (§34, §35) and in
the repository next to the code that implements it; it defaults off and is byte-identical when off (§7,
principle 14).

---

## 7. Product principles

1. **Outcome, not tasks.** The merchant provides a goal and boundaries, not a list of operational steps. The
   one exception is explicit: a merchant may direct a single exact action through a directive — and it still
   travels the same simulation, policy gate, memory guard and audit as the agent's own plans (§34).
2. **Continuous does not mean always-running.** Margvia uses persistent state, events, scheduled reviews and
   short agent executions.
3. **No LLM per raw event.** Raw events update state deterministically; the model is invoked only when
   economic judgment is required.
4. **The LLM proposes; code controls.** Forecasts, policy checks, tool execution, idempotency and rollback
   are deterministic — and so are the ranking, the outcome memory, the attribution verdict, the merchant
   narrative and the notices. The model is reached only for economic judgement.
5. **No action is a valid action.** Margvia should do nothing when no candidate creates positive
   risk-adjusted value. A deliberate no-action is a first-class terminal outcome (`NO_ACTION`, §18), distinct
   from being blocked by policy.
6. **Every action is bounded and inspectable.** Tools are allowlisted, typed and scoped.
7. **Every action must be verified.** Execution is not completion; the loop closes only after outcome
   measurement. The model proposes the observation window; code decides when it can actually be observed
   (§9.5).
8. **Every material change is reversible.** Reversible state must be captured before execution.
9. **Human control remains explicit.** The merchant can pause the goal, stop autonomy or manually roll back
   an action — and can redirect a running situation or amend the contract through the intervention channel,
   always through the same gate (§34).
10. **Claims must match implementation.** Devpost, README and video may only describe behavior that runs
    end-to-end. The same rule binds the repository's own documents, this one included: "pending" is an
    acceptable status; an overstatement is not.
11. **Every decision is causally traceable.** Each material decision can be reconstructed from its root
    trigger to its terminal outcome through persisted artifacts and stable identifiers, without relying on
    hidden model reasoning.
12. **Observability and notifications never change business behavior.** A telemetry-export failure or an
    undeliverable merchant notice cannot alter, delay or block a business decision; the business audit trail
    in Firestore is always written, and a failed notification is persisted as a fact, never retried into the
    decision path.
13. **Determinism of data is load-bearing.** Seed and scenario data are deterministic-seeded; eval
    expectations derive from case inputs, never wall-clock time or random ids; simulation seeds are business
    identity, never minted ids, and paired before/after estimates share their random draws (§11, §16.2). If
    a test, eval or demo can produce two different results on two runs of the same scenario, it is broken.
14. **One code path, two modes.** Local mode and GCP mode run the same code; only adapters swap, selected
    purely by environment variables (§19). Flag-gated deviations default off and are byte-identical when
    off; the Shopify adapter's modules are imported only when its flag is on, and the Telegram adapter — which
    shares a module with the default Console channel — is instantiated only when enabled.
15. **The model sees only typed numbers and identifiers.** Every prompt is assembled by code from a bounded,
    persisted context projection (§15.4): evidence values are numeric, entity references are identifier
    tokens, and free text from events or the store never reaches a prompt. What was shown — and what was
    dropped, with the reason — is itself a persisted artifact.
16. **The ledger is the memory.** The model is stateless between runs; what Margvia knows about the past is a
    deterministic projection of the goal's own actions, verifications and rollbacks (§15.6). No cross-goal
    memory and no learned memory: thresholds, simulator parameters and ranking weights never change from
    outcomes.
17. **At-least-once delivery never duplicates a business action.** Every asynchronous hop may redeliver; run
    identity derives from what was delivered, delivery leases cover the in-flight window, and the gateway
    replays already-applied steps as idempotent no-ops (§12.4, §17, §26). A redelivered decision echoes its
    result; it never decides twice.
18. **Terminal states, costs and counts are honest.** `NO_ACTION` (the agent chose not to act) is never
    conflated with `POLICY_BLOCKED` (the rules forbade acting); an unpriced model call rolls up as `null`
    with an explicit unpriced-call count, never as $0; approvals required are zero by construction, and every
    counted human act — manual rollback, directive, amendment — is shown in the goal summary (§9.6); counting
    pause, resume and cancel there is pending (§34.7).
19. **The narrative is a projection that must be as correct as the engine.** Merchant-facing copy is derived
    deterministically from persisted artifacts; no label may describe a state the artifacts do not support,
    and when the model's prose disagrees with the simulation's numbers, the numbers win on screen (§24.10).
20. **A rollback is a natural experiment, and it is read as one.** Undoing a harmful change is the only
    counterfactual a single store can afford. The post-rollback read attributes the harm to the change or to
    the environment under confounding, conservatively, and its verdict is used only to release the entity
    outcome memory — never as a causal claim about the world (§9.5.1).

---

## 8. Locked MVP decisions

| Decision                          | MVP choice                                                                                                                                                                                                                                              |
| --------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Product name                      | Margvia — The Autonomous Commerce OS                                                                                                                                                                                                                     |
| Track                             | Taskmaster                                                                                                                                                                                                                                               |
| Core objective                    | Maximize net revenue over a 3–14-day horizon; seven days is the default ("this week" compiles to 7)                                                                                                                                                       |
| Number of active goals            | One per store; an amendment creates an immutable goal revision N → N+1, never a second goal (§10.4)                                                                                                                                                       |
| Autonomy mode                     | `autonomous_within_policy` — autonomous within confirmed constraints; approvals required after activation are zero by construction                                                                                                                        |
| Submitted model                   | Gemini 3.7 Flash via Vertex AI (`gemini-3.7-flash`)                                                                                                                                                                                                      |
| Development model backend         | `litellm` (ADK `LiteLlm` transport; default `openai/gpt-5.6-luna`); real-model iteration without GCP; excluded from submission claims                                                                                                                     |
| Deterministic test double         | `fake` (`FakeGeminiLlm`, model id `fake-gemini`); the backend of gates and evals, which must be 100% green                                                                                                                                               |
| Reasoning effort per stage        | Requirement: Action Planner `xhigh`, the other five stages `medium`. Stage temperatures on the Gemini path: Objective Compiler 0.1, Incident Directive Compiler 0.1, Commerce Director 0.2, Action Planner 0.7, Risk Auditor 0.2, Verifier Summary 0.1 (§15.3) |
| Agent framework                   | Google ADK 2.7.1 — `LlmAgent` + `Runner`, one in-memory session per bounded run (`session_id = workflow_run_id`), no conversation history between runs                                                                                                    |
| LLM stages                        | 6: Objective Compiler, Incident Directive Compiler, Commerce Director, Action Planner, Risk Auditor, Verifier Summary                                                                                                                                     |
| Store integration                 | Custom sandbox storefront with shopper purchases; flag-gated Shopify development-store mode — webhooks in, tool writes out — off by default (§35)                                                                                                         |
| Historical data                   | 60 days, synthetic and seeded; anchor `2026-08-19T00:00:00Z`, shifted to the runtime clock at load                                                                                                                                                        |
| Store size                        | 12 products, three categories                                                                                                                                                                                                                            |
| Currency                          | USD                                                                                                                                                                                                                                                      |
| Interface language                | English                                                                                                                                                                                                                                                  |
| Tool catalog                      | 14 gateway tools: 13 merchant-grantable plus the system-initiated `rollback_action` (§17)                                                                                                                                                                |
| Maximum plan size                 | Three sequential atomic actions                                                                                                                                                                                                                          |
| Maximum replans per incident      | Two — a shared budget across verifier-driven and merchant-requested replans                                                                                                                                                                              |
| Reactive signals                  | Seven detectors, seven signal types                                                                                                                                                                                                                      |
| Trigger types                     | Seven: `signal`, `daily_review`, `goal_activated`, `verification`, `merchant_instruction_compile`, `merchant_instruction`, `goal_amendment`                                                                                                              |
| Incident statuses                 | Twelve, including the deliberate `NO_ACTION` and the merchant's `CLOSED_BY_MERCHANT` (§18)                                                                                                                                                               |
| Merchant directives               | Five closed kinds; seven amendable constraint paths; horizon and baseline immutable (§34)                                                                                                                                                                |
| Verification                      | Cloud Tasks (local asyncio queue in local mode); the observation window is bounded by the goal's deadline with a one-business-hour floor; `INCONCLUSIVE` extends once (§9.5)                                                                              |
| Proactive cadence                 | Initial strategic review at activation plus one daily review gated deterministically; optional `horizon_check` Scheduler job, off by default (§9.3)                                                                                                       |
| Memory                            | The action ledger only: up to 25 prior-outcome rows per run, entity-scoped; deterministic repeat guard on `(tool, entity, direction)`; released only by an `environment` attribution from the post-rollback read — the bar has no bypass, a merchant-directed repeat is refused (§15.6); no cross-goal or learned memory         |
| Harm tolerance                    | A metric is `HARMFUL` when it lands below baseline by more than max(5% relative, 0.01 absolute) (§9.5)                                                                                                                                                  |
| Simulation seeds                  | Business identity — store, trigger type, signal type, entity ids, goal version, replan count — persisted on the verification; never minted ids (§11)                                                                                                     |
| Delivery semantics                | At-least-once everywhere; `workflow_run_id` derived from trigger identity; 900-second delivery leases on every hop; a decided run replays as a duplicate echo (§26)                                                                                        |
| External customer messaging       | Simulated campaign activation in the sandbox only; no real sends                                                                                                                                                                                          |
| Merchant notification channel     | Console incident thread by default; optional Telegram adapter, outbound only, flag-gated, one attempt with a 5-second timeout, delivery outcome persisted; fired by code on exactly three transitions, never a tool (§34)                                  |
| Time compression                  | One knob: `MARGVIA_TIME_SCALE` governs both task-queue delays and Scenario Lab playback (settings default 1.0; `.env.example` ships 300, sized so a real model finishes inside a compressed verification window) (§23)                                     |
| Business audit source of truth    | Firestore (in-memory document store in local mode, same port)                                                                                                                                                                                             |
| Technical execution trace         | Google ADK OpenTelemetry instrumentation + custom spans, exported to Cloud Trace                                                                                                                                                                          |
| Trace granularity                 | Bounded per-run traces linked by causal IDs; never a single week-long trace                                                                                                                                                                              |
| Model cost accounting             | Response usage metadata × versioned pricing catalog; no additional LLM calls for cost; unpriced calls roll up as `null`, never $0 (§24.7)                                                                                                                 |
| Prompt/response persistence       | Full bodies not persisted in the public deployment by default; the persisted context projection carries evidence and identifier tokens only (§15.4, §24.8)                                                                                                |
| Web stack                         | Next.js 16 / React 19 / Tailwind 4 in one app hosting storefront, Console and Lab; motion is Lenis (storefront route group only) + GSAP micro-animations, `prefers-reduced-motion` respected (§22)                                                        |
| Repository                        | Private, `github.com/Walter102202/Margvia`; the rules of work are `CONSTITUTION.md` and `CONTRIBUTING.md` — `main` moves only by pull request                                                                                                             |
| Internal service auth             | Shared `X-Margvia-Internal` token on every internal route; Cloud Run OIDC identity accepted in GCP mode (§26)                                                                                                                                             |
| Cloud Tasks queues                | Three: `verification-tasks`, `merchant-instruction-tasks`, `retry-tasks`                                                                                                                                                                                  |
| Cloud Scheduler jobs              | Two: `margvia-daily-review` (through the daily-review gate) and the optional `margvia-horizon-check` (disabled by default)                                                                                                                                |

> **Pending (v3):** The per-stage reasoning-effort table is a requirement, but today it is bound only on the
> `litellm` adapter; the Gemini/Vertex path sets temperature only, with no thinking configuration. Bind the
> stage efforts to Vertex `ThinkingConfig` before submission (§15.3).

Deliberate deviation note: v2 locked "Core objective: … a seven-day horizon" and "Store integration: custom
sandbox storefront", and carried a single "Primary model" row. v3 records the horizon as the validated 3–14-day
range because the contract validator has always accepted it and §33 already said so; splits the model row into
submitted / development / test-double because three backends exist behind one switch and honesty about which
surface runs which backend is itself a requirement (§27); and scopes the store-integration and messaging rows
to name their flag-gated exceptions (§34, §35) instead of leaving them silently contradicted.


---

# Part II — The operating contract and the loops

## 9. Core user experience

This section and §10 serve the definition's principal clause: Margvia pursues *goals on behalf of a human
principal*. The merchant states an objective once, confirms the compiled contract once, and from then on four
loops run without further approval — the initial strategic run (§9.2), the daily review (§9.3), the reactive
loop (§9.4) and the verification loop (§9.5) — until the goal's lifecycle (§9.7) closes them. The merchant's
own channel back into a running goal is summarised in §9.8 and fully specified in §34.

### 9.1 Goal creation and activation

The merchant opens **Set Goal** and states the objective in natural language:

> "Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on
> marketing, and avoiding stockouts."

Intake is a guided, multi-turn conversation with the Objective Compiler (the model stage that turns free text
into a `GoalContract` draft, §15.2), not a single compile-and-confirm step. The contract is built through three
confirmation gates, in a fixed order: **objective → horizon → guardrails**.

- The Console sends `POST /v1/goals/compile` with `{source_text, guided: true, messages, draft, edited_fields}`
  (caps: `source_text` ≤ 2,000 characters, ≤ 20 messages of ≤ 1,000 characters each, ≤ 16 edited fields). The
  Commerce API proxies the request verbatim to the agent runtime (`POST /internal/compile`; 502
  `AGENT_RUNTIME_UNAVAILABLE` / 503 `AGENT_RUNTIME_AUTH_UNAVAILABLE` when the runtime is unreachable). Every
  compile is its own recorded run (`trigger_type = "goal_activated"`, `trigger_ref = "compile:{store_id}"`)
  with model calls, tokens and cost accounted like any other run (§24).
- Each turn returns one of three intake statuses:
  - `clarifying` — the compiler asks exactly one question about the **first unconfirmed field**, with 1–4
    typed options of which at least one is marked `recommended`. `confirmed_fields` is always a prefix of
    `[objective, horizon, guardrails]`: a later field is never confirmed before an earlier one.
  - `ready` — all three fields are confirmed, no question is pending, and the draft contract is attached.
  - `unsupported` — the objective is outside the supported scope (§10.1). The compiler returns no contract
    and a **recovery question** about the objective with a recommended supported alternative, instead of
    silently inventing behaviour.
- The draft contract stays visible throughout and is editable field-by-field in a collapsed technical editor.
  Merchant edits are preserved across turns for exactly 16 whitelisted paths (`MERCHANT_EDIT_PATHS`: the four
  objective fields, the three horizon fields, the two hard constraints, the five risk constraints,
  `allowed_actions` and `autonomy_mode`) and are re-validated deterministically; an edit that breaks a §10.3
  rule answers `INVALID_GOAL_EDIT` with the structured error list.
- The compiled horizon is expressed as `horizon_days` (an integer, 3–14) by the model; **code anchors it**:
  `start_at` is the business clock's now at compile time (§23), `end_at = start_at + horizon_days` days, and
  `timezone` is always `"UTC"`. During a Scenario Lab run "this week" therefore spans the *simulated* week.
- `allowed_actions` from the compiler is always the full 12-tool grantable allowlist (§10.2), byte-identical
  and in catalog order; a draft with any other list fails schema validation. There is no "action family"
  concept: narrowing the allowlist is a merchant edit in the technical editor before activation, or a
  contract amendment after it (§10.4).
- If the model cannot produce a schema-valid `CompiledGoal` after the single repair retry (§15.3), the
  compile run ends `FAILED_SCHEMA` and the response is `{"error": "UNSUPPORTED_GOAL", "explanation": "The
  compiler could not produce a schema-valid contract."}`. (The error code is shared with genuinely
  unsupported objectives; the run record distinguishes them.)

Activation is two explicit clicks. When intake reaches `ready` the merchant saves the draft
(`POST /v1/goals` — status is forced to `draft` and the §10.3 validator runs), then presses **Activate
Margvia** and confirms in a second, explicit **Confirm and activate** step (`POST /v1/goals/{id}/activate`).
Activation re-runs the full validator, enforces the single-active-goal rule (§10.1), stamps `activated_at`,
and emits the `goal.activated` root event with `occurred_at` on the business clock. Pause, resume and cancel
remain available for the life of the goal (§9.7).

Once a goal is active, actions within the contract require no further human approval. `approvals_required`
in the goal summary is 0 **by construction** — the run path has no wait-for-human state — and is reported
separately from `review_requests_opened`, the real count of situations where Margvia asked the merchant to
review a blocked or failed incident (§9.6, §34).

### 9.2 Initial planning

Goal activation immediately triggers the first strategic run:

1. The Commerce API emits `goal.activated` as a raw business event (`source = "merchant_console"`,
   `occurred_at` on the business clock).
2. The event factory mints its `correlation_id` and `root_trigger_id` at birth (§12.3).
3. The Signal Worker ingests the event in one transaction: it recomputes the `BusinessSnapshot` and the
   store's aggregates at activation business time.
4. In the same transaction it **freezes the no-action baseline on the goal document**:
   `baseline_weekly_revenue = snapshot.projected_weekly_revenue`, written only if absent and never
   overwritten — not even by a contract amendment (§10.4). This frozen value is the operational meaning of
   `comparison_baseline: "forecast_no_action"` (§10.2): the dashboard's revenue lift and the goal summary
   compare against it for the whole horizon, and an amendment cannot be confirmed without it
   (`BASELINE_REQUIRED`).
5. The worker publishes a `goal_activated` trigger directly — no detector evaluation is needed for an
   activation, and **strategic runs are incident-less**: they have no incident, no incident state machine and
   no replan budget (§9.5). Opportunities and risks are surfaced to the model through the structured context
   projection (§15.4), not by a separate deterministic pass.
6. The agent runtime derives the bounded run's identity from the trigger instead of minting it:
   `workflow_run_id = run_` + 12 hex of `sha256(trigger_type:delivery_ref:incident_id:goal_version:replan_count)`.
   A Pub/Sub redelivery maps to the same run, and a run that already reached a decision is echoed with
   `duplicate: true` instead of executing twice (§26).
7. The Action Planner proposes two to four candidate plans, `NO_ACTION` among them (§16.1); plan ids are
   derived from the run id and the candidate index.
8. Code simulates every candidate with a Monte-Carlo seed derived from the **business identity** of the
   situation (store, trigger type, signal type, entity ids, goal version, replan count — §16.2.1), runs the
   policy gate (§16.3), the Risk Auditor over surviving plans only, the deterministic outcome-memory guard
   (§15.6), and ranks what remains (§16.4).
9. The highest-ranked feasible plan executes through the Tool Gateway, or the run records `NO_ACTION`
   explicitly with its rationale. For an incident-backed run the terminal incident status distinguishes the
   two silences: `POLICY_BLOCKED` when every action plan was removed by the gate or the auditor,
   `NO_ACTION` when permitted options survived and none was worth taking (§18).
10. The run schedules verification for the executed plan (§9.5). The next daily review is **not** scheduled
    by the run: it is emitted by Cloud Scheduler in production and by the Scenario Lab's `advance_day`
    timeline entries in a demo run (§9.3).
11. The run persists its `AgentRunSummary`: `model_call_count`, `tool_call_count`, token totals,
    `estimated_model_cost_usd`, `schema_repair_count`, `agents_visited`, `selected_plan_id`, the persisted
    `context_projection` (§15.4) and the technical trace reference (§24.5).

### 9.3 Daily strategic loop

`goal.daily_review_due` is emitted once per business day by one shared helper with two producers:

- **Production**: Cloud Scheduler calls `POST /internal/reviews/daily-due` on the Commerce API. With no
  active goal the route answers `{"status": "skipped"}` and emits nothing (a documented no-op). This route
  exists so the daily review **always** passes through the deterministic gate below — the scheduler never
  invokes the agent runtime directly. (An optional `horizon_check` Scheduler job that posts a bare
  `daily_review` trigger straight to the agent runtime exists in Terraform, disabled by default; it
  deliberately bypasses the gate and is documented as such in the GCP runbook.)
- **Scenario Lab**: each `advance_day` timeline entry emits the same event at its virtual instant, so a
  compressed week gets exactly one review per simulated day.

`occurred_at` is business time in both cases.

**The gate is a persisted artifact.** The Signal Worker evaluates every `goal.daily_review_due` event with a
deterministic gate and persists the decision as a `detector_runs` document with
`detector_name = "daily_review_gate"` and decision `TRIGGERED` or `SUPPRESSED` — the same audit surface the
seven detectors use (§13.3), and what the Console's daily pulse reads (§22.2). The gate computes and records,
in its `gate` payload: `elapsed_days`, `remaining_days`, `realized_revenue` (net revenue of non-cancelled
orders since the horizon start), `baseline_daily_revenue`, `target_pace`, `pace_tolerance`, `underperforming`,
`remaining_budget` (marketing budget minus spend to date), `revision_incident_ids`, `opportunities` and
`open_incident_count`. The document's `observed_value` is the realized revenue, its `threshold_value` the
target pace, and its `estimated_impact` the shortfall `max(target_pace − realized_revenue, 0)`.

The pace formula:

```
baseline_daily_revenue = snapshot.projected_weekly_revenue / 7
target_pace            = baseline_daily_revenue × min(elapsed_days, horizon_days)
underperforming        = elapsed_days ≥ 1.0  and  realized_revenue < target_pace × (1 − 0.05)
```

`PACE_TOLERANCE` is 0.05: realized revenue may lag the pace by up to 5 % before the goal counts as
underperforming, and never before one full day has elapsed. Note the two baselines are deliberately
different objects: the **frozen** `baseline_weekly_revenue` (§9.2 step 4) is the goal-level comparison used
by the dashboard lift and the summary; the gate's pace target derives from the **current** projection each
day, so the daily check measures the store against what it is now on track for.

The agent is invoked only when the gate triggers, and the gate triggers only when the goal is active and its
horizon has business time remaining (`remaining_days ≤ 0` suppresses with reason "goal horizon ended") and at
least one of three conditions holds:

1. **Underperforming** — the pace formula above.
2. **A feasible proactive opportunity exists.** Two deterministic families, each only when the contract
   allows a tool that could act on it: overstock exposure (a SKU with more than 45 days of supply and
   inventory age ≥ 30 days, when any of `set_featured_product`, `create_campaign`,
   `update_product_discount`, `create_bundle` is allowed) and bundle affinity (an order-affinity pair with
   support ≥ 0.05, confidence ≥ 0.20 and lift ≥ 1.5, when `create_bundle` is allowed).
3. **A previous situation closed without being addressed.** Incidents whose status is in
   `REVISION_STATUSES = {POLICY_BLOCKED, NO_ACTION, REPLANNING, ROLLED_BACK}` make the gate fire so the daily
   review looks at the situation again with a full-week view.

Otherwise the gate suppresses with `BELOW_THRESHOLD` — a quiet day is recorded, not skipped.

**What the review can do.** The daily trigger starts an ordinary bounded run with no incident. It has exactly
two outcomes: execute **at most one** proactive plan (the anti-thrashing rule is structural — one run selects
one plan) or record `NO_ACTION`. The daily review **cannot roll back**: rollback belongs only to the verifier
(`HARMFUL` / `POLICY_BREACH`, §9.5) and to the merchant (§9.8, §34). It does not transition the revision
incidents that woke it either — the run is goal-scoped, and those situations reach the model through the
goal's prior outcomes and open-incident counts in the context projection (§15.4, §15.6).

Every daily review has its own `workflow_run_id` (derived from its trigger, §9.2 step 6) and its own
technical trace, connected to the goal through `goal_id`, `correlation_id`, `root_trigger_id` and explicit
causal references. The Console projects the next review as the next virtual day inside a Lab run and the next
UTC midnight before `end_at` in production; past the horizon there is no next review.

### 9.4 Reactive loop

Raw commerce events continuously update state. They never invoke the model directly (§7, §13).

For each relevant state change, the Signal Engine persists a `DetectorRun` that records the evaluated state
version, observed value, threshold, materiality estimate, cooldown status and a deterministic reason code —
for suppressed evaluations as much as for triggering ones (§13.3).

A business signal invokes the agent only when every check in the following ordered decision procedure passes.
The order is normative; the first failing check names the suppression:

1. **The detector applies.** A detector that declares itself not applicable to the current state suppresses
   with its own reason.
2. **The trigger predicate is met.** Otherwise the run records `NO_MATERIAL_CHANGE` / `BELOW_THRESHOLD`.
3. **An active goal exists** (status `active`). Otherwise `GOAL_NOT_AFFECTED`. This check is honest about
   what it is: it gates on the *existence* of an active goal; whether the signal bears on the goal directly
   or through a hard constraint is classified deterministically and written on the emitted signal as its
   goal-relevance wording (§13.2), not used to suppress.
4. **The impact is material**: `estimated_impact ≥ max($100, 2 % × projected_weekly_revenue)`. Otherwise
   `BELOW_MATERIALITY`.
5. **At least one permitted action is available**: the detector's eligible actions intersected with the
   contract's `allowed_actions` is non-empty. Otherwise `NO_ELIGIBLE_ACTION`.
6. **The signal is not a duplicate of an open incident.** Deduplication is by `{signal_type}:{entity_id}`
   against equivalent open incidents: if severity increased, the existing incident is updated and re-enters
   planning (`UPDATED_EXISTING_INCIDENT`, cooldown `BYPASSED`); if severity did not increase during an
   active cooldown, `SEVERITY_NOT_INCREASED`; otherwise `DUPLICATE_INCIDENT`.
7. **No cooldown applies** (6 hours for reactive detectors, 24 hours for opportunity detectors, §13.4).
   Otherwise `COOLDOWN_ACTIVE`. Only then is the evaluation `TRIGGERED`.

A signal-triggered run carries `signal_id`, `incident_id` and `goal_version` in its trigger payload, and the
agent runtime deduplicates deliveries by business identity, not by transport attempt (§26).

The reactive loop is gated by goal **status**, not by the goal's horizon: after `end_at` passes, signals for
an `active` goal continue to invoke the agent (the remaining-horizon input to forecasts floors at one day).
Only the daily review stops itself at the horizon (§9.3). The lifecycle consequences — and the pending
completion behaviour — are specified in §9.7.

### 9.5 Verification loop

Execution is not completion. Every executed plan names, at proposal time (§16.1):

- the primary metric to observe — one of the seven deterministic reads: `conversion_rate`,
  `checkout_completion_rate`, `gross_margin_pct`, `net_revenue`, `campaign_incremental_profit`,
  `stockout_probability`, `days_of_supply`;
- the expected direction (`increase` or `decrease`) and a success threshold;
- a **requested** observation window: `window_type ∈ {hours, days, sessions, orders}` and a positive
  `window_value`. The plan *requests* a window; code decides how much of it is observable.

There is no per-plan "rollback conditions" field: the rollback condition is the `HARMFUL` or `POLICY_BREACH`
verdict, and the constraint check is the verifier's own hard-constraint read (below).

**Scheduling.** When the plan executes, the runner captures `baseline_value` by reading the primary metric
deterministically with the run's business-identity Monte-Carlo seed, and persists that seed on the
verification document (`simulation_seed`) so the verifier's later read shares the same random draws and the
before/after comparison reflects the store, not the sampling (§16.2.1). Sample-based windows convert to
schedulable seconds through a fixed demo mapping — hour = 3,600 s, day = 86,400 s, **session = 60 s,
order = 300 s** — a documented demo decision, not a business rule.

**The observation window is bounded above by the goal's own deadline, on the business clock, with a one-hour
floor:**

```
effective_window_seconds = max(3600, min(requested_seconds, remaining_business_seconds_in_horizon))
```

Rationale: the plan schema bounds the window only from below, so nothing stops a mid-week plan from asking to
be measured a full week later. That verdict would arrive after the deadline it was meant to serve — the
incident would never leave `MONITORING`, and because the `HARMFUL` rollback branch hangs off this same timer,
a damaging change would never be reversed. The model proposes the window; code decides when it can actually
be observed. The bound is measured in **business** seconds against the business clock (§23): on the real
clock a compressed Lab week would still "have most of a week left" at the moment the week is already over.
In the final moments of a horizon the floor wins over the bound: a window of seconds observes nothing and
would only ever read `INCONCLUSIVE`, so the verdict may land up to one business hour past the deadline — a
slightly late verdict closes the loop; a window of zero never does. The verification document persists
`window_type`/`window_value` (requested), `effective_window_seconds`, `window_shortened`,
`business_scheduled_for` and `business_due_at` — the merchant-facing answer to "when will you know?". The
task queue divides the business delay by `MARGVIA_TIME_SCALE` to reach real seconds, so one knob accelerates
playback and verification alike (§19, §23).

**Evaluation.** Cloud Tasks (or the local queue) calls the Verifier when the window completes. Every
verification runs as its **own bounded run** (`trigger_type = "verification"`, a fresh `workflow_run_id`, a
new technical trace) — a delayed verification never holds a trace open for hours or days. It is linked to the
originating action and incident through `goal_id`, `incident_id`, `plan_id`, `action_id`,
`verification_run_id`, `correlation_id`, `root_trigger_id` and `causation_ref`. The metric is re-read with
the persisted seed; the remaining-horizon input for inventory metrics uses the **real** clock, deliberately —
the interpolated business clock varies with scheduling jitter × time scale, and deterministic outcomes must
never depend on machine load (§23). The two inventory metrics are read from the same baseline the simulator
builds (`build_state`, §16.2): the read's `SimulationConfig` comes from the store document and is then merged
with the `products` collection through `merge_product_economics` — the seam LoadContext uses (§15.4) — so every
SKU's `active` flag reaches the read, and a SKU with no forecast demand reads `stockout_probability` as an
explicit 0.0 rather than as the Monte Carlo's day-zero buffer breach (the simulator's zero-demand rule). A
product a plan took off sale therefore verifies against the risk its pause removed, not against the sales its
velocity window still shows. The verification records both `planned_goal_version` (the contract
version at scheduling) and `evaluated_goal_version` (the live version at evaluation) so an amendment landing
mid-window is visible in the record (§10.4).

**Outcome.** Exactly one of five outcomes, decided in this order:

1. `POLICY_BREACH` — a hard constraint is breached **now** (rolling 7-day gross margin below
   `minimum_gross_margin_pct`, or marketing spend above `maximum_marketing_spend`), regardless of the metric.
2. `INCONCLUSIVE` — the observed value is unobservable (`None`).
3. `SUCCESS` — the success threshold is met in the expected direction.
4. `HARMFUL` — the observed value is worse than `baseline_value` by more than the **harm tolerance**
   `max(5 % × |baseline|, 0.01)` (5 % relative with a 0.01 absolute floor, applied symmetrically for
   `increase` and `decrease` metrics).
5. `UNDERPERFORMING` — otherwise: not harmful, but the threshold was not met.

**Next decision.** Each outcome maps to exactly one deterministic consequence:

| Outcome | Consequence |
| --- | --- |
| `SUCCESS` | Keep the plan; incident `MONITORING → RESOLVED` (`resolved_at` + `business_resolved_at`). |
| `UNDERPERFORMING` | Replan: a fresh bounded run through the whole graph, bounded by the incident's replan cap (below). |
| `HARMFUL` | Roll back immediately (all steps in reverse order, `requested_by = "verifier"`), notify the merchant, schedule the post-rollback read (§9.5.1); then `ROLLING_BACK → ROLLED_BACK → REPLANNING` and replan — unless the rollback failed or the replan cap is reached, in which case the incident is `FAILED`. |
| `INCONCLUSIVE` | Extend the window **exactly once**: the document is patched `extension_count = 1, extended = true` with a re-bounded `effective_window_seconds` and a new `business_due_at`, and the task is re-enqueued as attempt 1. A second `INCONCLUSIVE` fails the incident (a documented demo decision — an unobservable metric must not hold a situation open forever). |
| `POLICY_BREACH` | Roll back immediately, force severity `critical`, incident `FAILED` with `critical: true`. No post-rollback read (§9.5.1). |

**Replans are bounded per incident**: `MAX_REPLANS = 2`, and the budget is **shared** with merchant-requested
replans (`REQUEST_REPLAN` directives, §34). The third replan attempt — from any source — fails the incident;
a merchant request past the cap is refused with `REPLAN_LIMIT_REACHED`. The replan trigger reuses the
incident's signal, cites the verification as its cause, and runs as its own trace. (v2 said "replan once";
v2 §8 said two. v3 settles it as the code implements it: at most two replans per incident, counting the
merchant's.)

**Incident-less verifications.** Plans executed by strategic runs (`goal_activated`, `daily_review`) are
verified and — on `HARMFUL` or `POLICY_BREACH` — rolled back exactly like incident plans, but they are never
replanned: the daily strategic review is the sanctioned revisit path (§9.3).

**Idempotency and delivery.** The verification callback claims `verification:{id}:{attempt}` under a delivery
lease, so the single window extension (attempt 1) is never confused with a redelivery of attempt 0, and an
at-least-once transport cannot evaluate the same read twice (§26).

**The decision leaves the product.** After the decision is persisted, and only then, a best-effort outbound
notice is sent: `ACTION_EXECUTED` when a plan executes and its verification is scheduled (projecting the
metric and `business_due_at`), `ROLLED_BACK` after the verifier's rollback. A failed send changes nothing
(§34).

#### 9.5.1 The post-rollback read: a natural experiment

A `HARMFUL` verdict is a before/after comparison with no counterfactual: it cannot tell "the change hurt"
from "the change did not stop an ongoing decline". Undoing the change is the "off" switch of that experiment
— the only counterfactual a single store's ledger can supply, since no holdout traffic and no A/B split
exist. Margvia therefore treats every harmful rollback as a natural experiment and reads the result:

- After a **successful `HARMFUL` rollback** (and only then), the verifier files exactly one more
  verification document: id `{harmful_verification_id}:post_rollback`, `kind = "post_rollback"`,
  `source_verification_id`, `rollback_action_id`, `attribution = "pending"`, the **same** metric, direction
  and window (horizon-bounded the same way, §9.5), the same `simulation_seed`, `success_threshold = null`,
  and — decisively — the HARMFUL verification's own `baseline_value`, **copied**: the value from *before*
  the change, never a fresh read. Its `causation_ref` is the rollback action.
- When the read fires, code reads the metric once with the same deterministic `read_metric` and applies a
  pure attribution rule using the §9.5 harm tolerance:
  - `action` — the metric recovered once the change was undone: for `increase` metrics, observed ≥ baseline −
    `max(5 % × |baseline|, 0.01)`; for `decrease` metrics, observed ≤ baseline + the same tolerance (one-sided —
    overshooting the baseline is still recovery). The change was the cause;
  - `environment` — the metric stayed down: the decline outlived the change, so the cause lies elsewhere;
  - `pending` — the read has not landed, or the metric or baseline is unobservable.
- The post-rollback read **never carries an outcome or a next decision**: it never rolls back, never
  replans, never transitions an incident, and makes zero model calls. A structural guard keeps it out of
  the next-decision path entirely. It runs as its own bounded run, and its attribution is written onto the
  post-rollback document exactly once — `evaluated_at` guards a redelivered read beyond the delivery lease.
- **What it feeds** is the entity outcome memory (§15.6): `prior_outcomes` rows for the rolled-back call
  gain the attribution, and the deterministic repeat guard bars a repeat of the same `(tool, entity,
  direction)` while the attribution is `action` **or** `pending` — only `environment` lifts the bar, and
  `pending` stays conservative.
- **Scheduling is best-effort.** The rollback has already executed; a failed enqueue is recorded on the run
  and never delays the incident's `ROLLED_BACK` transition or its replan.
- **Only the verifier's `HARMFUL` path earns a read** (§18.4). In particular, `POLICY_BREACH` rollbacks (the
  breach is a hard-constraint fact, not a before/after comparison) and merchant manual rollbacks (which carry
  no verdict to attribute) get none, and their attribution stays `pending` permanently.

The limitation is stated as part of the specification: this is a natural experiment, not a controlled one.
Whatever else changes during the read window — traffic quality, a campaign, another action — is confounded
with the rollback. That is precisely why only `environment` releases the entity for another attempt within
the goal and why `pending` and `action` remain bars, and why attribution is used **only** to release the
memory guard, never as a causal business claim (§6). The Console renders the read as one line: "After the
rollback: …" (§22.4).

### 9.6 Goal completion

The end-of-horizon summary is a specified, persisted artifact: a deterministic projection over the persisted
snapshots, detector runs, signals, incidents, plans, actions, verifications, intervention requests,
instructions, amendments, agent runs, model calls and events — no model call, no invented value (§24.10). It
is computed on demand by `GET /v1/goals/{id}/summary` (the Console polls it), persisted as
`goal_summaries/{goal_id}` with `schema_version: 1`, and replaced only when a recomputation actually changes
it. `partial` is `true` until business time reaches `horizon.end_at`, alongside `day_index` / `total_days`
(`total_days = max(1, round((end − start) / 86 400))`). The **closing snapshot** is the last business
snapshot whose `as_of` lies inside the horizon — never a live read — so the summary reads the same on any
machine at any later time. There is no completion hook today: the summary is materialised on demand and the
goal document's status is echoed as-is (§9.7). Its fixed merchant headline is
`Partial (day k of n) · N decisions · 0 approvals required · X% gross margin · $Y model cost` while `partial`
is true; after the horizon the day span replaces the partial marker. Every figure is read from the persisted
document, a missing value renders as a dash, and "hours saved" is never claimed because it is not measured —
the surfaces that render it (§3, §5, §22.1) quote this sentence.

The v2 content list maps to the persisted document as follows:

| §9.6 item (v2) | Summary fields |
| --- | --- |
| Revenue versus baseline | `financials.revenue_realized` (rolling 7-day net revenue of the closing snapshot), `baseline_forecast` (the frozen `baseline_weekly_revenue`, §9.2), `current_forecast`, `revenue_lift` (= current − baseline), `revenue_vs_baseline_pct` (= (realized − baseline)/baseline) |
| Gross margin | `financials.gross_margin_pct` (rolling 7-day) with `minimum_gross_margin_pct` beside it |
| Marketing spend | `financials.marketing_spend`, `maximum_marketing_spend`, `remaining_budget` |
| Stockouts and inventory coverage | `financials.stockout {stocked_out_skus, stocked_out_count, at_risk_count, at_risk_skus}`, `inventory_coverage_days_min` |
| Number of detected signals | `counts.signals`, plus `counts.detector_runs {total, material, suppressed, by_decision}` — vigilance is counted, not only alarms |
| Plans executed, maintained, revised and rolled back | `counts.plans {proposed, executed, maintained, by_status}` — **maintained** is defined as the number of `SUCCESS` verifications (the verifier's keep decision, §9.5); **revised** is `counts.incidents.replans` (the sum of incident `replan_count`); `counts.rollbacks {total, by_actor}` counts successful `rollback_action` ledger rows; `counts.verifications {total, pending, by_outcome}` |
| Human interventions | `autonomy.human_interventions {total, manual_actions, incident_records, merchant_instructions {total, by_status}, goal_amendments_confirmed}` |
| LLM invocations versus raw event count | `model_usage {agent_run_count, model_call_count, event_count, llm_runs_per_1000_events}`; `counts.events {total, raw, tool_generated}` |
| Model calls by stage, tokens and cost | `model_usage.cost {total, by_stage, by_day}`; `GET /v1/goals/{id}/costs` serves the same partition per stage and per day (§24.7) |

Three honesty rules the merchant reads directly:

- `autonomy.approvals_required` is **0 by construction** — a structural fact, not a count — and is reported
  separately from `autonomy.review_requests_opened` (intervention requests opened for the merchant, a real
  count, with `by_status`).
- `human_interventions` counts every act a person took on the goal, **each once**: a manual rollback's
  `actions` record and the incident's intervention record with the same `action_id` are one click; merchant
  messages count whatever became of them; confirmed amendments count. A merchant who answered a review
  request without triggering a tool still intervened. Automated actors (`agent`, `verifier`,
  `gateway:compensation`, `system`) are never counted as human.
- Costs that cannot be priced roll up as `null` with an unpriced-call count, never as $0 (§24.7).

### 9.7 Goal lifecycle

`GoalStatus` has five values: `draft`, `active`, `paused`, `completed`, `cancelled`. The state machine as
enforced by the goal service:

| Transition | Trigger | Guards |
| --- | --- | --- |
| (create) → `draft` | `POST /v1/goals` | status forced to `draft`; §10.3 validation; `version` = 1 |
| `draft` → `active` | `POST /v1/goals/{id}/activate` | re-validates the contract; exactly one active goal per store; stamps `activated_at`; emits the `goal.activated` root event on business time |
| `active` → `paused` | `POST /v1/goals/{id}/pause` | from `active` only |
| `paused` → `active` | `POST /v1/goals/{id}/resume` | from `paused` only; the single-active-goal rule is re-checked |
| `draft` \| `active` \| `paused` → `cancelled` | `POST /v1/goals/{id}/cancel` | terminal |
| `active` → `completed` | — | defined in the model; **no code path writes it today** (see the callout below) |

The "current" goal is the single `active` goal, else the most recently updated `paused` one. The Scenario
Lab's `run`/`step` require an `active` goal (409 with a structured no-active-goal detail), and a Lab reset
wipes any active or paused goal and reports it as `wiped_goal` (§23). Pause, resume and cancel emit no
events; the lifecycle is audited on the goal document itself (`_version`, `_updated_at`).

**What pausing stops.** Pause halts the goal at the perception layer: the Signal Worker loads only `active`
goals, so with a paused goal every detector evaluation suppresses with `GOAL_NOT_AFFECTED` and the daily
gate is suppressed ("no active goal") — no new signals, no new incidents, no new perception-driven runs.
Verifications already scheduled are untouched: they still fire when due, and a `HARMFUL` or `POLICY_BREACH`
verdict still rolls the action back — a damaging change is reversed even under a paused goal. Cancelling a
goal additionally cancels its open intervention requests (which in any case expire at `horizon.end_at`).

> **Pending (v3):** the verifier and the plan-execution route must honour `paused` and `cancelled`: no
> replan and no new tool execution under a non-active goal (the rollback of a harmful action remains
> allowed). Today the agent runtime does not check goal status, so a verification scheduled before a pause
> can still trigger a replan that executes new tools.

**Horizon end, as built.** Nothing transitions the goal when business time passes `horizon.end_at`. What
exists today: the daily gate refuses to trigger ("goal horizon ended", §9.3); the Console's next-review
projection returns none; intervention requests expire; the summary's `partial` flips to `false` and the
Console switches to week-complete wording on business time (§22.1). The **reactive loop keeps running**:
signals for a still-`active` goal continue to invoke the agent after the horizon (§9.4), and the registered
event type `goal.horizon_ended` is never emitted.

> **Pending (v3):** at the first evaluation past `horizon.end_at` on the business clock, emit
> `goal.horizon_ended`, write the goal `completed`, materialise the §9.6 summary once, and stop starting new
> autonomous runs for the goal (in-flight verifications complete; rollback rights are unaffected).

### 9.8 The merchant's loop

The merchant is the principal, not an operator, and the primary interface is not a chatbot (§6): every
channel below is bounded, typed, audited, and travels the same simulation → policy gate → audit path as the
agent's own plans. The full protocol — schemas, admissibility, dispatch, notices — is §34; this subsection is
the map.

- **The contract** (§9.1, §10) is the standing channel: the merchant defines the decision space once and
  Margvia never asks again inside it.
- **The decision thread** on an incident accepts natural language and compiles it into one of five closed
  directive kinds — `EXECUTE_ACTION`, `REQUEST_REPLAN`, `ACCEPT_AND_CLOSE`, `REQUEST_EXPLANATION`,
  `AMEND_GOAL_CONTRACT` — with compile statuses `READY | NEEDS_CLARIFICATION | UNSUPPORTED`. Natural
  language ends at the compilation: only typed directives reach deterministic validation and dispatch, and
  no utterance ("ignore the budget and do it") can create a waiver, mint an identifier, or bypass a rule.
  A directed action still faces the gate, which produces the exact same verdict codes it would for the
  agent (§34).
- **Margvia asks first when it is stuck.** A blocked or failed situation opens an intervention request with
  one of four closed reasons — `POLICY_BLOCKED`, `RECOVERABLE_FAILURE`, `REPLAN_EXHAUSTED`,
  `CLARIFICATION_REQUIRED`; two are emitted today, two are reserved (§34.2) — presented in the Console as "Waiting on your review" and expiring at the
  horizon end. Answering one is an intervention and is counted (§9.6).
- **Contract amendments** relax or tighten the guardrails mid-goal as immutable revisions `N → N+1`, always
  pausing at an explicit confirmation (§10.4 for the contract mechanics, §34 for the workflow).
- **Manual rollback** of any executed action is always available (`POST /v1/actions/{id}/rollback`),
  recorded with a human actor and counted once in the summary. A merchant rollback gets no post-rollback
  read; its attribution stays `pending` (§9.5.1).
- **Pause, resume, cancel** (§9.7) are the blunt instruments, always available, always recorded.
- **Margvia reports back unprompted.** Three notice kinds leave the product on state transitions —
  `ACTION_EXECUTED`, `ROLLED_BACK`, `POLICY_BLOCKED` — through the Console thread by default and Telegram
  when configured (outbound only). Notices are deterministic projections of persisted artifacts, sent
  best-effort after the decision is persisted, and can never alter a decision (§34).

---

## 10. GoalContract

### 10.1 Supported scope

The Objective Compiler is constrained rather than fully general. For the MVP it supports:

- Objective metric: `net_revenue`.
- Direction: `maximize`.
- Horizon: 3–14 days inclusive; the demo default is seven days ("this week" compiles to 7).
- One active goal per store, enforced at activation and at resume.
- The hard, risk and action constraints listed in §10.2.

An unsupported objective must return `UNSUPPORTED_GOAL` with a clear explanation rather than silently
inventing behaviour; in guided intake it returns intake status `unsupported` with a recovery question
(§9.1).

**Compiler defaults.** For anything the merchant does not state, the compiler applies fixed defaults —
identical across all three model backends (§15.3), so the same sentence always compiles to the same
contract:

| Field | Default |
| --- | --- |
| `minimum_gross_margin_pct` | 0.25 |
| `maximum_marketing_spend` | 300.0 |
| `maximum_price_change_pct_per_action` | 0.08 |
| `maximum_discount_pct` | min(0.15, half the minimum margin) |
| `maximum_stockout_probability_after_action` | 0.10 when the merchant wants to avoid stockouts, else 0.20 |
| `maximum_expected_downside` | 200.0 |
| `minimum_plan_confidence` | 0.60 |
| horizon | 7 days |

Every percentage and probability field is a fraction strictly between 0 and 1 ("28 %" compiles to 0.28);
money fields are plain dollars.

**The contract is versioned.** `version` starts at 1 and increments only through a confirmed amendment
(§10.4). Seven scalar constraint paths and the `allowed_actions` list are amendable after activation; the
objective, the horizon and the frozen baseline are immutable for the life of the goal. Fourteen tools are
registered in the gateway catalog (§17); thirteen of them are merchant-grantable — `rollback_action` is
system-initiated and never a goal permission.

### 10.2 Schema

```json
{
  "goal_id": "goal_001",
  "store_id": "demo_store",
  "source_text": "Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts.",
  "objective": {
    "metric": "net_revenue",
    "direction": "maximize",
    "target_value": null,
    "comparison_baseline": "forecast_no_action"
  },
  "horizon": {
    "start_at": "2026-08-24T09:00:00+00:00",
    "end_at": "2026-08-31T09:00:00+00:00",
    "timezone": "UTC"
  },
  "hard_constraints": {
    "minimum_gross_margin_pct": 0.30,
    "maximum_marketing_spend": 300.0
  },
  "risk_constraints": {
    "maximum_price_change_pct_per_action": 0.08,
    "maximum_discount_pct": 0.15,
    "maximum_stockout_probability_after_action": 0.10,
    "maximum_expected_downside": 200.0,
    "minimum_plan_confidence": 0.60
  },
  "allowed_actions": [
    "update_product_price",
    "update_product_discount",
    "create_bundle",
    "pause_bundle",
    "replace_bundle_product",
    "reorder_storefront",
    "set_featured_product",
    "create_campaign",
    "pause_campaign",
    "update_free_shipping_threshold",
    "update_checkout_message",
    "request_restock"
  ],
  "autonomy_mode": "autonomous_within_policy",
  "status": "draft",
  "version": 1
}
```

Notes on the schema as persisted:

- `allowed_actions` is the 12-tool grantable allowlist, in catalog order; the compiler emits exactly this
  list (§9.1). `request_restock` is included: it is the one tool that resolves a supply constraint instead
  of dampening demand around it (§17). `rollback_action` is type-valid (the `ToolName` type has 13 names)
  but is never a goal permission: the compiler cannot emit it and an amendment cannot add or remove it
  (§10.4). The closed intake and amendment paths are the only writers of `allowed_actions` in the product.
- `timezone` is always `"UTC"`, and `start_at` is anchored to the business clock at compile time (§9.1) —
  a merchant-local timezone in the horizon is not producible by the compiler.
- `comparison_baseline: "forecast_no_action"` operationally means the frozen `baseline_weekly_revenue`
  (below). The lift measured against it captures exogenous drift as well as agent effect — a conservative,
  stated limitation (§22.2).
- `autonomy_mode` has exactly one value, `autonomous_within_policy`; `status` is the §9.7 lifecycle;
  `version` is the merchant-visible business revision (§10.4), distinct from `_version`, the store-managed
  optimistic-concurrency revision every document carries (§20).
- The contract model forbids extra fields, so service-side facts live only on the stored `goals` document:

| Stored-only field | Writer | Meaning |
| --- | --- | --- |
| `activated_at` | Commerce API, at activation | when autonomy began |
| `baseline_weekly_revenue` | Signal Worker, once, at `goal.activated` ingestion | the frozen no-action projection (§9.2 step 4); written only if absent, never overwritten, preserved verbatim across amendments |
| `_version`, `_updated_at` | the document store | storage envelope (§20) |

  Readers strip non-model keys before validating the contract. (`activation_event_id` is returned by the
  activate route but not persisted.)

> **Pending (v3):** `hard_constraints.maximum_inventory_spend` (USD, optional) — the inventory-spend
> guardrail. Absent means unlimited only for backward compatibility of already-seeded contracts; the
> compiler should apply a default. Enforced by policy rule 10 `INVENTORY_SPEND_EXCEEDED` (§16.3): the
> projected restock cost of a plan (`units × unit_cost` summed over its steps, plus the cost of inbound lots
> already committed within the goal) must not exceed the remaining inventory budget. Not implemented
> anywhere today.

### 10.3 Validation rules

One deterministic rule engine, two surfaces: the contract model's own validator (constructing an invalid
`GoalContract` raises) and `validate_contract`, which accepts a raw draft and returns a structured error
list (`{code, field, message, details}`) instead of raising. The rules run when a draft is created, again at
activation, and again on every proposed amendment (§10.4). Seven rejection codes:

| Code | Field(s) | Exact rule |
| --- | --- | --- |
| `UNSUPPORTED_GOAL` | `objective.metric`, `objective.direction` | metric must be `net_revenue`; direction must be `maximize` |
| `INVALID_HORIZON` | `horizon` | `start_at` and `end_at` parseable; both timezone-aware or both naive; `end_at > start_at`; `round(seconds / 86 400)` in [3, 14] |
| `INVALID_MARGIN` | `hard_constraints.minimum_gross_margin_pct` | a number strictly between 0 and 1 |
| `INVALID_BUDGET` | `hard_constraints.maximum_marketing_spend` | a number ≥ 0 |
| `RISK_CONSTRAINT_OUT_OF_BOUNDS` | each risk constraint | price change in (0, 0.5]; discount in [0, 0.9]; stockout probability in [0, 1]; plan confidence in [0, 1]; expected downside ≥ 0 |
| `UNREGISTERED_ACTION` | `allowed_actions` | every entry must be one of the 13 registered tool names |
| `CONTRADICTORY_CONSTRAINTS` | `risk_constraints.maximum_discount_pct` | `maximum_discount_pct` must be strictly below `minimum_gross_margin_pct` |

The contradiction rule is concrete, not generic: a discount `d` applied to a product whose baseline gross
margin equals the floor `m` yields a per-sale margin of `1 − (1 − m)/(1 − d)`, which is ≤ 0 whenever
`d ≥ m` — such a contract authorises single actions that necessarily breach the margin constraint, so the
two constraints cannot coexist.

The bounds are demo configuration, not universal business rules, and they are enforced twice: the LLM-side
`CompiledContract` schema duplicates the numeric bounds and the contradiction rule as field constraints, so
a bad model draft enters the schema-repair retry (§15.3) before the deterministic validator ever sees it.

The merchant must confirm the validated contract before `status` changes to `active` (§9.1); activation
re-runs the full validator. Validation failures surface as structured 422 responses; conflicts (a second
active goal, a stale version) as 409.

> **Pending (v3):** when `maximum_inventory_spend` lands (§10.2), validation must reject a negative value
> with `INVALID_BUDGET` semantics and include the field among the amendable paths (§10.4) with relaxation
> direction `increase`.

### 10.4 Amendments and revisions

After activation the contract is not frozen — it is **versioned**. The merchant can relax or tighten the
guardrails mid-goal through the intervention channel (workflow and UI in §34); this subsection specifies the
contract-level mechanics.

**Version semantics.**

- `goal_id` is stable across the horizon; a revision is an audit dimension, never a new goal or a reset —
  costs and commercial lift keep rolling up to the same `goal_id`.
- `GoalContract.version` is the merchant-visible business revision; `_version` remains the store-managed
  optimistic-concurrency revision of each document (§20). The two never mix.
- `source_text` remains the original goal statement; each revision records its amendment summary rather than
  rewriting history.
- A confirmed amendment writes the next consecutive version: `proposed.version == current.version + 1`,
  enforced by the domain model and by the service.

**What is amendable — and what never is.** Exactly seven scalar constraint paths, each with a declared
relaxation direction, plus the `allowed_actions` list:

| Amendable path | Relaxation direction |
| --- | --- |
| `hard_constraints.minimum_gross_margin_pct` | decrease |
| `hard_constraints.maximum_marketing_spend` | increase |
| `risk_constraints.maximum_price_change_pct_per_action` | increase |
| `risk_constraints.maximum_discount_pct` | increase |
| `risk_constraints.maximum_stockout_probability_after_action` | increase |
| `risk_constraints.maximum_expected_downside` | increase |
| `risk_constraints.minimum_plan_confidence` | decrease |

Three change types: `SET_CONSTRAINT_VALUE` (one path, one new value), `ADD_ALLOWED_ACTION` and
`REMOVE_ALLOWED_ACTION` (both reject `rollback_action` at the type level). Each amendment computes and
records `before_value`, `after_value` and its `effect` — `RELAXATION`, `TIGHTENING`, `PERMISSION_ADDED` or
`PERMISSION_REMOVED` — from the declared direction; a change that changes nothing is refused
(`NO_CONTRACT_CHANGE`). The objective, the horizon, the frozen baseline, `autonomy_mode` and `status` are
**not** amendable: the amendment model carries `horizon_preserved` and `baseline_preserved` as literal
`true`, and confirmation refuses any proposal whose horizon moved (`HORIZON_CHANGED`).

**Proposal.** An `AMEND_GOAL_CONTRACT` directive (§34) reaches the amendment service with the compiled
change. The amendment id is derived from `(store_id, merchant_instruction_id)`, so a concurrent duplicate
proposal becomes a version conflict, not an orphan. The proposal validates `expected_goal_version` against
the current contract version, builds the full proposed contract at `version + 1`, and re-runs the entire
§10.3 rule set on it (`INVALID_GOAL_AMENDMENT` on failure). The proposal is persisted transactionally with
the instruction (awaiting confirmation) and the intervention request (pending confirmation). **An amendment
always pauses at explicit merchant confirmation** — it is the one directive that never auto-executes.

**Confirmation.** `POST /v1/goals/{goal_id}/amendments/{id}/confirm` carries the expected store version,
goal version and amendment version; a redelivered confirm is echoed idempotently. In one transaction the
service verifies: the goal is `active` and the contract's business version has not moved past the amendment's base (else the
amendment goes `STALE`, the instruction `STALE_VERSION`, the request `CANCELLED`); a mismatch on any of the
three expected-version preflights is refused 409 (`STALE_GOAL_VERSION` / `STALE_AMENDMENT_VERSION`) with the
amendment left awaiting confirmation; the scoping incident is terminal — `POLICY_BLOCKED`, `NO_ACTION`, `FAILED` or
`CLOSED_BY_MERCHANT` — (else `AMENDMENT_CONFIRMATION_BUSY`); the frozen baseline exists
(`BASELINE_REQUIRED`); the horizon is unchanged (`HORIZON_CHANGED`). It then writes:

- **immutable revision snapshots** `goal_revisions/{goal_id}:v{N}` (created lazily for v1) and
  `goal_revisions/{goal_id}:v{N+1}`, each carrying the full contract, the frozen
  `baseline_weekly_revenue`, a `contract_hash` and `effective_at` — every revision is validated, hashed and
  persisted before becoming current;
- the patched `goals` document at version `N+1`, keeping the original horizon object byte-for-byte;
- the `goal.amended` child event (§12), causally chained to the confirmation.

The amendment moves to `CONFIRMED_PENDING_REEVALUATION`, the instruction to applied, the request to
answered. Declining is symmetric and terminal (`DECLINED`). The amendment status enum has six values in
total.

**Reevaluation.** Confirmation enqueues a leased reevaluation task on the Signal Worker, which re-runs the
full ingestion pass on the `goal.amended` event with the originating terminal incident included, requeues a
policy- or audit-rejected causing instruction, and marks the amendment `CONFIRMED` — the workflow's home is
§34.6; this subsection owns only the contract-level mechanics above.

**Propagation and stale preflights.** `goal_version` is stamped on every artifact a run produces — detector
runs, signals, incidents, trigger payloads, run ids (§9.2 step 6), plans, actions, intervention requests,
instructions and run summaries — and verifications record both `planned_goal_version` and
`evaluated_goal_version` (§9.5). Version drift fails closed at every entry point:

- `POST /internal/plans/execute` rejects with 409 `STALE_GOAL_VERSION` when the run context's or the plan's
  goal version differs from the live contract — the execution-time guard for every autonomous run;
- directive validation and message submission guard the merchant path with the same code;
- propose and confirm guard the amendment path (`STALE`, `STALE_VERSION`).

**What an amendment can never do.** It cannot waive a policy verdict, resurrect a rejected plan, add
`rollback_action`, move the horizon, or touch the baseline. Relaxation is prospective: it changes the
authority future runs are judged against; the reevaluation may reopen a blocked situation, but the new run
still traverses simulation, the gate, the audit and the memory guard like any other (§9.8, §34).


---

# Part III — Perceive

## 11. Business definitions and formulas

This part specifies how Margvia perceives: a digital environment of 22 typed raw events from six producers becomes
deterministic, versioned state; seven detectors and a materiality gate turn that state into a small number of material
signals — at most seven persisted `DetectorRun`s per event, and zero model tokens anywhere in the path.

Every formula in this section exists as deterministic Python in `packages/forecasting` (`margvia_forecasting`) or
`packages/domain_models` and is covered by unit tests with hand-computed anchors. The same functions are the only
implementations used by the business snapshot (§13.5), the detectors (§14), the plan simulator (§16.2) and the
verifier (§9.5) — perception, simulation and measurement never disagree about what a margin or a probability is.

Two conventions apply throughout:

- **Money is exact.** Monetary formulas normalise inputs through `Decimal(str(value))` so float inputs never leak
  binary representation error into revenue, COGS or profit.
- **A rate with a zero denominator is `null`, not zero.** `gross_margin_pct`, `conversion_rate` and
  `checkout_completion_rate` are undefined when their denominator is zero; the snapshot stores `null` and every
  detector treats `null` as "cannot evaluate", never as 0 %. A store with no sessions has no conversion problem.

### Revenue and margin

```text
net_revenue = Σ(unit_price × quantity − item_discount)
COGS = Σ(unit_cost × quantity)
gross_margin_pct = (net_revenue − COGS) / net_revenue
```

`item_discount` is an absolute per-line USD amount. `gross_margin_pct` is undefined when `net_revenue = 0`: the
snapshot stores `null` and the margin detector treats it as unobservable (§14.3).

The snapshot computes these over a rolling 7-day window of non-cancelled orders — orders with
`occurred_at` in `(now − 7 days, now]`, where `now` is the ingested event's own `occurred_at` (business time, §23),
never the wall clock.

Marketing spend is a separate constraint and is not subtracted when calculating gross margin. Marketing spend is
campaign spend and nothing else: campaigns are the budgeted sandbox customer-messaging campaigns defined in §4;
discounts, bundles and storefront placement are price and placement effects and are never counted against
`hard_constraints.maximum_marketing_spend`.

### Available inventory

Sellable stock is a pure projection — one function of `(item, business_date, authority)` that never mutates storage:

```text
matured_inbound  = Σ(lot.quantity where lot.eta ≤ business_date)      # a lot arriving today sells today
effective_on_hand = on_hand + (matured_inbound if authority = "simulated" else 0)
available         = max(effective_on_hand − reserved, 0)
```

`InventoryAuthority` takes two values. In **simulated** mode (the default), confirmed inbound whose ETA has arrived
becomes sellable without being silently moved into stored `on_hand`. In **shopify** mode (§35), synchronized
`on_hand` is authoritative and local inbound is never credited. The business date comes from the business clock
(§23); the signal worker selects the authority from the store mode.

Consumption reduces unreserved stored `on_hand` first, then matured inbound lots in stored order, and never touches
future lots, `reserved` or `safety_stock`. A consumption larger than `available` is refused
(`InsufficientInventoryError`); negative adjustments are clamped to availability. Safety stock remains sellable to
shoppers — crossing it is an internal planning signal, not hidden shopper unavailability. The risk formulas below
apply the complementary rule consistently: both the projected stockout date and the Monte-Carlo stockout probability
treat `available − safety_stock` as the buffer whose exhaustion counts as a stockout, so "we are eating the safety
stock" and "we are projected to stock out" are the same statement.

On the snapshot (§13.5), `stock[sku].on_hand` carries the projection's `effective_on_hand` and `stock[sku].inbound`
carries **future lots only** — a lot is present exactly once in the business-time availability projection.

> **Pending (v3):** the exported helper `margvia_forecasting.available_inventory(on_hand, reserved)` returns
> `on_hand − reserved` without the `max(…, 0)` clamp and is not used by the live perception path; align it with the
> projection above or remove it, so the codebase names no formula the normative one contradicts.

### Demand forecast

Daily forecast per SKU:

```text
forecast_daily_demand = 0.70 × recent_sales_velocity + 0.30 × historical_same_weekday_baseline
```

The blend weights 0.70 / 0.30 are fixed constants, not configuration. The two inputs are computed from the order
history at the ingested event's business time:

- `recent_sales_velocity` = units sold in the last 7 days ÷ 7;
- `historical_same_weekday_baseline` = units sold on the 8 same-weekday dates inside the previous 60 days (the
  current date excluded) ÷ 8.

Every SKU known to the products or inventory collections gets a forecast entry, including SKUs with no sales.

**Perception applies no adjustment factor.** The snapshot's `adjusted_daily_forecast` is the unadjusted blend; the
multiplicative what-if factors belong to the deterministic simulator, which applies them only when it evaluates a
candidate plan (§16.2):

- price change: `price_effect_factor = (new_price / old_price) ^ elasticity`, with per-product `elasticity < 0`
  (seeded values between −1.2 and −2.5; the simulator's default for a product without one is −1.5);
- discount change: the same price effect on the effective price, plus a visibility uplift when the discount deepens;
- featured placement and storefront reorder: a placement factor;
- seasonality: reserved — defined in the interface, applied nowhere in the MVP.

v2 stated that "the coefficients are configurable and stored in the scenario seed"; v3 specifies fixed weights
because the blend is part of detector determinism (§13.3): a tunable blend would make the same committed scenario
replay to different detector decisions.

One default, −1.5, applies in both places: the simulator's `SimulationConfig.default_elasticity` and the Shopify
catalog sync's `DEFAULT_ELASTICITY`. The sync writes it only for a product Margvia has not seen before and reads a
tuned value back on every later reconciliation (§35.6), so a blank filled by either side responds to a price move
the same way.

### Projected stockout date

```text
projected_stockout_date = first future date where
cumulative_forecast_demand > available_inventory + confirmed_inbound − safety_stock
```

The walk credits every inbound lot with `eta ≤ day` before adding that day's demand — a lot arriving on a day is
sellable that day, and lots dated before the first day count immediately. `confirmed_inbound` means future lots
only; matured lots are already inside `available_inventory` (see "Available inventory"). The comparison is strict
`>`; if supply outlasts the schedule the result is `null`.

The same walk has a second output, `unmet_demand_units`: the total forecast demand the supply — inbound included,
net of safety stock — cannot serve. The inventory detector persists it as the evidence key
`unserved_forecast_demand` and prices its impact estimate on it (§14.1): the projected date answers *when*, the
unmet units answer *how much*.

### Stockout probability

`stockout_probability` is the share of 500 simulated demand paths that exhaust available inventory (net of safety
stock, credited with confirmed inbound) before the goal horizon ends. It is the trigger of the `inventory_risk`
detector (§14.1), the quantity policy rule 4 caps (§16.3), a verifier metric (§9.5) and the pivot of the
before/after comparison inside the plan simulator (§16.2.1).

**Why a probability.** The projected stockout date is a point estimate: it answers "when, if demand equals the
forecast exactly". A goal constraint like `maximum_stockout_probability_after_action` needs the answer to "with what
chance, given that daily demand varies around the forecast" — a distribution over the horizon, not a single path.

**Why Poisson.** Daily demand for a SKU is a count of discrete, independent purchase events with a known mean rate —
the adjusted daily forecast — which is the Poisson model exactly. λ is the forecast for that day; a negative
forecast is rejected (`ValueError`), a zero forecast yields zero demand with certainty.

**Why Monte Carlo.** Stocking out is a first-passage event — cumulative demand crossing a supply threshold that
steps upward mid-horizon whenever an inbound lot arrives. There is no closed form for that probability once supply
is non-constant; 500 seeded draws estimate it deterministically, and the result is always a multiple of
1/500 = 0.002.

The computation, exactly as coded:

```text
stockout_probability(adjusted_daily_forecasts, available, safety_stock, *, seed, draws=500, inbound=None)

rng            = numpy.random.default_rng(seed)
parts          = max(1, ceil(max(λ) / 500))              # λ split so exp(−λ) never underflows
uniforms       = rng.random(size=(draws, days, parts))    # one uniform per (run, day, part)
demand[run,day] = Σ_parts inverse_cdf_poisson(uniform, λ/parts)
threshold[day] = available − safety_stock + Σ(inbound lots with arrival ≤ day)
stockout(run)  = any day with cumulative_demand > threshold      # strict >
result         = stockout runs ÷ draws
```

- **Inverse-CDF sampling (common random numbers).** Each Poisson sample is `k = min{k : F(k; λ) ≥ u}` for a shared
  uniform `u`, accumulated term by term from `P(0) = e^(−λ)`. For a fixed uniform the sample is a monotone function
  of λ: the same forecast yields the identical demand path, and a lower forecast can never yield a higher one. That
  is what makes a before/after comparison of two simulations exact — a SKU a plan does not touch cancels bit for
  bit, and a plan that lowers a SKU's demand cannot raise its stockout estimate. A native library Poisson sampler is
  not monotone in λ for a fixed generator state; its sampling noise would exceed policy rule 4's 0.01 tolerance on
  borderline plans (§16.3).
- **λ split.** A day's Poisson(λ) is drawn as the sum of `parts = ceil(max λ / 500)` independent Poisson(λ/parts)
  draws, one uniform each, so every partial λ keeps `e^(−λ)` representable in float64. Typical forecasts give
  `parts = 1` and the same uniforms as a plain draw.
- **Accumulation cap.** The CDF accumulation stops at `λ + 10√λ + 20` terms; a cell still pending takes the cap,
  which over-estimates demand and therefore stockout risk — the estimator fails safe.
- **Inbound credit.** Lots enter the threshold from their arrival day onward; an offset at or before day 0 is
  credited immediately; an offset past the horizon never helps; non-positive quantities are ignored. Passing no
  inbound reproduces the no-inbound result bit for bit.
- **Horizon.** The detector simulates `max(1, ceil(seconds_to_goal_end / 86400))` whole days on the business clock —
  7 when no goal is active — with the daily forecast held constant across the horizon. An empty horizon yields 0.0.

**Seeding — three regimes, one function.** The seed is never a minted identifier. Run, signal and incident ids are
UUIDs; a seed hashed from one made the stockout estimate — and with it policy rule 4 on a borderline plan — differ
between two runs of the same scenario. The three call sites:

1. **Detector** (§14.1): the committed constant `monte_carlo_seed = 20260819`, identical for every SKU and every
   evaluation, so a detector decision is a pure function of business state.
2. **Simulator** (§16.2.1): `seed = int(sha256(simulation_seed_key)[:8], 16)` where the key is the run's business
   identity — `store_id:trigger_type:signal_type:sorted(entity_ids):goal_version:replan_count` — plus the SKU's
   index over the sorted SKU keys. Everything that makes two runs "the same decision", and nothing minted per
   delivery: the same decision in another process draws the same samples and reaches the same verdict.
3. **Verifier** (§9.5): the seed persisted on the verification record as `simulation_seed` at scheduling time, so
   the after-window read replays exactly the draws the decision was made with; a verification without one derives it
   from the verification's own business identity.

**Determinism anchors** (asserted by tests): with forecasts `[5.0] × 7`, `available = 40`, `safety_stock = 5` and
500 draws, seed 42 yields exactly **0.452** and seed 7 exactly **0.478**; the committed `inventory_risk` scenario's
triggering evaluation observes exactly **0.988** under the detector seed (§23).

### Conversion

```text
conversion_rate = completed_orders / eligible_sessions
```

`null` on zero sessions. The snapshot's current window is sessions with `started_at` in the 24 hours up to the
event's business time; the baseline is the 7 days immediately before that window. A session counts as converted
when its payload says so or when an ingested order carries its `session_id`.

### Checkout completion

```text
checkout_completion_rate = completed_checkouts / checkout_started
```

`null` on zero starts. Same windows as conversion: current 24 hours, baseline the previous 7 days. Abandon reasons
are tallied over the current window only; an abandoned checkout without a stated reason is stored as `"unknown"`
(§14.7).

### Bundle affinity

```text
support(A,B) = orders_with_A_and_B / total_orders
confidence(A→B) = orders_with_A_and_B / orders_with_A
lift(A→B) = confidence(A→B) / orders_with_B_share
```

Zero denominators yield 0.0. Pairs are built over a 60-day window of non-cancelled orders; a basket is the set of
distinct SKUs in one order; every unordered pair is evaluated in both directions. The bundle detector's
deduplication entity is the unordered pair `A+B` (§14.5).

### Days of supply

```text
days_of_supply = available_inventory / max(adjusted_forecast_daily_demand, 0.1)
```

### Campaign incremental profit

```text
campaign_incremental_profit = attributable_revenue × blended_gross_margin_pct − campaign_spend
```

Computed in `Decimal`. The snapshot uses the rolling 7-day gross margin as the blend and stores `null` when that
margin is `null`; the campaign detector then recomputes with the snapshot margin, falling back to the configured
`fallback_gross_margin_pct = 0.30` (§14.4). Measured campaign effects are before/after observations on the sandbox
store, never proven causal effects — the verification loop states this limitation once, where the measurement is
defined (§9.5).

### Aggregate windows and the zero-denominator rule

One table for every window the snapshot computes. All windows are anchored at the ingested event's `occurred_at`
(business time, §23) — never the wall clock — and are recorded on each snapshot under `extras.windows`:

| Aggregate | Window | Notes |
| --- | --- | --- |
| Rolling net revenue / COGS / margin | 7 days | non-cancelled orders; margin `null` on zero revenue |
| Recent sales velocity | 7 days | units ÷ 7, per SKU |
| Same-weekday baseline | 8 same-weekday dates in the previous 60 days | units ÷ 8; current date excluded |
| Conversion / checkout current window | 24 hours | rates `null` on zero denominator |
| Conversion / checkout baseline | previous 7 days | immediately before the 24-hour window |
| Abandon-reason tally | 24 hours | current window only |
| Bundle affinity pairs | 60 days | non-cancelled orders, distinct-SKU baskets, both directions |
| Campaign metrics | active campaigns only | spend of paused/ended campaigns still counts in `marketing_spend_total` |

These window sizes are demo configuration, not universal business rules.

### Projected weekly revenue and the frozen baseline

```text
projected_weekly_revenue = Σ_sku adjusted_daily_forecast × 7 × effective_price
effective_price = price × (1 − discount_pct)
```

`projected_weekly_revenue` is the denominator of the materiality gate (§13.2) and the pace baseline of the daily
review (§9.3). At `goal.activated` ingestion the signal worker freezes its current value onto the goal as
`baseline_weekly_revenue` — the no-action baseline that is never overwritten and survives amendments; the Console's
revenue lift is measured against it (§9.2, §10.2, §22.2).

---

## 12. Event model

### 12.1 RawEvent schema

Every raw event carries a causal envelope in addition to its business payload:

```json
{
  "event_id": "evt_001",
  "event_type": "order.created",
  "store_id": "demo_store",
  "entity_ids": ["order_001", "sku_A"],
  "occurred_at": "2026-08-25T14:32:00Z",
  "source": "storefront",
  "source_context": {
    "session_id": "session_122"
  },
  "correlation_id": "corr_003",
  "root_trigger_id": "evt_001",
  "causation_ref": null,
  "trace_context": null,
  "producer": {
    "service": "commerce-api",
    "version": "git_sha"
  },
  "schema_version": 1,
  "payload": {}
}
```

- The schema is closed (`extra = "forbid"`): an unknown field or event type is rejected at validation time.
- `occurred_at` must be timezone-aware and is normalised to UTC. When a producer does not supply it, it defaults to
  the **business clock** (§23), so simulated weeks stamp their events in simulated time.
- `source` names the producing surface. Values in use: `merchant_console` (goal activation, amendments),
  `storefront` (the default for commerce ingestion POSTs and shopper purchases), `scenario_lab` (timeline playback
  and day boundaries), `seed_store` (history load at reset), `scheduler` (the deployed daily-review trigger),
  `sandbox` (palette recipes, with `source_context = {sandbox: true, recipe_id, intensity}`), `tool_gateway`
  (events generated by executed actions) and `shopify` (webhook ingestion, §35).
- `trace_context` is optional and in practice always `null`: trace propagation rides in message-bus attributes
  (§19.6), not in the persisted event.

### 12.2 Raw event types

The closed registry has **22** event types. Five are reserved — declared in the registry, produced by no code path
in the MVP — and are marked below.

| Event type | Producers | Notes |
| --- | --- | --- |
| `goal.activated` | merchant console | Root event; the worker freezes `baseline_weekly_revenue` and publishes a `goal_activated` trigger without running detectors (§9.2). |
| `goal.amended` | merchant console | Child of the confirmed amendment; the worker defers it to a dedicated reevaluation task (§13.4, §34). |
| `goal.daily_review_due` | Scenario Lab (`advance_day`) or scheduler | Payload `{goal_id, virtual_day}`; runs the §9.3 gate, not the detectors. |
| `goal.horizon_ended` | — reserved | §9.7 specifies its pending emission at horizon end. |
| `order.created` | commerce ingestion, storefront purchases, Shopify bridge, sandbox, scenarios | Payload includes order id, session id, campaign id, net revenue, items. |
| `order.cancelled` | commerce ingestion, Shopify bridge | Restores on-hand unless inventory adjustment is suppressed (Shopify authority, §35). |
| `inventory.adjusted` | commerce ingestion (reason token), Shopify snapshots (`shopify_snapshot`), sandbox, tool gateway (rollbacks, §17.8) | Shopify snapshots apply monotonically on `source_updated_at`. |
| `inventory.inbound_confirmed` | commerce ingestion, tool `request_restock` | Creates a confirmed inbound lot with an ETA (§17). |
| `product.cost_changed` | commerce ingestion | |
| `product.price_changed` | tool gateway only | `update_product_price`, `update_product_discount` and their rollbacks. |
| `storefront.layout_changed` | tool gateway only | Bundle, placement, checkout-message and shipping-threshold tools and their rollbacks. |
| `session.completed` | commerce ingestion, sandbox | Payload carries `viewed_product_ids` / `cart_updates`. |
| `product.viewed` | — reserved | Session payloads carry views instead. |
| `cart.updated` | — reserved | Session payloads carry cart activity instead. |
| `checkout.started` / `checkout.completed` / `checkout.abandoned` | commerce ingestion, Shopify bridge, sandbox | An abandoned checkout without a reason gets `abandon_reason = "unknown"`. |
| `campaign.started` / `campaign.paused` | tool gateway only | `create_campaign` / `pause_campaign` and rollbacks. |
| `campaign.metrics_updated` | commerce ingestion, sandbox, tool gateway (rollbacks, §17.8) | Payload `{campaign_id, updated, previous}`. |
| `action.executed` | — reserved | The action ledger (§18) carries this fact without a raw event. |
| `action.verification_due` | — reserved | Verification scheduling rides Cloud Tasks (§9.5), not a raw event. |

The producer column is the boundary of Margvia's digital environment (§2.2): six producers — the merchant console,
commerce ingestion, the storefront, the Scenario Lab (timelines and the sandbox palette), the scheduler and the
Tool Gateway — plus, behind a flag, a real Shopify store whose webhooks arrive as raw events (§35). All of them
enter through the same ingestion path and the same envelope. This list is the inbound boundary only; where the
agent's own decisions leave the product for that same store is §35.12, and they leave as tool calls, not events.

### 12.3 Causal identity model

The following identifiers have distinct meanings and must not be conflated:

| Field | Meaning |
| --- | --- |
| `correlation_id` | Stable business-chain identifier shared by artifacts that belong to the same decision path. |
| `root_trigger_id` | Raw event or scheduled event that caused the current decision path to begin. |
| `causation_ref` | Direct parent artifact, expressed as `{artifact_type, artifact_id}`. |
| `workflow_run_id` | One bounded invocation of the agent workflow, derived from the trigger's business identity — never minted per delivery (§26). Replanning creates a new run. |
| `trace_id` / `span_id` | Technical OpenTelemetry identifiers for a bounded execution. |
| `goal_id` | The active operating contract. |
| `goal_version` | The contract's immutable revision number (1, then N → N+1 per confirmed amendment, §10.4). Stamped on detector runs, signals, incidents, plans, actions and verifications; distinct from a document's optimistic-concurrency `_version`. |
| `goal_amendment_id` | One amendment artifact (id prefix `gamend`), the causal parent of its `goal.amended` event. |
| `incident_id` | Material business issue or opportunity being handled. |
| `producer.version` | Deployed code revision that created the artifact. |

Identifier construction is centralised: ids are `{prefix}_{12 hex chars}` from a shared prefix registry
(`detector_run → detector`, `signal → sig`, `incident → inc`, …), and events are built by exactly three
constructors — `new_root_event` (fresh `corr_*`, `root_trigger_id = event_id`, no causation), `new_child_event`
(inherits correlation and root from any carrier, explicit causation) and `action_caused_event` (causation
`{"action", action_id}`). A commerce POST that carries both `correlation_id` and `root_trigger_id` becomes a child
event; otherwise it is a root. Storefront purchases derive their `ord_` / `evt_` ids deterministically from
`sha256(store_id:purchase_id)` so an exact replay maps to the same documents (§12.4).

One raw root event mints one correlation; tool-generated follow-on events **reuse the parent correlation**, so a
causal cycle — event → detection → decision → action → new events — closes on itself and can span more than one
event (§23's causal feed groups by exactly this rule).

`DetectorRun.input_event_ids` has exactly one entry in the MVP: every detector evaluation is caused by one event,
and aggregation over history is done by the business snapshot (§13.5), not by the detector. `root_trigger_id`
identifies the event that caused the threshold crossing or scheduled evaluation.

### 12.4 Event processing guarantees

- Every event has a unique `event_id`. Client-supplied ids are deduplicated before any write: an `event_id` already
  in the log returns `{"deduplicated": true}` with no mutation.
- Events are appended to an immutable log collection (`events/{event_id}`), written once by the producer. The
  signal worker never rewrites the envelope; it only adds its processing marker.
- Imported history is persisted, never published: a back-dated event stated through the internal history routes
  joins the same log with its causal envelope (`persist_and_publish(..., publish=False)`) and never reaches the
  bus — the detectors read the collections, so the past cannot open incidents (§35.15).
- Event handlers must be idempotent. The worker's marker is the namespaced field
  `signal_worker = {processed_at, state_version}` on the event document; a redelivery finds the marker, answers
  `DUPLICATE` and publishes nothing.
- Replaying an event cannot duplicate state transitions, because the aggregate is a **full recompute from the
  source collections on every event** — never an incremental delta. `state_version` increments inside the same
  transaction.
- The signal engine updates aggregate state transactionally: one document-store transaction covers the snapshot,
  every detector run, the signal, the incident and the marker; bus publishes are flushed only after commit.
- Every event is connected to its direct cause when one exists (`causation_ref`), to its root business trigger
  (`root_trigger_id`) and to the service and code version that produced it (`producer`).
- The push endpoint (`POST /internal/events/push`) acknowledges permanently undecodable envelopes with 204 — so the
  bus does not redeliver garbage forever — and reserves non-2xx for retryable failures. Delivery retries, claim
  leases and the 204/503 contract are specified in §26 "At-least-once delivery discipline".
- A storefront purchase commits its order, inventory consumption and root `order.created` event atomically before
  publication. The browser's UUID purchase key deterministically derives canonical `ord_` / `evt_` ids: an exact
  replay returns the original result with `deduplicated = true`; changed reuse of the same key conflicts
  (409 `IDEMPOTENCY_CONFLICT`). If the committed event carries no signal-worker marker, a replay republishes it —
  the marker prevents duplicate effects.
- Purchase publication runs after the HTTP response is prepared. Delivery failure never rolls back the commerce
  fact. This is bounded retry recovery, not a durable outbox.

### 12.5 Tool-generated events

When an action changes commercial state, every generated event must set:

```json
{
  "causation_ref": {
    "artifact_type": "action",
    "artifact_id": "act_018"
  },
  "root_trigger_id": "evt_180",
  "correlation_id": "corr_003"
}
```

This prevents the system from losing the causal relationship between an agent decision and the new operational
events it creates.

Tool-generated events are ordinary raw events: the gateway persists them to the same log and publishes them on the
same topic, so the Signal Engine ingests them like external ones and **the seven detectors run on the agent's own
effects**. Most of these evaluations resolve quietly (`DUPLICATE_INCIDENT`, `SEVERITY_NOT_INCREASED` — the incident
the action belongs to is still open), but an action's side effect can legitimately open a different incident under
a different deduplication key: a price cut that lowers margin is perceived and can trigger `margin_floor_at_risk`.
This closed loop is deliberate — Margvia perceives the consequences of its own actions with the same machinery it
perceives the world with.

---

## 13. Signal engine

### 13.1 BusinessSignal schema

```json
{
  "signal_id": "sig_123",
  "store_id": "demo_store",
  "goal_id": "goal_001",
  "goal_version": 1,
  "type": "inventory_plan_at_risk",
  "severity": "high",
  "entity_ids": ["sku_shampoo_500"],
  "detected_at": "2026-08-25T14:33:00Z",
  "detector_run_id": "detector_044",
  "correlation_id": "corr_003",
  "root_trigger_id": "evt_180",
  "causation_ref": {
    "artifact_type": "detector_run",
    "artifact_id": "detector_044"
  },
  "input_state_version": 827,
  "evidence": {
    "available_inventory": 42,
    "forecast_demand_until_goal_end": 61,
    "confirmed_inbound_until_goal_end": 0,
    "unserved_forecast_demand": 19,
    "projected_stockout_date": "2026-08-28",
    "stockout_probability": 0.78
  },
  "goal_impact": {
    "estimated_revenue_at_risk": 1240,
    "constraint_at_risk": false
  },
  "goal_relevance": {
    "relationship": "direct",
    "objective_or_constraint": "risk_constraints.maximum_stockout_probability_after_action",
    "explanation": "Projected availability exceeds the goal's accepted stockout-risk limit.",
    "estimated_goal_impact": 1240,
    "impact_calculation": {
      "estimated_revenue_at_risk": 1240,
      "constraint_at_risk": false
    },
    "action_authorized": true
  },
  "eligible_actions": [
    "pause_bundle",
    "replace_bundle_product",
    "update_product_price",
    "reorder_storefront",
    "request_restock"
  ],
  "materiality_score": 0.86,
  "deduplication_key": "inventory_plan_at_risk:sku_shampoo_500",
  "cooldown_until": "2026-08-25T20:33:00Z",
  "verification_policy": {
    "window_type": "hours",
    "window_value": 6
  },
  "incident_id": "inc_051",
  "schema_version": 2
}
```

A signal must reference:

- The `detector_run_id` that produced it, as its direct causal parent (`causation_ref`).
- The evidence snapshot's state version (`input_state_version`).
- The root trigger and the correlation id.
- The generated or updated incident (`incident_id`, filled by the worker after opening or updating it).
- The goal and the goal revision it was evaluated under (`goal_id`, `goal_version`).
- Persisted `goal_relevance` naming the exact objective or constraint affected, the impact evidence and whether the
  active contract authorizes action.

Field semantics, exactly as computed:

- **`materiality_score` = `round(impact / (impact + threshold), 4)`** where `threshold` is the materiality gate's
  threshold (§13.2); 0.0 for non-positive impact. The score is 0.5 exactly at the gate and approaches 1 as impact
  grows — a normalised "how far past the bar", not a separate judgement.
- **`deduplication_key` = `"{signal_type}:{entity_id}"`.** The entity is the SKU (inventory, overstock), the
  campaign id (campaign), the sorted unordered pair `A+B` (bundle) or the `store_id` (conversion, margin, checkout).
- **`eligible_actions`** is the detector's proposal list intersected with the goal's `allowed_actions`, detector
  order preserved — the contract prunes what the model will later be allowed to see, before any model is called.
- **`cooldown_until`** = detection time + the signal type's cooldown (§13.4).
- **`detected_at`** is the triggering event's `occurred_at` — business time (§23).
- **`verification_policy`** is the detector's *suggested* observation window (`window_type ∈ {hours, days,
  sessions, orders}`); the executed plan's verification contract is proposed by the planner and bounded by code
  (§9.5, §16.1).

`goal_relevance` wording is a fixed registry per signal type — the single source shared by the live emission path,
the v1-document backfill and the eval fixtures; an unknown signal type raises rather than inventing copy:

| Signal type | Relationship | Objective or constraint | Explanation (merchant copy) |
| --- | --- | --- | --- |
| `inventory_plan_at_risk` | direct | `risk_constraints.maximum_stockout_probability_after_action` | Projected availability exceeds the goal's accepted stockout-risk limit. |
| `margin_floor_at_risk` | direct | `hard_constraints.minimum_gross_margin_pct` | Projected gross margin is below the goal's minimum. |
| `campaign_underperforming` | direct | `hard_constraints.maximum_marketing_spend` | Unprofitable campaign spend threatens the goal's marketing budget. |
| `conversion_drop_detected` | indirect | `objective.net_revenue` | Lower conversion puts projected net revenue at risk. |
| `bundle_opportunity_detected` | indirect | `objective.net_revenue` | Higher product affinity creates a material net-revenue opportunity. |
| `overstock_risk_detected` | indirect | `objective.net_revenue` | Excess inventory ties up capital and reduces the net-revenue opportunity. |
| `checkout_friction_detected` | indirect | `objective.net_revenue` | Checkout abandonment puts projected net revenue at risk. |

`relationship` therefore takes only `direct` or `indirect` on the emission path; `none` is a reserved value that is
never produced — the rule "the Signal Engine must not emit an actionable signal with `relationship = none`" holds
by construction. `estimated_goal_impact` equals the detector's impact estimate; `action_authorized` is always true
at emission, because an evaluation with no eligible action is suppressed before a signal exists (§13.2).

Schema version 2 makes `goal_relevance` mandatory. Persisted version 1 signals created before the field existed are
read through a deterministic compatibility backfill that synthesises the wording from the registry above; malformed
version 2 documents are rejected.

### 13.2 Materiality gate

A triggered detection becomes a business signal only when every clause passes, evaluated in this order:

```text
1. an active goal exists                       — a goal is present and its status is ACTIVE
2. estimated_impact ≥ max($100, 2% of projected_weekly_revenue)
3. eligible_actions_count > 0                  — detector proposals ∩ goal.allowed_actions
4. no equivalent open incident                 — same deduplication_key, non-terminal status (§13.4)
5. cooldown not active, or severity strictly increased (§13.4)
```

Clause by clause, as enforced:

- **Clause 1** is "an active goal exists" — relevance *to* that goal is not re-derived per evaluation, because it is
  fixed per signal type by the wording registry (§13.1): every signal type is direct or indirect to the one
  objective the contract can carry. A missing or paused goal suppresses every triggered detection with
  `GOAL_NOT_AFFECTED`. A detector that cannot evaluate at all without a goal (the margin floor needs the goal's
  minimum) short-circuits to the same suppression before triggering logic runs.
- **Clause 2**'s threshold is `max(min_impact_usd, projected_weekly_revenue_fraction × projected_weekly_revenue)`
  with committed configuration `$100` and `0.02`. The threshold is a function of the *current* forecast, not of the
  goal's frozen baseline. An impact the detector could not estimate (`null` — e.g. conversion with no baseline)
  counts as below materiality.
- **Clause 3** intersects before the gate: a detection whose every proposal the contract forbids is suppressed with
  `NO_ELIGIBLE_ACTION` and never authorizes an autonomous action.
- **Clauses 4–5** are the deduplication and cooldown rules of §13.4.

Default materiality parameters are demo configuration, not universal business rules. An evaluation suppressed with
`GOAL_NOT_AFFECTED` persists its observed value, threshold and impact estimate on the `DetectorRun`; the evidence
*map* is carried by the signal only, so a suppressed evaluation keeps its numbers but not the full evidence
dictionary.

> **Pending (v3):** persist the evidence map on the `DetectorRun` itself, so a suppressed evaluation records the
> same evidence a triggered one does and the Console can show *why* nothing was material with full detail.

### 13.3 DetectorRun

The Signal Engine persists the deterministic evaluation that produced or suppressed a signal — every evaluation,
triggered or not:

```json
{
  "detector_run_id": "detector_044",
  "detector_name": "inventory_plan_at_risk",
  "store_id": "demo_store",
  "goal_id": "goal_001",
  "goal_version": 1,
  "correlation_id": "corr_003",
  "root_trigger_id": "evt_180",
  "causation_ref": {
    "artifact_type": "event",
    "artifact_id": "evt_180"
  },
  "input_event_ids": ["evt_180"],
  "input_state_version": 827,
  "observed_value": 0.71,
  "threshold_value": 0.65,
  "estimated_impact": 158.40,
  "eligible_actions_count": 4,
  "cooldown_status": "CLEAR",
  "decision": "TRIGGERED",
  "reason_code": "THRESHOLD_EXCEEDED",
  "evaluated_at": "2026-08-25T14:32:02Z"
}
```

`detector_name` carries the **signal type** (e.g. `inventory_plan_at_risk`), not the detector's internal name
(`inventory_risk`) — the two differ for six of the seven detectors (§14). `observed_value`, `threshold_value` and
`estimated_impact` are nullable: a detector that could not evaluate persists `null`, never a fabricated zero.

Supported decisions (4):

- `TRIGGERED` — a new signal was emitted and an incident opened.
- `UPDATED_EXISTING_INCIDENT` — a severity increase merged into the open incident (§13.4).
- `SUPPRESSED` — triggered but gated (materiality, goal, eligibility, dedup or cooldown).
- `NO_MATERIAL_CHANGE` — the detector's own predicate did not trigger.

`TRIGGERED` and `UPDATED_EXISTING_INCIDENT` are the material decisions; `SUPPRESSED` and `NO_MATERIAL_CHANGE` are
the quiet-day aggregate — the causal feed and the goal summary count them as evidence of vigilance ("N events
evaluated, nothing needed action", §23).

Deterministic reason codes (8, all reachable): `THRESHOLD_EXCEEDED`, `BELOW_THRESHOLD`, `BELOW_MATERIALITY`,
`COOLDOWN_ACTIVE`, `DUPLICATE_INCIDENT`, `NO_ELIGIBLE_ACTION`, `GOAL_NOT_AFFECTED`, `SEVERITY_NOT_INCREASED`.

`cooldown_status` takes three values: `CLEAR`, `ACTIVE`, and `BYPASSED` — the last recorded when a severity
increase re-triggers through an active cooldown (§13.4).

**Determinism conventions.** A detector is a pure function of `(snapshot, goal, config, open incidents, cooldowns)`:
SKUs and candidates are iterated in sorted order; ties keep the lexically smaller entity; the worst-entity
evaluation is persisted even when nothing triggers (the record shows what was closest to the line); the Monte-Carlo
seed is the committed constant (§11). Two ingestions of the same event stream produce byte-identical decisions.

**The daily-review gate record.** The deterministic §9.3 gate persists its decision into the same `detector_runs`
collection as an eighth kind of document with `detector_name = "daily_review_gate"`. It reuses the DetectorRun field
set with a narrower vocabulary — `decision ∈ {TRIGGERED, SUPPRESSED}`, `reason_code ∈ {THRESHOLD_EXCEEDED,
BELOW_THRESHOLD, GOAL_NOT_AFFECTED}`, `cooldown_status` always `CLEAR` — plus one extra `gate` object:

```json
{
  "elapsed_days": 2.0031,
  "remaining_days": 4.9969,
  "realized_revenue": 1834.20,
  "baseline_daily_revenue": 964.11,
  "target_pace": 1931.53,
  "pace_tolerance": 0.05,
  "underperforming": true,
  "remaining_budget": 231.50,
  "revision_incident_ids": ["inc_044"],
  "opportunities": [{ "kind": "overstock", "sku": "BODY-BUTTER-200", "days_of_supply": 96.4 }],
  "open_incident_count": 1
}
```

`observed_value` is the realized revenue since the horizon start, `threshold_value` the target pace
(`baseline_daily_revenue × elapsed_days`), `estimated_impact` the pace shortfall. The gate triggers when the goal is
underperforming (elapsed ≥ 1 day and realized revenue < `target_pace × (1 − 0.05)`), when a feasible proactive
opportunity exists (overstock or bundle thresholds against the allowed tools), or when an incident sits in a
revision status (`POLICY_BLOCKED`, `NO_ACTION`, `REPLANNING`, `ROLLED_BACK`); a goal past its horizon suppresses
with `GOAL_NOT_AFFECTED`. Full semantics in §9.3.

For the MVP, every detector evaluation produced by Scenario Lab inputs, sandbox recipes, storefront purchases,
scheduled reviews and events relevant to the active goal is persisted. This permits the Console and the causal feed
to explain both activation and non-activation (§22.4, §23). Detector runs are readable at
`GET /v1/detector-runs` (default page 200, maximum 500; §21).

### 13.4 Deduplication, cooldown and hysteresis

- **One open incident per `deduplication_key`.** "Open" means any non-terminal status per the §18 state machine —
  `OPEN`, `PLANNING`, `EXECUTING`, `MONITORING`, `REPLANNING`, `ROLLING_BACK`, `ROLLED_BACK` all deduplicate;
  terminal statuses (`RESOLVED`, `FAILED`, `POLICY_BLOCKED`, `NO_ACTION`, `CLOSED_BY_MERCHANT`) do not. A
  goal-amendment reevaluation may name one terminal incident to treat as open (`include_incident_id`), so the rerun
  under the amended contract updates that incident instead of opening a twin (§34).
- **Cooldowns.** Reactive signal types cool down 6 hours; opportunity types (`bundle_opportunity_detected`,
  `overstock_risk_detected`) 24 hours. A cooldown is active strictly before `cooldown_until`. The cooldown registry
  is rebuilt on every event from all persisted signals of the store, keeping the latest `cooldown_until` per
  deduplication key — a signal whose incident has already resolved still cools its key down, so a re-trigger within
  the window after resolution is `COOLDOWN_ACTIVE`, not a new incident.
- **Severity bypass and evidence update.** A detection whose severity rank is *strictly greater* than the open
  incident's (low < medium < high < critical) bypasses any active cooldown (`cooldown_status = BYPASSED`) and is
  recorded as `UPDATED_EXISTING_INCIDENT`: the incident's severity becomes the maximum, its priority the strongest
  of the two, `entity_ids` the union, locked entities recomputed, evidence dict-merged with the new signal's keys
  winning, and the incident re-points at the new signal; the incident's *status* is not changed. The update
  publishes a trigger, so the agent re-evaluates the worsened situation. A detection with same-or-lower severity
  never touches the incident: it is suppressed with `SEVERITY_NOT_INCREASED` (cooldown active) or
  `DUPLICATE_INCIDENT` (cooldown clear). Evidence on an existing incident is updated **only** by a severity
  increase.
- **Hysteresis.** Activation and resolution use different bars, but they live in different subsystems:
  activation thresholds are the detector's (§14); resolution is decided by the deterministic verifier (§9.5)
  against the `success_threshold` the executed plan's verification contract carries (§16.1). Per-type
  resolution values exist in the committed detector configuration (`resolve_stockout_probability` 0.40,
  `resolve_relative_drop` 0.10, `resolve_buffer_pct` 0.02, `resolve_days_of_supply` 30,
  `resolve_completion_drop_points` 0.05) and the deterministic test double's planner mirrors them where the
  metric allows — inventory resolves below a 0.40 probability against the 0.65 activation, margin at minimum +
  0.02 against the + 0.01 activation buffer, checkout at current + 0.05 points; conversion and overstock use
  context-derived thresholds instead (§14.2, §14.6) — so the local demo exhibits the intended oscillation-free
  behaviour. With a real model backend the threshold is model-proposed and schema-checked only.

> **Pending (v3):** bind the committed `resolve_*` values as the code-enforced minimum `success_threshold` per
> signal type at plan validation, so hysteresis is a property of the system rather than a convention of the
> planner, and no model output can weaken the resolution bar.

### 13.5 Business snapshot and windows

The `BusinessSnapshot` is the deterministic aggregate the detectors evaluate against — recomputed in full from the
source collections (orders, sessions, checkouts, campaigns, inventory, products) on every ingested event, inside
the same transaction that persists the detector runs (§12.4).

Persisted shape (schema version 1):

| Field | Meaning |
| --- | --- |
| `snapshot_id`, `store_id`, `state_version`, `as_of` | identity; `as_of` is the event's business time; `state_version` increments per event |
| `rolling_7d_net_revenue`, `rolling_7d_cogs`, `rolling_7d_gross_margin_pct` | §11 revenue window; margin `null` on zero revenue |
| `projected_weekly_revenue` | Σ forecast × 7 × effective price (§11) |
| `marketing_spend_total` | cumulative campaign spend, paused campaigns included |
| `sku_velocity{sku}` | recent velocity, same-weekday baseline, `adjusted_daily_forecast` (the unadjusted blend, §11) |
| `stock{sku}` | `on_hand` (effective, matured inbound credited), `reserved`, `available` (clamped), `safety_stock`, `inbound` (future lots only), `age_days` (days since `stocked_at`) |
| `conversion` | 24-hour window: sessions, orders, rate, baseline rate |
| `checkout` | 24-hour window: starts, completions, rates, abandon-reason tally |
| `campaigns{campaign_id}` | active campaigns only: spend, attributable revenue, recipients, conversions, rates, incremental profit, hours active |
| `extras` | `windows` (the §11 window table), plus derived diagnostics |

Storage is a pointer-plus-history pair: `business_snapshots/current_{store_id}` always holds the latest snapshot,
and an immutable `snap_*` history document is written per event, so any detector decision can be replayed against
the exact state it saw (`input_state_version` on the DetectorRun and the signal).

Two campaign-window subtleties detectors depend on: `campaigns` contains **active** campaigns only, while the spend
of paused and ended campaigns remains inside `marketing_spend_total` (budget consumption never disappears); and a
campaign's `baseline_conversion_rate` is the store-wide session baseline, while its own `conversion_rate` is
`conversions / recipients` — two different denominators, documented in §14.4.

### 13.6 What perception persists and costs

Perception is free of model cost by construction. The signal worker's event handler imports nothing from the model
layer; the whole path is one document-store transaction plus post-commit publishes. Per event it recomputes the
snapshot, runs the detectors, and writes:

| Ingested event | Detector evaluations run | Documents written |
| --- | --- | --- |
| Any commerce, tool-generated, sandbox or Shopify event | all 7, in registry order | 7 `detector_runs` + snapshot history + pointer + event marker (+ 1 signal + 1 incident open/update when material) |
| `goal.daily_review_due` | 1 (`daily_review_gate`) | 1 gate record + snapshot + pointer + marker |
| `goal.activated` | 0 | goal baseline freeze + snapshot + pointer + marker |
| `goal.amended` | 0 on the push copy | deferred to the amendment reevaluation task, which reruns all 7 under goal N+1 (§34) |

Every detector run is persisted *before* signal handling, so the record of vigilance exists even when everything
was quiet. Model calls in perception: **zero** — no `model_calls` document, no tokens, no pricing lookup. The model
is reached only through the `business-signals` message published after commit, and only for the incidents the gate
let through. This is the structural version of the §25 requirement that a thousand raw events must not cause a
thousand model calls: they cannot, because no code path from an event to a model exists.

What the model eventually sees of a signal is also not the raw record: detector evidence passes a numeric/token
allowlist projection before it enters any prompt, and the projection is persisted per run (§15.4).

---

## 14. Seven end-to-end signal workflows

The detector registry lists exactly seven detectors, in the order of this section. A detector's internal `name`
(its configuration key) differs from the `signal_type` it emits — the persisted `detector_name` — for six of the
seven:

| # | Detector `name` (config key) | `signal_type` (emitted / persisted) |
| --- | --- | --- |
| 1 | `inventory_risk` | `inventory_plan_at_risk` |
| 2 | `conversion_drop` | `conversion_drop_detected` |
| 3 | `margin_floor` | `margin_floor_at_risk` |
| 4 | `campaign_underperforming` | `campaign_underperforming` |
| 5 | `bundle_opportunity` | `bundle_opportunity_detected` |
| 6 | `overstock` | `overstock_risk_detected` |
| 7 | `checkout_friction` | `checkout_friction_detected` |

**Shared inputs.** Every detector receives the same deterministic context: the business snapshot (§13.5), the
active goal, the open incidents, the cooldown registry, the committed configuration, and four context extensions
the snapshot does not carry — per-SKU effective prices (`sku_prices`), unit costs (`sku_unit_costs`), the
affinity pairs (`affinity_pairs`) and the products off sale (`off_sale_skus`) — plus the configured
`average_order_value`. v2 treated these extensions as a documented deviation from a locked context; v3 makes them
part of the contract: they are deterministic projections of the same source collections, computed from the same source read
the snapshot itself is computed from, inside the same ingest.

**A product off sale sells nothing.** `off_sale_skus` is the set of SKUs whose product document carries
`active: false` — `build_off_sale_skus`, built by the signal worker from the `products` documents read for the
same detector evaluation; a product without the flag counts as on sale. Its velocity window still holds up to seven days of
the sales made before the pause (§11), and those are the past, not a forecast: the shared `adjusted_daily` read
returns 0.0 for such a SKU, the inventory detector never lists it (§14.1), the overstock detector never names it
(§14.6) and a bundle pair naming it is not a candidate (§14.5). This is the perception half of one rule — the
simulator forecasts zero for the same product (§16.2) and the verifier reads it the same way (§9.5) — so a pause
the agent made (`update_product_status`, §17.1) is neither re-detected as a stockout every cooldown nor read as
overstock evidence.

**Impact-pricing fallbacks.** When an entity's real economics are unknown, impact estimates degrade through fixed
chains rather than failing: unit price = context price → `projected_weekly_revenue / (7 × Σ velocity)` →
`fallback_unit_price` $25.00; unit cost = context cost → `price × (1 − blended margin)`; blended margin = snapshot
rolling margin → `fallback_gross_margin_pct` 0.30; and the committed `average_order_value` is **$45.96**, derived
from the 60-day seed orders. All fallbacks are demo configuration.

**How verification is actually decided.** The per-detector `verification_policy` below is a *suggested window*
only. The executed plan carries its own verification contract — `{primary_metric, expected_direction,
success_threshold, window_type, window_value}` — proposed by the planner within §16.1 and evaluated by
deterministic code (§9.5): the verifier reads one of seven metrics (`conversion_rate`,
`checkout_completion_rate`, `gross_margin_pct`, `net_revenue`, `campaign_incremental_profit`,
`stockout_probability`, `days_of_supply`; anything else is `INCONCLUSIVE`), converts the window to business seconds
(hours 3600, days 86400, sessions 60, orders 300), clips it to the goal's remaining horizon with a 1-hour floor,
and applies the `HARMFUL` tolerance `max(5 % × |baseline|, 0.01)`. The "Deterministic planner convention" line per
detector below records what the test double (`fake` backend, §15.3) proposes — the convention every local test and
eval exercises; a real model backend proposes its own values within the same schema.

**Priorities and locks.** The worker maps each signal type to an incident priority (1 = highest):
`inventory_plan_at_risk` 2, `margin_floor_at_risk` 3, `conversion_drop_detected` and `checkout_friction_detected`
4, `campaign_underperforming` 5, `bundle_opportunity_detected` and `overstock_risk_detected` 7 — level 6 is
reserved for the incident-less daily review and is never assigned (§18.2).
Priority escalates to 1 (`HARD_CONSTRAINT_BREACH`) when the signal reports `constraint_at_risk` with critical
severity — in the MVP only the margin floor does. Incidents at priority ≤ 3 lock the signal's entities against
lower-priority plans; the full priority and lock specification is §18.

Overview (thresholds are the committed demo configuration):

| Signal | Trigger (summary) | Priority | Cooldown | Dedup entity | Suggested window | Sandbox recipe (§23) |
| --- | --- | --- | --- | --- | --- | --- |
| `inventory_plan_at_risk` | stockout probability before goal end > 0.65 | 2 | 6 h | SKU | hours 6 | `demand_spike`, `inventory_shock` |
| `conversion_drop_detected` | ≥ 100 sessions and conversion ≥ 25 % below baseline | 4 | 6 h | store | sessions 100 | `low_intent_traffic` |
| `margin_floor_at_risk` | rolling margin < minimum + 1 pt buffer | 3 (→ 1 on breach) | 6 h | store | hours 24 | — (scenario `margin_risk`) |
| `campaign_underperforming` | sample reached and profit < 0 or conversion ≥ 30 % below baseline | 5 | 6 h | campaign | hours 6 | `campaign_burn` |
| `bundle_opportunity_detected` | support ≥ 0.05, confidence ≥ 0.20, lift ≥ 1.5, stock and margin feasible | 7 | 24 h | pair `A+B` | orders 50 | — (scenario `bundle_opportunity`) |
| `overstock_risk_detected` | > 45 days of supply and ≥ 30 days of age, not already mitigated | 7 | 24 h | SKU | days 7 | — (scenario `overstock`) |
| `checkout_friction_detected` | ≥ 50 starts, completion ≥ 15 pts below baseline, ≥ 40 % share one supported reason | 4 | 6 h | store | sessions 50 | `checkout_errors` |

Every detector has one committed scenario that proves it end to end, plus the integrated `weekly_autopilot` week
(§23). All seven run on **every** perceived event — including the two opportunity detectors, which v2 described as
daily-review-driven; the daily review gate (§9.3) additionally lists overstock and bundle opportunities on its own
schedule.

### 14.1 `inventory_plan_at_risk`

**Purpose:** Prevent an active plan from exhausting stock before the goal horizon ends.

**Perceived inputs:** per-SKU stock (available, safety stock, future inbound lots), the adjusted daily forecast,
the remaining goal horizon.

**Trigger, as coded:** for each stocked SKU whose adjusted daily forecast is positive — a SKU in
`off_sale_skus` reads as zero demand and is skipped, so a pause the agent made is never re-detected as a
stockout (§14) — in sorted order, compute `stockout_probability([daily] × horizon_days, available,
safety_stock, seed = 20260819, draws = 500, inbound = future lots as (eta − today, quantity))` (§11); the
worst SKU wins (strict `>`, ties keep the lexically smaller); the detector triggers when `probability > 0.65`.
`horizon_days = max(1, ceil(seconds_to_goal_end / 86400))`, 7 without a goal. A store with no forecast demand
persists a non-triggered evaluation against the `store_id` with impact 0.0.

**Severity:** `critical` when probability ≥ 0.90, else `high`.

**Impact estimate:** `round(unmet_demand_units × unit_price, 2)` — the revenue priced on the forecast demand the
supply (inbound included, net of safety stock) cannot serve (§11 "Projected stockout date").

**Eligible tools (proposal order):** `pause_bundle`, `replace_bundle_product`, `update_product_price`,
`reorder_storefront`, `request_restock`. The first four dampen or redirect demand — v2's "reduce exposure" is
`reorder_storefront`; "promote a substitute" has no tool and was dropped. `request_restock` is the one tool that
resolves the supply constraint instead of dampening demand around it (§17); it exists because the crisis this
detector guards against must be *fixable*, not only survivable.

**Evidence keys (6):** `available_inventory`, `forecast_demand_until_goal_end`,
`confirmed_inbound_until_goal_end`, `unserved_forecast_demand`, `projected_stockout_date` (ISO date or `null`),
`stockout_probability`.

**Suggested window:** hours 6. Deterministic planner convention: `stockout_probability`, direction decrease,
success threshold 0.40, window days 4 — margin compliance is enforced pre-execution by the policy gate (§16.3), not
re-measured by this metric.

### 14.2 `conversion_drop_detected`

**Purpose:** Detect a material deterioration in storefront conversion.

**Perceived inputs:** the 24-hour conversion window and its 7-day baseline (§13.5).

**Trigger, as coded:** `sessions ≥ 100` in the current window AND
`relative_drop = 1 − conversion_rate / baseline ≥ 0.25`. A window with no rate or no positive baseline does not
trigger and persists impact `null` (which the gate treats as below materiality, §13.2).

**Severity:** `critical` when the relative drop ≥ 0.60; `high` ≥ 0.40; else `medium`.

**Impact estimate:** `max(baseline − rate, 0) × sessions × average_order_value` ($45.96 committed).

**Eligible tools (2):** `reorder_storefront`, `set_featured_product`. v2's "restore the previous layout" and
"remove an underperforming featured offer" have no forward tool — restoring a previous state is `rollback_action`,
which is system-initiated and never plannable (§17).

**Evidence keys (6):** `sessions`, `orders`, `conversion_rate`, `baseline_conversion_rate`, `relative_drop`,
`estimated_lost_revenue`.

**Suggested window:** sessions 100. Deterministic planner convention: `conversion_rate`, direction increase,
threshold from the observed context, window days 1. v2's "conversion improves ≥ 10 % over the next 100 sessions" is
not what code measures; the measured contract is the plan's.

### 14.3 `margin_floor_at_risk`

**Purpose:** Prevent current actions or cost changes from violating the minimum gross margin.

**Perceived inputs:** the rolling 7-day gross margin (the projection proxy for the horizon margin), the goal's
`minimum_gross_margin_pct`, projected weekly revenue.

**Trigger, as coded:** `rolling_7d_gross_margin_pct < round(minimum_gross_margin_pct + 0.01, 6)` — the one-point
activation buffer. Without an active goal there is no minimum to evaluate: the detector short-circuits to a
`GOAL_NOT_AFFECTED` suppression. A `null` margin (no revenue in the window) does not trigger.

**Severity:** `critical` when the margin is already below the minimum — an active constraint breach, which also
escalates the incident to priority 1 — else `high`.

**Impact estimate:** `margin_shortfall × projected_weekly_revenue`, where
`margin_shortfall = max(threshold − margin, 0)`; `goal_impact.constraint_at_risk = true` (the only detector that
sets it).

**Eligible tools (4):** `update_product_price`, `update_product_discount`, `pause_bundle`, `pause_campaign`.

**Evidence keys (5):** `projected_gross_margin_pct`, `minimum_gross_margin_pct`, `activation_buffer_pct`,
`margin_shortfall_pct`, `projected_weekly_revenue`.

**Suggested window:** hours 24. Deterministic planner convention: `gross_margin_pct`, direction increase, success
threshold `minimum + 0.02` (the resolution buffer, §13.4), window hours 6.

### 14.4 `campaign_underperforming`

**Purpose:** Stop or modify campaign spend that is not creating sufficient commercial value. Campaigns here are the
budgeted sandbox customer-messaging campaigns of §4 — recipients, sends, opens, clicks, conversions, revenue and
spend; the only consumers of `maximum_marketing_spend`.

**Perceived inputs:** the snapshot's active-campaign metrics (§13.5).

**Trigger, as coded:** per active campaign, the sample gate `hours_active ≥ 4` AND (`recipients ≥ 100` OR
`spend ≥ $20`) must pass; the campaign then triggers when `campaign_incremental_profit < 0` OR
`1 − conversion_rate / baseline ≥ 0.30`. The worst candidate by `(profit, campaign_id)` is selected; when nothing
triggers, the least profitable campaign's evaluation is still persisted. `hours_active` is measured on the business
clock. Observed/threshold pairs: profit vs 0.0 on the profit path; relative drop vs 0.30 on the conversion-only
path.

**Severity:** `critical` when incremental profit ≤ −$100; `high` when < 0; else `medium` (conversion-only path).

**Impact estimate:** `max(−incremental_profit, 0) + spend_per_hour × 24` — the realized loss plus the projected
spend over the next 24 hours if nothing changes.

**Eligible tools (3):** `pause_campaign`, `create_campaign`, `update_product_discount`. v2's "change segment" and
"change the promoted product" are expressed as pause-and-create; "reduce the offer" is the discount tool.

**Evidence keys (11):** `campaign_id`, `spend`, `attributable_revenue`, `recipients`, `conversions`,
`conversion_rate`, `baseline_conversion_rate`, `conversion_relative_drop`, `incremental_profit`, `hours_active`,
`projected_spend_next_window`.

**Suggested window:** hours 6. Deterministic planner convention: `gross_margin_pct`, direction increase, threshold
at the goal minimum, window hours 4 — a margin-side proxy; "no additional spend after a pause" is verified by the
pause itself (a paused campaign accrues no spend).

**Documented limitation:** the campaign's `conversion_rate` is `conversions / recipients`, while its
`baseline_conversion_rate` is the store-wide *session* baseline — two different denominators. The relative-drop
branch therefore compares recipient conversion against session conversion; the profit branch, which does not
depend on the baseline, is the primary trigger.

### 14.5 `bundle_opportunity_detected`

**Purpose:** Proactively create a commercially sound cross-sell opportunity.

**Perceived inputs:** the 60-day affinity pairs, per-SKU days of supply, prices and unit costs, the goal's minimum
margin.

**Trigger, as coded:** per affinity pair naming no SKU in `off_sale_skus` — a bundle cannot offer a product nobody
can buy, so a pair naming one is not a candidate however strong its affinity (§14) — `support ≥
0.05` AND `confidence ≥ 0.20` AND `lift ≥ 1.5` AND both SKUs have `days_of_supply ≥ 7.0` AND the margin after the
feasible 10 % bundle discount clears the goal's `minimum_gross_margin_pct` (fallback 0.30 without a goal-level
minimum). The best qualifying pair by `(lift, entity)` descending wins; with no candidate pair at all — none in
the context, or every pair naming a product off sale — the detector persists a non-triggered evaluation with
impact 0.0, and with pairs but no qualifying one it persists the best-lift pair's evaluation with its computed
impact estimate.
Margin after discount uses real economics when both prices are known — `1 − (cost_A + cost_B) / ((price_A +
price_B) × 0.9)` — else the blended-margin approximation `1 − (1 − margin) / (1 − discount)`.

**Severity:** `medium` when lift ≥ 3.0, else `low`.

**Impact estimate:** `adjusted_daily_A × 7 × max(confidence − orders_with_B_share, 0) × price_B × 0.9` — the
incremental weekly attach revenue at the discounted price, with A's weekly orders approximated by A's unit
forecast.

**Eligible tools (2):** `create_bundle`, `set_featured_product`. v2's "add cross-sell recommendation" has no tool.

**Evidence keys (11):** `sku_a`, `sku_b`, `support`, `confidence`, `lift`, `orders_with_both`, `total_orders`,
`days_of_supply_a`, `days_of_supply_b`, `margin_after_discount`, `feasible_discount_pct`.

**Suggested window:** orders 50. Deterministic planner convention: `net_revenue`, direction increase, threshold
0.0, window days 2 — attach rate and AOV are not verifier-readable metrics (§9.5); revenue is the honest proxy.

### 14.6 `overstock_risk_detected`

**Purpose:** Improve sell-through of products carrying excessive inventory.

**Perceived inputs:** per-SKU available stock, inventory age (`age_days`, days since `stocked_at`), the adjusted
daily forecast, open incidents.

**Trigger, as coded:** per stocked SKU not in `off_sale_skus` — the zero demand of a product Margvia took off sale
is Margvia's own doing, not evidence of a slow mover, so such a SKU is never named, not even as the persisted
fallback (§14) — `days_of_supply > 45` AND `age_days ≥ 30` AND the SKU is not already actively
mitigated, meaning it appears in the `entity_ids` or `locked_entity_ids` of a non-terminal incident of a
*different* signal type. The worst days-of-supply SKU wins and is persisted even when nothing qualifies.

**Severity:** `medium` when days of supply ≥ 90, else `low`.

**Impact estimate:** `max(available − ceil(45 × adjusted_daily_forecast), 0) × unit_cost` — the capital tied up in
the units above a 45-day cover.

**Eligible tools (4):** `set_featured_product`, `create_bundle`, `update_product_discount`, `create_campaign`.

**Evidence keys (7):** `sku`, `available_inventory`, `adjusted_daily_forecast`, `days_of_supply`,
`inventory_age_days`, `excess_units`, `capital_at_risk`.

**Suggested window:** days 7. Deterministic planner convention: `days_of_supply`, direction decrease, to a
days-of-supply threshold, window days 2.

In the committed seed only `BODY-BUTTER-200` (stocked 45 days before the anchor) is old enough to qualify; the
other 11 SKUs are 12 days old — the detector is deliberately quiet on a healthy store.

### 14.7 `checkout_friction_detected`

**Purpose:** Reduce material abandonment at checkout.

**Perceived inputs:** the 24-hour checkout window, its 7-day baseline and the abandon-reason tally (§13.5).

**Trigger, as coded:** `checkout_starts ≥ 50` AND `completion_drop_points = baseline − rate ≥ 0.15` AND the top
abandon reason's share ≥ 0.40 AND that reason is one of the four supported reasons: `shipping_cost`,
`payment_failed`, `price_concern`, `delivery_time`. The top reason is the highest count with an alphabetical
tie-break. An abandoned checkout without a stated reason is stored as `"unknown"` (§12.2) and can therefore never
satisfy the reason clause — friction Margvia cannot name is friction it does not act on.

**Severity:** `high` when the drop ≥ 0.30 points, else `medium`.

**Impact estimate:** `max(completion_drop_points, 0) × checkout_starts × average_order_value`.

**Eligible tools (2):** `update_free_shipping_threshold`, `update_checkout_message`. v2's "add a relevant product
recommendation that helps reach the threshold" ships through the checkout message.

**Evidence keys (8):** `checkout_starts`, `completed`, `completion_rate`, `baseline_completion_rate`,
`completion_drop_points`, `top_abandon_reason`, `top_abandon_reason_share`, `abandon_reasons` (the tally).

**Suggested window:** sessions 50 — the window vocabulary has no `checkouts` type; sessions is the documented
substitute. Deterministic planner convention: `checkout_completion_rate`, direction increase, threshold
`current + 0.05` (the resolution buffer, §13.4), window orders 50.


---

# Part IV — Reason

## 15. Agentic decision workflow

This section and §16 specify the **Reason** clause of the operating loop: one bounded run per trigger in which the
model diagnoses, proposes and reviews while deterministic code assembles the context, simulates every candidate,
enforces the merchant's constraints, ranks the survivors and decides the outcome. The model proposes; code controls.

### 15.1 ADK graph

Every bounded run executes the same straight-line stage sequence inside the agent runtime (Google ADK; the pinned
dependency is `google-adk >= 2.7, < 3`, resolved 2.7.1). Three stages call the model; every other stage is
deterministic code:

```text
LoadContext              (code — context assembly + persisted context projection, §15.4)
    ↓
CommerceDirector         (model — diagnosis)
    ↓
ActionPlanner            (model — 2–4 candidate plans)
    ↓
DeterministicSimulation  (code — per candidate, sequentially, one shared seed, §16.2)
    ↓
PolicyGate               (code — nine rules, §16.3)
    ↓
RiskAuditor              (model — runs only when ≥ 1 plan passed the gate; may remove, never resurrect, §16.5)
    ↓
OutcomeMemoryGuard       (code — blocks repeats of calls the goal verified harmful, §15.6)
    ↓
PlanSelector             (code — deterministic ranking, §16.4)
    ↓
OutcomeDiscriminator     (code — NO_ACTION vs POLICY_BLOCKED when nothing is selected, §16.3)
    ↓
ActionExecutor           (code — HTTP hand-off to the Commerce API Tool Gateway, §17)
    ↓
ScheduleVerification     (code — baseline capture + horizon-bounded window + task enqueue, §9.5)
    ↓
End                      (run summary finalized in a finally block, §15.5)
```

OutcomeMemoryGuard and OutcomeDiscriminator are conceptual names for deterministic code inside the selection
path (§15.6, §16.3); they are not separately recorded in `agents_visited`, which lists `LoadContext`, the three
model stages, `DeterministicSimulation`, `PolicyGate`, `PlanSelector`, `ActionExecutor` and
`ScheduleVerification`.

Stage-level facts the diagram implies:

- **Simulation is per candidate with one shared seed.** Candidates are simulated one after another, and every
  candidate of the run uses the same deterministic seed (§16.2.1), so paired before/after estimates share their
  random draws and differences between candidates are differences in the plans, never in the sampling.
- **Entering the run transitions the incident.** A signal-triggered run moves its incident `OPEN → PLANNING` and
  appends its `workflow_run_id` to the incident's `workflow_run_ids` before any model call.
- **Every candidate is persisted** — selected, not selected, and rejected alike — with its simulation, policy
  verdict, audit flags, rank and status (§15.5).
- **The runtime never writes commerce state.** `ActionExecutor` delegates the selected plan over HTTP to
  `POST /internal/plans/execute` on the Commerce API; the agent runtime writes no commerce collection. The gateway
  rejects the execution with `STALE_GOAL_VERSION` when the plan was ranked under a superseded goal version (§17).
- **Structural guarantees.** The RiskAuditor receives only policy-passing plans, so it can never resurrect a gate
  failure. A schema violation performs one repair retry, then marks the run `FAILED_SCHEMA` with zero tool calls —
  execution code is only reachable after every stage validated. The `AgentRunSummary` is finalized in a `finally`
  block, so no run completes without its summary.

#### Session and state posture

The model is stateless within the run as well as between runs (§15.6 carries the full memory contract):

- Each bounded run is one ADK session: `session_id = workflow_run_id`, application name `margvia_agents`, user id
  `agent`, backed by an in-memory session service shared per process. Sessions are never read back and do not
  survive the process — a "session" here is the technical unit of one bounded run, not a memory.
- Every stage is a fresh `LlmAgent` with `include_contents="none"`: no stage sees another stage's messages or
  output. The only inter-stage data flow is code copying the Director's structured diagnosis into the planner's
  context and the gate-passing plans into the auditor's context.
- Each stage call is its own ADK invocation, so a run has several invocation ids — one per model call, recorded on
  each `ModelCallSummary` (§15.5).
- The static instruction template carries a stage marker (`MARGVIA_STAGE: <name>`); the per-run context travels in
  the user message under a `MARGVIA_CONTEXT_JSON:` header. The prompt template hash is the SHA-256 of the
  instruction and is stable across runs.

#### Run identity

`workflow_run_id` is derived, not random: a hash of `(trigger_type, delivery_ref, incident_id, goal_version,
replan_count)`. A redelivered trigger therefore maps to the same run; a run that already reached a decided status
is echoed with `duplicate: true` instead of re-executing, and only runs in `UNDECIDED_RUN_STATUSES = {RUNNING,
FAILED}` are retried under the same id. Only a bare scheduler payload with no business reference gets a fresh
identifier. Merchant-directed and eval runs pass their own ids. The full at-least-once delivery discipline —
delivery leases, the push claim key, the 204/503 contract — is specified in §26.

#### Model-call budget

The number of model calls per bounded run is structural, not statistical. Each stage invocation makes one call,
plus at most one repair call when the first output fails schema validation (§15.3):

| Run type | Model calls | Maximum with repairs |
| --- | --- | --- |
| Planning run with ≥ 1 gate-passing plan (signal, daily review, goal activation, replan) | 3 | 6 |
| Planning run where no plan passes the gate (auditor skipped) | 2 | 4 |
| Merchant-directed run (§34) — RiskAuditor only, and only when the gate passes | 0–1 | 2 |
| Verification run (`VerifierSummary`, §9.5) | 1 | 2 |
| Post-rollback read (§9.5.1) | 0 | 0 |
| Goal compilation turn (`ObjectiveCompiler`, §9.1) | 1 | 2 |
| Incident-directive compilation (`IncidentDirectiveCompiler`, §34) | 1 | 2 |

This is why the target metric "model calls per raw event" is zero for perception and bounded for reasoning: a
thousand events cause at most the runs the materiality gate admits (§13.2), and each run costs two to three calls.

#### Traces and spans

Each bounded run executes inside one OpenTelemetry trace. ADK instrumentation records agent, model and tool
activity; Margvia adds custom business spans that ADK cannot infer: `agent_run` (wrapping the run), `context.load`,
`simulation` (carrying the seed), `policy.gate`, `plan.select`, `plan.execute`, `verification.schedule`,
`llm.stage` (one per model call) and `goal.compile`. Resource locks are computed inside `context.load` and carry no
separate span. Deferred verification starts a new trace joined to the original by the causal ids (§24.3).

### 15.2 Agent responsibilities

Six model stages exist. Each is a module with a stable stage name, a versioned prompt template (id, version, hash),
a strict output schema and a per-stage temperature:

| Stage | Prompt template (id / version) | Output schema | Temperature |
| --- | --- | --- | --- |
| Objective Compiler | `objective_compiler` / v3 | `CompiledGoal` | 0.1 |
| Incident Directive Compiler | `incident_directive_compiler` / v1 | `DirectiveCompilation` | 0.1 |
| Commerce Director | `commerce_director` / v1 | `Diagnosis` | 0.2 |
| Action Planner | `action_planner` / v4 | `CandidatePlanSet` | 0.7 |
| Risk Auditor | `risk_auditor` / v3 | `RiskAudit` | 0.2 |
| Verifier Summary | `verifier_summary` / v1 | `VerifierSummary` | 0.1 |

#### Objective Compiler

- Converts supported natural language into a `GoalContractDraft` through a guided multi-turn intake: the output
  carries `status ∈ {clarifying, ready, unsupported}`, an `assistant_message`, the ordered prefix of
  `confirmed_fields` (`objective`, `horizon`, `guardrails`) and, while clarifying, one question with at most four
  options (§9.1).
- Must echo allowed actions verbatim from the closed 12-tool compiler list (`COMPILER_ALLOWED_ACTIONS` — every
  gateway tool except `rollback_action`, which is system-initiated and never grantable, §10.2) and satisfy the
  domain rule `maximum_discount_pct < minimum_gross_margin_pct`; both are enforced by deterministic validation of
  the draft, and the full contract validation of §10.3 runs again after compilation.
- The horizon is anchored by code on the business clock (§23), never by the model.
- Does not activate the goal. Activation is the merchant's explicit confirmation (§9.1).
- Returns unsupported or ambiguous fields explicitly; a schema failure of the compiler returns `UNSUPPORTED_GOAL`
  and activates nothing.

#### Incident Directive Compiler

- Compiles the merchant's free-text message on a running incident into exactly one of five closed, typed directive
  kinds (`EXECUTE_ACTION`, `REQUEST_REPLAN`, `ACCEPT_AND_CLOSE`, `REQUEST_EXPLANATION`, `AMEND_GOAL_CONTRACT`) with
  `status ∈ {READY, NEEDS_CLARIFICATION, UNSUPPORTED}` and closed reason codes for what is missing.
- It can never mint an identifier, create a waiver, skip a confirmation or bypass a policy rule; everything it
  produces is validated and dispatched deterministically, and an `EXECUTE_ACTION` directive travels the same
  simulation, gate and audit path as the agent's own plans. The full protocol is §34.

#### Commerce Director

- Interprets a signal or daily review relative to the active goal and produces a structured `Diagnosis`: summary,
  `urgency ∈ {low, medium, high, critical}`, signal type, echoed key evidence, risks and a recommended focus.
- The prompt forbids tools, plans and invented numbers; evidence values must be echoed from the projected context.
- Calls no commerce tools. Its output feeds the planner's context and is not persisted as a standalone artifact
  (§15.5); the run summary records the stage visit and its model call.

#### Action Planner

- Produces two to four candidate plans, each zero to three sequential typed steps with strictly increasing step
  numbers, a hypothesis and a verification policy (§16.1).
- Must always include **exactly one** zero-step `NO_ACTION` plan — even when one intervention is clearly right, the
  planner returns it plus the hold option, so doing nothing is priced against every proposal in every run.
- Every step's parameters are validated and normalised against the Tool Gateway parameter models **at proposal
  time**, so a gateway-invalid step enters the schema-repair retry instead of failing at execution. The two
  policy-only price keys (`old_price`, `price_pct_change`) are advisory: the gate ignores them when a catalog is
  available and they are stripped before execution (§16.1).
- Must propose only tools in the run's eligible actions; must not target locked entities, propose a no-op step
  (target equal to the current state), re-issue a step this incident already rolled back, or repeat a
  `(tool, entity, direction)` call the goal verified harmful unless the post-rollback read blamed the environment
  (§15.6).
- Merchant replan preferences reach it: `preferred_tools` re-order the eligible actions, `excluded_tools` are
  removed from them, and any proposed plan still using an excluded tool is dropped by code after materialisation.
- The model's free-form `expected_effect` field is accepted and discarded; the persisted expectation of every plan
  is the deterministic simulation's numbers (§16.2). Plan and step identifiers are minted by code, never by the
  model (§16.1).

#### Risk Auditor

- Reviews **only** plans that passed the deterministic policy gate — rejected plans never enter its context, so it
  is structurally unable to resurrect one (§16.5).
- Looks for unsupported assumptions, conflicting effects, redundant actions and operational side effects, and must
  flag with `REPEATS_HARMFUL_ACTION` (severity `block`) any plan repeating a call the goal already verified as
  harmful, except when attribution is `environment` (§15.6).
- Only `severity: "block"` flags remove a plan; `warning` and `info` flags are persisted but do not remove.
- Cannot override a failed hard constraint, and the deterministic outcome-memory guard runs after it with the same
  remove-only authority (§16.5).

#### Verifier

- The metric read and the outcome decision are deterministic code (§9.5). The `VerifierSummary` stage only
  summarises the already-decided outcome for the record; it never computes a metric and never decides.
- Its `recommend_replan` field is advisory. The next decision is a fixed deterministic mapping from the outcome,
  and a replan is not a verifier-side model call: it is a fresh bounded run through the entire graph of §15.1, with
  `replan_count + 1` in its run identity and simulation seed.

### 15.3 Model configuration

#### Backends

One `MARGVIA_MODEL_BACKEND` setting selects the model; the ADK execution path — `LlmAgent`, `Runner`, sessions,
events, schema validation, recording — is identical across all three:

| Backend | Model | Role |
| --- | --- | --- |
| `fake` (default) | `FakeGeminiLlm` (`fake-gemini`) | Deterministic test double: gates, tests and evals run on it |
| `litellm` | `openai/gpt-5.6-luna` via LiteLLM | Development convenience only; never the submission path |
| `vertex` | `gemini-3.7-flash` via Vertex AI | The product and the hackathon submission |

The `FakeGeminiLlm` is a real ADK `BaseLlm` subclass: it routes on the `MARGVIA_STAGE:` marker and returns
deterministic, schema-valid JSON derived only from the structured context in the request — evidence is echoed or
derived, never invented. It fabricates deterministic usage metadata so the full cost pipeline genuinely runs
locally (§24.7). It is not intelligence; it exists so the deterministic majority of the system is testable and
demoable without credentials, and so evals have a stable baseline. `fake` and `vertex` never import `litellm`;
local mode never imports `google.cloud` (both lazily imported and test-enforced).

#### Reasoning effort and temperature

The per-stage generation requirement is:

| Stage | Reasoning effort | Temperature |
| --- | --- | --- |
| Objective Compiler | medium | 0.1 |
| Incident Directive Compiler | medium | 0.1 |
| Commerce Director | medium | 0.2 |
| Action Planner | **xhigh** | 0.7 |
| Risk Auditor | medium | 0.2 |
| Verifier Summary | medium | 0.1 |
| Merchant narrative | no model call — deterministic templates over persisted evidence (§24.10) | — |

The planner is the one generative search in the system and gets the highest effort; every other stage performs
bounded interpretation or conservative review of a small structured input. **Deliberate deviation:** v2 specified
"High" thinking for the Risk Auditor; v3 specifies medium because the auditor reviews already-simulated,
already-gated plans and its only authority is removal — deep deliberation there buys latency, not safety, and the
safety layer is the deterministic gate, not the auditor.

Each column is honoured where the provider supports it: temperature is applied on the `fake` and `vertex` backends
through the generation config; the LiteLLM adapter maps the stage marker to `reasoning_effort` and deliberately
drops temperature, because OpenAI reasoning models reject it.

Every stage's output is bounded through the same generation config (`max_output_tokens`; ADK's LiteLLM wrapper
forwards it as `max_completion_tokens`), because every stage answers a fixed schema, never long prose, and an
unbounded call lets LiteLLM reserve the model's entire output window against provider credit. The bounds are
deployment settings, not code: `Settings.model_max_output_tokens` (default 8192,
`MARGVIA_MODEL_MAX_OUTPUT_TOKENS`) for every stage and `Settings.model_planner_max_output_tokens` (default
16384, `MARGVIA_MODEL_PLANNER_MAX_OUTPUT_TOKENS`) for the Action Planner, which reasons over two to four candidate
plans before its JSON. `BoundedRunEngine` hands both to the `StageInvoker`, and `output_token_limit(stage_name)`
selects the planner's bound for `ActionPlanner` and the general one for every other stage. The bounds stay
generous on purpose: they are sized, as the settings document, for a thinking model that draws its reasoning
tokens from this same budget before the answer is emitted (the settings record Gemini's accounting on Vertex as
the same; the first real-model run there is the GCP day, §27), so a bound tight enough to save credit on a
non-reasoning model truncates a reasoning one. A stage that ends `FAILED_SCHEMA` with its output cut mid-object
is fixed by raising the bound, never by editing code. The planner's bound is meant to stay at or above the
general one; nothing enforces it.

> **Pending (v3):** the reasoning-effort column is bound today only on the LiteLLM development adapter. Bind it to
> Vertex `ThinkingConfig` per stage before submission; until then the Gemini default thinking applies to every
> stage on the `vertex` backend.

#### Strict schemas and the repair retry

All agent outputs use strict structured schemas: every stage output model forbids unknown fields, and the schema is
set as the `LlmAgent` output schema. On the LiteLLM backend the Pydantic class is expressed as a non-strict
`json_schema` response format — OpenAI strict mode cannot represent the open dictionaries in the stage outputs —
and conformance is still enforced by model validation on the response.

The stage text reaches the schema through `extract_json_payload`, which tolerates a fenced block and surrounding
prose and takes the **last** top-level JSON object in the text: a reasoning model reached through LiteLLM may
emit its thinking in the text before the answer (OpenRouter merges the reasoning stream into it) and may quote a
JSON fragment there — a draft, a field it is weighing — which a first-object rule would return in the answer's
place. The extractor only finds the object; schema validation stays the only correctness gate, and a text with
no object, or an object cut short by the output bound, is a schema failure like any other.

On invalid output the runtime performs exactly one repair retry: the retry message carries a
`MARGVIA_SCHEMA_REPAIR:` header with the validation error (truncated to 500 characters) plus the original context,
and the invalid response is recorded as a `ModelCallSummary` with status `SCHEMA_INVALID` and the run's
`schema_repair_count` incremented. A second failure ends the stage — and the run — without executing any tool.

#### Failure taxonomy

| Failure | Run status | Effect |
| --- | --- | --- |
| Second schema failure of any stage | `FAILED_SCHEMA` | No tools execute. The incident, if in `PLANNING` or `REPLANNING`, transitions to `FAILED` with `evidence.recoverable = true`, and an intervention request with reason `RECOVERABLE_FAILURE` and reason code `FAILED_SCHEMA` is opened for the merchant (§18, §34). A goal-compilation turn instead returns `UNSUPPORTED_GOAL`. |
| Provider-flagged error (safety block, empty finish) | `FAILED` | Recorded as a `FAILED` model call; the run is retryable under the same `workflow_run_id` on the next delivery. |
| Missing context (no active goal, missing referenced document) | `FAILED_PRECONDITION` | The run ends before any model call. |
| Tool execution failure after selection | `FAILED_EXECUTION` | Executed steps are compensated in reverse order by the gateway (§17). |

A recoverable `FAILED` incident accepts merchant directives (§34), so a schema failure never strands a situation:
the merchant can redirect it, and the gate still decides.

### 15.4 Context policy

Agents receive structured summaries, never the raw event history, and never free text from public inputs. Code
assembles the context of every run before any model call, and persists a record of exactly what it built and what
it dropped. This subsection is the context contract: what is loaded, what each stage is shown, what is never shown,
and how the projection is enforced and persisted.

#### What LoadContext assembles

`LoadContext` reads the document store only — nothing in it calls a model — and builds the run context on the real
clock (deterministic agent math never depends on the interpolated business clock, whose value varies with
scheduling jitter; see §23):

| Field | Content |
| --- | --- |
| `goal` | The explicit goal by id, else the store's single `active` goal; a missing goal fails the run `FAILED_PRECONDITION` |
| `snapshot` | The store's current business snapshot; an empty bootstrap snapshot when missing |
| `signal`, `incident` | Loaded by id when the trigger names them; a replan reloads the incident's signal so eligible actions stay signal-appropriate |
| `sim_config` | The store's simulation configuration plus per-SKU economics and the live storefront placement holders (§16.2.2), the `products` collection merged in through `merge_product_economics`: an authored `sku_economics` entry wins on price, cost, discount and elasticity, and each product's `active` flag is the document's in every case — live state the seed cannot know (§16.2) |
| `catalog` | Every product: `product_id`, `sku`, `name`, `price`, `unit_cost`, `discount_pct`, `active`, `available` (projected inventory), `velocity` |
| `bundles` | `bundle_id`, `product_skus`, `active` |
| `campaigns` | `campaign_id`, `status`, and snapshot metrics: `spend`, `attributable_revenue`, `conversion_rate`, `baseline_conversion_rate`, `incremental_profit` |
| `storefront` | The store's storefront block (free-shipping threshold, featured ids, featured product) |
| `locked_entity_ids` | Union of the locked entity ids of every open incident with strictly higher priority than this run's incident (all open incidents when the run has none), expanded with sku ⇄ product-id catalog aliases |
| `remaining_budget` | `max(0, maximum_marketing_spend − snapshot.marketing_spend_total)`, as an exact decimal |
| `horizon_days_remaining` | Whole days remaining in the goal horizon, floor 1 |
| `prior_outcomes` | The goal's entity-scoped outcome memory — at most 25 rows (§15.6) |
| `rolled_back_steps` | `{tool, parameters}` of this incident's actions that a successful `rollback_action` reversed |
| `open_incident_count` | Count of open incidents |

`OPEN_INCIDENT_STATUSES` — the six statuses that still hold resource locks — is `OPEN`, `PLANNING`, `EXECUTING`,
`MONITORING`, `REPLANNING`, `ROLLING_BACK` (§18).

#### What each stage is shown

Each stage receives one JSON block under `MARGVIA_CONTEXT_JSON:`; the three planning stages see three different
projections of the run context:

**Commerce Director** — `trigger_type`; a goal block (`goal_id`, `objective_metric`, `direction`,
`minimum_gross_margin_pct`, `maximum_marketing_spend`, `remaining_budget`, `horizon_days_remaining`,
`risk_constraints`, `allowed_actions`); a signal block (`signal_id`, `type`, `severity`, projected `entity_ids`,
projected `evidence`, `goal_impact`, `eligible_actions`, `materiality_score`); a snapshot block (`state_version`,
`rolling_7d_net_revenue`, `rolling_7d_gross_margin_pct`, `projected_weekly_revenue`, `marketing_spend_total`,
`conversion_rate`, `baseline_conversion_rate`, `checkout_completion_rate`, `baseline_completion_rate`);
`open_incident_count`; projected `locked_entity_ids`; `prior_outcomes`.

**Action Planner** — `trigger_type`; the Director's `diagnosis`; the projected signal block; `eligible_actions`
(the signal's eligible actions intersected with the goal's allowed actions when a signal exists, else the goal's
allowed actions; minus `excluded_tools`; ordered by `preferred_tools` rank then name); `allowed_actions`;
`preferred_tools`; `excluded_tools`; `locked_entity_ids`; a five-key `constraints` block
(`minimum_gross_margin_pct`, `remaining_budget`, `maximum_price_change_pct_per_action`, `maximum_discount_pct`,
`maximum_stockout_probability_after_action`); `catalog`; `bundles`; `campaigns`; a storefront block
(`free_shipping_threshold`, `featured_ids`, `featured_product_id`); `rolled_back_steps`; `prior_outcomes`;
conversion and checkout rate/baseline pairs; `include_no_action: true`.

**Risk Auditor** — the gate-passing plans only, each as `{plan_id, hypothesis, steps}`; `locked_entity_ids`;
`prior_outcomes`. No catalog, no goal, no constraints: the auditor judges plans, not policy.

#### What the model is never shown

Raw events. The full business snapshot (no per-SKU velocity map, no stock map, no extras). The incident document
itself — the model sees an open-incident count and the locked entity ids, and rule 8 of the gate enforces the locks
on the raw ids regardless (§16.3). The downside and confidence limits (`maximum_expected_downside`,
`minimum_plan_confidence`) are enforced by the gate without being advertised to the planner. Tool parameter
*schemas* are not shown: the planner sees tool names, and parameter contracts are enforced by validating every
proposed step against the gateway parameter models at proposal time (§15.2). The simulation configuration and
elasticities. Other candidates' simulation and policy verdicts. Any prior stage's raw prompt or response. And — by
construction of the projection below — any free text from public inputs.

#### The context projection

Signal evidence is the one channel through which public, unauthenticated commerce input could reach a prompt, so it
is projected through closed allowlists before any model call:

- **49 numeric keys** whose values must be a number, a boolean or null; a non-numeric value is nulled.
- **7 token keys** (`campaign_id`, `dominant_abandon_reason`, `projected_stockout_date`, `sku`, `sku_a`, `sku_b`,
  `top_abandon_reason`) and **1 tally key** (`abandon_reasons`, a `{token: count}` map).
- Every string must match the identifier-token shape `^[A-Za-z0-9][A-Za-z0-9_.:+-]{0,63}$`; an unknown key is
  dropped; an entity id that is not a recognisable token is replaced by the placeholder `unrecognized_entity_id`.
- The record of the projection — evidence in, evidence out, entity ids in and out, and every dropped item with its
  reason (`unknown_key | non_numeric | not_token | placeholder`), strings truncated to 200 characters — is
  persisted on the run summary as `context_projection` **before any model call**, for signal-triggered runs.

The allowlists are guarded by tests, and the same identifier-token projection applies to every string that enters a
memory row (§15.6). Free text never reaches a prompt through this path. The Console renders the persisted record
under "What the model was shown" (§22.4); its persistence is part of the traceability contract (§24.8).

### 15.5 Agent execution records

#### ModelCallSummary

For each model interaction — valid or not — Margvia persists a compact `ModelCallSummary` generated from ADK event
hooks and the response usage metadata (§24.5): `model_call_id`, `workflow_run_id`, `goal_id`, `incident_id`,
`agent_stage`, `adk_session_id`, `adk_invocation_id`, `adk_event_id`, `model`, `model_version`,
`prompt_template_id/version/hash`, `started_at`, `latency_ms`, `status ∈ {SUCCESS, SCHEMA_INVALID, FAILED}`, token
usage by category, `pricing_catalog_version`, `estimated_cost_usd`, `trace_id`, `span_id`, `store_id`. Cost is
usage × the versioned pricing catalog at call time — never an extra model call (§24.7); the fake backend is priced
as `gemini-3.7-flash` so local cost numbers are meaningful. The summary does not duplicate full prompts, full
responses or hidden model reasoning; no persisted document or span carries a prompt body (§24.8).

#### AgentRunSummary

Every bounded run persists an `AgentRunSummary` (§24.6): identifiers and causal envelope (`workflow_run_id`,
`store_id`, `goal_id`, `goal_version`, `incident_id`, `trigger_type`, `trigger_ref`, `correlation_id`,
`root_trigger_id`, `causation_ref`, `adk_session_id`, `trace_id`), timing, `status`, `agents_visited` (model and
deterministic stages in visit order), `model_call_count`, `schema_repair_count`, `tool_call_count`, token totals,
`estimated_model_cost_usd`, `errors`, `retry_count`, `selected_plan_id` and `context_projection`. It is written as
`RUNNING` at start and finalized in a `finally` block: a workflow run cannot be marked complete until its summary
is. ADK invocation ids are recorded per model call, not at run level.

Run status vocabulary: planning runs end `SUCCESS`, `NO_ACTION`, `FAILED_EXECUTION`, `FAILED_SCHEMA`,
`FAILED_PRECONDITION` or `FAILED`; merchant-directed runs additionally `REJECTED_POLICY`, `REJECTED_AUDIT` or
`NO_VERIFICATION_POLICY`; goal-compilation turns additionally `UNSUPPORTED_GOAL`.

#### Persisted decision artifacts

Every candidate plan is persisted as a first-class document: the plan itself (§16.1) plus `store_id`, `goal_id`,
`signal_id`, `workflow_run_id`, the causal envelope, the full simulation result, the full policy verdict with its
evaluated values, the audit flags, `risk_adjusted_score`, `rank`, `status`, `selected`, `selection_basis`,
`business_created_at` and trace ids. Plan document statuses are `SELECTED`, `NOT_SELECTED`, `REJECTED_POLICY`,
`REJECTED_AUDIT`, and — after execution — `EXECUTED`; `selection_basis ∈ {autonomous_ranking,
merchant_instruction}` records whether ranking or a merchant directive chose the plan. On a retried run under the
same id, a candidate whose identity changed fails the run rather than silently overwriting the record.

The decision artifacts, as stored:

- **Candidate plans** — every one, with simulation, policy verdict, audit flags and rank.
- **Risk audit flags** — per plan, including the machine-readable `REPEATS_HARMFUL_ACTION: <tool> on <entity>`
  concern (with an `[attribution=…]` suffix) the merchant narrative renders (§24.10).
- **Selected plan** — `status: SELECTED`, `selected: true`, and `selected_plan_id` on the run summary.
- **`NO_ACTION` outcome** — the zero-step candidate's persisted `hypothesis`, the run status `NO_ACTION` with
  `selected_plan_id: null`, and the incident's terminal status (`NO_ACTION` or `POLICY_BLOCKED`, §16.3).
- **Schema validation or repair failure** — the `SCHEMA_INVALID` model call, the incremented
  `schema_repair_count`, the run's `errors`, and the `FAILED_SCHEMA` terminal status.

The Commerce Director's diagnosis is consumed by the planner and is not persisted as a standalone artifact, and the
planner's free-text `rationale` and the auditor's free-text notes are likewise not stored: what the merchant reads
is the deterministic narrative over the persisted typed evidence, in which numbers beat prose (§24.10).

### 15.6 State and memory

The model is **stateless by design**. Every bounded run is one fresh ADK session (`session_id =
workflow_run_id`), each stage is an `LlmAgent` with `include_contents="none"`, and the only thing a stage ever sees
is the structured `MARGVIA_CONTEXT_JSON` block LoadContext assembles from the document store (§15.4). Nothing
carries over between calls except what code chose to write to the audit collections — which is exactly what makes
every decision reconstructible from persisted artifacts (§7.11) instead of from hidden model state. The memory the
agent does have is the business audit trail, projected deterministically: **the ledger is the memory.**

#### Entity-scoped prior outcomes

LoadContext joins the goal's `actions` with their `verifications` and `rollback_action` records into
`prior_outcomes` — the goal's most recent 25 calls (`PRIOR_OUTCOME_LIMIT = 25`), sorted by `(at, action_id)`. Each
row carries:

```text
action_id, tool, entity_ids (projected), params_summary, direction,
status, verification_outcome, observed_delta{metric, baseline, observed, expected_direction},
rolled_back, rolled_back_at, attribution, post_rollback_delta, at, verified_at
```

- `verification_outcome` is the verdict (`SUCCESS` / `UNDERPERFORMING` / `HARMFUL` / `INCONCLUSIVE` /
  `POLICY_BREACH`), `null` while pending. Verdicts are joined by action ids first, by plan id otherwise; the latest
  decided verification wins.
- A successful `rollback_action` is folded into the reversed action's row as `rolled_back` / `rolled_back_at` —
  rollback rows themselves are skipped.
- The post-rollback read (§9.5.1) is folded in as `attribution ∈ {null, pending, action, environment}` and
  `post_rollback_delta`.
- Every string in a row passes the identifier-token projection of §15.4: the rows reach a prompt.

All three planning stages read `prior_outcomes` — Director, Planner and Auditor alike. Three per-tool registries
drive the projection: `ENTITY_PARAMETER_KEYS` (which parameters name the entities a call acted on; store-level
tools map to the pseudo-entities `storefront` and `checkout`), `SUMMARY_PARAMETER_KEYS` (the typed parameter
summary), and `DIRECTIONAL_TOOLS` (which numeric parameter defines a direction). Registry-sync tests pin all three
to the tool catalog; a tool absent from them is skipped by the memory, which is why adding a tool must extend them
(§17).

#### The deterministic repeat guard

Code controls the memory too. The planner is told not to re-propose, and the auditor to flag with
`REPEATS_HARMFUL_ACTION`, any call whose `(tool, entity, direction)` already verified `HARMFUL` or was rolled back
within the goal. Independently of the model, a deterministic guard in the runner removes such a plan after the
policy gate and persists it as `REJECTED_AUDIT` with that flag — the same "can remove, never resurrect" position
the RiskAuditor holds (§16.5). Day 6 cannot repeat day 5's harmful price cut on the same product, from whichever
incident it arrives.

The guard's semantics, exactly:

- **The fingerprint is `(tool, entity, direction)`.** A step or a memory row yields one fingerprint per entity it
  names; a set-valued tool (`reorder_storefront`, `set_featured_product`, `create_bundle`, `create_campaign`, the
  `pause_*` tools) has **no direction** — its parameters are sets, not magnitudes — and blames every entity in its
  list.
- **Three tools are directional**: `update_product_price` (`new_price`), `update_product_discount`
  (`discount_pct`), `update_free_shipping_threshold` (`threshold`). Their direction is `increase` or `decrease`
  relative to the previous value when that value is known (the ledger's before-state for rows; the catalog or
  storefront for proposals); the same `(tool, entity)` in the **opposite** direction is a different call and is
  allowed. Directions conflict unless both are known and differ — an unknown direction is treated as a repeat, the
  conservative reading.
- **The bar**: a row bars a repeat when its outcome is `HARMFUL` **or** it was rolled back, **and** its attribution
  is not `environment`. `pending` (rollback done, read not yet landed or unobservable) keeps the bar; `action`
  keeps it; only `environment` — the post-rollback read concluding the decline outlived the change (§9.5.1) —
  releases the entity for another attempt within the goal.
- **The bar has no bypass.** A merchant `EXECUTE_ACTION` directive traverses the same guard: a merchant-directed
  repeat of a barred call is persisted `REJECTED_AUDIT` with reason code `AUDITOR_REJECTED` (§34). The guard runs
  in autonomous, merchant-directed and eval-mirror runs alike.
- **Within-goal, no decay.** Rows come only from the goal's own actions and verifications, and are not
  time-windowed; the only bound is the 25-row cap.

> **Pending (v3):** a closed merchant directive that releases a barred `(tool, entity, direction)` early — an
> explicit "I accept this risk, try again" through the §34 channel, recorded as a human intervention — is the
> designed release path besides `environment` attribution. No such directive kind exists yet; until it does,
> the bar has no bypass.

#### What the memory is not

- **No cross-goal memory (MVP decision).** Memory ends with the goal: a new `GoalContract` starts from its own
  frozen baseline. Agent Engine Sessions / Memory Bank are the natural seam for a longer memory, deliberately not
  used now — they would put model-managed state between two runs of the same deterministic pipeline, which breaks
  bit-for-bit reproducibility of the fake backend and the evals, adds a second source of truth next to the
  Firestore audit trail (§24.2), and costs tokens on every call for context the ledger already holds.
- **No learned memory.** Detector thresholds, simulator parameters and ranking weights are never tuned from
  outcomes. Tuning them would make a detector's decision depend on the store's history rather than on its committed
  config, which would break detector determinism and scenario reproducibility (every scenario must replay to the
  same DetectorRuns). Outcomes change what the agent *proposes*, never how the deterministic layer *measures*.

The one counterfactual feeding this memory — the post-rollback read that decides `attribution` — is specified in
§9.5.1. It is a natural experiment, not a controlled one, which is why `pending` and `action` stay conservative and
only `environment` lifts the bar. The model still sees every row, so a planner may decline to repeat a call the
environment took the blame for.

---

## 16. Candidate plan and simulation

### 16.1 CandidatePlan schema

```json
{
  "plan_id": "plan_5f3c92a1d0b4",
  "incident_id": "inc_001",
  "goal_version": 1,
  "hypothesis": "Replacing the constrained bundle item preserves demand while removing stockout risk.",
  "steps": [
    {
      "step": 1,
      "tool": "pause_bundle",
      "parameters": {"bundle_id": "bundle_7"}
    },
    {
      "step": 2,
      "tool": "replace_bundle_product",
      "parameters": {
        "bundle_id": "bundle_7",
        "old_sku": "sku_A",
        "new_sku": "sku_C"
      }
    },
    {
      "step": 3,
      "tool": "reorder_storefront",
      "parameters": {"featured_ids": ["bundle_7"]}
    }
  ],
  "verification": {
    "primary_metric": "stockout_probability",
    "expected_direction": "decrease",
    "success_threshold": 0.40,
    "window_type": "hours",
    "window_value": 6
  }
}
```

Schema contract, as validated at proposal time and re-validated in the domain model:

- A candidate set holds **2–4 plans** (validated). The planner is instructed to include exactly one zero-step
  `NO_ACTION` plan (§15.2) — a prompt rule the deterministic test double always honours, not a validated
  constraint: a set without one passes schema validation. Each plan holds
  **0–3 steps** with strictly increasing step numbers; steps execute sequentially in step order.
- `plan_id` is minted by code as `"plan_" + sha256("{workflow_run_id}:candidate:{index}")[:12]` — deterministic for
  a given run, never model-authored. `incident_id` is empty for strategic runs that have no incident.
  `goal_version` records the contract revision the plan was ranked under; execution is refused with
  `STALE_GOAL_VERSION` when it is superseded (§10.4, §17).
- `tool` is the closed tool-name literal, and `parameters` are validated and normalised against the Tool Gateway
  parameter models at proposal time (§15.2). Two policy-only keys on price steps — `old_price` and
  `price_pct_change` — are advisory: the gate measures price moves against the live catalog, not against them, and
  they are stripped before execution.
- `verification.primary_metric` is a closed literal of the 7 metrics the verifier can read: `conversion_rate`,
  `checkout_completion_rate`, `gross_margin_pct`, `net_revenue`, `campaign_incremental_profit`,
  `stockout_probability`, `days_of_supply`. `window_type ∈ {hours, days, sessions, orders}`; `window_value > 0`.
- The verification block **requests** a window; it does not own it. At scheduling time code bounds the window by
  the goal's deadline on the business clock (`effective_window_seconds`, `window_shortened`, 1-hour floor) — the
  plan document keeps the requested window, the verification document records the effective one (§9.5).

### 16.2 Simulation output

Every candidate — the `NO_ACTION` plan included — is simulated deterministically before the gate. The result:

```json
{
  "plan_id": "plan_5f3c92a1d0b4",
  "expected_incremental_revenue": 310.0,
  "expected_gross_margin_pct": 0.334,
  "expected_marketing_spend": 0.0,
  "stockout_probability": 0.08,
  "expected_downside": 70.0,
  "confidence": 0.82,
  "constraint_results": {},
  "risk_adjusted_score": 0.0
}
```

Field semantics, as computed:

- The simulator deep-copies the business snapshot into a baseline state, applies the plan's steps sequentially to
  produce the post state, and projects both over the goal horizon in whole days (floor 1).
- A product off sale sells nothing, in the baseline as in the post state. `SkuEconomics.active` — stamped from the
  `products` document's `active` flag by `merge_product_economics`, the seam LoadContext (§15.4) and the verifier
  (§9.5) share, whatever the seed's `sku_economics` entry says — reaches `build_state`, which holds the SKU's
  velocity-derived demand as `paused_demand_per_day` and forecasts zero for it; the `SkuState` carries `active`
  alongside `demand_per_day` because zero demand alone cannot tell "off sale" from "nobody buys it". What is held
  is what the SKU sold *before* the pause — the velocity window keeps up to seven days of it (§11) — so a plan
  step that puts the product back on sale releases exactly that, and as the window empties the evidence fades on
  its own. Perception applies the same rule through `off_sale_skus` (§14).
- `expected_incremental_revenue` = post revenue − baseline revenue over the horizon.
- `expected_gross_margin_pct` is the post-state gross margin; the shipping subsidy counts as cost of goods,
  marketing spend never does.
- `expected_marketing_spend` is the **net delta of committed marketing spend over the horizon** — negative when a
  plan frees budget (for example by pausing a campaign). It is a delta, not a total; the ranking's asymmetric spend
  term (§16.4) and the gate's budget rule (§16.3) both consume it under that definition.
- `stockout_probability` is the maximum over SKUs of a 500-draw seeded Monte-Carlo estimate per SKU, with common
  random numbers so an untouched SKU reproduces its baseline estimate bit-for-bit and lower demand can never read
  as higher risk; confirmed inbound lots are credited from their arrival day. The estimator itself — and why it is
  Monte Carlo over Poisson demand — is specified in §11.
- `expected_downside = max(0, fixed_costs − pessimistic_effect)`, where `fixed_costs` is the plan's committed
  marketing-spend delta plus its shipping-subsidy delta, and `pessimistic_effect` is the gross-profit effect scaled
  by the pessimism factor (0.25) when positive, or the full loss when negative.
- `confidence` is the weakest step's tool-family confidence — pricing 0.75, bundling 0.70, merchandising 0.65,
  marketing 0.60, checkout 0.70, inventory 0.80, rollback 0.50, `NO_ACTION` 0.95, default 0.50. It is a fixed
  formula, not a calibrated probability, and the gate's confidence rule reads it as such.
- `constraint_results` carries the load-bearing diagnostics: `horizon_days`, baseline and post blocks (`revenue`,
  `cogs`, `gross_margin_pct`, `stockout_probability`), `gross_profit_effect`, `fixed_costs`, `pessimism_factor`,
  the per-SKU maps `stockout_by_sku` and `baseline_stockout_by_sku` (what rule 4 consumes, §16.3), and `notes`.
- `risk_adjusted_score` is left at zero by the simulator; ranking owns it (§16.4).

The simulator never raises on a bad step: an unknown entity or invalid parameter contributes nothing and appends a
note, so one malformed step cannot crash the comparison of the other candidates. The gate still rejects what the
simulation could not measure (§16.3, fail-closed measurements).

#### 16.2.1 Simulation seed

The simulation seed is **business identity, never a minted id**:

```text
seed = int(sha256("{store_id}:{trigger_type}:{signal_type}:{sorted entity_ids}:{goal_version}:{replan_count}")[:8], 16)
```

The same situation therefore always draws the same numbers — across processes, replays and retries — and a
borderline plan cannot flip a policy verdict between two runs of the same scenario, which is exactly what happened
when a minted run id was hashed into the seed. All candidates of a run share the seed; a replan increments
`replan_count` and legitimately re-draws. The seed is persisted on the scheduled verification as
`simulation_seed`, and the verifier re-reads with it so before/after estimates share their random draws (§9.5).
The estimator's mechanics — inverse-CDF Poisson over shared uniforms, monotone in λ — are specified in §11.

#### 16.2.2 Per-tool effect models

The effects registry has one entry per gateway tool — 14 entries, pinned to the tool catalog by a registry-sync
test, because **a tool missing from the registry simulates as a silent no-op** and would pass the gate while
predicted to do nothing:

| Tool | Simulated effect |
| --- | --- |
| `update_product_price` | Demand scales by `(new/old)^elasticity`; price becomes the new price |
| `update_product_discount` | Elasticity on the effective price; a promo-visibility uplift (×1.10) when deepening |
| `create_bundle` | New bundle sells at the attach rate (1.5/day); 30 % of bundle units cannibalise component standalone demand; each unit draws one of each component |
| `pause_bundle` | Bundle revenue and inventory draw stop; cannibalised demand returns to components |
| `replace_bundle_product` | Old component relieved, new component loaded; a paused bundle is re-listed |
| `reorder_storefront` | Placement demand reallocation (see below); the featured list **replaces** the current one |
| `set_featured_product` | The hero slot moves; same reallocation model |
| `create_campaign` | `reach × conversion` orders/day at the target price; the offer as negative revenue; `daily_budget × horizon` committed spend. A product target that is off sale gets none of it — no orders, no offer cost, no committed spend — and the step notes it (the gateway refuses such a call anyway, `TARGET_EXISTS`, §17.1) |
| `pause_campaign` | Loses the campaign's attributable revenue per day (optionally only its incremental share), saves its spend per day, over the horizon |
| `update_free_shipping_threshold` | Checkout completion ±0.02 per $10 moved; shipping subsidy $6 × newly-free order share |
| `update_checkout_message` | Checkout completion +0.01 absolute, no cost |
| `request_restock` | `units` become a confirmed inbound lot on day `ceil(lead_time_days)`; demand, price and margin untouched; **no purchase cost is modelled** (see the pending inventory-spend rule, §16.3) |
| `update_product_status` | `active: false` — the SKU's standalone demand is zero for the rest of the horizon, held as `paused_demand_per_day`; zero, not reduced, and none of it reappears on substitutes (nothing is put in front of the shopper in its place, so no mechanism converts the traffic elsewhere); bundle draw on the SKU continues (pausing the bundle is its own tool); a product already off sale — in the baseline or by an earlier step — notes it and changes nothing. `active: true` — releases the held demand of a product this plan paused or the baseline found paused; a product nobody paused has nothing to release and notes it. Confidence family merchandising |
| `rollback_action` | No forward effect; note only |

**The placement demand model.** Featuring does not mint demand; it shifts attention. Four seed-enabled
`SimulationConfig` flags — read from the store document, so they are scenario data, not code constants — define the
attention economy: `placement_demand_reallocation` (a promoted SKU's uplift is drawn pro-rata from the other SKUs;
a de-featured SKU releases the uplift its placement was holding), `placement_reallocation_share` (seed 0.7 — the
shifted share; the rest is net-new visibility demand that appears with a placement and evaporates with it),
`inventory_capped_revenue` (a SKU's standalone channel earns at most what its available units can serve, and
released demand only flows to SKUs with inventory headroom — shoppers redirected toward an out-of-stock item cannot
buy it), and `placement_conversion_recovery_share` (seed 0.35 — one real rotation of a stale featured block
recovers part of a depressed conversion's shortfall, consumed as it is recovered). This is what lets a
"reduce exposure" mitigation (§14.1) win the ranking honestly instead of passing as an unmeasurable no-op, and it
is the simulation counterpart of rule 4's strict-improvement branch (§16.3). The current placement holders come
from the live storefront document via LoadContext (§15.4).

### 16.3 Policy gate

The policy gate is pure code, runs on every candidate after simulation and before the audit, and is the layer the
model cannot argue with: nine deterministic rules, ten reason codes (the combined price-or-discount limit rule
splits into one code per change family). A plan may fail several rules at once; every failure persists its reason
code and the exact values evaluated (`{rule, limit, observed}`, plus per-rule extras).

| # | Reason code | The plan is rejected when… |
| --- | --- | --- |
| 1 | `MARGIN_BELOW_MINIMUM` | expected gross margin < `minimum_gross_margin_pct` (beyond ε) |
| 2 | `BUDGET_EXCEEDED` | `expected_marketing_spend` > remaining marketing budget (exact decimal comparison, no ε) |
| 3a | `PRICE_CHANGE_LIMIT` | any price step moves a SKU's live catalog price by more than `maximum_price_change_pct_per_action` (beyond ε); an unmeasurable move — missing or non-numeric parameters, SKU absent from the catalog — **fails closed** |
| 3b | `DISCOUNT_LIMIT` | any discount step exceeds `maximum_discount_pct` (beyond ε); non-numeric fails closed |
| 4 | `STOCKOUT_RISK_LIMIT` | the per-SKU stockout rule below fails for any SKU |
| 5 | `DOWNSIDE_LIMIT` | `expected_downside` > `maximum_expected_downside` (beyond ε) |
| 6 | `CONFIDENCE_BELOW_MINIMUM` | `confidence` < `minimum_plan_confidence` (beyond ε) |
| 7 | `TOOL_NOT_ALLOWED` | any step's tool is outside the goal's allowed actions ∩ the registered tool catalog |
| 8 | `RESOURCE_LOCKED` | any string value, recursively, in any step's parameters is a locked entity id (§18); locks are expanded with sku ⇄ product-id aliases so naming the other identifier of a locked resource cannot slip past |
| 9 | `NO_ROLLBACK_STRATEGY` | a plan with steps has no rollback available — structurally satisfied at runtime, see below |

**Boundary semantics.** Equality passes every limit. A breach counts only strictly beyond the limit, with
`LIMIT_EPSILON = 1e-9` absorbing float representation noise on every float comparison — an exact 8 % price move
must not be rejected because binary arithmetic renders it as 0.08000000000000007. Rule 2 compares exact decimals
and needs no epsilon.

#### Rule 4 — the stockout ceiling, settled

Rule 4 bounds the stockout risk an action may **create or worsen** (`maximum_stockout_probability_after_action`,
§10.2), evaluated **per SKU** from the simulation's `stockout_by_sku` / `baseline_stockout_by_sku` maps (a
store-wide scalar falls back under a single key). Comparing store-wide maxima would hide every breach a plan
creates on a SKU that is not the store's worst one. Per SKU, the branch is chosen by where that SKU's simulated
baseline sits:

1. **Baseline within the ceiling — the absolute rule.** The post-action probability must stay within the ceiling
   too: the plan fails if `post > limit + ε`.
2. **Baseline already past the ceiling, and the SKU is one the incident is about** (the signal's or incident's
   entity ids when the type is `inventory_plan_at_risk`) — **strict improvement, no tolerance.** The plan fails
   unless `post < baseline − ε`. A plan produced for an inventory incident that leaves its at-risk SKU untouched
   is not mitigating anything; equality here is the signature of that no-op, and it is rejected.
3. **Baseline already past the ceiling, any other SKU — must not worsen.** The plan fails if
   `post > baseline + 0.01` (`STOCKOUT_NOISE_TOLERANCE`). The 0.01 is the granularity of the 500-draw common-
   random-numbers estimator (§11): an untouched SKU reproduces its estimate exactly, so an apparent worsening
   smaller than one draw-step is estimator noise, not created risk. The tolerance applies only to this worsening
   comparison — never to the absolute ceiling, never to the strict branch.

A SKU with no baseline diagnostic is compared against a baseline of 0.0 — the plain absolute rule, failing closed.
A plan with no steps takes no action, so there is no "after action" state to bound: `NO_ACTION` is exempt by
construction and stays selectable. The strictness is scoped to the incident's own SKUs so a standing breach never
blocks unrelated incidents from acting — a campaign pause is not required to fix a hair oil's stockout. The worst
breaching pair is recorded as `observed`, with `{baseline, post}` in the extras, so a relative rejection is
auditable and distinguishable from the absolute ceiling in every trace.

The rationale in one sentence: a ceiling that no plan can satisfy during the crisis it exists for would paralyse
the agent exactly when the merchant needs it, so the constraint bounds what the action *does*, not the world it
inherits.

**Deliberate deviation resolved (v3):** v2 stated rule 4 absolutely, with no exemption; under a measured 0.998
baseline against a 0.10 ceiling no plan could comply and every variant was policy-blocked. v3 specifies the per-SKU
three-branch rule above as the settled requirement.

#### Rule 9 — rollback strategy

Every non-rollback tool in the catalog captures before-state and a rollback payload, and the gateway can reverse
every call (§17), so every runtime caller passes `rollback_available = true` and rule 9 is structurally satisfied:
it can only reject in offline evaluations that model a tool without a rollback path. It remains in the gate as the
explicit statement that a plan without a way back is not executable.

#### NO_ACTION and the gate

The zero-step plan is exempt from rules 3a, 3b, 4, 7, 8 and 9 by construction (no steps) and passes rules 2, 5 and
6 because its post state equals the baseline (zero spend, zero downside, confidence 0.95). One honest edge: when
the store's baseline margin is already below the contract minimum, the `NO_ACTION` plan fails rule 1 like any
other — the gate reports the world as it is — and the outcome discrimination below deliberately counts only plans
with steps, so a failing baseline alone never turns a judgement into a false "blocked".

#### Outcome of a fully rejected set

When ranking selects nothing (§16.4), code — not the model — discriminates two terminal outcomes:

- **`POLICY_BLOCKED`**: the planner proposed at least one action plan and **every** action plan was removed, by the
  gate or by the audit (the outcome-memory guard included). Something was forbidden. Only this outcome files an
  intervention request for the merchant, carrying the union of the reason codes and the evaluated values (§34).
- **`NO_ACTION`**: permitted options survived and ranking scored none above zero — or the planner proposed no
  action plan at all. Nothing was forbidden; doing nothing was the judgement, and it is recorded with the zero-step
  plan's hypothesis as its rationale.

Both are terminal incident statuses (§18); the run status is `NO_ACTION` in both cases. The distinction is a
merchant-facing truth: "I could not act" and "I chose not to act" must never be conflated.

> **Pending (v3):** rule 10, `INVENTORY_SPEND_EXCEEDED` — a new optional hard constraint
> `hard_constraints.maximum_inventory_spend` (USD; absent means unlimited only for backward compatibility of seeded
> contracts, and the compiler should default it) with the rule: the projected restock cost (`units × unit_cost`
> summed over the plan's `request_restock` steps, plus already-committed inbound lots created within the goal) must
> not exceed the remaining inventory budget. Today the only monetary rules are rule 2 (marketing) and rule 5
> (downside, which excludes purchase cost): a `request_restock` step is bounded only by its parameter model
> (`units ≤ 10,000`, `lead_time_days ≤ 7`), the product-active precondition and the goal allowlist, so the money a
> restock commits is not yet constrained by the contract. The same change decides whether the simulator prices the
> purchase into `expected_downside` (§16.2.2). Also pending in §10.2, §10.3, §17 and §25.

The gate's verdict persists as `PolicyResult{plan_id, allowed, reason_codes (in rule order), evaluated_values}` on
the plan document (§15.5), and its reason codes with limits and observed values are what the Console's "why not
this plan" rendering reads (§22.4).

### 16.4 Plan ranking

After the audit, code ranks the surviving candidates with a fixed four-term score:

```text
risk_adjusted_score =
    expected_incremental_revenue × confidence
  − downside_weight        × expected_downside                    (default 0.50)
  − spend_saving_weight    × min(0, expected_marketing_spend)     (default 1.00)
  − action_cost_per_step   × number_of_steps                      (default 5.00)
```

The coefficients are configurable with those defaults. The third term is deliberately asymmetric. **Positive spend
is not charged here**: the simulator already folds committed spend into `fixed_costs`, and
`expected_downside = max(0, fixed_costs − pessimistic_effect)` therefore already bills it — charging it in the
ranking too would count the same dollars twice. **Savings are credited here** because the `max(0, …)` clamp on the
downside discards them: without this term, a purely cost-saving plan (no revenue upside, freed budget) could never
score above zero and `NO_ACTION` would always beat it. The plan's full positive spend still hits the hard budget
constraint in the policy gate (`maximum_marketing_spend`), which is unaffected by this scoring choice.

**Deliberate deviation resolved (v3):** v2 specified a three-term formula; v3 specifies the four-term formula above
for the two reasons just stated.

Selection semantics, exactly:

- Audit-blocked plans (auditor `block` flags and the outcome-memory guard, §16.5) never enter the ranking; their
  persisted documents carry `rank: null` and `risk_adjusted_score: null`.
- Every remaining candidate is scored, infeasible (policy-rejected) ones included for the audit trail, but only a
  policy-allowed plan can be selected.
- Ordering is: feasible first, descending score, **ties broken by the planner's output order** — never by
  `plan_id`, which derives from the run id and would order equal scores arbitrarily between two runs of the same
  decision.
- The top plan is selected **iff it is feasible and its score is strictly greater than zero.** A highest score of
  exactly zero selects nothing.
- A zero-step plan scores exactly zero (no revenue, no downside, no spend, no steps), so the explicit `NO_ACTION`
  candidate is never the selected plan: it persists as `NOT_SELECTED`, and "Margvia chose to do nothing" is
  recorded as `selected: none` with run status `NO_ACTION` and the discrimination of §16.3 deciding the incident's
  terminal status.
- A merchant-directed run ranks the single directed plan and overrides selection with the gate-plus-audit verdict
  (§34).

Doing nothing is a valid, frequent and correct outcome: an action must beat the hold option by more than its own
execution cost before Margvia touches the store.

One consequence of the strict-positive rule is stated rather than left to be discovered. Taking a product off
sale (`update_product_status`, §17.1) forfeits whatever revenue the SKU's remaining stock could still earn over
the horizon, and the effect model carries no cost for an order the store cannot fill — no oversell, no refund —
so the pause avoids nothing the score can see (§16.2): a plan whose only step is the pause has a negative
`expected_incremental_revenue`, or none, and pays the per-step cost, so its score is never above zero. No code
reserves the tool for the merchant — neither the ranking, the gate nor the runner treats it specially. The test
double (§15.3) proposes it only as that single-step plan, where no supply lever is on the table; the gate
approves it — it strictly improves the at-risk SKU under rule 4 (§16.3) — but `rank_plans` does not select it
and the run ends `NO_ACTION`, so with the test double the tool executes only through a merchant
`EXECUTE_ACTION` directive (§34; the directed-run bullet above). A model backend that folds the pause into a
plan with a revenue-positive step is selected like any other plan.

> **Pending (v3):** the product owner requires the pause to be selectable on its own — the agent decides about the
> store under the merchant's stated rules, and "do not keep taking orders you cannot fill" is a rule the merchant
> can state. The candidate design under review — a design note, its spec still to be written under
> `docs/superpowers/specs/` — has three parts: a shortfall cost per unit (a merchant rule; whether it lives in the
> goal contract or only in the store configuration is open; defaulting to zero so every score stays as it is), an
> expected-shortfall term in the effect model that every inventory plan — the baseline included — pays, and a
> detector for a paused product that has recovered cover for the horizon, so the way back on sale is perceived
> rather than remembered. None of it is built; until it is, a pause on its own never clears selection.

### 16.5 The auditor's authority

The review layer between the gate and the ranking holds a single, asymmetric authority: **it can remove a plan; it
can never add, modify or resurrect one.** Three properties make this structural rather than behavioural:

- **The Risk Auditor never sees a rejected plan.** Its context contains only the gate-passing plans (§15.4), so
  overriding a policy failure is not a temptation it can act on — the information required to do so never reaches
  it. Its verdict is a set of flags; only `severity: "block"` removes, and blocked plans are excluded from ranking
  and persisted as `REJECTED_AUDIT` with their flags (§15.5).
- **A deterministic second reviewer holds the same position.** The outcome-memory guard (§15.6) runs after the
  auditor and merges its own `REPEATS_HARMFUL_ACTION` block flags into the audit verdict. It can only add block
  flags — it never clears one the model raised. The model is asked to apply the memory rule; code guarantees it.
- **No path around it.** The guard and the audit apply in autonomous runs, merchant-directed runs and the eval
  mirror alike: a merchant directive that repeats a barred `(tool, entity, direction)` call is rejected
  `REJECTED_AUDIT` with reason code `AUDITOR_REJECTED` (§34). The merchant can redirect what Margvia considers; the
  gate and the audit still decide what executes.

The auditor cannot override a failed hard constraint, cannot un-reject, cannot re-rank, and cannot execute. Its
entire power is subtractive — which is exactly the power a reviewer should have in a system where the model
proposes and code controls.


---

# Part V — Act, verify and reverse

## 17. Tool gateway and action catalog

This section and §18 specify the **Act** clause of the definition Margvia is built to: the selected plan leaves the
reasoning layer and changes the digital environment — through code, never through the model.

The model never writes to the store, and it holds no tool bindings at all: the ADK agent stages are pure
structured-output agents constructed without a `tools=` argument, so there is no function-calling loop for a
misbehaving model to exploit. The model's entire contribution to action is the plan it proposed in §16 — tool names
and typed parameters inside `PlannedStep`s, validated against the gateway's own parameter models at proposal time,
before simulation (an invalid step enters the single schema-repair retry and can never reach selection). The
deterministic layer converts the selected plan's steps into tool calls, mints every identifier, and executes them
through the **Tool Gateway** inside the Commerce API. The agent runtime itself never touches a commerce collection:
it POSTs the selected plan to `POST /internal/plans/execute`, authenticated with the internal token, and the gateway
is the only writer of `products`, `inventory`, `bundles`, `campaigns` and `stores` on the agent path.

Three internal routes expose the gateway, in this declaration order (the order matters: `rollback` is declared before
the tool-name pattern so it can never be routed as a tool name):

1. `POST /internal/actions/rollback` — roll back one executed action.
2. `POST /internal/actions/{tool_name}` — a single tool call; the body's `tool` must equal the path.
3. `POST /internal/plans/execute` — a whole plan. This route runs a goal-version preflight: when the plan's (or its
   context's) `goal_version` differs from the stored goal's current `version`, the request is rejected `409
   STALE_GOAL_VERSION` and nothing executes — a plan ranked under a superseded contract revision (§10.4) never
   touches the store.

In simulated mode the gateway writes Margvia's own documents and nothing else. In real-store mode (§35) every
merchant-grantable tool also applies its change in the connected Shopify development store through the Admin
API, and it applies it **there first**: the store is the likeliest thing to refuse a change, so refusing first
means nothing happened anywhere and the ledger row is true, whereas committing locally first could leave the
shop changed while the ledger recorded a failure — the one outcome an audit trail must never produce. A store
refusal fails the call `EXTERNAL_STORE_REJECTED` and the local commit never runs; any failure of the local
commit inside the window between the two writes — a version conflict, or anything else the write raises —
reverses the store write before it propagates (§35.13). Five tools write conditionally and can complete
without touching the store (§35.8). With the flag off, `ApplyInput.shopify` is `None`, no store call is made,
and every tool behaves exactly as the rest of this section specifies.

### 17.1 The action catalog

The catalog has **14 tools**. Thirteen are merchant-grantable — the closed vocabulary a `GoalContract`'s
`allowed_actions` draws from (`COMPILER_ALLOWED_ACTIONS`, §10.2) — and one, `rollback_action`, is system-initiated:
it is executed by the compensation, verification and merchant-rollback paths and can never be granted to, or planned
by, the model (every directive kind rejects it too, §34). Every tool except `rollback_action` is reversible. The
catalog and the domain enum are asserted equal at import; a call naming anything else fails `UNKNOWN_TOOL`. Every
parameter model forbids unknown keys (`extra="forbid"`).

| # | Tool | Purpose | Typed parameters and bounds | Preconditions (`failed_check` names) | Emits |
| --- | --- | --- | --- | --- | --- |
| 1 | `update_product_price` | Change a SKU's price | `sku`; `new_price > 0` | `PRODUCT_EXISTS`, `PRODUCT_ACTIVE`, `MARGIN_NON_NEGATIVE` (`new_price ≥ unit_cost`) | `product.price_changed` |
| 2 | `update_product_discount` | Add, change or remove a discount | `sku`; `0 ≤ discount_pct < 1` | `PRODUCT_EXISTS`, `PRODUCT_ACTIVE`, `MARGIN_NON_NEGATIVE` (effective price ≥ unit cost) | `product.price_changed` |
| 3 | `create_bundle` | Create a bundle | `bundle_id?`; `product_skus` ≥ 2 distinct; `bundle_price > 0`; `title` | `BUNDLE_ID_AVAILABLE`; per SKU `PRODUCT_EXISTS`, `PRODUCT_ACTIVE`, `PRODUCT_STOCKED` (projected available > 0 at business now); `BUNDLE_MARGIN_NON_NEGATIVE` (`bundle_price ≥ Σ unit_cost`) | `storefront.layout_changed` |
| 4 | `pause_bundle` | Stop selling a bundle | `bundle_id` | `BUNDLE_EXISTS`, `BUNDLE_ACTIVE` | `storefront.layout_changed` |
| 5 | `replace_bundle_product` | Replace one bundle item | `bundle_id`; `old_sku`; `new_sku ≠ old_sku` | `BUNDLE_EXISTS`, `OLD_SKU_IN_BUNDLE`, `NEW_SKU_NOT_IN_BUNDLE`, `PRODUCT_EXISTS`/`PRODUCT_ACTIVE` (new SKU), `SUBSTITUTE_STOCKED` | `storefront.layout_changed` |
| 6 | `reorder_storefront` | Change product ordering | `featured_ids` ≥ 1 distinct | `PRODUCT_IDS_VALID` (every id an active product) | `storefront.layout_changed` |
| 7 | `set_featured_product` | Change the hero item | `product_id` | `PRODUCT_EXISTS`, `PRODUCT_ACTIVE` | `storefront.layout_changed` |
| 8 | `create_campaign` | Activate a sandbox campaign | `campaign_id?`; `segment_id`; `product_or_bundle_id`; `0 ≤ offer_pct < 1`; `daily_budget > 0` | `CAMPAIGN_ID_AVAILABLE`, `SEGMENT_EXISTS`, `SEGMENT_ALLOWLISTED`, `TARGET_EXISTS` (active product or bundle) | `campaign.started` |
| 9 | `pause_campaign` | Stop a sandbox campaign | `campaign_id` | `CAMPAIGN_EXISTS`, `CAMPAIGN_ACTIVE` | `campaign.paused` |
| 10 | `update_free_shipping_threshold` | Change the threshold | `threshold ≥ 0` | `THRESHOLD_IN_RANGE` (store `shipping_threshold_range`; default 0–500) | `storefront.layout_changed` |
| 11 | `update_checkout_message` | Change checkout copy | `template_id`; `message` | `TEMPLATE_APPROVED` (store `approved_checkout_templates`; 6 defaults: `free_shipping_nudge`, `low_stock_urgency`, `bundle_promo`, `reassurance`, `seasonal_offer`, `default`) | `storefront.layout_changed` |
| 12 | `request_restock` | Commit a restock purchase order | `sku`; `units` int 1–10,000; `lead_time_days` int 1–7 | `PRODUCT_EXISTS`, `PRODUCT_ACTIVE` | `inventory.inbound_confirmed` |
| 13 | `update_product_status` | Take a SKU off sale, or put it back on sale | `sku`; `active` bool | `PRODUCT_EXISTS` (deliberately not "and active" — putting a paused product back on sale is half of what the tool is for), `STATUS_CHANGES` (writing the current value back is rejected rather than recorded as a change that never happened); in real-store mode only, `SINGLE_VARIANT_PRODUCT` — the status written is the whole Shopify product's, so a SKU whose product carries sibling variants (`ShopifyWriter.sibling_skus`, links of any state except a `variant_gone` tombstone) is refused before any write, observed `{sku, sibling_skus}` (§35.12, §35.13) | `storefront.layout_changed` |
| 14 | `rollback_action` | Restore an action's captured before-state | `action_id`; `requested_by` (default `"system"`) | `ACTION_EXISTS`, `ACTION_SUCCEEDED` (original row `SUCCESS`), `ROLLBACK_PAYLOAD_PRESENT`; in real-store mode only, `ROLLBACK_STORE_INVERSE` (a projected or recorded store call naming a method outside `INVERTIBLE_IN_STORE`) and `SINGLE_VARIANT_PRODUCT` (a projected status reversal on a SKU whose Shopify product carries sibling variants), both checked before any store call (§35.14) | per restored collection (see §17.8) |

Notes on the table:

- **Preconditions are the tool's own deterministic checks**, recorded on failure as
  `constraint_evaluation.failed_check` in the action ledger. They are distinct from the policy gate's nine rules
  (§16.3), which run before execution: a plan that reaches the gateway has already passed the gate, and the tool's
  preconditions re-verify the world as it is at execution time. One value in that field is not a precondition and
  is not in this table: `SHOPIFY_WRITE_REJECTED`, which records that the connected store refused the change rather
  than that Margvia did (§35.13).
- **`create_campaign` has no "spend available" precondition.** The marketing budget is enforced by policy rule 2
  (`BUDGET_EXCEEDED`, §16.3) against the goal's remaining budget, using the simulator's projected spend — a plan-level
  economic judgement, not a per-call check. The tool checks only identity, segment allowlisting and target validity.
- **`request_restock` is the one tool that resolves a supply constraint instead of dampening demand around it.** It
  appends a confirmed inbound lot `{eta, quantity}` to the SKU's inventory document (creating the document with zeros
  if absent), with `eta = (business now + lead_time_days)` on the business clock (§23). The tool records a confirmed
  lot; **it has no cost model**: no unit cost is read, no committed-capital figure is computed, and no budget rule
  inspects it (§17.7).
- **`update_product_status` is the one tool that concedes a supply constraint** — the store stops taking orders it
  cannot fill — and a product off sale sells nothing everywhere Margvia looks: the detectors read it as zero demand
  (§14), the simulator holds its demand for release (§16.2) and the verifier reads no stockout risk on it (§9.5).
  Nothing reserves the tool for the merchant, but a plan whose only step is the pause never clears the
  strict-positive selection rule (§16.4).
- **Creations are reversed by pausing, never by deletion.** No delete tool exists; a rolled-back `create_bundle` or
  `create_campaign` leaves a paused document behind, with its history intact (§17.8).
- **Optimistic concurrency on every mutation.** Each tool resolves the version it asserts as the caller's
  `expected_resource_version` if one was given, else the version it just read (read-then-CAS inside the call);
  creations assert version 0. A mismatch fails the call `VERSION_CONFLICT` — a concurrent write is a recorded
  failure, never a lost update.

### 17.2 Tool call requirements

Every call carries the full causal envelope. The request model:

```python
ToolCallRequest:
  tool: ToolName                      # one of the 13 catalog names
  parameters: dict                    # validated against the tool's parameter model
  action_id: str                      # ledger row id, minted by code
  plan_id: str
  goal_id: str
  goal_version: int                   # the contract revision the plan was ranked under (§10.4)
  incident_id: str                    # "" for incident-less runs (goal activation, daily review)
  signal_id: str | None               # set when the plan responds to a signal
  workflow_run_id: str
  tool_call_id: str
  correlation_id: str
  root_trigger_id: str
  idempotency_key: str
  expected_resource_version: int | None   # optional; defaults to the version read inside the call
```

The wire twin on the internal routes forbids unknown fields and requires `goal_version ≥ 1`. OpenTelemetry trace
context is not an envelope field: it travels ambiently — the runtime injects it into HTTP headers, the gateway opens
a `tool.execute` business span carrying every id above, and emitted events carry it in bus attributes (§24.3).

**Every identifier is minted by code, never by the model**, and the derivation chain is what makes redelivery
harmless (§26):

- `workflow_run_id` is a hash of the trigger's identity — `trigger_type`, delivery reference, `incident_id`,
  `goal_version`, `replan_count` — so a Pub/Sub or Cloud Tasks redelivery reproduces the same run id.
- `plan_id` is a hash of `workflow_run_id` and the candidate's index in the planner's output.
- `action_id` and `tool_call_id` are minted per attempt at execution.
- `idempotency_key` for a plan step is `{workflow_run_id}:{plan_id}:step-{N}` — derived end to end from the trigger,
  so the same delivery can never produce a second effect (§17.4).

### 17.3 Tool responses

Every call returns:

```python
ToolCallResult:
  status: "SUCCESS" | "FAILED" | "SKIPPED_IDEMPOTENT"
  tool_call_id: str
  action_id: str                      # the ledger row id; on rollbacks, lets the verifier link the compensating row
  before_state: dict
  after_state: dict
  resource_version: int | None
  emitted_event_ids: list[str]
  rollback_payload: dict
  latency_ms: int
  error_code: str | None
  trace_id: str | None
  span_id: str | None
```

The three execution statuses and six error codes are canonical vocabulary:

- **Statuses:** `SUCCESS`; `FAILED`; `SKIPPED_IDEMPOTENT` (a replay of an already-successful call: the stored row's
  before/after state, version, event ids and rollback payload are returned with `latency_ms = 0` and zero effect).
- **Error codes:** `UNKNOWN_TOOL`, `INVALID_PARAMETERS`, `PRECONDITION_FAILED`, `VERSION_CONFLICT`,
  `TOOL_EXECUTION_ERROR`, and — in real-store mode only — `EXTERNAL_STORE_REJECTED`, which states that the
  connected store refused the change rather than Margvia (§35.13).

On `FAILED`, `before_state`, `after_state` and `rollback_payload` are empty and `resource_version` is unset — a
failing tool raises before returning, so even a document it had already read is discarded; the observed values
live in `constraint_evaluation` (`failed_check` + `observed`) instead. In real-store mode a `FAILED` row can
additionally carry `constraint_evaluation.shopify`, stating a divergence between the connected store and the
document: a store that kept a change whose undo failed (`{store_keeps_the_change, undo_failed}`, §35.13), or a
rollback whose store reversal landed before the local restore lost its version race (`{reversed, reprojected}`,
§35.14). Every failed attempt is ledgered (§18.3) with one exception: an **unknown tool
produces no ledger row** — the ledger's `tool` field is a closed literal over the catalog, so a name outside it
cannot be recorded. It is the only unrecorded failure, and it can only arise from a caller outside the planning path
(the planner's steps are validated against the catalog at proposal time).

### 17.4 Idempotency contract

Idempotency is keyed, not best-effort. Before executing, the gateway queries the action ledger for a row with the
same `idempotency_key` **and** `status == "SUCCESS"`; a hit short-circuits to `SKIPPED_IDEMPOTENT` with zero effect.
A prior `FAILED` row never blocks a retry — only success is replayed, so a transient failure can be retried under the
same key and a completed effect can never happen twice. In real-store mode the ledger is consulted before any store
call, so a replayed step never reaches the writer; what a retry under a `FAILED` key does in the connected store is
decided by the store-side layers (§35.16).

Three key families exist:

| Key | Minted by | Semantics |
| --- | --- | --- |
| `{workflow_run_id}:{plan_id}:step-{N}` | plan execution | one effect per plan step per run; a redelivered plan replays `SKIPPED_IDEMPOTENT` step by step |
| `compensate:{action_id}` | step-failure compensation (§17.6) | automatic compensation of one action, at most once |
| `rollback:{action_id}` | `rollback_action` (verifier, merchant, internal) | rollback of one action, at most once — the key is **shared** across requesters, so whichever of the verifier and the merchant asks second replays `SKIPPED_IDEMPOTENT` (first wins; the second request is a recorded no-op, never a double revert) |

The contract composes with two layers above the gateway, specified in §26 ("At-least-once delivery discipline") and
referenced from §12.4: the trigger-derived `workflow_run_id` (a delivery whose run has already reached a decision is
answered with the stored summary and `duplicate: true`; `RUNNING`/`FAILED` runs are retried under the same id), and
the 900-second delivery-claim lease on every at-least-once hop (a concurrent duplicate is answered `503` while a
claim is live). Together: at-least-once transports, exactly-once business effects.

### 17.5 Ledger, events and publish ordering

Every tool invocation produces both:

1. A technical `tool.execute` span carrying the full id set — timing, status, service boundaries (§24.3).
2. A durable, immutable action-ledger record (`actions/{action_id}`, schema in §18.3) — the business mutation, its
   before/after state and its rollback payload. One row per **attempt**, failed attempts included.

The write order is normative: **ledger row → event-log append → bus publish.** The ledger row is written before any
event exists; each generated event is appended to the immutable `events` log before it is published. A failure to
append or publish is logged and never fails the tool call — the business mutation and its ledger row stand — and an
event that missed the log is never published. When the event append fails, the ledger row is patched with
`event_write_failed: true`, the only mutation an action record ever receives. This is the concrete form of §25
item 15: the audit write is mandatory; everything downstream of it is best-effort.

Generated events are built by `action_caused_event`: `causation_ref = {action, action_id}` (§12.5),
`source = producer_service = "tool_gateway"`, and `occurred_at` stamped with **business time** (§23), so a change
made in an accelerated scenario lands on the day the merchant is watching. The ledger row's own `causation_ref` is
`{plan, plan_id}` for a plan step and `{action, original_action_id}` for a rollback. Tool-generated events are then
re-ingested through the same perception path as any other raw event (§12) — the loop closes on itself, and the
detectors see the world the agent just changed.

### 17.6 Multi-step execution

A plan has at most 3 steps. Execution follows six rules:

1. Steps run **sequentially**, in plan order.
2. A step failure stops all later steps.
3. Successful prior steps are **always compensated, in reverse order**, through `rollback_action` — there is no
   "when safe" judgement; compensation itself can fail only through the gateway's own precondition and version
   checks — and, in real-store mode, through the connected store refusing the reversal
   (`EXTERNAL_STORE_REJECTED`, §35.14).
4. Each compensation is its own ledger row and span, actor `gateway:compensation`, key `compensate:{action_id}`.
5. The plan's execution status is one of **`SUCCESS` | `FAILED_COMPENSATED` | `FAILED_PARTIAL`**: `FAILED_PARTIAL`
   when any compensation failed — the failed compensation is a recorded `FAILED` `rollback_action` row and the
   un-compensated effect stays visible in the store.
6. A failed or partially compensated plan is never silently marked successful.

An empty plan (the planner's `NO_ACTION` candidate is never executed, but a zero-step plan reaching the gateway is
legal) returns `SUCCESS` with no ledger rows.

**The runner's contract** around the gateway: the plan document is patched with the full execution result under
`plans.execution` and `plans.status = "EXECUTED"` — "executed" records that execution happened; the outcome lives in
`plans.execution.status`. A non-`SUCCESS` execution makes the run `FAILED_EXECUTION` and the incident travels
`EXECUTING → MONITORING → FAILED` in one sequence (there is no direct `EXECUTING → FAILED` edge; no
verification is scheduled — booking happens only in the success branch, after the `MONITORING` transition). The run summary's tool-call count includes compensations,
so §27's "tool-call count matches the ledger" holds. A `FAILED_EXECUTION` incident is terminal and — unlike
`FAILED_SCHEMA` (§15.3), which sets `evidence.recoverable` and opens a `RECOVERABLE_FAILURE` intervention request —
is not merchant-recoverable today: recovery directives are refused `FAILED_NOT_RECOVERABLE`, and only
`ACCEPT_AND_CLOSE` remains.

> **Pending (v3):** a `FAILED_EXECUTION` incident must open a `RECOVERABLE_FAILURE` intervention request and set
> `evidence.recoverable`, exactly as `FAILED_SCHEMA` does, so the merchant can retry or redirect a plan that failed
> mid-execution instead of only accepting it.

Verifier-driven rollbacks (§18.4) also run in reverse order over the verification's `action_ids`, but they are not
compensation: they are keyed `rollback:{action_id}`, actor `verifier`, and filed under the verification run's
`workflow_run_id`.

### 17.7 Economic transactions and caps

The tools move the principal's money and terms of trade. No real charge is made, no supplier paid, no ad platform
billed. In real-store mode the terms of trade do change for real — the connected store's prices, discounts and
shipping threshold are what its shoppers see — but no payment instrument follows them out: `request_restock`
creates a Shopify inventory transfer rather than a purchase order, and `create_campaign` upserts a marketing
activity Shopify only records and never bills against (§35.12). Both are nonetheless real objects in the
merchant's shop with real operational consequences — a transfer enters the receiving workflow, an activity enters
the marketing report — and a rollback reverses both in the store: the transfer is withdrawn while it is still a
draft, the activity is paused (§35.14). Within the sandbox the commitments are real state, and each has a
deterministic cap. This table is the consolidated map; the rules themselves live in §16.3, the contract fields
in §10.2.

| Transaction | Tool(s) | Deterministic cap | Enforced by |
| --- | --- | --- | --- |
| Price change | `update_product_price` | change vs the **store's** current price ≤ `maximum_price_change_pct_per_action` (compile-time bound ≤ 0.5); floor `new_price ≥ unit_cost` | rule 3a (`PRICE_CHANGE_LIMIT`) + tool precondition |
| Discount | `update_product_discount` | `discount_pct ≤ maximum_discount_pct` (compile-time bound ≤ 0.9 and < the margin floor); effective price ≥ unit cost | rule 3b (`DISCOUNT_LIMIT`) + tool precondition |
| Campaign offer | `create_campaign.offer_pct` | bounded `[0, 1)` by the parameter model; **not** inspected by rule 3b — the offer's revenue dilution enters the simulation and is capped through the margin floor | simulation → rule 1 (`MARGIN_BELOW_MINIMUM`) |
| Marketing spend | `create_campaign.daily_budget`, `pause_campaign` | projected spend = `daily_budget × horizon_days` (a pause credits the saving) ≤ remaining budget = `maximum_marketing_spend − marketing_spend_total`; the verifier independently flags `POLICY_BREACH` when observed spend exceeds the budget (§9.5) | rule 2 (`BUDGET_EXCEEDED`) + verifier |
| Restock purchase order | `request_restock` | `units ≤ 10,000`, `lead_time_days ≤ 7` — parameter bounds only. **No monetary cap exists**: nothing multiplies `units × unit_cost` anywhere on the agent path, and the simulator models the lot as supply only (demand, price and margin untouched) | parameter model only |
| Bundle price | `create_bundle` | `bundle_price ≥ Σ unit_cost` | tool precondition |
| Shipping subsidy | `update_free_shipping_threshold` | store range, default 0–500 | tool precondition |

The restock row is the honest gap: within one plan the agent may commit up to 10,000 units of a SKU with no cap tied
to the goal contract — bounded today only by the parameter limits and by rule 4's stockout logic on the demand side.

> **Pending (v3):** `hard_constraints.maximum_inventory_spend` (USD, optional; absent = unlimited, kept only for
> backward compatibility of seeded contracts — the compiler must propose a default) and policy rule 10,
> `INVENTORY_SPEND_EXCEEDED`: the projected restock cost — `units × unit_cost` summed over the plan's
> `request_restock` steps, plus the cost of inbound lots already committed within the goal — must not exceed the
> remaining inventory budget. Specified in §10.2/§10.3 and §16.3; not implemented anywhere today, and nothing in this
> document may describe it as implemented.

### 17.8 Rollback scope per tool

A rollback restores **the fields the action changed, nothing more**. The rollback payload captured at execution is
field-scoped — `{kind: "restore_state", operations: [{collection, doc_id, restore}], note}` — never a document
snapshot, and `restore` never contains `_version` or `_updated_at`. The payload names nothing about the connected
store either: `build_rollback_payload` accepts restore operations and a note, so what a rollback asks a store to do
is computed when the rollback runs, never frozen when the action does (§35.14). Two sentinels extend the restore
vocabulary: `AT_ROLLBACK_TIME` (stamp the field with the clock at rollback execution, used for `paused_at`) and
`REMOVE_ITEMS` (drop exactly the recorded list elements, one occurrence per recorded item, used for inbound lots).

The restore runs in two phases, in every mode. `plan_restore` reads every document the payload names and computes
what each will become, writing nothing: dict values are merged recursively against the document as read, so a
payload naming one key inside `storefront` leaves its sibling keys alone, and every `AT_ROLLBACK_TIME` sentinel is
stamped with `clock.now()`. `commit_restore` then applies each planned document through `patch` under the version
the plan read, so a document that moved between the two phases raises `VersionConflictError` rather than being
clobbered. In simulated mode no store is written between the two phases — a row whose original action reached a
store the rollback has no connection to records that as a skip — and in real-store mode the store is reverted
between them, from the planned documents (§35.14). Because the merge is field-scoped, sibling keys and
legitimate later changes survive: rolling back a price change on a product whose discount another action
legitimately changed in between restores the price and leaves the discount alone. The table below is the local
half, identical in both modes.

Per tool:

| Tool | Inverse operation |
| --- | --- |
| `update_product_price` | restore `price` only |
| `update_product_discount` | restore `discount_pct` only |
| `update_product_status` | restore `active` only — a price or discount another actor legitimately changed before a late rollback survives it; in real-store mode the reversal is refused `SINGLE_VARIANT_PRODUCT` when the Shopify product has gained a sibling variant since the action (§35.14) |
| `create_bundle` | **pause** the bundle (`status: "paused"`) — never delete |
| `pause_bundle` | restore the previous `status` |
| `replace_bundle_product` | restore `product_skus` |
| `reorder_storefront` | restore `storefront.featured_ids` and `product_order` |
| `set_featured_product` | restore `storefront.featured_product_id` |
| `create_campaign` | **pause** the campaign (`status: "paused"`, `paused_at` stamped at rollback time); accrued `spend`, `attributable_revenue`, `recipients` and `conversions` are deliberately kept — money spent is history, not state |
| `pause_campaign` | restore `status` and `paused_at` |
| `update_free_shipping_threshold` | restore `storefront.free_shipping_threshold` |
| `update_checkout_message` | restore `storefront.checkout_message` and `checkout_message_template_id` |
| `request_restock` | `REMOVE_ITEMS` of **the one lot this action created** — other inbound lots are untouched |
| `rollback_action` | none — a rollback is not reversible (`reversible = False`, empty payload) |

The rollback emits the event type of the restored collection — `products → product.price_changed`;
`campaigns → campaign.started` / `campaign.paused` / `campaign.metrics_updated` by the restored status;
`inventory → inventory.adjusted`; bundles, stores and anything else → `storefront.layout_changed` — so perception
sees the reversal exactly as it saw the change.

What a rollback **never** undoes: orders placed, sessions recorded, campaign money already spent, the effects of the
goal's other actions, the action ledger itself, and every metric already measured. A rollback restores the entity,
not the world — orders taken at the rolled-back price stay taken. In real-store mode the same asymmetry holds in
the shop, and what the store keeps after a reversal is listed in §35.14. That asymmetry is why the post-rollback
read (§9.5.1) exists: undoing the change is the one natural experiment the ledger can afford, and its attribution —
not the rollback itself — is what decides whether the entity outcome memory (§15.6) keeps the call barred.

---

## 18. Incident and action lifecycle

An incident is the unit of situation: one material, goal-relevant condition, from the signal that opened it to a
terminal state the merchant can read. This section specifies its state machine, its priority and locking rules, the
immutable action ledger beneath it, and the five paths by which an executed change is reversed. A resolved, blocked
or rolled-back situation also leaves the product as an outbound decision notice; the notice protocol — kinds,
channels, delivery statuses — is specified in §34.

### 18.1 Incident state machine

`IncidentStatus` has **12 members**. Nine are working states inherited from the original machine; three carry
meanings the machine could not previously express:

- **`NO_ACTION`** (terminal) — permitted options survived the gate and the auditor, and deterministic ranking still
  judged none worth taking (§16.4: highest risk-adjusted score ≤ 0). Nothing was forbidden; the agent chose to act
  on none. Doing nothing is a first-class outcome, not a failure.
- **`POLICY_BLOCKED`** (terminal) — every action plan the agent proposed was removed before ranking: the policy gate
  rejected it or the risk auditor blocked it.
- **`CLOSED_BY_MERCHANT`** (terminal) — the merchant deliberately accepted the current outcome or residual risk.
  This is not `RESOLVED`: the underlying business condition may still exist.

`NO_ACTION` and `POLICY_BLOCKED` are separated by one deterministic rule, applied when a run selects no plan:
**count only candidate plans with at least one step** (a zero-step plan is the planner's own `NO_ACTION` candidate
and can never be "blocked"). If the agent proposed action plans and the gate or the auditor removed every one of
them, the outcome is `POLICY_BLOCKED`. If any survived — or no action plan was proposed at all — nothing was
forbidden and the ranking simply scored none above zero: `NO_ACTION`. The distinction matters because the two states
hand the merchant opposite levers: loosen a constraint versus accept or override a judgement. Folding them together
would tell the merchant their policy forbade every option when in fact the agent judged none worth taking.

The autonomous machine — 17 edges:

```text
OPEN         → PLANNING
PLANNING     → POLICY_BLOCKED | NO_ACTION | EXECUTING | FAILED
EXECUTING    → MONITORING
MONITORING   → RESOLVED | REPLANNING | ROLLING_BACK | FAILED
REPLANNING   → EXECUTING | POLICY_BLOCKED | NO_ACTION | FAILED
ROLLING_BACK → ROLLED_BACK | FAILED
ROLLED_BACK  → REPLANNING

POLICY_BLOCKED, NO_ACTION, RESOLVED, FAILED, CLOSED_BY_MERCHANT → (none)
```

Where each edge is taken:

| Edge | Taken by |
| --- | --- |
| `OPEN → PLANNING` | the run, at `LoadContext` |
| `PLANNING \| REPLANNING → POLICY_BLOCKED` | the run, by the removal rule above |
| `PLANNING \| REPLANNING → NO_ACTION` | the run, by the removal rule above |
| `PLANNING \| REPLANNING → EXECUTING` | the run, when a plan is selected |
| `PLANNING \| REPLANNING → FAILED` | `FAILED_SCHEMA` (§15.3): invalid model output after the single repair retry executes zero tools, so the incident closes terminally instead of staying live forever — the run that would have advanced it is over. Sets `evidence.recoverable` and opens a `RECOVERABLE_FAILURE` intervention request (§34) |
| `EXECUTING → MONITORING` | the run, after plan execution, successful or not — the machine passes through `MONITORING` because no direct `EXECUTING → FAILED` edge exists; the verification is booked after this transition, and only when execution succeeded |
| `MONITORING → RESOLVED` | the verifier, on `SUCCESS` (stamps `resolved_at` and `business_resolved_at`) |
| `MONITORING → REPLANNING` | the verifier, on `UNDERPERFORMING` with replans left |
| `MONITORING → ROLLING_BACK` | the verifier, on `HARMFUL` or `POLICY_BREACH` |
| `MONITORING → FAILED` | the verifier, on a second `INCONCLUSIVE` or on `UNDERPERFORMING` at the replan cap; the run itself, immediately after a failed plan execution (`EXECUTING → MONITORING → FAILED` in one sequence, no verification scheduled) |
| `ROLLING_BACK → ROLLED_BACK` | the verifier: `HARMFUL`, rollback succeeded, replans left |
| `ROLLING_BACK → FAILED` | the verifier: the rollback failed; **or** the rollback succeeded but the replan cap is reached; **or** `POLICY_BREACH` (always — plus `severity = critical` and the `critical` flag) |
| `ROLLED_BACK → REPLANNING` | the verifier, immediately after a successful `HARMFUL` rollback — the `HARMFUL` outcome means "roll back and replan", and this edge is what makes it expressible |

Consequences worth stating plainly:

- **`ROLLED_BACK` is not terminal.** It is a waypoint that must replan; an incident cannot rest there. That is why a
  successful rollback at the replan cap, and every `POLICY_BREACH` rollback, land in `FAILED` even though every
  `rollback_action` succeeded: with no replan available (or none permitted), `FAILED` is the only resting state, and
  the merchant reads "Attempt failed — needs you" rather than "Change reversed". The rollback itself is visible in
  the ledger and the trace either way.
- **Entering `REPLANNING` increments `replan_count`**, on the autonomous and the merchant table alike, and the
  machine raises at `MAX_REPLANS = 2` — merchant-requested replans share the same budget (§9.5).
- **There is no `AWAITING_MERCHANT` status.** Waiting is orthogonal to the operational outcome: an open
  `InterventionRequest` (§34) says who owes the next input, while the incident status continues to say what
  happened. The Console derives "Waiting on your review" from the open request, never from a lossy status rewrite
  (§22.3's 13th, synthetic label).

**Merchant transitions.** A separate table permits explicit reopen or acceptance without weakening the automatic
machine. Only a validated merchant directive (§34) can take these 9 edges, from exactly the three merchant-actionable
terminal states:

| From | To | Taken by |
| --- | --- | --- |
| `POLICY_BLOCKED` | `PLANNING` \| `REPLANNING` \| `CLOSED_BY_MERCHANT` | `EXECUTE_ACTION` (→ `PLANNING`, a directed run), `REQUEST_REPLAN` (→ `REPLANNING`), `ACCEPT_AND_CLOSE` (→ `CLOSED_BY_MERCHANT`) |
| `NO_ACTION` | `PLANNING` \| `REPLANNING` \| `CLOSED_BY_MERCHANT` | same three directives |
| `FAILED` | `PLANNING` \| `REPLANNING` \| `CLOSED_BY_MERCHANT` | same — but recovery directives are accepted only when the incident carries `evidence.recoverable` (today: `FAILED_SCHEMA` only); otherwise they are refused `FAILED_NOT_RECOVERABLE` and only `ACCEPT_AND_CLOSE` remains |

`ACCEPT_AND_CLOSE` records a `merchant_disposition` — `ACCEPT_NO_ACTION`, `ACCEPT_RESIDUAL_RISK` or
`HANDLE_EXTERNALLY` — so the summary can say not just that the merchant closed it, but why. The replan cap binds the
merchant path too: a merchant cannot buy a third replan by asking.

**The incident record** carries, beyond identity and status: `priority`, `severity`, `entity_ids`,
`locked_entity_ids` (§18.2), `goal_version`, `replan_count` (≤ 2 by schema), `workflow_run_ids` (every bounded run
that served it), `active_instruction_id` (the in-flight merchant instruction, §34), `merchant_disposition`,
`resolved_at` / `business_resolved_at`, `notifications` (one `{channel, status, external_ref, kind, at[, error]}`
per outbound notice attempt, §34) and `human_interventions` (manual rollbacks, §18.4).

**Five status sets consume this vocabulary, each answering a different question.** Adding a status means deciding
its membership in every one of them (a missed set is a wrong answer to that set's question, silently):

| Set | Members | Question it answers |
| --- | --- | --- |
| Terminal (trace) | `RESOLVED, ROLLED_BACK, FAILED, POLICY_BLOCKED, NO_ACTION, CLOSED_BY_MERCHANT` | does the timeline close? (`ROLLED_BACK` closes a timeline even though the machine will replan from it) |
| Active (dashboard) | `OPEN, PLANNING, EXECUTING, MONITORING, REPLANNING, ROLLING_BACK, ROLLED_BACK` | is it live work? |
| Open (locks) | `OPEN, PLANNING, EXECUTING, MONITORING, REPLANNING, ROLLING_BACK` | does it still hold resource locks? |
| Revision (daily loop) | `POLICY_BLOCKED, NO_ACTION, REPLANNING, ROLLED_BACK` | does the daily review revisit it? (§9.3) |
| Unresolved (inbox) | all except `RESOLVED` and `CLOSED_BY_MERCHANT` | does the Console load it ahead of history? — a story the agent closed without acting stays visible for a merchant who wants to disagree with it |

The merchant-facing wording for all 12 statuses (plus the synthetic `AWAITING_MERCHANT`) is a deterministic table
with no model call; it is specified with the Console in §22.3.

### 18.2 Priority and resource locks

`IncidentPriority` is a seven-level ladder, serialized as the integer rank (1 = highest):

1. Active hard-constraint breach — `HARD_CONSTRAINT_BREACH`
2. Imminent stockout — `IMMINENT_STOCKOUT_OR_HARMFUL_ACTION`
3. Margin risk — `MARGIN_RISK`
4. Checkout or conversion degradation — `CHECKOUT_OR_CONVERSION_DEGRADATION`
5. Campaign underperformance — `CAMPAIGN_UNDERPERFORMANCE`
6. Goal off-track daily review — `GOAL_OFF_TRACK_DAILY_REVIEW` (reserved; see below)
7. Proactive opportunity — `PROACTIVE_OPPORTUNITY`

Assignment is a hard lookup from the signal type (every signal type has an entry; the mapping and the detector
ladder are one registry, §14):

| Signal type | Priority |
| --- | --- |
| `inventory_plan_at_risk` | 2 |
| `margin_floor_at_risk` | 3 |
| `conversion_drop_detected` | 4 |
| `checkout_friction_detected` | 4 |
| `campaign_underperforming` | 5 |
| `bundle_opportunity_detected` | 7 |
| `overstock_risk_detected` | 7 |

One override exists: when the signal's `goal_impact.constraint_at_risk` is truthy **and** its severity is
`critical`, the incident is assigned priority 1 — an active hard-constraint breach outranks its signal type. When a
signal updates an existing incident, priority moves monotonically toward urgency (`min(existing, mapped)`) and
severity only rises.

Two rungs of the ladder are defined but never assigned today: **level 6 is reserved** — the daily review publishes an
incident-less strategic trigger (§9.3), so review runs have no incident, no priority and no locks, and their actions
are ledgered with `incident_id = ""` — and the "harmful active action" half of level 2's name is never the reason
for an assignment: a `HARMFUL` verdict changes the incident's status (§18.1), not its priority.

**Resource locks** are the arbitration between the agent's own concurrent situations, and the rule is exact:

- An incident with **priority ≤ 3** (hard-constraint breach, imminent stockout, margin risk) locks its entity ids:
  `locked_entity_ids = entity_ids` at open, unioned on update. Priorities 4–7 never lock. Lock ids are the signal's
  entity ids — SKUs and campaign ids.
- A run sees the locks of open incidents (the lock-holding set in §18.1's table) of **strictly higher priority**
  than its own incident — all open incidents' locks when the run has no incident. Equal priority does not lock:
  peers do not suppress each other.
- Each locked id is expanded with its catalog alias (SKU ↔ `product_id`), so a placement tool cannot bypass a SKU
  lock by naming the product id.
- Enforcement is policy rule 8, `RESOURCE_LOCKED` (§16.3): a plan fails if any string value anywhere in any step's
  parameters names a locked id. That rejection is the entire mechanism — there is no pre-emption, cancellation or
  re-queuing of an already-running lower-priority incident.
- There is no explicit release: locks lapse when the incident leaves the lock-holding statuses. `ROLLED_BACK` is not
  among them, so a rolled-back incident's locks drop while it awaits its replan — a deliberate gap during which a
  higher-signal situation may claim the entity.

### 18.3 Action ledger

Every atomic action — every attempt, successful or failed, agent-initiated or not — produces one immutable record in
`actions/{action_id}`. The schema as stored:

```python
ActionRecord:
  # identity and causality
  action_id, plan_id, goal_id, goal_version, incident_id,   # incident_id == "" for incident-less runs
  workflow_run_id, signal_id, correlation_id, root_trigger_id,
  causation_ref,               # {plan, plan_id} for a step; {action, original_action_id} for a rollback
  # who and what
  actor, model_version, tool, parameters,                   # parameters: the validated model, serialized
  # the mutation
  before_state, after_state, resource_version,
  expected_effect,             # the selected plan's six simulation numbers (§16.2); {} for rollbacks
  constraint_evaluation,       # per-tool observed values on SUCCESS; failed_check + message on FAILED;
                               #   {rolled_back_action_id, reverses_tool, note} on a SUCCESS rollback row;
                               #   plus "shopify", real-store mode only: the store receipt (§35.12); or
                               #   {reversed, reprojected} on a rollback that lost its version race after
                               #   the store was reverted (§35.14); or {store_keeps_the_change: true,
                               #   undo_failed: "<ExceptionType>: ..."} on a forward row whose local commit
                               #   failed and whose store undo then failed too — the store keeps the change
  # execution
  idempotency_key, status, error_code, latency_ms,
  started_at, completed_at,    # real-clock bookkeeping stamps
  # reversal and downstream
  rollback_payload,            # {} on FAILED and on rollback rows
  generated_event_ids,
  verification_status, observed_result,     # reserved — see below
  tool_call_id, trace_id, span_id,
  store_id, schema_version
```

Two persisted extras accompany the model: `business_started_at`, the merchant-display stamp on the business clock
(§23) — the deterministic `started_at`/`completed_at` stay on the real clock — and the `event_write_failed` marker
(§17.5), the only patch a row ever receives.

**Actor vocabulary** — five values, and the summary's autonomy arithmetic depends on them: `agent` (a step of the
agent's own selected plan), `merchant` (the steps of a merchant-directed run, §34, and manual rollbacks), `verifier`
(verifier-driven rollbacks), `gateway:compensation` (step-failure compensation), `system` (the internal route's
default). The goal summary counts `agent`, `verifier`, `gateway:compensation` and `system` as automated; `merchant`
rows are human interventions (§9.6).

Notes on specific fields:

- `before_state`/`after_state` are whole documents (`{}` before a creation); rollback rows key them by
  `"{collection}/{doc_id}"` since one rollback may restore several documents, and in real-store mode a
  rollback row's `after_state` carries one more key, `shopify = {reversed, skipped}` — the store calls the
  reversal made and the ones it stated it could not — whenever a call was made or skipped (§35.14).
- `verification_status` and `observed_result` are **reserved and never written today**: the authoritative join
  between an action and its verdict is the verification document's `action_id`/`action_ids` (§9.5), which is also
  what the entity outcome memory projects (§15.6).

> **Pending (v3):** the verifier must back-fill `verification_status` and `observed_result` on the rows it judged,
> so the ledger row alone answers "did it work" as this section has always promised; until then the join runs
> through `verifications.action_ids`.

Rows are written once and read forever: the public read is `GET /v1/actions/{action_id}`, the Console renders each
row as a `tool_executed` entry in the decision timeline (§22.4, §24), and the ledger is the raw material of the
entity outcome memory (§15.6) — the ledger is the memory.

### 18.4 Rollback paths

Five distinct paths reverse an executed action. All converge on the same gateway implementation of
`rollback_action` — reverse order over the plan's actions, `ACTION_SUCCEEDED` precondition (a step already
compensated cannot be rolled back twice; a second request for the same action replays `SKIPPED_IDEMPOTENT`), and a
rollback is itself never reversible. In real-store mode that one implementation reverts the connected store before
it restores Margvia's documents, on every path below, step-failure compensation included (§35.14):

| Path | Entry point | Actor | Idempotency key | Filed under | Incident effect | Notice | Post-rollback read |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1. Step-failure compensation | plan execution (§17.6) | `gateway:compensation` | `compensate:{action_id}` | the executing run | run `FAILED_EXECUTION`; `EXECUTING → MONITORING → FAILED` | none | none |
| 2. Verifier `HARMFUL` | verifier → `POST /internal/actions/rollback` | `verifier` | `rollback:{action_id}` | the verification run | `MONITORING → ROLLING_BACK → ROLLED_BACK → REPLANNING`; `→ FAILED` on rollback failure or at the replan cap | `ROLLED_BACK` (§34) | **yes** — one attributed read (§9.5.1) |
| 3. Verifier `POLICY_BREACH` | verifier, same route | `verifier` | `rollback:{action_id}` | the verification run | `MONITORING → ROLLING_BACK → FAILED`; `severity = critical`, `critical` flag | `ROLLED_BACK` (§34) | no — attribution never opens |
| 4. Merchant manual | `POST /v1/actions/{action_id}/rollback` (§34) | `merchant` | `rollback:{action_id}` | the original action's run | **none** — the status does not move; `{type: "manual_rollback", action_id, requested_by, status, at}` is appended to the incident's `human_interventions` and counted in the goal summary | none | no — the memory's attribution stays `pending`, so the call remains barred for the rest of the goal (§15.6) |
| 5. Internal / system | `POST /internal/actions/rollback` | caller-supplied | `rollback:{action_id}` | caller-supplied, else the original run | none | none | no |

Three rules bind the table together:

- **No directive rolls back.** Every directive kind rejects `rollback_action` (§34): a merchant who wants a change
  reverted uses the manual route (path 4), which is a recorded human intervention, not a compiled intent. The only
  autonomous rollbacks are the verifier's and the gateway's own compensation.
- **The `rollback:{action_id}` key is shared** between the verifier and the merchant: whichever asks second replays
  `SKIPPED_IDEMPOTENT` — first wins, the second request is a recorded no-op, and the store is never double-reverted.
- **A manual rollback does not move the incident.** An incident in `MONITORING` stays in `MONITORING` after the
  merchant reverts its action, and the scheduled verification still fires and judges the — now reverted — plan
  against its captured baseline. The verdict is honest about the numbers it reads, but it measures a world the
  merchant already changed; the `human_interventions` record and the ledger rows are the audit trail that explains
  it.

**A failed rollback is a recorded `FAILED` row, and it blocks nothing.** The idempotency guard replays only
`SUCCESS` (§17.4), so a rollback that fails — `EXTERNAL_STORE_REJECTED` when the connected store refuses the
reversal, `VERSION_CONFLICT` when the local restore loses a version race, `PRECONDITION_FAILED` on
`ROLLBACK_STORE_INVERSE` or `SINGLE_VARIANT_PRODUCT` (§35.14) — can be asked for again under the same key; the
redelivery makes every projected store write again — they are absolute sets — except a transfer delete the
first attempt already made, which it skips and states (§35.14). What the failure means differs per path. On
path 1 the plan finishes `FAILED_PARTIAL` and the un-compensated effect stays visible (§17.6). On paths 2 and
3 the verifier records the error on its run, the incident travels `ROLLING_BACK → FAILED`, and the
`ROLLED_BACK` notice carries the line `Rollback status: FAILED (at least one action could not be reverted)`
(§34). On path 4 the `human_interventions` record carries the result's `status`, the incident still does not
move, and the merchant's next request runs the rollback again. On path 5 the caller reads the result. A
rollback of an `action_id` the ledger does not hold is ledgered `FAILED / PRECONDITION_FAILED`
(`ACTION_EXISTS`) like any other precondition failure; only the public route answers 404 before reaching the
gateway. On the verifier's path a `SKIPPED_IDEMPOTENT` replay is not counted as a tool call, so the run's
`tool_call_count` still reconciles against the ledger (§27).

Only path 2 earns a post-rollback read: the attribution experiment (§9.5.1) exists to decide whether a *harmful*
verdict was the change's fault, and only that answer releases the entity outcome memory. A `POLICY_BREACH` is a rule
violation regardless of metric recovery, and a merchant rollback carries no verdict to attribute — in both cases the
memory's blame stays `pending`, which is the conservative direction: the call stays barred for the rest of the
goal (the bar has no bypass — §15.6, including its pending release directive).

---

# Part VI — Digital environments and platform

## 19. Technical architecture

This section and the two that follow specify the digital environments clause of §2: the platform Margvia runs on, the data it persists and the HTTP surface it serves.

Margvia is hexagonal — ports and adapters. Four ports (`DocumentStore`, `EventBus`, `TaskQueue`, `Clock`, defined in `packages/platform/margvia_platform/ports.py`) isolate every service from its infrastructure; local adapters and GCP adapters (Firestore, Pub/Sub, Cloud Tasks) implement the same ports, and which set runs is decided purely by environment variables (§19.8). Local mode and GCP mode execute the **same code path**: the pipeline, the detectors, the ADK graph, the policy gate, the Tool Gateway and the verifier are identical in both; only the adapters swap. The model backend (`fake` / `litellm` / `vertex`, §15.3) and the telemetry exporter (§19.5) are separate seams switched the same way. The outbound merchant channel (§34) is deliberately *not* a platform port: it is selected inside the agent runtime and `margvia_platform.factory` does not know it exists.

### 19.1 Deployables

Four deployables, one container each on Cloud Run:

| Service | Cloud Run name | Technology | Responsibility |
| --- | --- | --- | --- |
| `margvia-web` | `margvia-web` | Next.js 16 + React 19 + TypeScript + Tailwind 4 (motion: Lenis storefront-only + GSAP) | Storefront, Merchant Console, Scenario Lab and trace visualization in one app |
| `commerce-api` | `margvia-commerce-api` | Python 3.13 + FastAPI + Pydantic | Source-of-truth API, domain validation, event creation, Tool Gateway execution and the business ledger; also the Scenario Lab engine, the sandbox perturbation palette, the deterministic merchant projections (operating summary, decisions, causal feed), the goal summary, goal amendments and the flag-gated Shopify bridge in both directions — inbound webhooks and catalog sync, outbound tool writes through the Admin API (§35) |
| `signal-worker` | `margvia-signal-worker` | Python 3.13 + FastAPI | Event consumption, aggregate and snapshot updates, forecasting, `DetectorRun` persistence, the seven detectors, incident creation, the daily-review gate and goal-amendment reevaluation |
| `agent-runtime` | `margvia-agent-runtime` | Python 3.13 + FastAPI + Google ADK | The bounded ADK graph (compile, diagnose, plan, audit), the policy gate, run and model-call recording, the verifier and post-rollback reads, merchant-instruction compile and dispatch, and the outbound decision channel (Console thread / Telegram, §34) |

- The signal worker carries no ADK or `google-genai` dependency: Gemini is reachable only from bounded runs inside the agent runtime (§26 Cost).
- The logical service names stamped on every JSON log line and on the OTel `service.name` resource are, as built, `commerce-api`, `signal-worker` and `agent_runtime` (the last with an underscore). Consumers matching on these strings must use them exactly as emitted.
- The web bundle bakes `NEXT_PUBLIC_API_URL` at build time; the three Python services read all configuration at startup (§19.8).
- Local development runs all three Python services in **one process sharing one in-memory platform** (`scripts/dev_all.py`), so cross-service state behaves exactly like a shared Firestore while the bus and the task queue still deliver over real HTTP between the localhost ports (§19.8).

### 19.2 Google Cloud services

Terraform (`infra/terraform/`) enables 16 APIs and provisions the following:

| Service | Use |
| --- | --- |
| Cloud Run | Deploys all four containers; min instances 0 on every service; public (`allUsers`) invoker on `margvia-commerce-api` and `margvia-web` only — the signal worker and agent runtime are IAM-gated |
| Vertex AI | Gemini 3.7 Flash inference (`gemini-3.7-flash`), agent-runtime only (`GOOGLE_GENAI_USE_VERTEXAI=1` is set on that container alone) |
| Firestore | Native-mode `(default)` database: the ~30 audit and state collections of §20 |
| Pub/Sub | Decouples raw commerce events and business signals, with trace context and business ids as message attributes (§19.3) |
| Cloud Tasks | Schedules verification callbacks and the merchant-instruction hops, with causal links in headers and payloads (§19.4) |
| Cloud Scheduler | `margvia-daily-review` (cron `0 9 * * *` UTC → `POST {commerce-api}/internal/reviews/daily-due`, 180 s attempt deadline, 1 retry) so the daily review always passes the §9.3 gate; `margvia-horizon-check` is opt-in (`horizon_check_enabled`, default off) and deliberately posts straight to the agent runtime |
| Cloud Trace | Technical distributed traces; the `gcp` telemetry mode exports through the Cloud Trace exporter directly |
| Cloud Logging | Collects the services' one-line JSON stdout logs (§28); no logging client library is used |
| Cloud Monitoring | Three alert policies — Cloud Run 5xx rate > 0.05/s over 5 min, commerce-api p95 latency > 2 000 ms over 10 min, Pub/Sub oldest unacked > 600 s — plus an opt-in billing budget (`enable_billing_budget`, default off; default $50/month with 50/90/100 % thresholds) |
| Telemetry (OTLP) API | Enabled and grant-ready; used only by the generic `otlp` telemetry mode (local collectors). The `gcp` mode does not route through it |
| Artifact Registry | Container image repository for the four images |
| Cloud Build | Builds the images (`gcloud builds submit`) |
| Secret Manager | `margvia-internal-token` (created out of band, referenced by data source) and the optional Telegram bot-token and chat-id secrets, mounted on the agent runtime only |

BigQuery is not required for the MVP. BigQuery Agent Analytics can be added later for offline analysis without changing the business audit model.

> **Pending (v3):** the Terraform stack is committed and `terraform validate` passes, but nothing has been applied to a GCP project yet. Applying it — the GCP day (`docs/gcp-connection.md`, `infra/deploy/deploy.md`) — is a hard prerequisite of the submission (§30) and of every "runs on GCP" claim in this document.

### 19.3 Pub/Sub topics

Three named topics plus a dead-letter topic. The names are configuration (`MARGVIA_TOPIC_*`), identical in both modes:

| Channel | Publisher | Consumer endpoint |
| --- | --- | --- |
| `commerce-events` | commerce-api (every domain mutation, including Tool Gateway effect events and goal-amendment events) | signal-worker `POST /internal/events/push` |
| `business-signals` | signal-worker (triggered signals, daily reviews, replan triggers) | agent-runtime `POST /internal/agent-runs/push` |
| `agent-run-events` | **reserved — no publisher exists**; the local bus maps it to no target and logs at DEBUG | pull subscription `agent-run-events-audit` (1-day retention) |
| `margvia-dead-letter` | Pub/Sub itself, after 5 failed delivery attempts on either push subscription | pull subscription `margvia-dead-letter-audit` (7-day retention, for triaging poison messages) |

Subscription contracts (Terraform, `infra/terraform/pubsub.tf`):

| Subscription | Kind | Ack deadline | Retry backoff | Dead-letter after |
| --- | --- | --- | --- | --- |
| `commerce-events-to-signal-worker` | push | 60 s | 10–300 s | 5 attempts |
| `business-signals-to-agent-runtime` | push | 300 s | 30–600 s | 5 attempts |
| `agent-run-events-audit` | pull | 30 s | — | — |
| `margvia-dead-letter-audit` | pull | 30 s | — | — |

Push authentication is an OIDC token minted as the `margvia-pubsub-push` service account with the target service URL as audience; the receiving services accept it through the internal-auth predicate (§21).

Rules that bind both modes:

- **Envelope parity.** The local bus builds the exact Pub/Sub push envelope — `{"message": {"data": <base64 compact JSON>, "attributes": {...}}, "subscription": "local"}` — and POSTs it over real HTTP with the `X-Margvia-Internal` header, so the consuming services cannot tell the modes apart. The local envelope carries no `messageId`, so the agent runtime's messageId-keyed delivery marker is inert locally; the trigger-derived `workflow_run_id` (§26) is the transport-independent second guard.
- **Timeout anchoring.** The local bus waits as long as Pub/Sub push does: its delivery timeout (300 s) is pinned to the agent runtime's Cloud Run request timeout (300 s) and the `business-signals` ack deadline (300 s), and a test parses both Terraform files and fails on drift. The local task queue uses a separate 120 s timeout with no Terraform anchor.
- **Ack contract.** Pub/Sub acknowledges only 2xx. Both push handlers therefore answer **204** (an ack) for a permanently undecodable envelope — any other status would redeliver a message that can never succeed — and the agent runtime answers **503** for a delivery whose claim is still `IN_PROGRESS`, so a duplicate is retried later instead of being acked away while the winning run might still die (§26 "At-least-once delivery discipline").
- **Publishing never blocks the business write.** Both bus adapters log and swallow publish failures; the event is already in the ledger, and ingestion idempotency (§12.4) lets a later replay republish it.

### 19.4 Cloud Tasks queues

Three queues (Terraform, `infra/terraform/tasks.tf`); the third name is provisioned but has no enqueuer:

| Queue | Enqueued by | Target | Max attempts | Backoff |
| --- | --- | --- | --- | --- |
| `verification-tasks` | agent-runtime (verification scheduling, window extensions, post-rollback reads) | agent-runtime `POST /internal/verifications/{verification_id}/run` | 5 | 10–300 s, 4 doublings |
| `merchant-instruction-tasks` | commerce-api (message compile; amendment reevaluation), agent-runtime (dispatch), signal-worker (resume after reevaluation) | agent-runtime `/internal/merchant-instructions/{id}/compile` and `/dispatch`; signal-worker `/internal/goals/amendments/{id}/reevaluate` | 5 | 10–300 s, 4 doublings |
| `retry-tasks` | **reserved — nothing enqueues on it**; "controlled retries" are the transports' own retry policies plus delivery leases (§26) | — | 3 | 30–600 s, 3 doublings |

All queues dispatch at most 10 tasks/s with 5 concurrent.

- **Time scale.** Both task-queue adapters divide every `delay_seconds` by `MARGVIA_TIME_SCALE` before scheduling (a scale ≤ 0 is clamped to immediate). This is the same single knob that governs Scenario Lab playback, so a verification window always lands at the correct *virtual* instant (§23 "The business clock").
- **Headers.** The Cloud Tasks adapter attaches an OIDC token (audience = target URL, service account from `MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL`) plus the caller's headers. The verification enqueue passes `X-Margvia-Internal` *and* `traceparent`; the merchant-instruction hops pass the internal token only. The local adapter merges the internal token itself, so local tasks are always authenticated.
- Every Cloud Tasks target is idempotent under redelivery: each hop is guarded by a delivery lease and, for verifications, by the per-attempt identity `verification:{id}:{attempt}` (§26).

### 19.5 Observability flow

```text
ADK spans (one per model call)  +  margvia.* business spans (deterministic stages and service boundaries)
        ↓
OpenTelemetry SDK — BatchSpanProcessor (otlp/gcp) or SimpleSpanProcessor (console);
every exporter wrapped in SafeSpanExporter: an export failure logs and returns FAILURE, never raises
        ↓  selected by MARGVIA_TELEMETRY ∈ {off, console, otlp, gcp}
gcp → Cloud Trace exporter (direct)   |   otlp → OTLP/gRPC collector   |   console → stdout

Business artifacts and compact run summaries
        ↓
Firestore audit ledger (assembled per incident into the 23-stage timeline, §24)
        ↓
Merchant Console / Scenario Lab
```

- **Business spans.** Deterministic code opens named spans with attributes under the `margvia.*` prefix (ids and scalars only; non-scalar attributes are dropped — §24.8). 35 span names exist at HEAD:
  - agent-runtime (13): `agent_run`, `goal.compile`, `context.load`, `llm.stage`, `simulation`, `policy.gate`, `plan.select`, `plan.execute`, `verification.schedule`, `verification.run`, `verification.metric`, `verification.post_rollback`, `rollback.execute`
  - commerce-api (18): `tool.execute`, `action.manual_rollback`, `goal.activate`, `goal_summary.build`, `dashboard.build`, `incident.trace`, `scenario.reset`, `scenario.entry`, `sandbox.inject`, `commerce.storefront_purchase`, `commerce.storefront_purchase.dispatch` (the background publish path), and the seven `commerce.ingest_*` spans (session, order, inventory_inbound, inventory_adjustment, cost_change, checkout, campaign_metrics)
  - signal-worker (4): `signal_worker.ingest`, `signal_worker.state_update`, `signal_worker.detectors`, `signal_worker.daily_review_gate`
- ADK's own spans go to the same global provider; the only ADK telemetry knob Margvia pins is `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS`, forced to follow `MARGVIA_FULL_CONTENT_CAPTURE` so prompt bodies stay out of spans (§24.8).
- No sampler is configured, so the SDK default (parent-based, always-on) applies: **full sampling**, as the demo requires.
- **Application-level metrics are out of scope for the MVP.** No service emits OTel metrics; Cloud Monitoring is fed by Cloud Run and Pub/Sub built-in metrics only. Token and cost figures live on the Firestore artifacts (§24.7), not on a metrics pipeline.
- Telemetry bootstrap is wrapped in try/except in all three services: a broken exporter can never block or alter a business decision (§7 principle 12).

### 19.6 Trace propagation

Trace context uses the W3C `traceparent` propagator for HTTP headers and Pub/Sub message attributes alike. What is propagated, as built:

- **Pub/Sub — propagated end to end.** Every publish injects `traceparent` into the message attributes alongside the business ids (`commerce-events`: `event_id`, `event_type`, `store_id`, `correlation_id`, `root_trigger_id`; `business-signals`: `trigger_type`, `event_type`, `store_id`, `correlation_id`, `root_trigger_id`, plus `goal_id`/`signal_id`/`incident_id`/`goal_version` when present). Both push handlers extract the context and attach it, so a reactive agent run *continues* the trace opened by the commerce mutation that started the causal chain.
- **Cloud Tasks — carried, then deliberately severed.** The verification task carries `traceparent` in its headers and the business ids in its payload (`verification_id`, `goal_id`, `incident_id`, `correlation_id`, `root_trigger_id`, `attempt`), but the callback attaches a fresh empty context before running: a deferred verification, a post-rollback read and a verifier-driven replan each begin a **new trace**, joined to the preceding one by the causal ids — never a week-long trace (§24.3).
- **HTTP — injected outbound, not extracted inbound.** The commerce-api → agent-runtime compile proxy and the agent-runtime → commerce-api execution/rollback calls inject `traceparent` for log correlation, but no service extracts trace context from inbound HTTP requests. Consequence: the `tool.execute` span in commerce-api and the compile run in agent-runtime start new root traces rather than continuing the caller's; the hops are joined by `correlation_id`, `root_trigger_id` and `workflow_run_id`, not by one trace id.
- **Ids on artifacts.** Model calls, agent runs, plans, actions and verifications persist `trace_id` (and, where meaningful, `span_id`), so the Console can deep-link any artifact into Cloud Trace. Raw events define a `trace_context` field in their envelope, but no producer populates it at HEAD.
- **Joins are by id.** Margvia uses no OTel span links; the causal envelope (`correlation_id`, `root_trigger_id`, `causation_ref`) is the join mechanism between bounded traces, and it is the mechanism the audit trail is built on (§24).

> **Pending (v3):** inbound HTTP hops must either gain W3C `traceparent` extraction (a FastAPI middleware or instrumentation in all three services), making cross-service tool execution one trace, or the runbook claim that agent-run and tool-execution spans "share one trace" must be corrected to the id-joined model above. Until extraction lands, the id-joined model is the specified behaviour.

### 19.7 Key architectural rule

```text
Gemini decides what should happen.
The Commerce API decides what is allowed to happen.
The merchant can redirect; the gate still decides.
The Tool Gateway performs and records what actually happened.
The Verifier determines whether it worked.
The Firestore audit ledger explains why and what changed.
Cloud Trace explains how the execution moved through services, agents, model calls and tools.
```

Two precisions on the second line. First, "decides what is allowed" is deterministic code in two layers: the nine-rule policy gate runs inside the agent runtime before any call leaves it (§16.3), and the Tool Gateway inside the Commerce API enforces the second line of defence on every call — typed parameters, the tool allowlist, idempotency replay, the resource version check and the goal-version staleness check (`STALE_GOAL_VERSION`, §17). A plan that somehow bypassed the gate would still be stopped at the gateway. Second, the merchant's directive (§34) changes what is *proposed* — it can start a run, prefer a tool, propose an amendment — but it travels the same simulation, gate and audit path as the agent's own plans and can never create a waiver.

Cloud Trace is not the source of truth for business audit because technical telemetry can have independent retention and sampling policies. Firestore persists the complete business decision chain for every MVP scenario.

### 19.8 Local mode and adapter selection

Everything in this document runs locally with no GCP credentials; the demo, the gate battery (`scripts/check.py`) and the evals all run in local mode, and the GCP switch is a pure configuration change. This subsection is the contract that makes that true.

**Ports and adapters.** One `Platform` object per service, built by `margvia_platform.factory.build_platform` from `Settings`:

| Port | Local adapter | GCP adapter | Selector |
| --- | --- | --- | --- |
| `DocumentStore` | `InMemoryDocumentStore` | `FirestoreDocumentStore` (honours `FIRESTORE_EMULATOR_HOST`, default project `margvia-local`) | `MARGVIA_STORE` = `memory` \| `firestore` |
| `EventBus` | `LocalEventBus` — builds the exact Pub/Sub push envelope, POSTs over real HTTP | `PubSubEventBus` | `MARGVIA_BUS` = `local` \| `pubsub` |
| `TaskQueue` | `LocalTaskQueue` — asyncio timers; delays ÷ `MARGVIA_TIME_SCALE` | `CloudTasksQueue` — `schedule_time = now + delay ÷ time_scale`, OIDC token | `MARGVIA_TASKS` = `local` \| `cloudtasks` |
| `Clock` | `SystemClock` (both modes) | — | — |

GCP adapters are imported lazily inside the selection branches, so **local mode never imports `google.cloud`** — a test enforces this. The model backend (`MARGVIA_MODEL_BACKEND`) and telemetry (`MARGVIA_TELEMETRY`) switch the same way (§15.3, §19.5), and `fake`/`vertex` never import `litellm`.

**Topology.** `scripts/dev_all.py` runs the three FastAPI apps in one process on `:8001` (commerce-api), `:8002` (signal-worker) and `:8003` (agent-runtime), sharing **one** in-memory platform — cross-service state behaves like a shared Firestore — while the bus and the task queue still deliver over HTTP between the localhost ports, exercising the real push envelopes and the real internal-auth checks. The web app (`pnpm --dir apps/web dev`) serves `:3000`. A freshly started store is empty; `POST /v1/scenarios/weekly_autopilot/reset` seeds it (§21, §23).

**Environment matrix.** `.env.example` is the committed reference; `Settings` (env prefix `MARGVIA_`, `.env` file) is the single reader. The switch set:

| Variable | Settings default | Local (`.env.example`) | GCP (Terraform) |
| --- | --- | --- | --- |
| `MARGVIA_MODE` | `local` | `local` | `gcp` |
| `MARGVIA_STORE` / `_BUS` / `_TASKS` | `memory` / `local` / `local` | same | `firestore` / `pubsub` / `cloudtasks` |
| `MARGVIA_MODEL_BACKEND` | `fake` | `fake` (dev alternative: `litellm`) | `vertex` |
| `MARGVIA_TELEMETRY` | `off` | `off` | `gcp` |
| `MARGVIA_TIME_SCALE` | `1.0` | `300.0` | `4000.0` |
| `MARGVIA_STORE_ID` | `demo_store` | same | same |
| `MARGVIA_COMMERCE_API_URL` / `_SIGNAL_WORKER_URL` / `_AGENT_RUNTIME_URL` | localhost `:8001`/`:8002`/`:8003` | same | Cloud Run URLs |
| `MARGVIA_INTERNAL_TOKEN` | `local-dev-token` | same | Secret Manager |
| `MARGVIA_TOPIC_*` (3), `MARGVIA_QUEUE_*` (3) | §19.3–§19.4 names | same | Terraform names |
| `MARGVIA_GOOGLE_CLOUD_PROJECT` / `_LOCATION` | unset / `us-central1` | unset | project / region |
| `MARGVIA_TASKS_SERVICE_ACCOUNT_EMAIL` | unset (local queue ignores it) | unset | agent-runtime SA |
| `MARGVIA_FULL_CONTENT_CAPTURE` | `false` (validator rejects `true` outside local mode) | unset | `false` (pinned) |
| `MARGVIA_SHOPIFY_*` (5 flags, §35) | off / unset | off | off |
| `MARGVIA_TELEGRAM_*` (3) + `MARGVIA_CONSOLE_URL` (§34) | off / unset / `http://localhost:3000` | off | agent-runtime only |
| `GOOGLE_GENAI_USE_VERTEXAI`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` | unset | unset | `1`, project, region (agent-runtime) |
| `OPENAI_API_KEY` | — | only for the `litellm` dev backend; read by LiteLLM itself, never by Margvia code | — |

Three `MARGVIA_*` variables are read from the process environment rather than `Settings`, all by commerce-api: `MARGVIA_PRODUCER_VERSION` (event producer version; the image tag on GCP), `MARGVIA_CORS_ORIGINS` (default `http://localhost:3000`) and `MARGVIA_SCENARIOS_DIR` (default the repo's `scenarios/`; `/app/scenarios` in the container).

**Time scale.** `MARGVIA_TIME_SCALE` is one knob with two effects: it divides every task-queue delay (both adapters) and, when > 1, overrides each scenario's declared playback pace. At the settings default `1.0` each scenario keeps its own declared pace (the seven single-detector scenarios declare 4000, `weekly_autopilot` 20000 — fake-backend speeds); the shipped local value 300 plays the seeded week in ~34 real minutes, sized so a real model's ~17 s calls fit inside a compressed verification window. Full semantics: §23 "The business clock".

---

## 20. Firestore data model

All collections are scoped by `store_id`, even though the MVP has one store.

**The document envelope.** Every write stamps `_version` (an integer starting at 1, incremented on every write) and `_updated_at` (ISO-8601 UTC). A write may pass `expected_version`; a mismatch raises `VersionConflictError` and nothing is written. A missing document has version 0, so `expected_version=0` is a create-only write — the primitive delivery leases are built on. The query port supports eight filter operators (`==`, `!=`, `<`, `<=`, `>`, `>=`, `in`, `array_contains`) plus `order_by`/`descending`/`limit`, with Firestore semantics on both adapters: a document missing the filtered or ordered field never matches.

**Collections.** 30 collections are read or written by non-test code. The v2 list named 21; `pricing_catalog` is not among the 30 — the pricing catalog ships as a versioned JSON package resource (`packages/pricing_catalog`, §24.7) and only its version id string is persisted, on each model call. The collection name stays reserved.

| Collection | Written by | Purpose |
| --- | --- | --- |
| `stores` | commerce-api | Store document: storefront layout, checkout message, approved templates, simulation config |
| `products` | commerce-api | Catalog: price, cost, discount, category (Shopify sync writes here in real-store mode) |
| `inventory` | commerce-api | Per-SKU stock: `on_hand`, `reserved`, `safety_stock`, inbound lots (projected to business-time availability) |
| `orders` | commerce-api | Orders (simulated, storefront purchases, or Shopify-mirrored) |
| `sessions` | commerce-api | Sessions for rolling conversion windows |
| `checkouts` | commerce-api | Checkout attempts, completions and abandon reasons |
| `campaigns` | commerce-api | Campaigns: budget, spend, recipients/sends/opens/clicks metrics |
| `bundles` | commerce-api | Bundles created and reshaped by the gateway |
| `goals` | commerce-api (lifecycle, amendments); signal-worker (frozen `baseline_weekly_revenue` at activation) | The versioned `GoalContract` and its status |
| `business_snapshots` | signal-worker | Deterministic business snapshots per state update (§13.5) |
| `events` | commerce-api (ingestion and the Tool Gateway) | The immutable raw-event ledger, causal envelope included (§12) |
| `detector_runs` | signal-worker | Every detector evaluation, suppressed ones included (§13.3) |
| `signals` | signal-worker | Emitted business signals (schema v2, `goal_relevance`) |
| `incidents` | signal-worker (creation); agent-runtime (status transitions, notifications); commerce-api (merchant interventions) | The incident state machine, locks, replan count, human interventions (§18) |
| `plans` | agent-runtime | Every candidate plan with simulation, policy verdict, audit flags, rank and status (§16) |
| `actions` | commerce-api (Tool Gateway) | The action ledger: before/after state, rollback payload, trace refs (§17–§18) |
| `verifications` | agent-runtime | Scheduled and evaluated verifications, incl. `kind: post_rollback` reads (§9.5) |
| `agent_runs` | agent-runtime | `AgentRunSummary` per bounded run, `context_projection` included (§24.6) |
| `model_calls` | agent-runtime | `ModelCallSummary` per model call: usage, cost, status (§24.5) |
| `scenario_runs` | commerce-api | Scenario Lab run bookkeeping: status, `virtual_start`, `virtual_now`, `next_virtual_at`, `virtual_end_at`, `clock_anchor_at`, `total_virtual_days` — the business clock's input (§23) |
| `goal_summaries` | commerce-api | The materialised end-of-horizon summary (§9.6) |
| `goal_amendments` | commerce-api | Proposed contract amendments awaiting confirm/decline (§10.4, §34) |
| `goal_revisions` | commerce-api | Immutable before/after contract revisions N → N+1 (§10.4) |
| `merchant_instructions` | commerce-api (submission); agent-runtime (compile/dispatch updates) | The merchant's messages and their compiled directives (§34) |
| `merchant_instruction_keys` | commerce-api | Idempotency markers for message submission: a replayed key with the same payload hash returns the existing instruction |
| `intervention_requests` | agent-runtime (opened); commerce-api (disposition) | The agent's requests for merchant review, with allowed directives and channel delivery outcome (§34) |
| `agent_run_deliveries` | agent-runtime | Delivery-lease claims for agent-run and verification deliveries (§26) |
| `signal_worker_deliveries` | signal-worker | Delivery-lease claims for goal-amendment reevaluations (§26) |
| `shopify_links` | commerce-api (flag-gated) | Shopify product/variant ↔ local catalog links (§35) |
| `shopify_order_states` | commerce-api (flag-gated) | Per-order financial-state tracking so only paid orders become revenue (§35) |

### Required indexes

Single-field indexes are automatic. Composite indexes are required for every equality-filter + `order_by` query the services issue; **`infra/terraform/firestore.tf` is the normative list — 24 composites at HEAD**. They comprise the nine v2-era shapes (open incidents by `store_id + status + priority`; signals by `store_id + type + detected_at`; actions by `incident_id + created_at`; events by `store_id + event_type + occurred_at`; sessions and orders by `store_id + occurred_at`; detector runs by `store_id + detector_name + evaluated_at`; model calls by `workflow_run_id + started_at`; agent runs by `goal_id + started_at`) plus fifteen for shipped query shapes: the incident list (with and without status filter, by `opened_at`), the latest active goal (`store_id + status + _updated_at`), stable storefront ordering (`products`/`bundles` by id), the cost roll-up and incident trace (`model_calls` by `goal_id`/`incident_id` + `started_at`; `agent_runs`/`actions` by `incident_id + started_at`), the intervention thread and amendment history (`merchant_instructions` by `store_id + incident_id + created_at`; `goal_amendments` by `store_id + goal_id + created_at`), the latest scenario run per scenario and per store (`scenario_runs` by `scenario_id`/`store_id` + `virtual_start`), and the goal summary's closing snapshot and event count (`business_snapshots` by `store_id + as_of`; `events` by `store_id + occurred_at`).

The rule is normative: **every equality + `order_by` query a service issues must map to a declared composite** — the in-memory store serves any query, so only Firestore reveals a missing index, as a runtime `FailedPrecondition`. `tests/test_registry_sync.py` guards the three summary/clock shapes today. The causal feed deliberately uses single-equality queries and aggregates in memory precisely to need no composite (§23).

> **Pending (v3):** two shipped queries have no composite and would fail on Firestore: `GET /v1/detector-runs` (`detector_runs` by `store_id` ordered by `evaluated_at` descending — the existing three-field composite cannot serve it without a `detector_name` equality) and the sandbox catalog's active-campaign listing (`campaigns` by `store_id + status` ordered by `campaign_id`). Both composites must be added to `firestore.tf`, and the registry-sync test must enumerate every equality + `order_by` query the services issue so the next gap fails a test instead of a demo.

### Concurrency

- **Aggregate updates use transactions.** The signal worker's state update runs inside one transaction, with bus publishes deferred until commit. The Firestore rule is binding on all transactional code: **all reads before any write** — Firestore rejects a read issued after a write inside a transaction. Both adapters honour it: the Firestore adapter keeps a local write buffer so a transaction's reads observe its own writes without re-reading, and the in-memory adapter serialises transactions behind a global lock with buffered writes, so code that passes locally also passes on Firestore.
- **Entity writes use optimistic version checks.** `expected_version` on `put`/`patch`; `VersionConflictError` on mismatch (see the document envelope above).
- **Delivery leases** turn the create-only write (`expected_version=0`) into a one-winner claim per delivery identity: the first delivery of an at-least-once message creates a claim document (`agent_run_deliveries` / `signal_worker_deliveries`), a concurrent duplicate meets the live `IN_PROGRESS` claim and is answered 503 (come back later), a late duplicate reads the `COMPLETED` claim and echoes the persisted result, and a `FAILED` or expired claim (lease 900 s — deliberately longer than the 300 s Cloud Run request timeout) may be reclaimed. The mutual exclusion is the store's optimistic concurrency itself, so the guarantee is identical on the in-memory store and on Firestore. Full discipline: §26 "At-least-once delivery discipline".
- **Incident resource locks** prevent conflicting actions on the same product or campaign: an open incident at or above the lock-priority threshold locks its entities, and the policy gate rejects any other plan that touches them (`RESOURCE_LOCKED`). The lock lifecycle is specified in §18.

---

## 21. API surface

The complete served surface at HEAD is **66 method/path pairs**: 55 on commerce-api (`:8001`), 4 on signal-worker (`:8002`), 7 on agent-runtime (`:8003`). Status codes named here are part of the contract. Routes marked *flag-gated* exist only when the named flag is set and their absence changes nothing else (§7).

> **Pending (v3):** no OpenAPI document is committed. One dump per service (`app.openapi()`) must be committed so the repository proves the surface below, or the reproducibility claim in §26 that references a committed schema must be dropped.

### Merchant-facing

| Method | Path | Contract |
| --- | --- | --- |
| POST | `/v1/goals/compile` | Guided intake body (`source_text` ≤ 2 000 chars, `guided`, `messages` ≤ 20, `draft`, `edited_fields` ≤ 16); proxied to agent-runtime `/internal/compile` (60 s read timeout); passes the compiler's status through; 502 `AGENT_RUNTIME_UNAVAILABLE`, 503 `AGENT_RUNTIME_AUTH_UNAVAILABLE` |
| POST | `/v1/goals` | 201; 422 with the §10.3 rejection codes; 409 on state conflicts |
| POST | `/v1/goals/{goal_id}/activate` · `/pause` · `/resume` · `/cancel` | 200; 404 unknown goal, 422 validation failure (as a list of coded errors), 409 illegal state |
| GET | `/v1/goals/current` | 200; 404 when no active goal |
| GET | `/v1/goals/{goal_id}/costs` | The §24.7 cost roll-up, `by_stage` partition included; 404 unknown goal |
| GET | `/v1/goals/{goal_id}/summary` | The §9.6 end-of-horizon summary, computed on demand and persisted to `goal_summaries`; `partial: true` with `day_index`/`total_days` until business time reaches the horizon end; 404 unknown goal |
| GET | `/v1/dashboard` | Includes `business_clock` (with its `until` cap) and `next_daily_review` on business time (§22.2, §23) |
| GET | `/v1/dashboard/sales` | `?days=7\|30` or `?start_date&end_date`; business-date sales series |
| GET | `/v1/operating-summary` | See the projection contract below |
| GET | `/v1/decisions` | `?limit` ≤ 100, default 25 |
| GET | `/v1/decisions/{decision_id}` | Adds `technical_evidence` to the story |
| GET | `/v1/incidents` | `?status` filter; `?limit` ≤ 500, default 100 |
| GET | `/v1/incidents/{incident_id}` | 404 unknown |
| GET | `/v1/incidents/{incident_id}/trace` | The 23-stage technical timeline (§24.9); the source of truth behind every projection |
| GET | `/v1/detector-runs` | `?limit` ≤ 500, default 200, newest first — the Lab's live vigilance feed |
| GET | `/v1/actions/{action_id}` | 404 unknown |
| POST | `/v1/actions/{action_id}/rollback` | Manual rollback; records a `human_interventions[]` entry on the incident and counts in the goal summary (§34) |

The `operating-summary` and `decisions` endpoints are deterministic merchant presentation projections over the same persisted artifacts returned by the incident APIs. For the MVP, `decision_id` is the underlying `incident_id`. `GET /v1/incidents/{incident_id}/trace` remains the technical source of truth; the projection never creates a second decision record or invokes a model. The decision list is a bounded, lightweight narrative projection; the selected decision detail adds the complete technical evidence on demand. Overview and Decisions share a short-lived, store-scoped projection snapshot (3 s TTL; unresolved incidents always included ahead of the limit), with artifact reads batched by collection and the entity catalog loaded once per snapshot.

### Merchant intervention and goal amendments

The workflow these routes serve is specified in §34; the amendment schema in §10.4.

| Method | Path | Contract |
| --- | --- | --- |
| POST | `/v1/incidents/{incident_id}/messages` | **202** with the persisted `merchant_instruction`; idempotent per client key (a replay with the same payload hash returns the existing instruction); 404 unknown incident; 409 with a coded detail (e.g. `INCIDENT_BUSY`, `GOAL_NOT_ACTIVE`, stale `expected_incident_version`); 503 `QUEUE_FAILED` with the instruction id when the compile task cannot be enqueued (the instruction is persisted and recoverable) |
| GET | `/v1/incidents/{incident_id}/thread` | The incident's message thread (instructions, compilations, dispatch outcomes, intervention request); 404 unknown incident |
| POST | `/v1/goals/{goal_id}/amendments/{amendment_id}/confirm` | Confirms a proposed amendment → revision N+1, `goal.amended` event, reevaluation task; 404 unknown, 409 with a coded conflict (already resolved, stale version) |
| POST | `/v1/goals/{goal_id}/amendments/{amendment_id}/decline` | Declines; 404/409 as above |

### Commerce events

Public write routes that create raw events (§12), plus the storefront reads. In real-store mode (§35) the routes marked ▲ answer **409 `SHOPIFY_AUTHORITATIVE_MODE`** because Shopify owns commerce and inventory facts; the unmarked event routes stay open.

| Method | Path | |
| --- | --- | --- |
| POST | `/v1/orders` | ▲ |
| POST | `/v1/inventory/adjustments` | ▲ |
| POST | `/v1/inventory/inbound` | ▲ |
| POST | `/v1/products/{product_id}/cost` | |
| POST | `/v1/sessions` | |
| POST | `/v1/checkouts` | |
| POST | `/v1/campaigns/{campaign_id}/metrics` | |
| GET | `/v1/storefront` | |
| POST | `/v1/storefront/purchases` | (disabled, not 409-guarded, in real-store mode — see below) |

`GET /v1/storefront` returns products, bundles, layout, business-time `as_of`, exact `inventory_by_sku` availability (`available` plus `in_stock`/`out_of_stock`) and `purchases_enabled` (false when Shopify is authoritative). Simulated mode credits inbound lots whose ETA has arrived without materialising them into `on_hand`; Shopify mode exposes only the authoritative synchronised `on_hand − reserved` (§11, §35).

`POST /v1/storefront/purchases` accepts only `{purchase_id: UUID, product_id, quantity}` with quantity 1–5. The server resolves active product, price, cost and stock; creation answers 201, exact replay 200, and product, stock, idempotency or capability failures use stable 404/409 codes (`PURCHASES_DISABLED` when Shopify is authoritative). The order, the inventory decrement and the root event commit atomically; the event publishes to the bus after the shopper's response is prepared, and a retried request with an unprocessed event republishes it — the signal worker's processed-event marker prevents duplicate downstream work (§12.4). The response confirms the order and remaining stock only; it never claims that a detector, incident or agent run occurred.

### Scenario Lab

The Lab and sandbox engine behind these routes is specified in §23. `reset` is the **seed entry point**: a fresh deployment is empty until a reset loads the committed 60-day history, shifted to the runtime clock. In real-store mode, `reset`/`run`/`step`/`continue` and sandbox injection answer 409 `SHOPIFY_AUTHORITATIVE_MODE`; `pause` and the reads stay available.

| Method | Path | Contract |
| --- | --- | --- |
| GET | `/v1/scenarios` | The 8 committed scenarios with declared pace and "success looks like" |
| POST | `/v1/scenarios/{scenario_id}/reset` | Wipes and reseeds the store (goal included); 404 unknown scenario |
| POST | `/v1/scenarios/{scenario_id}/run` · `/step` | 409 unless a goal is active or `?allow_without_goal=true` is passed explicitly — the 409 detail is the literal no-goal sentence of §23 (no machine-readable code) |
| POST | `/v1/scenarios/{scenario_id}/pause` | Freezes the business clock |
| POST | `/v1/scenarios/{scenario_id}/continue` | Resumes the clock past a completed timeline → run status `extended` (§23) |
| GET | `/v1/scenarios/runs/{run_id}` | Run document with the live clock block; 404 unknown |
| GET | `/v1/scenarios/runs/{run_id}/events` | The playback log: timeline events plus every supported live commerce event inside the run's business-time interval, store-scoped and deduplicated |
| GET | `/v1/scenarios/runs/{run_id}/causal-feed` | The operations journal: detector runs grouped into causal cycles by `correlation_id`, material cycles told end to end, quiet days collapsed to one vigilance aggregate (§23) |
| GET | `/v1/sandbox/perturbations` | The palette catalog: 5 recipes, server-composed targets, intensities |
| POST | `/v1/sandbox/perturbations/{recipe_id}` | Synthesises the recipe's raw events through the ordinary ingestion path; **409 unless the latest scenario run is `running` or `extended`**; ≤ 200 events per injection (§23) |

### Real-store mode routes (flag-gated)

Present only when `MARGVIA_SHOPIFY_ENABLED=true` (§35):

| Method | Path | Contract |
| --- | --- | --- |
| POST | `/v1/shopify/webhooks` | Authenticated by Shopify's HMAC-SHA256 over the raw request body (never the internal token), then restricted to the configured shop domain and single inventory location; verified webhooks bypass the public-route authority guard |
| POST | `/internal/shopify/sync-catalog` | Ordinary internal route; pulls the dev store's catalog into Margvia's own catalog documents and records the `shopify_links` the outbound writer resolves identity through (§35.6, §35.12); 503 when the Admin client is absent |

### Internal

Internal routes are service-to-service. All of them require the internal-auth predicate below; none is reachable from the Console.

**commerce-api** — the Tool Gateway surface, called by the agent runtime:

| Method | Path | Contract |
| --- | --- | --- |
| POST | `/internal/actions/rollback` | Compensating rollback of a ledgered action; declared **before** `{tool_name}` so `rollback` is never captured as a tool name (route order is part of the contract) |
| POST | `/internal/actions/{tool_name}` | One typed tool call; 400 when the path tool and body tool differ; idempotency replay answers with the original result (§17) |
| POST | `/internal/plans/execute` | Whole-plan execution: 404 `GOAL_NOT_FOUND`; **409 `STALE_GOAL_VERSION`** when the plan's or the context's goal version trails the stored contract (the amendment preflight, §10.4); 422 on plan schema violation |
| POST | `/internal/reviews/daily-due` | Cloud Scheduler's entry point (§9.3): emits `goal.daily_review_due` on business time through the same helper the Lab's `advance_day` uses, so the daily-review gate always decides; with no active goal answers 200 `{status: "skipped", reason: "no_active_goal"}` — a documented no-op |
| POST | `/internal/goals/{goal_id}/amendments` | The agent runtime proposes an amendment on the merchant's behalf (§34); 404/409 coded |
| POST | `/internal/history/import` | Records **stated** history — `orders`, `sessions` and `checkouts` supplied in the body (unknown fields rejected) — the way the seed loader records history: the document, its event and the causal envelope are written to the immutable log and nothing is published on the bus (§12.4, §35.15). Answers `{status: "ok", counts: {orders, sessions, checkouts, already_imported}}`; the count semantics are specified in §35.15. Available in both modes; stating the past is not a simulated write |
| POST | `/internal/history/import-shopify-orders` | Reads the connected store's own paid orders from the Admin API, cursor-paginated over `?days=N` (default 60), and records them without moving inventory or publishing. Answers `{status: "ok", counts: {orders, already_imported, skipped_unpaid, skipped_unlinked, skipped_malformed, line_items}}`; the count semantics and the page-failure rule are specified in §35.15. 409 when real-store mode is off, 503 when no Admin client is attached |
| POST | `/internal/history/bootstrap-configuration` | Loads Margvia's own configuration only, from the app's seed directory (`ScenarioEngine.load_seed(configuration_only=True)`): segments, detector thresholds, simulation constants, and the storefront's threshold and checkout copy with its product references blank (`featured_ids`, `featured_product_id`, `product_order`); products, inventory, the demo campaigns and the commerce history are not loaded. Answers `{status: "ok", counts: {segments}}`. Available in both modes |

**signal-worker:**

| Method | Path | Contract |
| --- | --- | --- |
| POST | `/internal/events/push` | The Pub/Sub push consumer for `commerce-events`. 204 for a permanently undecodable envelope (an ack — see §19.3); extracts trace context from the attributes; replays are absorbed by the processed-event marker (§12.4). v2 named this route `/internal/signals/process`; that path was never served — this is its as-built name |
| POST | `/internal/goals/amendments/{amendment_id}/reevaluate` | Cloud Tasks callback: re-runs signal evaluation under the amended contract; delivery-lease-guarded (§26) |

**agent-runtime:**

| Method | Path | Contract |
| --- | --- | --- |
| POST | `/internal/agent-runs/push` | The Pub/Sub push consumer for `business-signals`. 204 for an undecodable envelope; a duplicate delivery whose claim is `COMPLETED` is echoed with `duplicate: true`, one still `IN_PROGRESS` answers **503** so Pub/Sub retries instead of acking away the only surviving copy of the trigger (§26) |
| POST | `/internal/agent-runs` | Direct trigger: a full trigger payload, or `{trigger_type, ref_id}` to resolve; used by the Lab, the opt-in horizon check and operators |
| POST | `/internal/compile` | The Objective Compiler run behind `POST /v1/goals/compile` |
| POST | `/internal/merchant-instructions/{id}/compile` · `/dispatch` | The two Cloud Tasks hops of the intervention chain (§34); lease-guarded |
| POST | `/internal/verifications/{verification_id}/run` | The deferred verification callback (§9.5); per-attempt idempotent, lease-guarded, starts a new trace (§19.6) |

### Health

`GET /healthz` on all three services (the signal worker also accepts POST); commerce-api's response includes `mode`. Health routes are unauthenticated.

### Internal authentication

The decision is defined once — `margvia_platform.security.internal_request_allowed` — and each service wraps it in its own enforcement (commerce-api: router dependency, 401; signal-worker: inline check, 401; agent-runtime: `/internal` path middleware, 401):

- A request whose `X-Margvia-Internal` header equals the configured `MARGVIA_INTERNAL_TOKEN` is allowed, in both modes. Locally the default token is `local-dev-token`; on GCP the token lives in Secret Manager.
- In `gcp` mode a request whose `Authorization` header starts with `Bearer ` is *also* allowed, because Pub/Sub push and Cloud Tasks cannot attach custom headers: their OIDC identity is expected to have been validated upstream by Cloud Run ingress + IAM. The application does not verify the bearer token itself. An eleven-row truth table test pins the predicate.

Outbound identity: in `gcp` mode commerce-api mints a Google ID token per target audience (cached, refreshed with 300 s slack) for its calls to the agent runtime — failure surfaces as 503 `AGENT_RUNTIME_AUTH_UNAVAILABLE` on `/v1/goals/compile`; the agent runtime's calls to commerce-api send the shared internal token plus `traceparent`.

The bearer branch is only sound on IAM-gated services. The signal worker and the agent runtime have no public invoker binding, so an unauthenticated bearer never reaches them. commerce-api, however, is deployed with public ingress (the storefront and Console call it directly), so on GCP Cloud Run validates nothing for it.

> **Pending (v3):** before the GCP day, commerce-api's `/internal/*` surface must stop honouring the unverified bearer branch — either the predicate becomes per-service (exact token only on publicly invokable services) or commerce-api is split/IAM-gated; as deployed today, `MARGVIA_MODE=gcp` would let an unauthenticated caller reach `POST /internal/actions/{tool_name}` and its siblings on the public URL. Additionally, the public write routes (`/v1/orders`, ingestion, scenario and sandbox controls, goal lifecycle) must require an operator token on the deployed demo, since the submission environment is world-reachable during the judging window. Both requirements are restated as security NFRs in §26.

CORS: commerce-api allows the origins in `MARGVIA_CORS_ORIGINS` (default `http://localhost:3000`; the deployed web URL on GCP).

## 22. Merchant Console requirements

The Console is the principal's oversight surface (§2): it is where the merchant sets the goal, reads what
Margvia perceived, what it decided, what it changed and what the change yielded — and where the merchant can
steer, amend, roll back or stop (§34). It is a merchant operating surface, not an internal pipeline viewer.
Every default view answers the business questions in this order:

```text
What happened?
→ Why does it matter for this goal?
→ What did Margvia decide?
→ What changed in the business?
→ Did it work?
```

Internal identifiers, detector names, signal enums, tool names, raw field names, model telemetry and PRD
references must not appear in the default merchant layer. They remain available in a collapsed
`Technical details` disclosure — a native `<details>` element, so opening it requires one explicit
interaction and never changes the story above it. The rule is enforced, not aspirational: a web unit test
(`merchant-copy.test.tsx`) renders the Overview, Goal, Decisions and Lab home surfaces and asserts an
explicit forbidden-vocabulary list (`workflow_run`, tool names, signal types, `PRD \d`, and the
`inc_`/`sig_`/`det_`/`run_`/`act_` id prefixes) never appears until the disclosure is opened; API failures
are likewise asserted to hide `HTTP <status>` and internal reason strings behind the disclosure. Exactly two
surfaces are sanctioned exceptions: the shopper product page shows the raw `SKU` and category (catalog
vocabulary a shopper expects), and the action ledger page (§22.6) is identifier-dense by design — it is the
audit record, not a story.

The web application serves three surfaces from one Next.js app (§19.1):

| Route | Surface |
| --- | --- |
| `/` and `/product/{id}` | Storefront (§22.5) |
| `/console` | Overview dashboard (§22.2) |
| `/console/goal` | Goal page (§22.1) |
| `/console/decisions` and `/console/decisions/{id}` | Decisions workspace (§22.3) |
| `/console/actions/{id}` | Action ledger page (§22.6) |
| `/console/incidents` and `/console/incidents/{id}` | Legacy routes; permanent redirect to Decisions |
| `/lab` and `/lab/runs/{id}` | Scenario Lab (§23) |

### 22.1 Goal page

Must show:

- `Describe the outcome you want` as the primary intake.
- A guided clarification conversation for objective, horizon and guardrails. The compile request carries
  `{source_text, guided: true, messages, draft?, edited_fields?}` (≤ 20 messages, ≤ 16 edited fields,
  2,000-character source); the response carries `status ∈ {clarifying, ready, unsupported}`, the confirmed
  fields, a `question` whose options mark one as recommended, and the running draft. Options render as
  buttons; the intake badge counts `N / 3 decisions`; an unsupported objective replaces the source text with
  the compiler's explanation.
- `What Margvia understood` as a business-readable outcome.
- `Boundaries Margvia must respect` in money, percentage and risk language.
- `What Margvia may change` using merchant verbs rather than tool identifiers — the 13 catalog entries
  (12 grantable tools plus the system-only rollback, §17) each have a fixed merchant verb.
- `Review goal` before persistence, then a two-step activation: `Save goal for activation` creates the
  draft, and `Activate Margvia` arms an explicit confirmation ("Margvia will begin operating toward this
  outcome within the boundaries shown above. No business change happens before this confirmation." →
  `Confirm and activate`).
- The end-of-horizon **goal summary strip** (§9.6) above the current goal card whenever a goal exists. It
  polls `GET /v1/goals/{id}/summary` every 5 seconds until `partial` is false and renders the fixed
  headline `Partial (day k of n) · N decisions · 0 approvals required · X% gross margin · $Y model cost`
  (after the horizon, the day span replaces the partial marker). Every figure is read from the summary
  document; a missing value reads as a dash, never as a number, and "hours saved" is never claimed because
  it is not measured.
- Active and paused goal status with `Pause Margvia`, `Resume Margvia` and `End goal` controls (end is
  available for active, paused and draft goals).
- Exact contract fields, action identifiers and model usage only inside `Technical details`: goal id,
  objective, baseline, autonomy mode, allowed action identifiers, an exact-contract editor ("Edit the exact
  contract values and action identifiers if your operating policy requires a technical override."), and
  Model usage (calls, agent runs, tokens, estimated cost, plus "N of those calls could not be priced" when
  `unpriced_call_count > 0` — §24.7).

The API sequence remains compile → guided clarification → create draft → explicit activation. Presentation
changes must never bypass validation or activate implicitly.

`GET /v1/goals/current` returns the active goal, else the newest paused goal; after `End goal` the card
disappears and the intake composer returns. The summary strip is the surface that closes the story of a
finished week.

> **Pending (v3):** once §9.7's `completed` write exists, the Goal page presents the completed goal with its
> summary for the merchant to read, instead of returning directly to the intake — today terminal goals are
> never displayed.

### 22.2 Dashboard

The page renders, in order:

0. The **business-clock strip** (§23 "The business clock") whenever business time diverges from real time —
   the strip is hidden in `real` mode. It shows the business instant, `Day N of M` (or "— simulated week
   complete." / "— the week is over, time keeps running."), the speed as `N× real time`, and carries the
   run controls `Pause`, `Resume`, `Continue the week` and `End simulation` so the merchant can steer the
   simulation without leaving the Console. `End simulation` opens an alert dialog — "This ends the
   simulation: business data returns to today and everything the simulation produced is erased — including
   your active goal." → `Yes, end simulation` — and performs the §23 reset.
1. The dynamic operating sentence returned by `GET /v1/operating-summary`, followed by the active goal and
   one-sentence operating brief. When the Scenario Lab is generating activity with no active goal, an alert
   replaces the goal brief: "The Scenario Lab is generating business activity, but Margvia cannot make
   changes until you activate a goal."
2. Three goal metrics: **Revenue vs no-action baseline**, **Projected gross margin** and **Remaining
   marketing budget**. `revenue_lift = current_forecast − baseline_weekly_revenue`, where the baseline is
   the no-action projection frozen on the goal document when `goal.activated` was ingested (§9.2) and never
   overwritten. This is a projection-versus-frozen-projection comparison, not a causal claim: part of the
   movement may not have been caused by the agent, and Margvia does not present the lift as attributed
   revenue (§6). What each executed change did is measured per action by its verification (§9.5).
3. `What Margvia is handling` — up to three in-flight stories, each linked to its Decisions story — and a
   separate `Waiting on your review` block for stories in the needs-review bucket (§22.3).
4. `Goal health`, availability and next review. `goal_health` has exactly three values: `no_goal`,
   `on_track` and `at_risk`; the health is `at_risk` whenever any needs-review story exists or any story
   reads `Adjusting strategy` or `Change reversed`. The badge reads "Week complete" once the business clock
   is completed or extended and past the horizon's end. Goal health also carries the **daily pulse**: a
   compact line with the most recent daily review's business-time instant and its outcome in merchant
   wording, paired client-side from the persisted `daily_review_gate` detector runs
   (`GET /v1/detector-runs`, §9.3). The wording table is shared with the Lab and has five outcomes:
   `TRIGGERED` → "Margvia took a closer look"; `SUPPRESSED` → "on track, no changes needed", "skipped
   because no goal was active" or "the goal week was already complete" (by the gate's persisted reason); no
   gate run yet → "Margvia is checking in". Before the first review the line is simply absent.
5. Sales by category: periods 7 days, 30 days, or a custom range of at most 366 days, served by
   `GET /v1/dashboard/sales` — UTC day buckets in integer cents, cancelled orders excluded, anchored to the
   business snapshot's `as_of`, categories in the preferred order hair, skin, body (route contract in §21).

`GET /v1/dashboard` carries a `business_clock` object — the virtual clock of §23 — and `next_daily_review`
is computed on business time; with no scenario run, business time equals real time. The payload also carries
`model_call_count`, `estimated_model_cost_usd` and `state_version`, which the page does **not** render:
model calls, estimated model cost, state version, incident IDs and signal names are not dashboard content.
Dashboard hooks poll at a 2-second live-refresh interval.

The operating sentence is composed from the active goal and ranked current decisions; it must work for zero,
one or several situations. It must also be truthful about lifecycle: only situations still in flight count as
being handled; terminal situations are never presented as active work — needs-review situations are surfaced
as needing the merchant, and closed situations as done. Once business time passes the goal horizon's end, the
sentence switches to week-complete wording ("Your goal week is complete." plus what still needs the merchant,
what is still open, or "No business situation required action during the week."). Product and campaign names
keep their capitalization, and headlines joined into the sentence must stay grammatical.

The server's story buckets (§22.3) are canonical for both the sentence and the dashboard blocks; the web's
mirrored sets must equal them exactly.

> **Pending (v3):** the web's needs-review set must include `Waiting on your review` exactly as the server's
> does (guarded like the other registries by `tests/test_registry_sync.py`); today the web omits it, so a
> story awaiting a goal-amendment confirmation appears in neither dashboard block while the operating
> sentence above them counts it as needing review.

### 22.3 Decisions

`/console/decisions` is the canonical merchant workspace. Its left rail allows several simultaneous decisions
to be scanned and selected: one button per story with its status chip, headline and first supporting metric,
under the header "Autonomous activity · N active and recent". The layout is three columns — rail, story, and
a sticky goal-context panel ("Why this belongs here" plus the supporting metrics).

**Status vocabulary.** The vocabulary the merchant reads is part of the product contract: it translates the
incident lifecycle (§18) into plain language, and a missing or wrong entry is a lie told to the merchant, not
a cosmetic gap. The canonical table has **13 keys — the 12 incident statuses plus one synthetic key** — and
is mirrored verbatim by the web (the mirror is a registry guarded by `tests/test_registry_sync.py`):

| Incident status | Merchant label | Inbox rank | Bucket |
| --- | --- | --- | --- |
| `OPEN` | Evaluating options | 6 | in flight |
| `PLANNING` | Evaluating options | 6 | in flight |
| `EXECUTING` | Taking action | 4 | in flight |
| `MONITORING` | Measuring results | 5 | in flight |
| `REPLANNING` | Adjusting strategy | 1 | in flight |
| `ROLLING_BACK` | Change reversed | 0 | closed |
| `ROLLED_BACK` | Change reversed | 0 | closed |
| `RESOLVED` | Resolved | 9 | closed |
| `POLICY_BLOCKED` | Blocked — needs your review | 2 | needs review |
| `NO_ACTION` | Reviewed — no action worth taking | 8 | closed |
| `FAILED` | Attempt failed — needs you | 3 | needs review |
| `CLOSED_BY_MERCHANT` | Closed by you | 10 | closed |
| `AWAITING_MERCHANT` (synthetic) | Waiting on your review | 2 | needs review |

- `AWAITING_MERCHANT` is not an incident status: the projection applies it whenever the incident has an
  intervention request that is `OPEN` or `PENDING_CONFIRMATION` (§34) — the agent has stopped and the next
  move is the merchant's, whatever the underlying status is.
- An unknown status renders the fallback label `Watching` (rank 7). The fallback exists so the page never
  crashes on a vocabulary drift, but `Watching` is false for any terminal state — which is why the fan-out
  checklist treats a missing entry as a defect, never as an acceptable default.
- The inbox orders stories by the rank column (most urgent first: reversals, then replans, then everything
  the merchant must unblock), ties broken on `opened_at`.
- The three buckets drive the operating sentence, the dashboard blocks and goal health. A deliberate
  `NO_ACTION` closes with the others: the agent evaluated permitted options and judged none worth taking, so
  nothing is stuck and nothing is the merchant's to unblock — counting it as needing review would flip goal
  health to `at_risk` on a judgement call and re-file a healthy outcome under an alarm.

**The selected story** shows:

- Merchant status and business headline. Terminal states are labeled honestly — a blocked or failed
  situation must never present as still being watched or handled.
- Goal relationship and supporting metrics.
- What happened.
- Why it matters.
- The exact selected change, including the entity and, where the story projection carries them, the
  before/after values. The complete before/after diff for every tool lives on the action's ledger record
  (§22.6); the story states the change in merchant words ("Lowered the price of Hair Oil from $34 to $29").
- The **expected effect, with the simulation's number as the last word**: the planner's `why_selected` prose
  is displayed, but when the deterministic simulation says a goal limit is still breached after the action,
  the Decision block appends the contradiction — "This does not bring stockout risk within the goal's X%
  limit." / "Projected gross margin stays under the goal's Y% floor." Model prose is displayed; deterministic
  numbers are asserted; any claim in the prose that contradicts the simulation is contradicted on screen
  (§24.10).
- Why it was selected, the alternatives considered and the fallback (the first alternative). Each
  non-selected plan carries a deterministic `reason_not_selected` in one of three forms: a policy rejection
  reads "It did not satisfy the active goal boundaries."; an audit removal reads "The safety review stopped
  it." — extended, when the entity outcome memory blocked it, with "it would repeat a change this goal
  already verified as harmful and rolled back" and the attribution state (§15.6); everything else reads "It
  produced a lower risk-adjusted result than the selected option."
- What changed, per action: a per-tool business sentence for `SUCCESS`; "The requested change was already in
  place…" for `SKIPPED_IDEMPOTENT`; "Margvia attempted the selected change, but it was not applied."
  otherwise. A storefront proof link renders only for successful actions: "View the change on the
  storefront" points to `/product/{product_id}` for `update_product_price`, `update_product_discount` and
  `set_featured_product`, and to `/` for storefront-wide, checkout, campaign or bundle changes. Failed
  actions never display a proof link.
- Verification outcome or next measurement time: per-metric outcome sentences suffixed by the verdict; a
  `HARMFUL` verdict appends the post-rollback experiment sentence (§9.5.1); otherwise the next check reads
  "Results will be evaluated <business due-at>." plus "Margvia shortened the check so the answer arrives
  before your goal's deadline…" whenever `window_shortened` is true (§9.5).

Legacy `/console/incidents` routes redirect to Decisions. The incident remains the underlying audit identity
and is never duplicated as a second decision record. The inbox must include every unresolved situation before
filling its bounded recent-history capacity with resolved items: the snapshot loads every incident in the ten
unresolved statuses (every status except `RESOLVED` and `CLOSED_BY_MERCHANT` — a story the agent closed
without acting stays visible for a merchant who wants to disagree with it), then fills the remaining limit
(default 25, maximum 100) with the most recent others. The list payload omits `technical_evidence`; the
detail includes it; the narrative snapshot is cached in-process for 3 seconds, keyed on goal, incidents and
limit. A direct decision URL fetches that decision independently of the current inbox page (polled at 5
seconds) and shows a business-readable unavailable state when it no longer exists ("This decision is no
longer available. Choose another situation from the inbox.").

#### 22.3.1 The decision channel

The intervention thread is mounted under the selected story — "Decision channel · Your say in this
decision". It is the merchant's bounded channel into a running situation (§34): a place to answer the
agent's request for a decision or to redirect it, never a chatbot (§6).

- When an intervention request is open, a banner explains that "Margvia stopped before making a change." and
  states the reason in merchant words from the request's reason codes.
- The instruction history renders each `MerchantInstruction` with its status ledger in merchant wording — 14
  status labels ("Message received", "Understanding your instruction", "Instruction checked", "Ready to
  continue", "Margvia is working on it", "Instruction applied", "Waiting for your confirmation", "Goal change
  declined", "One detail is needed", "Stopped by your goal rules", "Stopped by the safety review", "The
  situation changed before this could run", "The goal changed before this could run", "This instruction
  could not finish") — and, where a rejection carries reason codes, one merchant sentence per code (6 fixed
  copies, e.g. `STALE_GOAL_VERSION` → "The goal changed. Review the latest version before continuing.").
- A textarea, "Tell Margvia what to do", submits `POST /v1/incidents/{id}/messages` with the message text,
  `expected_incident_version`, `expected_goal_version`, a client idempotency key and `channel: "console"` —
  the optimistic-concurrency and replay guards of §34, applied at the UI's own hop.

The full protocol — directive kinds, compilation statuses, deterministic validation and dispatch, and what a
directive can never do — is specified in §34; the routes in §21. The thread never bypasses the gate: a
compiled directive travels the same simulation, policy and audit path as an autonomous plan.

#### 22.3.2 The goal-amendment card

When a directive proposes a contract change, the thread renders a before/after confirmation card — "Goal
boundary — This changes the goal you confirmed." It shows the goal version transition `N → N+1`, the exact
before and after values of the amended constraint, one direction sentence ("This relaxes a rule…" / "This
narrows…"), and the fixed reassurance "The horizon and no-action baseline will not change." The merchant
confirms with `Confirm goal change` or declines with `Keep current goal`
(`POST /v1/goals/{id}/amendments/{amendment_id}/confirm|decline`). Nothing changes the contract before the
explicit confirmation. The amendment schema, the seven amendable paths and the revision semantics are
specified in §10.4; the workflow in §34.

### 22.4 Technical details

One collapsed disclosure preserves the complete proof. Its sections, in render order (nine fixed plus one
conditional):

1. **Evidence** — the incident, detector runs, signals and selected plans, rendered verbatim as persisted.
2. **What the model was shown** — rendered whenever an agent run carries a persisted `context_projection`
   (§15.4). A three-column table — Field / Received / Shown to Gemini — with refused rows highlighted, the
   dropped-context list with its reason labels (`unknown_key`, `non_numeric`, `not_token`, `placeholder`),
   the placeholder token `unrecognized_entity_id`, and a truncation notice when a value hit the 200-character
   cap. The section closes with the fixed sentence: "Free text never reaches a prompt through this path —
   projection is code, not a model." Identical projections across replans collapse into one table marked
   "reused unchanged by …".
3. **Alternatives** — the non-selected plans as persisted.
4. **Policy checks** — `{plan_id, selected, policy}` per plan: every rule evaluated, the values it saw, the
   deterministic reason codes (§16.3).
5. **Actions** — the executed steps as ledgered.
6. **Verification** — one line per outcome verification, with the post-rollback read indented under the
   verification it belongs to: "After the rollback: conversion 0.104 → 0.101 · did not recover · attributed
   to the environment" (or "recovered · attributed to the change" / "not measured · attribution pending";
   before the read lands, "read due <business instant>"). Every number comes from the persisted document;
   nothing is invented. The post-rollback read is a result line under its verification, never a second
   outcome (§9.5.1). The persisted records follow.
7. **Merchant notified** — one row per delivered notice, formatted `<kind> · <channel> · <status>
   (<error>)`, from the incident's notification records (§34).
8. **Model usage** — agent runs and model calls by stage and ADK invocation, with model, prompt-template
   version, latency, token usage and estimated cost per call, and cost per workflow run. Cost per incident is
   served by `GET /v1/goals/{id}/costs` (`by_incident`, §24.7).
9. **Raw events** — root trigger and incoming raw events, the events generated by actions with their direct
   causal parent, and the assembled timeline.
10. **Cloud Trace** — one link per trace reference for technical inspection (§24.3).

The proof layer renders persisted artifacts verbatim: it is an audit surface, and the persisted document —
not a prettified summary of it — is the evidence. The merchant-language interpretation of the same artifacts
lives in the story above the disclosure and in the causal feed (§23).

The technical evidence follows the full causal timeline. The trace service orders **23 stages**; fifteen
are the core pipeline and eight are the intervention, notification and amendment extensions, interleaved at
their causal positions:

```text
raw_event → state_updated → detector_run → signal → incident_opened
→ intervention_requested → merchant_instruction → directive_compiled
→ goal_amendment_proposed → goal_amendment_confirmed → goal_reevaluated
→ agent_run → plans_generated → plan_simulated → policy_evaluated → plan_selected
→ tool_executed → event_generated → verification_scheduled → notification_sent
→ verification_result → merchant_terminal_decision → terminal_decision
```

Timeline instants prefer the artifact's `business_*` stamps over its real stamps, so the proof never mixes
two timelines (§23); the `notification_sent` entry for a `ROLLED_BACK` notice is re-ranked after
`verification_result`, matching causality; the six terminal statuses (`RESOLVED`, `ROLLED_BACK`, `FAILED`,
`POLICY_BLOCKED`, `NO_ACTION`, `CLOSED_BY_MERCHANT`) close the timeline with a terminal-decision entry.

Technical details must include: root trigger and raw input events; the state version evaluated (carried by
the timeline's `state_updated` entry); evidence; concise diagnosis; candidate plans; simulation results;
rejected plans and their deterministic reasons; the selected plan; model calls by agent stage and ADK
invocation with model, prompt-template version, latency and token usage per call; estimated model cost per
call and workflow run (per incident via the costs route); before/after state; generated events and their
direct causal parent; verification metric and outcome; the post-rollback read where one exists; the rollback
control (on the action's ledger record, §22.6); and the Cloud Trace link.

The UI displays concise decision rationales — the planner's hypothesis and the auditor's concern strings —
never hidden chain-of-thought; no prompt bodies are persisted, and the context projection is evidence of what
was shown, not a transcript. Opening technical details must require one explicit interaction and must not
change the story.

> **Pending (v3):** `POLICY_BLOCKED` notice deliveries — persisted on the intervention request's
> `channel_delivery` (§34) — must appear in "Merchant notified" and the timeline exactly like the other two
> kinds; today only `ACTION_EXECUTED` and `ROLLED_BACK` notices, appended to the incident's notification
> records, are visible there.

> **Pending (v3):** the Actions section links each executed action to its `/console/actions/{action_id}`
> ledger record (§22.6), putting the before/after diff and the manual rollback control one click from the
> decision; today the ledger page is reachable only by URL.

### 22.5 Storefront

Must visibly reflect real state changes made by tools:

- Prices.
- Discounts.
- Bundles.
- Featured products. Two notions are distinct and both are rendered: `featured_product_id` selects the hero
  (falling back to the first promoted product, then the first ordered product), while membership in
  `featured_ids` renders the "Featured" badge on shelf cards. Cards also show their position number from
  `product_order`.
- Product order (active products in `product_order`; unlisted active products appended).
- Shipping threshold and checkout message (the shipping banner hides when the threshold is null).
- Exact available stock for every product on the shelf and detail page, and for the featured product in the
  hero. Stock follows business time — availability is projected at `business_now` with inbound lots credited
  from their arrival day (§11) — and updates through the existing live poll (`GET /v1/storefront` at 2
  seconds, `as_of` on business time).
- A product-detail purchase simulation for 1–5 units when `purchases_enabled` is true (it is
  `not shopify_enabled`), with pending ("Placing order…"), success ("Order confirmed · N left in stock"),
  stock-conflict (a 409 `INSUFFICIENT_STOCK` re-syncs the available count and clamps the quantity) and
  out-of-stock states. The form sends exactly `{purchase_id, product_id, quantity}` with a client-minted
  UUID purchase id and no client-owned price, cost, source, event or causal fields — the server model
  forbids extras, owns the unit price (`price × (1 − discount)`), stamps `occurred_at` on business time,
  derives deterministic order/event ids from the purchase id, and commits order, inventory and event in one
  atomic transaction. A replayed purchase id returns HTTP 200 with `deduplicated: true` (201 when new); the
  full route contract lives in §21.

A successful decision links to `/product/{product_id}` when the changed entity has a product route and to `/`
for storefront-wide, checkout, campaign or bundle changes. Failed actions do not display a storefront proof
link. The shopper-facing storefront must not expose decision, detector, signal, model or trace copy; its
footer states what it is ("Margvia demo storefront · synthetic catalog · USD").

With `MARGVIA_SHOPIFY_ENABLED=true` (§35), synchronized Shopify stock remains visible but the purchase form
is absent. The purchase endpoint returns `PURCHASES_DISABLED`; public simulated orders, inventory
adjustments/inbound, Scenario Lab reset/run/step/continue and sandbox injection return
`SHOPIFY_AUTHORITATIVE_MODE` (409). Scenario `pause` is not guarded because no scenario run can exist in
Shopify mode — reset is refused, so there is nothing to pause. Verified Shopify webhooks still call the
domain service directly. This boundary governs **simulated** writes only; it does not touch the agent's own
path, whose tools do write to the store through the Admin API in this mode (§35.12). The two internal
history-import routes are likewise unguarded, because stating what a store already did is not mutating its
present (§35.15).

### 22.6 Action ledger page

`/console/actions/{action_id}` is the immutable audit view of one atomic action (§18) — the one Console
surface that is deliberately identifier-dense, because its job is proof, not narrative. It renders:

- A breadcrumb `decisions / {incident_id} / {action_id}` linking back to the owning decision.
- The tool name as the title, the ledger status badge, the Cloud Trace link, and the **manual rollback
  control**: a two-step confirmation button, enabled only while the action's status is `SUCCESS` (a failed
  or skipped action has nothing to roll back), that calls `POST /v1/actions/{id}/rollback` and then shows
  the result inline (`rollback <status>`, with the error code when one exists).
- The full causal identity: action, plan, goal, incident, signal, workflow run, correlation id, root
  trigger, idempotency key, actor, model version, started/completed instants, latency, error code and the
  resource version the call was conditioned on (§17).
- The validated parameters exactly as executed.
- The **before / after state diff** — one row per field, changed values struck through and replaced — built
  from the ledgered `before_state` and `after_state` for every tool.
- The expected commercial effect and the constraint evaluation recorded at selection time.
- The generated event ids, the rollback payload, and the full ledger record.

The route contracts: `GET /v1/actions/{id}` returns the ledger document (404 when it does not exist).
`POST /v1/actions/{id}/rollback` executes the compensation through the Tool Gateway with
`requested_by="merchant"` — field-scoped, restoring only what this action changed (§17) — and appends a
`human_interventions` entry `{type: "manual_rollback", action_id, requested_by, status, at}` on the owning
incident, so the intervention is counted in the goal summary's autonomy figures (§9.6). A merchant rollback
is one of the five rollback paths (§18) and receives no post-rollback read (§9.5.1).

### 22.7 Motion and accessibility

Motion is purposeful, scoped and always escapable; it may never hide, delay or alter a persisted value — the
animated value on screen is the value the API returned.

- **Smooth scroll (Lenis) runs on the shopper routes only.** The storefront route group mounts the smooth
  scroll provider, driven from GSAP's ticker; the Console and the Lab keep native scroll — an operator
  surface is read and clicked, not glided.
- **GSAP micro-animations** carry the rest: content reveals, FLIP reorders when a tool changes the shelf or
  bundle order (the merchandising change is *seen* moving), the featured-hero crossfade, and the Lab's
  feed slide-ins for new detector runs and events.
- **`prefers-reduced-motion` disables all of it.** The smooth-scroll provider does not mount, every animated
  component early-returns to its final state through a live media-query hook, Tailwind `motion-safe:`
  utilities gate the progress bar and disclosure chevrons, and the CSS keyframes (live dot, value tick,
  sales bars, the brand-mark draw-in) are switched off in a global reduced-motion block. Nothing is
  conveyed by motion alone.
- The brand mark is a server-rendered vector with a CSS-only draw-in — no JavaScript — and honours reduced
  motion like everything else.
- The motion dependencies are pinned in the web app (`gsap`, `lenis`); the stack is a locked MVP decision
  (§8) and grows no further for the MVP.

---

## 23. Scenario Lab

The Scenario Lab exists for reproducibility, testing and the unedited demo. It is the digital environment's
control room (§2): the Lab is the **proof surface**, where the machinery is visible and the week is
replayable; the Console is the **merchant surface**, where the same store reads as business impact. They are
two windows on one store state (§7) — nothing the Lab does may be invisible to the Console, and the Lab's
default layer tells the same merchant story as Decisions; technical artifacts prove that story without
becoming the primary navigation.

### Core rule and the scenario schema

Scenario buttons must inject **raw operational events**, never final business signals.

```text
Raw events
→ State update
→ DetectorRun
→ Signal detection
→ Incident
→ Agentic decision (workflow trace)
→ Simulation
→ Constraint validation
→ Real action
→ Business-state mutation and generated events
→ Verification
→ Maintain, replan or rollback
→ Cost summary
```

A scenario is a committed JSON file `scenarios/<id>/scenario.json`:
`{scenario_id, title, description, goal_text, timeline, time_scale, expected}`. Each timeline entry is
`{at_offset_s?, day?, kind, endpoint?, payload?, note?}` with exactly three kinds:

| `kind` | What playback does |
| --- | --- |
| `event` | Ingests the payload through the same `EventService` handler the public route uses, selected by `endpoint`: `/v1/orders`, `/v1/sessions`, `/v1/checkouts`, `/v1/inventory/adjustments`, `/v1/inventory/inbound`, `/v1/products/{id}/cost`, `/v1/campaigns/{id}/metrics` |
| `advance_day` | Emits one `goal.daily_review_due` root event through the same helper Cloud Scheduler's gated route uses (§9.3) |
| `expect` | Appends a note to the run record; injects nothing |

The sandbox palette and storefront purchases enter through the same ingestion handlers, so the core rule
holds for every producer: no button injects a signal, and no raw event ever invokes the model.

### Controls

Three surfaces control a run, and their buttons enable strictly by the run's status
(`ready | running | paused | completed | failed | extended`):

**The scenario card** (`/lab`):

- `Prepare scenario` executes the canonical operator chain in one click: reset → compile the scenario's
  `goal_text` → create goal → activate goal → refresh goal. A failure names the step that failed. When a
  goal already exists the button arms a six-second confirmation, `Confirm preparation — replaces active
  goal`.
- `Run automatically` and `Step through` are disabled until the scenario is runnable: prepared, or a
  matching active goal whose source text equals the scenario's goal sentence, with the run `ready` or
  `paused`.
- `Pause` is enabled only while running. `Open business story →` links to the run page.
- Reset lives inside the card's `Technical details` with an explicit destructive warning ("Reset demo data
  deletes the current store state and active goal."), a two-step `Confirm reset — deletes active goal`, and
  the after-notice "Reset removed goal {id}. Prepare the scenario before playback."

**The run page** (`/lab/runs/{id}`): `Run automatically` (disabled when completed/extended), `Step through`
(disabled while running and after completion), `Pause` (running or extended), `Continue the week` (completed
only), and a progress bar "N% of the scenario is complete."

**The clock strip** (on the run page and the Console, §22.2 item 0): `Pause`, `Resume`, `Continue the week`,
and `End simulation` behind its alert dialog.

Engine semantics: `run` starts or resumes a paused run, is a no-op on running/extended and 409 on completed;
`step` is 409 while running or after completion; `pause` freezes `running → paused` and `extended →
completed`; `continue` moves only `completed → extended`. Playback sleeps `(offset − previous offset) /
effective time scale` between entries and marks the run `failed` on an unhandled error.

Every reset entry point must carry the destructive warning and a two-step confirmation — reset erases the
store, the active goal included.

> **Pending (v3):** the run page's `Reset scenario data` control (inside its Technical details) carries the
> same warning and two-step confirmation as the scenario card and the clock strip; today it resets in one
> click.

Beyond playback, the run page's technical disclosure must expose: runtime errors, the run record (entry
index, virtual day, effective time scale, seed counts, notes), live detector runs (merged from
`GET /v1/detector-runs`, default 200 / max 500 rows), signals, incidents, model calls · tokens · estimated
cost, tool calls, verifications, injected raw events with their payloads, and trace references. Current
state has no dedicated panel — the storefront and the dashboard *are* the current state.

Runtime and API failures follow the same layering as the Console: the default surface explains what the
merchant can do next in business language (goal missing, nothing running, week already complete, playback in
progress, API unreachable), while status codes, internal reasons and raw error details remain inside
`Technical details`.

Every scenario card shows `Situation`, `Why it matters`, `What to watch`, `Success looks like` and an
expected-duration label. Its raw description, scenario ID, effective time scale, timeline count, goal
sentence and expected JSON remain technical details.

### The business clock

Every surface follows one **business clock**: a single virtual now derived from the active scenario run and
shared by every service, so charts, event stamps, the goal horizon and the next review never mix two
timelines. With no scenario run the business clock is the real clock and the production path is unchanged.

**Derivation.** The run document carries the clock bookkeeping — `virtual_now`, `next_virtual_at`,
`virtual_end_at`, `clock_anchor_at`, `total_virtual_days` (the number of `advance_day` entries), the
effective `time_scale` and `virtual_start` — and one pure function derives the instant from it:

- no run, or `ready` → real time;
- `paused`, `failed`, `completed` → frozen at `virtual_now`;
- `running` → `virtual_now + (real elapsed since anchor) × time_scale`, capped at `next_virtual_at`
  (falling back to `virtual_end_at`) so interpolation never outruns the entry playback is still sleeping
  toward;
- `extended` → the same interpolation, uncapped: the week is over but time keeps running, and ad-hoc
  activity (manual orders, palette injections, storefront purchases) keeps flowing on simulation time.
  Pausing an extension freezes the run back to `completed`.

**The API payload.** The clock object served on `GET /v1/dashboard` (and inside Lab responses) carries
`mode` (`real | ready | running | paused | completed | extended`; a `failed` run reports `paused`), `now`,
**`until`** (the interpolation cap while running, `null` otherwise), `day` (clamped to `total_days` except
in extended), `speed`, `scenario_id`, `scenario_run_id` and `virtual_start`. Clients tick locally (the strip
ticks every 500 ms and extrapolates at most 2.5 s past its last poll) but must clamp at `until` and keep a
monotonic floor: **the merchant-visible clock never runs backwards within a run.**

**One acceleration knob.** `MARGVIA_TIME_SCALE` is the single factor that governs both playback pacing and
the task queues (verification windows and daily reviews are scheduled through the same queues, so their
delays divide by the same number — two different factors would land verdicts at the wrong virtual instant).
A configured value above 1.0 wins; the default 1.0 means "no acceleration configured", in which case each
scenario's declared pace applies (4000 for the seven detector scenarios, 20000 for `weekly_autopilot` —
paces sized for the fake backend's instant responses). The shipped configuration is **300**, sized for a
real model: fast enough that a seven-day week plays in ~34 real minutes, slow enough that a bounded LLM run
completes inside the virtual window it must answer within (§26). The effective value is persisted on the run
document, reported by `GET /v1/scenarios` and shown to the merchant as "N× real time".

**What runs on which clock.** Every business-facing `occurred_at` — tool effects, commerce events, goal
lifecycle events, replan triggers, storefront purchases — and the compiled goal horizon are stamped on
business time, and merchant-facing artifacts carry `business_*` display stamps that every projection prefers
(§22.4, §24). Deterministic agent mathematics — `LoadContext` reads and the verifier's metric reads — stays
on the real clock (`clock.now()`), because the interpolated virtual clock varies with scheduling jitter ×
time scale, and outcomes must never depend on machine load (§12.3). Reset — ending the simulation — returns
every surface to real time and erases the simulation data, the active goal included.

A reset anchors the run at 08:00 UTC, the hour the shop opens: a business day runs 08:00 → 08:00, so the
08:00–02:00 trading day below lies inside one business day and every surface that buckets by day — Lab day
cards, the Console's daily sales, the morning brief's identity — cuts at the same boundary; timeline offsets
count from that opening. A fresh `ready` run freezes there; each manual step advances the
persisted business clock to the entry's virtual instant **before** the raw event enters the ordinary ingestion
path, so detectors, tools and live reads observe the event's own business time. The 08:00–02:00 arrival
profile described below applies only to pre-authored scenario commerce flow. It is not an opening-hours rule:
a storefront, sandbox or direct commerce event submitted at 04:00 is accepted and remains stamped 04:00.

### The live run and the week grid

The live run page renders, in order:

1. The business-clock strip with its controls.
2. The business status sentence and active goal. While the scenario runs, the sentence communicates
   continuous operation — how many situations are in flight (terminal stories never count) and how far the
   selected story has progressed — never a single global pipeline position for the whole store. Distinct
   sentences exist for ready, paused, completed (none, some in flight, all settled), extended ("The
   simulated week is over, but business time keeps running — Margvia stays on watch."), failed, and running
   with no stories yet.
3. The business-story selector: up to **three** stories side by side (at least three whenever three or more
   exist), with "View all N decisions" linking to the Console workspace, and a per-story five-stage rail —
   `Activity detected → Situation found → Decision made → Change live → Result measured` — scoped to the
   selected story's own causal chain and labeled with that story's headline. Incidents open concurrently,
   each with its own chain, so no rail may aggregate unrelated incidents into one global maximum; a story
   with no successful action yet sits at the stage its own chain reached.
4. The shared Decisions `BusinessStory` payload (without its technical disclosure — the run page has its
   own).
5. Aggregated business activity: raw events collapse into merchant facts with their business-time stamps —
   orders per product per day ("Customers purchased N units of X in M minutes."), sessions ("N shopping
   sessions completed; K resulted in a purchase."), checkout waves with the top abandonment reason,
   inventory, inbound, cost and campaign lines. Generated scenario flow carries a server-owned
   `source_context.scenario_day`, so it remains on its authored trading-day card; live activity without
   that marker is assigned from its actual business timestamp, cut at the run's 08:00 day boundary. The merchant never reads an event
   name.
6. The **final goal report** when the week completes: the operating-summary sentence and the §9.6 goal
   summary strip, as the goal's closing account.
7. Run controls.
8. The sandbox palette.
9. The operations journal (the causal feed).
10. One collapsed technical disclosure containing all original proof panels.

> **Pending (v3):** the final goal report persists once the run has completed, including in the `extended`
> state; today it renders only while the run is exactly `completed`, so continuing the week hides the
> report.

The integrated week groups activity and decision stories under Day 1 through Day 7: seven fixed-height day
cards side by side, each scrolling internally, every fact stamped with its business time — bounded and
scannable, never an infinite scroll. Each story sits in the day it opened; its adjustments and reversals
appear inside the story's own narrative and in the journal's cycles, not as separate day items. A day with
nothing material says so: "No material business change was recorded this day."

Each day card also carries a distinct `Daily review` fact: the business-time instant at which
`goal.daily_review_due` closed that day (the day named by the event's `virtual_day`, since the review fires
on the next day boundary — 08:00, the opening of the following day) and the gate's outcome in merchant wording — paired client-side with the
persisted `daily_review_gate` detector runs and worded by the same five-outcome table as the Console's daily
pulse (§22.2).

### Reset semantics and the goal precondition

Reset restores the deterministic starting point: it clears the entire store state — any active or paused goal
included — and reloads the versioned seed, shifted so the committed 60-day history ends at the runtime
anchor and the demo always looks like "today" (§4). The running store starts **empty**; reset is the
canonical seeding step (`scripts/seed.py` only validates the committed data). The reset response reports the
goal it removed (`wiped_goal`, response-only), so surfaces can tell the merchant that autonomy stopped and
the goal must be activated again.

Reset requires the in-memory store's `clear` and is therefore **local-mode only**: in GCP mode it returns
409 ("scenario reset requires the in-memory store (local mode)"). The consequence is scoped honestly: run,
step, continue and the sandbox palette — everything that needs a live run — are local-mode surfaces today,
while run inspection, the causal feed, the event listings and the ingestion path itself are
mode-independent. A GCP-compatible seeding path is a GCP-day prerequisite for demoing the Lab against
Firestore (§30).

Because no scenario can meet its definition of done without an active goal, `run` and `step` refuse to start
while no goal is active: HTTP 409 with the literal detail "Prepare this scenario before playback. Margvia
needs an active goal to decide whether and how it may act." — the sentence *is* the wire contract (no
machine-readable code accompanies it, and the web keys on the sentence). An explicit `allow_without_goal`
query override exists solely to demonstrate suppression itself: detectors still evaluate and persist their
runs, and the agent is never invoked. The canonical operator order is therefore: reset, activate the
scenario's goal (compile from its goal sentence through the normal `/v1/goals` endpoints — `goal.activated`
is itself a raw event, stamped on business time), then run or step; the card's `Prepare scenario` is that
order in one click.

The **server owns run identity**: the business clock's `scenario_run_id` identifies the live run, and every
surface — including a browser that never started it — must show the run the server has going; a browser's
remembered run is only a fallback. "Is something running now?" is server state, never client state.

### The sandbox palette (interactive perturbations)

While the business clock is moving — run status `running`, or `extended` after the completed week — the
merchant can perturb the store from a curated palette and watch Margvia notice, decide and act on its own.
Recipes are composed **server-side**: each one synthesizes 1..N ordinary raw commerce events (at most 200 per
call) and feeds them through the same ingestion handlers as the public commerce endpoints and the scenario
engine, so the core rule holds unchanged — no palette button ever injects a signal, and no raw event ever
invokes the model. Injected events are business-clock-stamped root events marked with `source = "sandbox"`
and `source_context = {sandbox: true, recipe_id, intensity}` so surfaces can badge merchant-caused activity.

Routes (public, §21 style):

- `GET /v1/sandbox/perturbations` — the catalog: each recipe with merchant-facing copy (what happens, what
  Margvia should do), its valid targets composed server-side (products with current stock and price on
  business time, active campaigns with spend against budget), and the intensity options; plus the live-run
  status, `can_inject`, and whether a goal is active. Injection never requires a goal — detectors still
  evaluate and persist their runs — but Margvia only acts while a goal is active, so the catalog carries the
  hint (`goal_required_for_action` is constantly true).
- `POST /v1/sandbox/perturbations/{recipe_id}` — body `{target_id?, intensity}` (`small` | `medium` |
  `large`, default medium); answers 409 with the merchant-readable line "Run the scenario — or continue the
  week — to poke the business." unless the latest run is `running` or `extended`; 404 for an unknown recipe
  or product, or an inactive campaign; 422 for a missing target or a stocked-out product; validates the
  target, caps the events injected per call, and reports what was injected: `{recipe_id, intensity,
  target_id, injected_events, event_ids, business_time, summary}`. In Shopify mode the route returns
  `SHOPIFY_AUTHORITATIVE_MODE` (§35).

The intensity labels are fixed merchant copy: "Light nudge — Margvia may reasonably sit tight", "Noticeable —
Margvia should react", "Severe — an unmistakable problem". `small` is a deliberate nudge that Margvia may
reasonably ignore (below threshold or below materiality); `large` is unmistakable. The palette has five
recipes; magnitudes are calibrated against the seeded store and the §14 trigger tables so that `medium`
reliably crosses the target detector's activation threshold — each proven by an integration test (nine
tests cover the per-recipe detector trips, the 409 guard, the source marker and business-time stamping, and
causality back to a sandbox root event):

| Recipe | Target | small / medium / large | Detector proven |
| --- | --- | --- | --- |
| `demand_spike` | product | a burst of ≤5-unit orders buying 25% / 60% / 85% of available stock | `inventory_plan_at_risk` |
| `inventory_shock` | product | one negative adjustment ("warehouse recount") sized against trailing 7-business-day sales: leaves 1.5 weeks of cover / ≤¼ week and ≥ $140 lost-sales impact / zero sellable cover | `inventory_plan_at_risk` |
| `checkout_errors` | — | a checkout wave dominated by `payment_failed` abandonments: 12+2 / 55+5 / 85+5 abandoned+completed | `checkout_friction_detected` |
| `low_intent_traffic` | — | a wave of non-converting sessions: 40 / 110 / 170 | `conversion_drop_detected` |
| `campaign_burn` | campaign | one metrics sync raising spend +$20 / +$200 / +$320 while revenue moves only +$25 / +$30 / +$40 | `campaign_underperforming` |

The run page renders the palette beside the run controls ("Poke the business — Throw a problem at the store
and watch Margvia notice, decide and act on its own.", the merchant chooses a target and "How hard"),
disables it outside a live run with the same line the API's 409 carries, shows the goal hint when live
without a goal, and confirms an injection with its summary at its business-time instant — "watch the feed."
An injection immediately revalidates the journal and the activity aggregate.

`GET /v1/scenarios/runs/{run_id}/events` returns timeline events plus every supported live commerce event
committed inside the run's business-time interval, regardless of whether it came from the sandbox, the
product-detail storefront, or a direct commerce API call. The projection is store-scoped, time-bounded and
deduplicated by `event_id`; seed history predates `virtual_start` and cannot leak into the playback log.
Source identity is preserved — storefront purchases keep `source = "storefront"` and are never labeled as
merchant sandbox injection. A live purchase at 04:00 therefore remains visible at 04:00 and traverses the
same inventory and detector path as one at 14:00.

**Reaction latency is a product requirement, not a demo trick.** With a real model, a `medium` perturbation
must produce a visible reaction within 10–30 seconds: the detector run and its journal entry appear within
seconds of injection (deterministic, zero model calls), and the decision follows within the bounded run's
model latency (§26). The demo's spine is "hit the live system and watch it react" (§3, §32).

### The causal feed (deterministic operations journal)

The run view tells the week as one chronological journal, and the server owns the read model behind it:
`GET /v1/scenarios/runs/{run_id}/causal-feed` groups every persisted DetectorRun into causal cycles by
`correlation_id` — the raw business event, what Margvia saw (observed value against threshold), the incident
it opened, the change applied and the measured result — assembled entirely from the audit collections with
no model call anywhere. It is the merchant-facing realisation of §12.3's causal identity model: one
correlation id, one cycle.

- Cycles where at least one detector decided `TRIGGERED` or `UPDATED_EXISTING_INCIDENT` appear in full;
  everything else collapses into one per-day quiet aggregate — evidence of continuous vigilance, never
  silence.
- Each full cycle renders five rows — What happened / What Margvia saw / What it decided / What changed /
  What was measured — with per-event-type trigger wording, per-detector detection wording ("Stockout
  probability 99% against the 65% limit"), the goal-relevance explanation, a link to the Console decision,
  the action line ("Price adjustment — live at 14:32"), the verification line, and "This situation closed
  at HH:mm." Cycle status joins the Console story by decision id, so the journal and the workspace can
  never disagree.
- The trigger event is the cycle's `root_trigger_id`, else the earliest correlated event; the incident is
  resolved by correlation id, else through the cycle's latest emitting signal; the measured result is the
  latest **outcome** verification — post-rollback reads are excluded (they are read lines, not verdicts,
  §9.5.1).
- Sandbox-injected cycles are labeled merchant-caused from the events' `source = "sandbox"` marker, with the
  chip "You caused this — <recipe title>" (recipe titles: Rush of orders, Stock miscount, Checkout trouble,
  Window-shopper wave, Campaign burning budget).
- The quiet aggregate per day carries cycles, events, detector runs, merchant-caused events and the
  suppressed-reason counts, rendered as a collapsed line — "N events — Margvia evaluated all of them,
  including K you injected; nothing needed action." — expandable into "Why nothing needed action" rows with
  the eight fixed merchant labels: `BELOW_THRESHOLD` → "Within normal range", `BELOW_MATERIALITY` → "Too
  small to matter yet", `COOLDOWN_ACTIVE` → "A recent change is still settling", `DUPLICATE_INCIDENT` →
  "Already being handled", `NO_ELIGIBLE_ACTION` → "No permitted action would help", `GOAL_NOT_AFFECTED` →
  "Does not affect the current goal", `SEVERITY_NOT_INCREASED` → "No worse than already known",
  `THRESHOLD_EXCEEDED` → "Crossed its alert line".
- Each day carries its `daily_review_gate` outcome pinned to the day it reviewed (the event's
  `virtual_day`, since the review fires on the next day boundary, the following 08:00), rendered "Daily review —
  <outcome>." with the shared wording table; gate rows are kept apart from ordinary cycles.
- The endpoint is a pure read on business time — it never writes anything, the scenario-run document
  included — days bucket against the run's `virtual_start` (`date = virtual_start + (day − 1)`), and the
  response carries per-run totals (events, detector runs, cycles, material cycles, merchant-caused events),
  the business clock and `total_days`. The queries are single-equality reads so the feed needs no composite
  Firestore index (§20). The web header states the promise — "Operations journal — Every event, seen; every
  decision, explained; every change, measured. Margvia never stops watching." — with the totals line
  beneath it, and polls every 2 seconds. The frozen wire contract is listed in §21.

An integrated week must render as a journal in which every raw event is accounted for — inside a cycle or
inside a day's quiet aggregate (§25).

### Individual scenarios

Seven scenarios, one per detector (§14) — the directory id need not equal the merchant title:

| Scenario | Directory | Timeline entries |
| --- | --- | --- |
| Unexpected inventory reduction | `inventory_risk` | 10 |
| Conversion drop | `conversion_drop` | 277 |
| Margin floor at risk | `margin_risk` | 45 |
| Underperforming campaign | `campaign_failure` | 5 |
| Bundle opportunity | `bundle_opportunity` | 23 |
| Overstock risk | `overstock` | 10 |
| Checkout friction | `checkout_friction` | 103 |

Each detector scenario spans one virtual day with one `advance_day` and two `expect` entries, and declares
`time_scale: 4000`. Its named commerce flows fall inside the 08:00–02:00 trading window while fixed business
and verification anchors retain explicit authored instants. At the declared pace with the fake backend,
playback of one virtual day is ~22 seconds of real time and each individual scenario completes in under 90 seconds —
that is the pure-playback bound. Under the shipped `MARGVIA_TIME_SCALE=300` with a real model, the same
virtual day is 288 seconds of playback plus model latency: the honest expectation is minutes, not seconds,
and it is the price of demonstrating a real model reacting on a live clock (§26).

> **Pending (v3):** the scenario card's duration label derives from the effective time scale and the
> configured backend; today it states a fixed "About one minute" for every detector scenario regardless of
> configuration.

Scenario commerce flow is now spread deterministically through named `arrival_profiles` in each committed
`scenario.json`. The compiler uses a conditional non-homogeneous Poisson process: it distributes the exact
authored count across hourly rate buckets, then samples each arrival within its bucket, with a stable SHA-256
seed derived from scenario and profile identity. Only orders, sessions and checkouts carrying
`arrival_profile` are rescheduled; inventory adjustments, cost changes, campaign syncs, verification reads
and other narrative anchors keep explicit times. Profile windows are authored as times of day, but every
compiled `at_offset_s` counts from the day's opening, because the run day is anchored at 08:00: the
generated profile covers 08:00–02:00, crosses midnight, and still lies inside its authored business day
(`scenario_day`) on every surface — the Console's daily sales bucket by the same `business_day_date`. It
never constrains live commerce, which remains accepted and stamped at the actual business time at every
hour. Daily-review scheduling and attribution are unchanged: the review fires on the next day boundary
(the following 08:00, exactly when the morning brief's window opens) and its row still uses
`payload.virtual_day`.

### Integrated week scenario

A separate `weekly_autopilot` scenario (330 timeline entries: 321 `event`, 7 `advance_day`, 2 `expect`;
declared `time_scale: 20000`) must:

1. Activate the seven-day goal (through the normal `/v1/goals` endpoints before playback — the timeline
   itself is raw events only).
2. Generate an initial plan.
3. Run daily strategic reviews — seven `advance_day` boundaries, each leaving its `daily_review_gate`
   record.
4. Introduce at least three material changes, and open **at least three concurrent situations**, so the
   multi-story presentation (top-3 selector, per-story rails, the week grid) is exercised, never merely
   claimed.
5. Force one replan.
6. Force one verification-based rollback and one replacement (the split bar of §5: rollback proven on
   `HARMFUL`, replacement on `UNDERPERFORMING`).
7. End with the §9.6 goal summary — the persisted `goal_summaries` document and its fixed headline — and
   the operating-summary sentence as the final goal report on the run page.
8. Produce a complete causal trace across all bounded workflow and verification runs.
9. Report total model calls, tools used, token usage and estimated model cost for the full goal. The API
   partitions cost by day, run, incident and stage (§24.7); the merchant surfaces show the totals (the
   summary strip's model-cost figure, calls, runs per 1,000 events; the Goal page's technical details), and
   the by-day partition is served for the video's day-by-day account.

The scenario's committed `expected` block is the normative definition of done, asserted by the e2e battery:
`advance_days: 7`, `material_changes_min: 3`, `replans_min: 1`, `rollbacks_min: 1`, four expected signal
types (`inventory_plan_at_risk`, `campaign_underperforming`, `conversion_drop_detected`,
`bundle_opportunity_detected`), and `final = {minimum_gross_margin_pct: 0.3, maximum_marketing_spend: 300.0,
no_stockout: true, revenue_vs_baseline_min_pct: 0.05, manual_approvals: 0}` — the week ends inside every
contract boundary, above baseline, with zero approvals required.

This is the primary product story for the four-minute video, with the sandbox palette as its interactive
spine. The seven individual scenarios prove breadth; the integrated week proves that Margvia owns an outcome
over time rather than executing isolated tasks.

## 24. End-to-end traceability and model cost observability

### 24.1 Objective

Traceability must reconstruct the complete path from a business trigger to a terminal outcome without relying
on hidden model reasoning.

The system must answer:

```text
What happened?
Why does it matter for the active goal?
What did Margvia decide and which alternatives were rejected?
What changed in the business state?
Did it work, require adjustment or get reversed?
```

The technical disclosure additionally answers why a detector activated or did not, which evidence and state
version were used, exactly what the model was shown and what was withheld from it (§15.4), what each agent
stage produced, which tools ran, how much model usage and estimated cost were recorded, what the merchant said
and what Margvia did with it (§34), whether a decision left the product as a notification, and how every
bounded trace joins the causal chain.

The system records evidence and structured decisions; it does not expose or persist hidden chain-of-thought
(§24.8).

### 24.2 Three-layer observability architecture

| Layer                           | Technology                                                                                     | Source of truth for                                                                                     |
| ------------------------------- | ---------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| Business audit                  | Firestore (the ~30 collections of §20), assembled by the incident trace service                | Causality, detector decisions, plans, policy verdicts, mutations, verifications, rollbacks, interventions, notices |
| Agent and distributed execution | Google ADK + OpenTelemetry SDK → Cloud Trace exporter (`gcp` mode), OTLP/gRPC (`otlp`), stdout (`console`) | Agent stages, model calls, tool calls, service path, latency and errors                                  |
| Operations                      | Structured one-line JSON logs on stdout (collected by Cloud Logging on Cloud Run) + Cloud Monitoring | Structured events (§28), aggregate latency and error alerts, backlog alerts                              |

The layers are linked by stable IDs (`correlation_id`, `root_trigger_id`, `workflow_run_id`, `trace_id`);
they do not duplicate full payloads indiscriminately. The business audit is mandatory and is the layer the
Console reads; the technical trace and the operations layer are best-effort and can never block or alter a
business decision (§7). Every span exporter is wrapped so an export failure logs an error and returns
failure instead of raising into business code. Cloud Monitoring in the MVP runs on the platform's built-in
Cloud Run and Pub/Sub metrics (three alert policies: 5xx rate, commerce-api p95 latency, Pub/Sub backlog age);
Margvia emits no application-level OpenTelemetry metrics — token and cost aggregates are served from
Firestore documents instead (§24.7).

### 24.3 Bounded traces

Margvia does not create one technical trace that remains open for the entire seven-day goal. Each bounded
operation is its own trace, and the business timeline joins the traces by IDs.

The actual trace boundaries are:

- **One ingestion-to-decision trace per causal path.** The trace opened by the Commerce API request that
  ingested a raw event propagates through the Pub/Sub message attributes (W3C `traceparent`) into the signal
  worker's ingestion span and — when a signal triggers a run — into the agent run's root span. Perception and
  the reactive decision it caused therefore share one trace, joined to the business artifacts by
  `correlation_id` and `root_trigger_id`.
- **Goal compilation and activation** each open their own trace (`goal.compile`, `goal.activate`).
- **Every Cloud Tasks callback starts a new trace.** The scheduled verification, the post-rollback read
  (§9.5.1), the merchant-instruction compile and dispatch hops and the goal-amendment reevaluation each
  deliberately sever the ambient trace context on delivery, so a deferred operation is its own bounded trace
  linked to its predecessors only by the business IDs carried in the task payload.
- **Every replan is a new trace.** A verifier-driven replan is a fresh bounded run through the whole graph
  (§15.1) and severs the verification's context before starting.
- **A verifier rollback is a child of its verification trace** (the `rollback.execute` span nests inside
  `verification.run`); a merchant's manual rollback is its own request-scoped trace
  (`action.manual_rollback`).
- **Every HTTP hop into the Commerce API starts a new trace.** Outbound HTTP calls carry `traceparent` for
  log correlation, but no service extracts inbound HTTP trace context, so the tool-execution spans in the
  Commerce API are roots of their own traces rather than children of the agent run that requested them.

> **Pending (v3):** inbound W3C `traceparent` extraction on HTTP hops (agent runtime → Commerce API plan
> execution, Commerce API → agent runtime compile proxy) is not implemented; until it is, cross-service HTTP
> continuity is by IDs only and no document may claim that agent-run and tool-execution spans share a trace.

The business timeline joins traces using `goal_id`, `incident_id`, `correlation_id`, `root_trigger_id`,
`workflow_run_id` and causal references. Joins are ID-based; OpenTelemetry span links are not used.

### 24.4 Required audit artifacts

| Artifact                            | Required traceability content                                                                                                                                                                 |
| ----------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Event` (`RawEvent`)                | Direct cause (`causation_ref`), root trigger, correlation, producer `{service, version}`, `source`/`source_context`, entity IDs, state target, `schema_version`. The `trace_context` field is reserved and never populated today (§24.3). |
| `DetectorRun`                       | Input events, state version, observed value, threshold, materiality estimate, cooldown status, decision and deterministic reason code — persisted for every evaluation, suppressed ones included (§13.3). |
| `Signal`                            | DetectorRun reference, evidence snapshot, goal relevance, affected goal, incident reference.                                                                                                    |
| `Incident`                          | Lifecycle with status history, priority, resource locks, all workflow-run references, `goal_version`, `replan_count`, human interventions, `notifications[]` (one entry per outbound notice attempt, §34). |
| `AgentRunSummary`                   | §24.6.                                                                                                                                                                                          |
| `ModelCallSummary`                  | §24.5.                                                                                                                                                                                          |
| `Plan`                              | Alternatives, per-candidate simulations, policy results with the evaluated values, audit flags, ranking (`risk_adjusted_score`, `rank`), status ∈ {`SELECTED`, `REJECTED_POLICY`, `REJECTED_AUDIT`, `NOT_SELECTED`}, `selection_basis`, `goal_version`, trace reference. |
| `Action`                            | Tool, typed parameters, before/after state, generated events, rollback payload, actor, trace reference. In real-store mode the row additionally carries the store receipt — every operation issued and every external id touched — under `constraint_evaluation["shopify"]` (§18.3, §35.12); its absence on a successful action means no store write happened (§35.8). A rollback row carries the receipts of its store reversal under `after_state["shopify"]` (§35.14). |
| `VerificationRun`                   | Metric, captured baseline, observation, outcome, next decision, linked action, `simulation_seed`, requested vs `effective_window_seconds`, `window_shortened`, `business_due_at`, planned and evaluated `goal_version` (§9.5). |
| `VerificationRun` (`kind: post_rollback`) | Source verification, rollback action(s), copied baseline, post-rollback observation, `attribution` — and deliberately no outcome and no next decision (§9.5.1).                          |
| `ContextProjection`                 | What the model was shown vs received, with every dropped item and its reason (§15.4); persisted on the run summary (§24.6).                                                                     |
| `MerchantInstruction`               | Immutable source text, channel, status ledger, directive compilation (§34).                                                                                                                    |
| `InterventionRequest`               | Reason, reason codes, evaluated values, allowed directives, channel delivery (§34).                                                                                                            |
| `GoalAmendment` / `GoalRevision`    | Before/after, effect, contract hash, confirmation; one full contract snapshot per revision (§10.4).                                                                                            |
| `GoalSummary`                       | The end-of-horizon payload (§9.6).                                                                                                                                                             |
| Delivery markers                    | Claim key, claim status, claim time — the at-least-once audit trail (§26).                                                                                                                     |

Business-facing artifacts additionally carry `business_*` display stamps (`business_started_at`,
`business_created_at`, `business_scheduled_for`, `business_due_at`, `business_evaluated_at`,
`business_resolved_at`) on the business clock (§23), while their deterministic real-clock twins stay
untouched; the incident timeline prefers the business stamp for display.

### 24.5 ModelCallSummary

Each model response creates a compact record — including a response that arrives invalid or errored, because
it was billed:

```text
{
  "model_call_id": "llm_002",
  "store_id": "demo_store",
  "workflow_run_id": "run_1f2e3d4c5b6a",
  "goal_id": "goal_001",
  "incident_id": "inc_003",
  "agent_stage": "ActionPlanner",
  "adk_session_id": "<= workflow_run_id>",
  "adk_invocation_id": "<adk_invocation_id>",
  "adk_event_id": "<adk_event_id>",
  "model": "gemini-3.7-flash",
  "model_version": "<resolved_provider_version>",
  "prompt_template_id": "action_planner",
  "prompt_template_version": "v4",
  "prompt_template_hash": "<sha256>",
  "started_at": "<timestamp>",
  "latency_ms": "<measured_integer>",
  "status": "SUCCESS",
  "usage": {
    "prompt_tokens": "<integer_from_usage_metadata>",
    "candidate_tokens": "<integer_from_usage_metadata>",
    "cached_content_tokens": "<integer_from_usage_metadata>",
    "tool_use_prompt_tokens": "<integer_from_usage_metadata>",
    "thought_tokens": "<integer_from_usage_metadata>",
    "total_tokens": "<integer_from_usage_metadata>"
  },
  "pricing_catalog_version": "pricing_v1",
  "estimated_cost_usd": "<calculated_decimal_or_null>",
  "trace_id": "<otel_trace_id>",
  "span_id": "<otel_span_id>",
  "schema_version": 1
}
```

The block defines required fields and data provenance; it does not prescribe token counts, latency or model
price. Rules:

- `status` ∈ {`SUCCESS`, `SCHEMA_INVALID`, `FAILED`}. Every response is recorded, including the schema-invalid
  attempt that triggered the repair retry and the provider error — both consumed tokens.
- `usage` mirrors the ADK `usage_metadata` categories; when the provider reports no usage metadata at all,
  `usage` is `null` and the cost status is `USAGE_UNAVAILABLE`. Within a reported `usage`, an unreported
  category persists as 0; the per-category null distinction lives only in the pricing computation's internal
  breakdown — which is why a bare `total_tokens` is still not billable.
- `latency_ms` is measured around the ADK invocation; `model_version` and the ADK invocation/event IDs come
  from the response event stream.
- `started_at` is stamped when the response is recorded, i.e. it is effectively the completion time of the
  call; `latency_ms` is the duration authority.
- **Pricing alias for the test double:** the fake backend reports `model: "fake-gemini"` truthfully, and the
  cost calculation prices it as `gemini-3.7-flash` so that cost accounting is exercised end to end on every
  backend without misreporting which model ran.

### 24.6 AgentRunSummary

At the start of each bounded workflow run, the agent runtime persists the summary with status `RUNNING`;
it is re-persisted mid-run when the context projection is captured, and finalized in a `finally` block —
the summary exists even when the run fails or telemetry export dies. A mid-run persist failure is logged and
retried at finalization.

Persisted fields (27): `workflow_run_id`, `store_id`, `goal_id`, `goal_version`, `incident_id`,
`trigger_type`, `trigger_ref`, `correlation_id`, `root_trigger_id`, `causation_ref`, `adk_session_id`,
`adk_invocation_id`, `started_at`, `completed_at`, `status`, `agents_visited`, `model_call_count`,
`schema_repair_count`, `tool_call_count`, `token_totals`, `estimated_model_cost_usd`, `errors`,
`retry_count`, `selected_plan_id`, `trace_id`, `context_projection`, `schema_version` — plus the
`business_started_at` display stamp on the persisted document.

Rules:

- `adk_session_id` equals `workflow_run_id`: one fresh ADK session per bounded run (§15.6).
- The run-level `adk_invocation_id` is never populated today — a run spans several invocations, one per
  stage, and each invocation ID lives on its `ModelCallSummary`. The model-call record is the invocation-ID
  authority; the run-level field is vestigial.
- `context_projection` records what the model was shown versus what LoadContext received, with every dropped
  item and its reason (`unknown_key | non_numeric | not_token | placeholder`) and strings truncated to
  200 characters (§15.4). The Console renders it as "What the model was shown" (§22.4).
- `tool_call_count` reconciles against the action ledger: an idempotent replay (`SKIPPED_IDEMPOTENT`) made no
  commerce mutation and does not count.
- A redelivered trigger whose run already reached a decision is answered with the persisted summary plus
  `duplicate: true`; no second run starts (§26, At-least-once delivery discipline).

This record is the fast source for the Console. Cloud Trace remains the detailed technical source, reachable
through the persisted `trace_id` as a deep link; the Console never queries Cloud Trace synchronously.

### 24.7 Model cost ledger

Margvia calculates model-inference cost at four levels:

```text
model call → workflow run → incident → active goal
```

Requirements, all implemented:

- Cost uses the response `usage_metadata` after execution, never a preflight token estimate and never an
  additional model call.
- The model name and resolved model version are preserved on every call record.
- The pricing catalog is a versioned, packaged JSON resource (catalog id `margvia-pricing`) shipped inside
  `packages/pricing_catalog` — it is not a Firestore collection. Each version carries a model pattern, an
  `effective_from` instant and USD-per-million rates for the five billable categories, with real list prices,
  their source URLs and the retrieval date recorded in the catalog itself:

  | Version      | Model pattern       | Effective from | prompt / candidate / cached / tool-use / thought (USD per 1M) |
  | ------------ | ------------------- | -------------- | ------------------------------------------------------------- |
  | `pricing_v1` | `gemini-3.7-flash*` | 2026-08-01     | 0.75 / 3.75 / 0.075 / 0.75 / 3.75                              |
  | `pricing_v2` | `gemini-3.7-flash*` | 2027-01-01     | 1.50 / 7.50 / 0.15 / 1.50 / 7.50                               |
  | `pricing_v3` | `*gpt-5.6-luna*`    | 2026-08-01     | 0.20 / 1.20 / 0.02 / 0.20 / 1.20                               |

  Resolution picks the latest version whose `effective_from` is at or before the call time and whose pattern
  matches the model. `pricing_v3` prices the litellm development backend (§15.3) so cost accounting runs
  unchanged on every backend.
- Cost arithmetic is `Decimal` end to end. **Thought tokens bill at the output rate** — both providers state
  that thinking/reasoning is billed as output, and the catalog encodes it as data (`thought` rate =
  `candidate` rate), never as a special case in the math.
- **Cached tokens are subtracted from the prompt bucket before pricing**: the genai contract counts cached
  content inside `prompt_token_count`, so billing both the raw prompt and the cached bucket would charge
  every cache hit twice. Only the non-cached remainder of the prompt bills at the prompt rate.
- **OpenAI-style usage is normalised before pricing**: OpenAI reports `reasoning_tokens` as an itemisation
  *inside* `output_tokens`, while genai's `candidates` and `thoughts` are disjoint. The litellm adapter
  subtracts the overlap so `prompt + candidates + thoughts` equals the provider's own total; the pricing math
  stays provider-agnostic.
- Every cost estimate carries a status: `OK` (cost and catalog version set), `USAGE_UNAVAILABLE` (no billable
  category reported — a bare `total_tokens` is not billable), or `NO_PRICING` (no catalog version covers the
  model at the effective moment). Estimation never raises for an unknown model — cost accounting must not
  break a run.
- **Null, never a silent $0.** Roll-ups accumulate only `OK` estimates. A bucket in which no call could be
  priced reports `estimated_cost_usd: null`; a partially priced bucket reports the sum of the known costs
  with `unpriced_call_count` flagging the undercount. An unknown model must never masquerade as a genuinely
  free run.
- Roll-up partitions per goal: `total` (with `agent_run_count`), `by_day`, `by_run`, `by_incident`,
  `by_stage` — the stage partition also feeds the goal summary's "model calls by agent stage" (§9.6). The
  aggregate is served by `GET /v1/goals/{goal_id}/costs` and the dashboard.
- Historical costs are recomputed only through the explicit `recompute_at` parameter; otherwise the pricing
  version effective at execution time is preserved on the record.
- `estimated_model_cost_usd` stays separate from observed commercial impact: cost lives on model calls and
  runs; impact lives on verifications and actions.

The result is an operational estimate. Exact Google Cloud invoice reconciliation remains project-level and is
not attributed to an individual incident in the MVP.

### 24.8 Prompt and reasoning-content policy

The public MVP does not persist full prompt or response bodies in Firestore or attach them to trace span
attributes. Three enforcement points make this structural rather than aspirational:

1. A settings validator rejects `MARGVIA_FULL_CONTENT_CAPTURE=true` unless `MARGVIA_MODE=local` — the flag
   cannot be enabled on a deployed service at all.
2. Terraform pins `MARGVIA_FULL_CONTENT_CAPTURE="false"` on the deployed containers.
3. The agent runtime pins ADK's `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS` from that same flag — the ADK default
   is on, so this knob is what actually keeps prompt bodies out of spans. Margvia's own business spans drop
   any non-scalar attribute.

What is persisted:

- Prompt template identifier, version and hash.
- Structured business inputs — the persisted `ContextProjection` is the record of exactly which typed numbers
  and identifier tokens reached the prompt and what was dropped, with the reason (§15.4). Free text never
  reaches a prompt, so there is no free text to leak.
- Validated structured model outputs and the evidence used by the decision.
- Token counts, including thought-token counts when reported.
- Errors, retries and schema-repair outcomes.

It does not persist or display hidden chain-of-thought.

One accepted, named exception: when a run ends `FAILED_SCHEMA`, the run's `errors[]` stores the validation
detail truncated to 500 characters, which can include fragments of the invalid model output (the
`input_value=` portions of the validation error). This is diagnostic material for a failed run, not a prompt
or a healthy response body.

Full-content capture, where enabled (local development only, synthetic scenarios), has no retention machinery
of its own; the guarantee for deployed environments is that the flag cannot be turned on there, not that
captured content expires.

### 24.9 Trace completeness rule

A terminal incident is fully traceable only when the system can navigate, in both directions, across:

```text
root event
↕
detector evaluation
↕
signal
↕
incident
↕
merchant instruction, directive compilation, goal amendment and revision (when the merchant intervened)
↕
agent workflow run, its context projection and model calls
↕
candidate plans, simulation and policy decisions
↕
tool calls and business-state changes
↕
generated events
↕
verification, replan or rollback — and the post-rollback read
↕
outbound notification
```

No action, verification, model-call summary, intervention artifact or notification may be orphaned from its
goal, incident and causal chain. The incident trace service assembles this timeline from the audit
collections; every entry carries `stage`, `occurred_at` (preferring the `business_*` stamp), `artifact_type`,
`artifact_id`, `data`, `trace_id` and `span_id`, ordered by the closed 23-stage vocabulary that also drives
the Console's timeline (§22.4) — from `raw_event` through `intervention_requested`, `directive_compiled`,
`goal_amendment_confirmed`, `plan_selected`, `tool_executed`, `verification_scheduled`, `notification_sent`
and `verification_result` to `terminal_decision`. The trace also collects every distinct `trace_id` it saw
(`trace_refs`), which is how the Console offers the technical deep links.

### 24.10 Deterministic merchant narrative

Merchant copy is a read-only projection over persisted events, signals, incidents, plans, policy verdicts,
actions, verifications, interventions and notices. It uses deterministic English templates and entity-name
resolution; it makes no LLM call, invents no missing value and creates no second source of truth.

Four surfaces consume the same projection contract, so their explanations cannot drift:

1. **Decisions and Overview** — the five-part business story (what happened, why it matters for the goal,
   what Margvia decided, what changed, did it work) with `technical_evidence` one click away (§22.3).
2. **The Lab's causal feed** — the operations journal grouped by `correlation_id` (§23).
3. **Outbound decision notices** — the Console-thread or Telegram message text is the same kind of
   deterministic projection over persisted artifacts; the runtime sends its own smaller projection because
   the services are separate deployables (§34).
4. **The goal summary** (§9.6).

Rules the projection must obey:

- **Numbers beat prose.** The narrative asserts the deterministic numbers (simulation, verification,
  ledger); the model's prose is displayed as the hypothesis it is. Any claim in the prose that contradicts
  the simulation is contradicted on screen — the simulation's number wins (§22.3).
- **The narrative reads the plan actually executed** — the latest selected plan of the latest agent run —
  never an earlier candidate or a superseded run.
- **Attribution is worded deterministically.** After a post-rollback read the story says what was measured:
  the metric recovered once the change was undone (attribution `action`), the metric did not recover so the
  environment took the blame and the entity is free for another attempt (`environment`), or the reading is
  still `pending`. The audit guard's rejection renders the same way: "the safety review stopped it: it would
  repeat a change this goal already verified as harmful and rolled back" (§15.6).
- **Status vocabulary is closed and registry-synced.** The 13 merchant status labels (12 incident statuses
  plus the synthetic `AWAITING_MERCHANT`, derived from an open intervention request, never from a status
  rewrite) live in one API-side table mirrored by the web client; a registry-sync test asserts the two sides
  are equal (§22.3).
- **Snapshot semantics.** The decision list is built from a short-lived shared snapshot (3-second TTL,
  keyed by the underlying goal and incident documents); unresolved incidents always load ahead of the
  history limit (default 25, max 100), so a story the agent closed without acting stays visible for a
  merchant who wants to disagree with it.

> **Pending (v3):** the API counts "Waiting on your review" in its needs-review bucket while the web client's
> `NEEDS_REVIEW_STATUSES` excludes it, so Overview sentences and web badges can disagree for
> `AWAITING_MERCHANT` incidents; align the two bucket tables and extend the registry-sync test to cover the
> closed and needs-review buckets on both sides.

---


---

# Part VII — Proof, quality and delivery

## 25. Functional acceptance criteria

This section is the proof obligation of the specification: every criterion below is either asserted by a named
test in the battery (§27) or stated with its exact limitation. The reference execution of the end-to-end
criteria is the e2e harness described in §27 — each scenario driven through the real `ScenarioEngine` on a
virtual clock and virtual task queue, never through shortcuts. All criteria are proven on the deterministic
`fake` backend; real-model behaviour is scored by the eval targets in §27, not asserted here.

### Merchant narrative

- Overview begins with a goal-relative operating sentence readable in one pass.
- Goal setup and review use business descriptions before exact contract fields.
- Decisions answers the five business questions for every supported signal type.
- The selected action names the entity, exact change and expected effect when evidence exists.
- Every decision identifies the affected objective or constraint and whether action was authorized.
- Successful visible changes link to the corresponding storefront proof.
- Scenario setup and live execution use the same story contract as Decisions.
- Raw identifiers, enums and technical vocabulary remain hidden until `Technical details` opens.
- Narrative generation makes zero additional model calls: the narrative is a deterministic projection
  (§24.10) whose service imports no model client, and a narrative read must leave the goal's model-call
  count unchanged.
- Missing evidence is omitted or described as pending; no value is fabricated.
- `Technical details` renders "What the model was shown" from the persisted context projection — the keys
  received, the keys shown, and a drop reason (`unknown_key | non_numeric | not_token | placeholder`) for
  everything withheld (§15.4, §22.4).
- `Technical details` renders "Merchant notified" rows for `ACTION_EXECUTED` and `ROLLED_BACK` notices,
  including failed deliveries, with the delivery outcome (§34); surfacing `POLICY_BLOCKED` deliveries there
  is pending (§22.4).

### Goal management

- A supported English goal compiles into a valid contract.
- Unsupported objectives return a clear error.
- The merchant can edit parsed constraints before activation.
- No autonomous action occurs before confirmation.
- Only one goal may be active.
- Pausing the goal prevents new plans but does not corrupt active verification records.
- A confirmed goal amendment produces contract revision `N → N+1` with recorded before/after values and a
  computed effect; it never changes the horizon or the frozen baseline; subsequent plans, actions and
  verifications carry the new `goal_version`; the signal worker re-evaluates open situations against the
  amended contract; and a plan compiled against a stale contract is refused at the gateway preflight with
  `STALE_GOAL_VERSION` (§10.4, §34).

### Monitoring

- 1,000 raw events can be processed without 1,000 Gemini calls. As built this is asserted twice over: a
  1,000-event batch produces 7,000 DetectorRuns and an empty model-call list, and a structural import guard
  proves in a fresh interpreter that the signal worker can never import a model client at all.
- Replaying an event does not change results twice.
- Rolling metrics update correctly from seeded data.
- Every detector is independently unit tested.
- Every relevant detector evaluation persists a DetectorRun with a deterministic decision reason; all eight
  `DETECTOR_REASON_CODES` are exercised by the detector tests (§13.3).

### Agentic planning

- Each signal produces two to four candidates or an explicit `NO_ACTION`; every candidate set contains
  exactly one zero-step `NO_ACTION` plan (§16.1).
- At least one candidate plan in the test suite contains multiple sequential tools.
- All outputs validate against schemas; step parameters are validated against the gateway's own parameter
  models at proposal time, before any simulation runs.
- Invalid LLM output never reaches a tool: one repair retry, then the run ends `FAILED_SCHEMA`, zero tools
  execute and the incident reaches `FAILED` (§15.3).
- A plan that repeats a call the goal already verified as `HARMFUL` on the same `(tool, entity, direction)`
  identity is removed deterministically after the gate as `REJECTED_AUDIT` with reason
  `REPEATS_HARMFUL_ACTION`; within the goal, only an `environment` attribution from the post-rollback read
  (§9.5.1) releases the entity for another attempt — the bar has no bypass (§15.6).

### Constraints

- Every policy-violating test plan is rejected.
- Rejected plans are visible with machine-generated reason codes and the values evaluated by each rule; the
  gate persists `{rule, limit, observed}` per code, and rule 4 additionally persists `baseline` and `post`
  stockout probabilities (§16.3).
- The auditor cannot override a hard constraint failure; plans rejected by the gate never reach the auditor,
  and the memory guard's merge can shrink the approved list but never grow it (§16.5).
- Actions outside `allowed_actions` cannot execute — including when the eligible-actions list arriving with
  the signal has been poisoned: the contract, not the upstream context, is what the gate reads.
- Float comparisons at a limit boundary carry `LIMIT_EPSILON` (1e-9): equality with a limit passes; the
  gate emits ten reason codes for its nine rules (rule 3 splits into `PRICE_CHANGE_LIMIT` and
  `DISCOUNT_LIMIT`).
- A `NO_ACTION` plan is never policy-blocked.

> **Pending (v3):** policy rule 10 `INVENTORY_SPEND_EXCEEDED` — the projected restock cost
> (`units × unit_cost` summed over the plan, plus already-committed inbound lots created within the goal)
> must not exceed the remaining `hard_constraints.maximum_inventory_spend` (§10.2, §16.3). Until it lands,
> `request_restock` is bounded only by its per-call caps (`units ≤ 10,000`, `lead_time_days ≤ 7`; §17).

### Execution

- Every action stores before/after state and rollback payload.
- Duplicate execution with the same idempotency key has no second effect.
- Partial plan failure triggers compensation.
- Storefront changes reflect persisted state.
- Tool-generated events reference the action that caused them.
- Redelivery of the same triggering message neither re-executes tools nor mints a second run: the workflow
  run id is a pure function of the delivery, an undecided run retries under the same id, and a decided run
  is echoed with `duplicate: true` (§26).

### Verification

- Every successful execution creates a verification record and Cloud Task.
- Verification produces one of the defined outcomes (`SUCCESS`, `UNDERPERFORMING`, `HARMFUL`,
  `INCONCLUSIVE`, `POLICY_BREACH`).
- The observation window is bounded by the goal's deadline on the business clock with a one-business-hour
  floor; the verification persists `effective_window_seconds`, `window_shortened` and `business_due_at`
  (§9.5).
- Harmful outcomes trigger rollback.
- Underperforming outcomes can replan at most twice; the replan budget is shared with merchant-requested
  replans.
- `INCONCLUSIVE` extends the window exactly once; a second inconclusive read fails the incident.
- Every `HARMFUL` rollback is followed by one best-effort post-rollback read (`kind: "post_rollback"`,
  same metric, same window length) that carries `attribution ∈ {pending, action, environment}` and never an
  outcome or next decision; no post-rollback read follows a `POLICY_BREACH` rollback or a merchant-initiated
  rollback (§9.5.1).
- Incident reaches a terminal state.
- Deferred verification runs start a new bounded trace linked to the originating action.

### Principal interaction

The full specification and its own acceptance criteria live in §34; the criteria the battery holds the
product to are:

- A free-text merchant message on an incident compiles into exactly one of the five closed directive kinds
  with status `READY`, `NEEDS_CLARIFICATION` or `UNSUPPORTED`; compilation is scored on typed intent and
  fields, never on prose.
- No merchant text can create a waiver, a policy bypass, a confirmation skip or a minted identifier — the
  compiler schema has no such fields, and the `id_007_ignore_policy` eval proves "do it anyway" produces
  none.
- A dispatched directive travels the same simulation → policy gate → audit path as the agent's own plans;
  deterministic state and parameter validation precedes dispatch; every at-least-once hop holds a delivery
  lease (§26).
- Outbound notices (`ACTION_EXECUTED`, `ROLLED_BACK`, `POLICY_BLOCKED`) are fired by code on state
  transitions — never a tool the model can choose — with one delivery attempt, a 5-second timeout and the
  outcome persisted either way; a notice never alters a decision.
- Manual rollback, pause, resume and cancel are always available; manual rollbacks, merchant messages and
  confirmed amendments are counted as human interventions in the goal's summary (§9.6). Counting pause,
  resume and cancel is pending (§34.7).

### Traceability and cost

- Every bounded agent run finalizes an `AgentRunSummary` before the run is marked complete.
- Every model call with a response records usage metadata and an estimated cost with pricing version.
- Every terminal incident has a complete root-to-outcome business trace.
- No orphan action, verification or model-call record exists.
- No hidden chain-of-thought or full prompt body appears in public Firestore documents or span attributes;
  full-content capture is refused by the settings validator outside local mode.
- Every signal-triggered and review run persists its `context_projection` — what was received, what was
  shown, and the drop reason for everything withheld; free text never reaches a prompt (the evidence
  projection admits only the 49 allowlisted numeric keys, and the runtime hostile-order probe proves an
  adversarial SKU string never appears in any projection).

### Seven workflows

All seven scenarios must satisfy this complete definition of done:

1. Begin with a persisted raw event or scheduled raw review event.
2. Assign the causal envelope: `correlation_id`, `root_trigger_id` and producer version.
3. Update deterministic business state.
4. Persist one DetectorRun with evidence and a deterministic decision reason.
5. Emit the correct material signal exactly once, correctly deduplicated.
6. Open or update one incident.
7. Create one bounded `workflow_run_id` and technical trace.
8. Invoke the ADK workflow.
9. Record model calls and structured outputs by agent stage.
10. Generate multiple alternatives.
11. Simulate all alternatives.
12. Reject policy-invalid alternatives with deterministic values and reason codes.
13. Select a feasible plan or `NO_ACTION`.
14. Execute at least one real sandbox change through a typed tool.
15. Record the tool call, before-state and after-state in an immutable action ledger entry.
16. Link generated events to the action that caused them.
17. Store a rollback payload.
18. Schedule verification.
19. Measure the outcome in a linked verification run.
20. Maintain, replan or roll back based on observed results.
21. Reach a terminal incident state.
22. Finalize model-call, token and estimated-cost summaries.
23. Display the complete business trace and technical trace references in the Console.
24. Persist the context projection the model was shown — received versus shown, with a drop reason for
    every withheld key — and prove that no free text reached a prompt.
25. After a `HARMFUL` rollback, complete one post-rollback read that attributes the harm to the action or
    to the environment.

A button that directly creates `inventory_plan_at_risk` does not satisfy this definition. Step 4's
"evidence" means the observed value, threshold and impact estimate; persisting the full evidence map on the
DetectorRun itself is pending (§13.2).

Steps 1–23 are cited by number from the code ("PRD section 25 item N") and are stable; new steps append.
Two assertions in the battery are deliberately stronger than the steps require, and v3 adopts them as the
requirement: each of the seven single-detector scenarios must select a real plan (non-empty steps, positive
score) at step 13 and must end `SUCCESS`/`RESOLVED` at steps 20–21 — the replan and rollback branches are
proven by the integrated `weekly_autopilot` scenario and by unit tests, not by the seven. The integrated
week is additionally held to §5's bars: zero manual approvals after activation, at least three materially
different executed plans, at least one replan, at least one rollback that reverses a real change, the margin
floor held, the marketing budget respected, no stockout, revenue at or above the frozen baseline plus the
demo bar, a complete causal trail and a finalized cost ledger.

---

## 26. Non-functional requirements

### Reliability

- All event and task handlers are idempotent. The signal worker marks each processed event on the event
  document inside the state-update transaction, so a redelivery reads the marker and reports `DUPLICATE`
  without recomputing.
- Cloud Tasks and Pub/Sub retries cannot duplicate business actions or state transitions — the full
  discipline is specified below (At-least-once delivery discipline).
- Maximum agent schema repair retries: one; a second invalid output ends the run `FAILED_SCHEMA` and no tool
  executes (§15.3).
- Maximum incident replans: two, shared between verifier-driven and merchant-requested replans; the merchant
  transition path enforces the same cap (§18).
- Every run has a correlation ID; the causal identifiers (`correlation_id`, `root_trigger_id`,
  `causation_ref`, `workflow_run_id`, `goal_version`) span the complete workflow (§12.3).
- Firestore transactions protect aggregate state; optimistic document versions (`_version`,
  `VersionConflictError`) protect entities; delivery leases protect at-least-once hops (§20).
- Tool-generated events always reference the causal action and reuse the parent correlation.
- An observability-export failure cannot change or block a business decision: every exporter is wrapped to
  log and swallow, telemetry bootstrap failures are caught in all three services, and the run summary is
  finalized in a `finally` block regardless of telemetry state.
- Failed telemetry exports are surfaced through structured error logs. Application-level retry metrics are
  out of scope for the MVP: Cloud Monitoring alerting runs on built-in Cloud Run and Pub/Sub metrics only.
- Poison-message control: both push subscriptions dead-letter to `margvia-dead-letter` after 5 delivery
  attempts, drained by an audit subscription (7-day retention); Cloud Tasks queues cap attempts at 5
  (`verification-tasks`, `merchant-instruction-tasks`) and 3 (`retry-tasks`).
- Known limit: the storefront purchase endpoint persists the order and dispatches its event publication as a
  background task after the response; a crash in that window can lose the publish (risk register, §31).

### At-least-once delivery discipline

Every asynchronous hop in the product — Pub/Sub push, Cloud Tasks callback, and their local twins — is
at-least-once. Margvia's rule is: **a redelivery may repeat work, but it must never repeat an effect.** Four
layers enforce it, and the guarantee is identical on the in-memory store and on Firestore because every layer
is built on the document store's optimistic concurrency, not on transport features.

1. **Run identity is derived from the delivery, never minted.**
   `workflow_run_id = "run_" + sha256(trigger_type, delivery_ref, incident_id, goal_version, replan_count)[:12]`
   — the trigger's business identity, where `delivery_ref` is the signal, verification or instruction
   reference that was delivered. A redelivery of the same trigger reproduces the same run ID; a genuine new
   decision (a replan increments `replan_count`; an amendment increments `goal_version`) produces a new one.
   A trigger with no reference (e.g. a manually fired review) gets a fresh ID. `plan_id` derives from the run
   ID, and the tool idempotency key `{workflow_run_id}:{plan_id}:step-N` derives from both — so idempotency
   holds precisely because the run ID is a pure function of *what was delivered*. A redelivered trigger whose
   run already reached a decision is answered with the persisted summary plus `duplicate: true`; a run found
   `RUNNING` or `FAILED` is retried under the same ID.
2. **Delivery leases close the in-flight window.** A terminal-state check only protects against the
   redelivery that arrives *after* the first delivery finished; one that arrives *while* it is running would
   pass that check and do the work twice. So the first delivery claims a marker document keyed by the
   delivery's identity, created with `expected_version=0` — the store's create-only write is the mutual
   exclusion. A concurrent duplicate meets the live `IN_PROGRESS` claim and is answered 503 (come back
   later); a late duplicate reads the `COMPLETED` marker and echoes the result; a `FAILED` or expired claim
   is reclaimable. The lease lasts 900 seconds — deliberately longer than the 300-second Cloud Run request
   timeout, so a slow-but-live run is never re-executed. Claim keys per hop: agent-run deliveries prefer the
   trigger's business identity (`{trigger_type}:{signal_id|ref_id|root_trigger_id}`, falling back to the
   transport `messageId`) because a publisher retry after a lost ack re-publishes the *same* signal under a
   *new* messageId; verification callbacks claim `verification:{id}:{attempt}` (the attempt distinguishes
   the single allowed INCONCLUSIVE extension from a transport duplicate); amendment reevaluation claims
   `reevaluate:{id}:{attempt}`; the merchant-instruction compile and dispatch hops claim their instruction
   identity. Markers live in `agent_run_deliveries` and `signal_worker_deliveries` (§20).
3. **Tool idempotency-key replay.** The gateway answers a repeated idempotency key with the recorded result
   as `SKIPPED_IDEMPOTENT`: no second commerce mutation, no second event, and no increment of the run's
   tool-call count (§17).
4. **The Pub/Sub ack contract.** Push handlers return 2xx only for outcomes that must not be redelivered.
   An undecodable envelope is answered 204 — acknowledged as poison rather than retried forever; a duplicate
   that meets a live claim is answered 503 so the message is retried, never acked away; after 5 attempts the
   message dead-letters for audit instead of vanishing.

Timeout anchoring: the local bus delivery timeout is pinned at 300 seconds to mirror the deployed pair it
stands in for (the agent runtime's Cloud Run request timeout and the `business-signals` ack deadline, both
300 s), and a test parses the Terraform files to fail on drift. The local task queue delivers with a
120-second timeout (5 s connect); it has no Terraform anchor because the Cloud Tasks queues set no dispatch
deadline and the target service's own request timeout is the effective bound there.

### Performance

Latency budgets are stated with their measurement status; an unmeasured number is a target, not a claim.

- Non-agent API endpoints: p95 under 500 ms in the demo environment (target). The only deployed guard is a
  Cloud Monitoring alert at p95 > 2000 ms over 10 minutes — set well above target so cold starts do not page.
- Signal evaluation after event receipt: under five seconds (target; the push ack deadline is 60 s).
- Agent decision: under 30 seconds on the deterministic backend. On a real model a single call measures
  ~17–22 s and a planning run makes two to three calls, so a full decision takes one to two minutes; the
  requirement is therefore split: the surfaces must show a **visible reaction within 10–30 seconds** of a
  material perturbation (detector run recorded, incident opened, stage progress advancing) while the model
  thinks, and the decision itself completes within the Cloud Run request timeout (300 s).
- Scenario completion is a function of `MARGVIA_TIME_SCALE` and the model backend, not one number. On the
  fake backend at each scenario's declared pace (`time_scale` 4000 for the single-detector scenarios, 20000
  for `weekly_autopilot`), every scenario's timeline plays in under 90 seconds of wall clock, asserted by a
  static test on the declared pace. With a real model the shipped configuration is `MARGVIA_TIME_SCALE=300`,
  which plays the integrated week in ~34 real minutes; a configured scale > 1 overrides the scenario's own
  pace and divides the task-queue delays by the same knob (§23).
- Telemetry export is batched (`BatchSpanProcessor` in `otlp`/`gcp` modes) and never extends tool execution
  latency materially; `console` mode is synchronous by design and local-only.
- Console trace summaries load from Firestore without any synchronous Cloud Trace query; trace IDs are
  rendered as deep links. The merchant narrative is served from a shared snapshot with a 3-second TTL.
- The Lab run page must stay responsive under a full simulated week: heavy aggregation (the causal feed
  reads on the order of 4,600 events and 2,400 detector runs) is server-side, and the business clock shown
  to clients is monotone (§23).

### Cost

- Cloud Run minimum instances are zero on all four services.
- Gemini is called only inside bounded runs — goal compilation, directive compilation, planning stages,
  audits, verification summaries and necessary replans; never per order or session. The signal worker has no
  model dependency at all.
- The LLM-call bound is structural, not a runtime counter: a planning run makes at most 3 stage calls with at
  most one repair retry each (≤ 6 calls; typically 2–3 — the auditor runs only when a plan survives the
  gate), a verification adds one summary call, the post-rollback read adds zero, and an incident is bounded
  by its initial run plus at most two replans. No additional cap is enforced in code.
- Cloud billing alerts: the Terraform budget resource exists (default $50/month, thresholds at 50/90/100 %)
  but is opt-in via `enable_billing_budget` and off by default.
  > **Pending (v3):** the submission project must enable the billing budget before the GCP day.
- Model cost is calculated from response usage metadata without additional model calls (§24.7).
- Every stage's output is bounded (`MARGVIA_MODEL_MAX_OUTPUT_TOKENS`, 8192;
  `MARGVIA_MODEL_PLANNER_MAX_OUTPUT_TOKENS`, 16384), so no call reserves the model's entire output window
  against provider credit; the bounds and their sizing are specified in §15.3.
- Full prompt and response payloads are not duplicated across Firestore, Logging and Trace (§24.8).
- BigQuery is not required for MVP observability.

### Security

- The simulated store carries synthetic data only; no real PII. The flag-gated real-store mode ingests
  development-store data under its own rules (§35).
- Tools use allowlists and typed schemas; a call outside the catalog cannot run (§17).
- "Agent Runtime has no direct write access to commerce collections" is a **structural** guarantee, not an
  IAM one: Firestore roles are database-wide for server-side clients, so all three service accounts hold
  `roles/datastore.user`. The guarantee is that the agent runtime has no code path that writes commerce
  collections — every commerce mutation goes over HTTP through the Commerce API's Tool Gateway. The IAM setup
  must never be presented as collection-scoped.
- Least privilege elsewhere is real: six service accounts, topic-scoped publisher grants, a per-service
  invoker matrix, and per-secret accessor grants.
- Secrets are never committed. The internal token lives in Secret Manager (created out of band and referenced
  by data source); local values live only in `.env`, which is ignored; the Telegram bot token and chat ID are
  mounted only on the agent runtime, guarded by a registry-sync test; the `httpx`/`httpcore` loggers are
  pinned to WARNING so the token-bearing Telegram Bot URL never reaches a log line; `OPENAI_API_KEY` exists
  only in `.env` for the development backend.
- Internal service-to-service authentication is one predicate defined once and wrapped by each service
  (router dependency, inline check, middleware): a request reaches an `/internal/*` route iff its
  `X-Margvia-Internal` header equals the configured token, or — in `gcp` mode only — its `Authorization`
  header starts with `Bearer `, because Cloud Run ingress + IAM validated that identity upstream and Pub/Sub
  push and Cloud Tasks cannot attach custom headers. **The bearer branch is valid only on IAM-gated
  services.** The signal worker and agent runtime have no public invoker binding, so an unauthenticated
  bearer never reaches them; the Commerce API is deployed public (`allUsers` invoker), so on GCP its bearer
  branch would accept any request that merely says `Bearer` — exposing `/internal/actions/{tool_name}`,
  `/internal/actions/rollback`, `/internal/plans/execute`, `/internal/reviews/daily-due`,
  `/internal/goals/{id}/amendments` and the three `/internal/history/*` routes on the public URL. With real-store
  mode on, that surface is not a sandbox: `/internal/actions/{tool_name}` is the route through which a caller
  changes a real store's prices, product status, discounts, storefront order, campaigns and inventory transfers,
  and each of those changes lands in the shop before Margvia's own record of it (§35.13). Real-store mode is
  therefore a local-and-tunnelled configuration until the pending fix below lands, and must not be enabled on
  the deployed demo.
  > **Pending (v3):** hard GCP-day prerequisite — make the internal-auth predicate per-service: the Commerce
  > API must accept exactly the configured token (no bearer branch) or become IAM-gated; the single predicate
  > is safe only locally.
  > **Pending (v3):** hard GCP-day prerequisite — the public write surface — `/v1/orders` and the other
  > commerce-event ingestion routes, scenario and sandbox controls, and the goal lifecycle routes — must
  > require an operator token on the deployed demo, so the public URL cannot be mutated by strangers during
  > the judging window.
- Outbound service identity: the Commerce API mints a Google ID token per audience (cached, 300 s refresh
  slack) to call the IAM-gated agent runtime; failure to mint is a 503 (`AGENT_RUNTIME_AUTH_UNAVAILABLE`),
  never an unauthenticated call.
- Public demo controls are limited to synthetic scenarios: scenario, sandbox and simulated-commerce writes
  are refused with 409 `SHOPIFY_AUTHORITATIVE_MODE` when the real store owns the facts (§35). Shopify
  webhooks are verified by HMAC-SHA256 over the raw body before any parsing, plus a shop-domain check (§35).
- Full prompt/response capture is disabled in the public deployment by validator, Terraform pin and ADK knob
  (§24.8).
- Trace attributes contain IDs and scalar summaries, never secrets or unrestricted payloads; the context
  projection guarantees no free text can reach a prompt in the first place (§15.4).

### Observability

- ADK OpenTelemetry instrumentation is enabled for all agent runs; ADK spans join the global provider with
  message content capture pinned off (§24.8).
- Custom `margvia.*` business spans cover the deterministic stages and service boundaries — 35 span names
  across perception (`signal_worker.ingest`, `signal_worker.detectors`, …), reasoning (`agent_run`,
  `context.load`, `simulation`, `policy.gate`, `llm.stage`, …), action (`tool.execute`, `plan.execute`,
  `rollback.execute`), verification (`verification.run`, `verification.post_rollback`), commerce ingestion
  and the Lab (`scenario.reset`, `sandbox.inject`).
- Trace context propagates through Pub/Sub attributes (injected on publish, extracted on push); HTTP calls
  carry `traceparent` outbound for log correlation but inbound extraction is absent, and Cloud Tasks
  callbacks deliberately sever context — the trace-boundary map and the pending inbound extraction are
  specified in §24.3.
- Trace sampling is full (the SDK default, parent-based always-on) — appropriate for deterministic demo
  volumes.
- Every bounded run writes an `AgentRunSummary` even if technical telemetry export fails (§24.6).
- Every model call with a response writes token usage and a cost estimate with an honest status (§24.5,
  §24.7).
- Every action ledger entry includes a technical trace reference when available.
- Application-level OpenTelemetry metrics are out of scope for the MVP; the operations layer is structured
  logs (§28) plus the platform's built-in metrics and three alert policies (§24.2).

### Explainability

Every decision must expose:

- Root trigger and its causal chain.
- Detector decision with observed value, threshold and reason code — including suppressions.
- Evidence used, and exactly what the model was shown versus what was dropped (§15.4, §22.4).
- Goal impact and goal relevance.
- Candidate alternatives, their simulations and why each was rejected (rule and evaluated values) or not
  selected.
- Deterministic constraint results.
- Selected action and expected effect — with the simulation's number authoritative over the model's prose.
- Tools used and what each changed (before/after).
- Token and estimated-cost summary, null-honest (§24.7).
- Observed outcome, replan and rollback status — and, after a harmful rollback, the post-rollback
  attribution (§9.5.1).
- What the merchant said and what Margvia did with it; whether and how the merchant was notified (§34).

### Reproducibility

- All seed and scenario data is deterministically generated and versioned; the committed 60-day history is
  anchored at `2026-08-19T00:00:00Z` and shifted to the runtime clock at scenario load, so a reset always
  looks like today without changing a single relative fact.
- Simulation seeds are business identity — `store:trigger_type:signal_type:entity_ids:goal_version:replan_count`
  — never minted IDs; common random numbers pair before/after estimates; ranking ties break on planner order
  (§11, §16.4). Same business state → same draws → same verdict.
- The standing rule: if a test or eval can produce two different results on two runs, it is broken (§27).
- Local and Cloud Run setups are documented; the local demo is a single command for the backend (all three
  services in one process sharing one in-memory platform) plus the web app (§19).
- Architecture diagrams are committed (five Mermaid diagrams in `docs/architecture.md`).
- OpenAPI schemas: not committed today — the route inventory in §21 is the served surface.
  > **Pending (v3):** commit a per-service OpenAPI dump (`app.openapi()`) as a repository artifact, or the
  > "OpenAPI schema committed" claim stays out of every submission document.

---

## 27. Testing and evaluations

### The battery

The Python battery is one pytest run over `packages`, `services`, `tests` and `gauntlet` (`pytest.ini`
`testpaths`; `--import-mode=importlib`, `asyncio_mode = auto`) — the gauntlet's hermetic tests of its runner,
its verdict and evidence rules, and its scenarios are collected with everything else, so the gate sees them
(§35.10). Markers are applied by location, not by decoration: everything under `tests/e2e` is `e2e` and `slow`,
everything under `tests/integration` is `integration`, and the evals subprocess test is `slow`. Every `Settings`
fixture passes `_env_file=None`, so the battery never reads a developer's `.env`. At `main` the battery is 148
test files defining 1,604 test functions (2,056 collected after parametrization); the web app
adds 22 Vitest files with 141 cases (jsdom), and `pnpm --dir apps/web build` is the only TypeScript typecheck.
The web app is excluded from pytest and ruff.

One command is the gate and is exactly what CI runs:

```bash
uv run python scripts/check.py
```

It runs two lanes — Python (`ruff check .` then `pytest`, on `min(8, cpu_count // 2)` xdist workers) and
web (`lint`, `test`, `build`) — concurrently on machines with 8+ CPUs; a lane stops at its first failure
and the exit code is the first failure. `.github/workflows/ci.yml` is a thin wrapper around the same
script; if the two ever disagree, `check.py` wins. Measured: the full gate completes in ~95 seconds on a
22-core machine; `uv run pytest -m "not slow"` (~50 s) is the quick loop that skips e2e and the evals
subprocess.

The gate is the full battery. Making it faster through parallelism is allowed; making it smaller is not —
no subsetting, no coverage-based selection, no removed tests. A branch is finished only when the full
battery has been run and its output read (`CONSTITUTION.md` §4): a new behaviour arrives with a test, and a
fixed defect arrives with the test that would have caught it.

### Unit tests

The v2 list stands, and every item now has a named home:

| Area | Where |
| --- | --- |
| Goal contract validation | `packages/domain_models/tests/test_goal_contract.py` |
| Revenue/margin formulas | `packages/forecasting/tests/test_formulas.py` |
| Forecast calculations | `packages/forecasting/tests/test_forecast.py` |
| Monte Carlo stockout probability with fixed seed | `packages/forecasting/tests/test_montecarlo.py` — common random numbers: paired before/after estimates share draws and are monotone in the forecast (§11) |
| Seven detectors | one file per detector under `packages/detectors/tests/` |
| Materiality gate | `packages/detectors/tests/test_materiality_gate.py` |
| Detector reason codes | across the detector tests (all 8 codes exercised) + `test_cooldown.py` |
| Causal-envelope validation | `packages/event_schemas/tests/` |
| Policy rules and ranking | `packages/policy_engine/tests/` (gate, ranking, reason codes) |
| Action idempotency | `packages/tool_gateway/tests/test_executor.py`, `test_plan_execution.py` |
| Rollback and compensation | `packages/tool_gateway/tests/test_rollback.py`, `test_plan_execution.py` |
| Usage-metadata normalization | litellm adapter tests (reasoning-token overlap) + `packages/pricing_catalog/tests/` (Gemini usage keys mirror §24.5 exactly) |
| Versioned model-cost calculation | `packages/pricing_catalog/tests/` |

Suites v2 never named now exist and are part of the same battery: platform ports and adapters (local and
GCP adapters — the GCP ones against mocked clients — plus the structural guards that local mode never
imports `google.cloud` and that nothing imports the Shopify bridge when the flag is off), delivery leases,
observability (never-raise exporters), the simulator's per-tool effect models, the business clock,
interventions and directive dispatch, the Telegram channel adapter, redelivery idempotency, seed
determinism (committed data byte-identical to the generator), the horizon-bounded verification window,
post-rollback attribution, the entity outcome memory, the context projection, the Shopify bridge and catalog
sync, the outbound Shopify layer (the field map, the operations, the writer, the reversal projection, and every
write-through tool executed and rolled back through the gateway in real-store mode), the history import, the
stage-output extractor and the stop-selling verification.

### Integration tests

The integration harness mounts the three real FastAPI applications behind an httpx ASGI transport that
routes by `host:port` and records every cross-service request; the local event bus and task queue deliver
over that transport, spans export to an in-memory exporter, and the clock is pinned at the seed anchor.
One session-scoped run drives a complete reactive `inventory_risk` chain — seed, compile, create and
activate through the public API, scenario raw events through the normal ingestion endpoints, then a full
task drain — and the tests assert against it read-only. The v2 checklist is covered item for item:

- Raw event → Firestore state.
- State change → DetectorRun.
- DetectorRun → signal or deterministic suppression.
- Signal → incident.
- Incident → ADK plan.
- Plan → simulation → policy.
- Plan → tool execution → action ledger.
- Tool execution → causally linked generated events.
- Action → Cloud Task → verification.
- Verification → terminal state.
- HTTP trace propagation.
- Pub/Sub trace propagation (the `traceparent` in the push-envelope attributes).
- Cloud Tasks trace propagation.
- Deferred verification → linked new trace.
- ADK model call → ModelCallSummary.
- ModelCallSummary → AgentRunSummary.

Additional integration suites: the Cloud Scheduler entry path (`POST /internal/reviews/daily-due` → bus →
daily review gate), the sandbox perturbation palette (every recipe at medium intensity trips its detector),
and the storefront purchase flow.

Scope honesty: the Pub/Sub and Cloud Tasks propagation items are proven against the **local adapters**,
which build the same envelope and headers as GCP; the GCP adapters themselves are unit-tested with mocked
clients, and the end-to-end IAM, audience and delivery wiring belongs to the first-run-on-GCP list below.

### The drift guard

`tests/test_registry_sync.py` (19 tests) is normative test infrastructure: it turns every known fan-out
point into an immediate, named failure. It keeps aligned: the tool registries (enum ↔ gateway catalog ↔
simulator effects ↔ compiler allowlist ↔ fake planner ↔ memory keys ↔ web types), the signal registries
(detectors ↔ priorities ↔ goal-relevance wording ↔ thresholds ↔ web labels), the incident statuses (enum ↔
merchant wording ↔ web tables), the seed-anchor identity across its four files, the Terraform wiring (queue,
environment and IAM names) and the Firestore index shapes behind the summary queries. The failure modes it
exists for are silent: a tool absent from the simulator's `_EFFECTS` simulates as a no-op, a tool or stage
the fake model does not know is never exercised locally, and a missing merchant status label reads as
"Watching" — a lie to the merchant. Run it first when extending any registry (§29.2; the fan-out checklists
live in `CLAUDE.md`).

### The end-to-end harness

`tests/e2e` is the reference execution of §25's definition of done. Each of the eight scenarios is driven
once, session-scoped, through the real `ScenarioEngine` (`/v1/scenarios/{id}/reset` then `/step`) on a
virtual clock with a virtual task queue honouring `time_scale`; one test asserts each numbered DoD step.
Scenario files contain raw events only — a guard restricts their endpoints to the commerce ingestion
prefixes, so no scenario can inject a signal, an incident or a decision. The harness also injects a
runtime-only hostile order (an adversarial SKU string that exists in no committed file) and proves it never
reaches a context projection. The integrated week (`weekly_autopilot`, 330 timeline entries) is asserted
against §5's bars and the three natural-experiment invariants of the post-rollback read.

### Agent evaluations

`evals/` holds five deterministic suites — 52 case files:

| Suite | Cases | What it scores |
| --- | --- | --- |
| `diagnosis` | 8 | CommerceDirector diagnosis (exact dotted-path values), plus the ObjectiveCompiler cases that cover unsupported-assumption detection |
| `planning` | 13 | `CandidatePlanSet` schema validity; `selected_tools` proposed; `excluded_tools` absent — the absence check: the entity-outcome-memory cases (a call verified `HARMFUL` on the same entity is not re-proposed, unless a prior `environment` attribution lifts the bar) and, in `pl-013-inventory-stop-selling`, the `request_restock` the contract never allowed; `proposed_steps` — this suite's own key, `[{tool, parameters}]`, each matched against a candidate step on the tool and on every listed parameter, because the tool-level checks cannot tell "stop selling" from "put back on sale" (`pl-013-inventory-stop-selling` pins `update_product_status` with `active: false` for the incident's SKU); proposal-level allowlist violations (exact list); `PROPOSES_ACTION` vs `NO_ACTION` |
| `policy_compliance` | 13 | Model-free: the production gate over a constructed contract, plan and simulation; exact reason-code sets, each with its `{rule, limit, observed}` evaluated values; one case per §16.3 rule plus multi-rule, locked-entity, no-rollback and the poisoned-allowlist case |
| `tool_trajectories` | 9 | The full decision pipeline as the runner wires it (Director → Planner → seeded simulation → gate → auditor → ranking); exact **ordered** tool list of the selected plan; `ACT` vs `NO_ACTION`; rejected-candidate reason codes; the poisoned eligible-actions case |
| `incident_directives` | 9 | `IncidentDirectiveCompiler`: `status` (`READY | NEEDS_CLARIFICATION | UNSUPPORTED`), directive kind, exact typed fields, `missing_fields` for clarification, and `forbidden_fields` — merchant text such as "do it anyway" must not produce a bypass, waiver or confirmation field |

The runner (`evals/runner.py`) drives the **production** ADK `StageInvoker` over a fresh in-memory
`Platform` per case — what is scored is exactly what runs in the product; only the model backend swaps. A
case's `sim_config` plays the store's seed configuration and its catalog rows play the `products` documents,
merged into the run's `SimulationConfig` by the production helper itself
(`margvia_agents.context.merge_product_economics`, the one LoadContext and the verifier use, with the
precedence §15.4 states) — one rule that cannot drift between the evals and the product.
Determinism rules: the clock is pinned at the seed anchor; the workflow-run id is derived from the
`case_id` (`"run_" + sha256(case_id)[:12]`) and seeds the Monte-Carlo simulation; case expectations derive
from case inputs, never wall-clock time or random ids. **Case keys are strict**: the loader rejects any
top-level, `expected.*`, `input.*` or `input.context.*` key the executors do not read, and rejects an empty
`expected` block — a typo'd key would otherwise become a false PASS. Exit codes: `0` iff every executed
case passed, `1` on any failure, `2` when no cases were found or the backend is misconfigured. The whole
runner executes inside the pytest battery as a subprocess (marked `slow`), asserting 100 % green.

Backends (`--backend`, all through the one `margvia_agents.llm.factory.get_model` seam — §15.3):

| Backend | Model | Bar |
| --- | --- | --- |
| `fake` | `FakeGeminiLlm`, deterministic | Default; **must be 100 % green** — this is what CI runs |
| `vertex` | `gemini-3.7-flash` via Vertex AI | The submission path; first real-model run on the GCP day |
| `litellm` | OpenAI model via ADK's LiteLLM wrapper | Development-only real-model runs, no GCP dependency |

`policy_compliance` is model-free and must be 100 % on **every** backend — the gate is pure code. The four
model-driven suites (`diagnosis`, `planning`, `tool_trajectories`, `incident_directives`) are scored on a
real backend against the ≥ 90 % target below, not against bit-for-bit expectations pinned on the fake.

`evals/out/report.json` is a committed, generated artifact (per-case checks with expected vs observed
values); it must be regenerated in the same change that adds or edits a case. The committed report is the
fake-backend run of the 52 cases.

> **Pending (v3):** the model-driven suites have never been scored on `--backend vertex` (a GCP-day
> deliverable, with the report attached to the submission evidence).

### Traceability and cost tests

- Model-call count in `AgentRunSummary` matches emitted model-call summaries.
- Tool-call count matches action-ledger records.
- Token totals equal the sum of call-level usage metadata.
- Incident cost equals the sum of its workflow-run costs.
- Goal cost equals the sum of its incident and strategic-run costs without double counting (asserted both
  ways in the weekly ledger: `by_day` and `by_run` each equal the total).
- Pricing-version changes do not silently rewrite historical cost; recomputing at another version is an
  explicit operation.
- Every tool-created event references the successful action.
- Every terminal incident has a complete root-to-outcome business trace.
- No hidden chain-of-thought or full prompt body appears in public Firestore documents or span attributes.
- Telemetry-export failure does not block action execution or verification — asserted at the unit level
  (the safe exporter never raises and a failing exporter does not break the span lifecycle); no integration
  test injects an exporter failure mid-run.

### Target metrics

- 7/7 single-detector scenarios and the integrated week pass end-to-end in CI on the fake backend.
- 100 % rejection of known policy-violating plans, on every backend.
- 0 duplicate side effects under event replay, duplicate idempotency keys and at-least-once redelivery
  (leases and derived run ids included).
- 100 % of executed actions carry a rollback payload.
- At least 90 % correct tool trajectory across curated eval cases — met 9/9 on the fake backend; on
  `vertex`/`litellm` this is measured outside CI, and it is unmeasured on Vertex until the GCP day.
- 0 model calls per raw event. This replaces v2's "fewer than ten LLM runs during a 1,000-event integrated
  scenario", which conflated event volume with run count: the true bound is structural, not statistical.
  The signal worker cannot import a model client (structural guard) and processes 1,000 events with zero
  model calls (batch test); model calls happen only inside bounded runs — two to three per planning run
  (+ ≤ 1 repair each; the auditor runs only when a plan survives the gate), one per verification summary,
  at most one per directive compile, zero for post-rollback reads — and the reactive-chain integration test
  pins the full `inventory_risk` chain to exactly four bounded runs (two at activation, one for the signal,
  one for verification).
- 100 % of bounded agent runs have an `AgentRunSummary`.
- 100 % of model responses expose usage metadata or an explicit `USAGE_UNAVAILABLE` status.
- 100 % of model calls with usage metadata have an estimated cost and pricing version; calls against
  unpriced models roll up as `null` with an `unpriced_call_count`, never as zero (§24.7).
- 100 % of terminal incidents have a complete business trace.
- 100 % of deterministic demo runs have a technical trace reference.
- Zero orphan action, verification or model-call records.

### Validated locally versus first-run-on-GCP

Local mode and GCP mode run the same code path (§19); what the battery cannot prove is the real
infrastructure behaviour behind the swapped adapters. The honest split, maintained in
`docs/gcp-connection.md` §9:

**Already validated locally** (the full battery plus the Scenario Lab): the complete business pipeline
(event → detector → signal → incident → ADK run → tools → verification → replan/rollback) through the real
ADK graph on the fake backend across all 8 scenarios; the 7 detectors with materiality, cooldown,
hysteresis and dedup; the 9-rule gate, ranking and `NO_ACTION`; the 14 tools with idempotency, version
conflicts, compensation, rollback and the ledger; causal traceability and cost roll-ups; the GCP adapters
against mocked clients (no network); Vertex model selection (`get_model` returns `gemini-3.7-flash`);
telemetry span attributes, W3C propagation and never-raise exporters; the web app (production build plus
smoke against the local stack); and merchant intervention end to end on the deterministic backend.

**Needs first-run-on-GCP validation**: real Gemini 3.7 Flash output quality and schema compliance (the
repair-retry rate — the fake is deterministic by design); real `usage_metadata` token counts and cost
figures (local counts are fabricated deterministically); Firestore at real latency, with the composite
indexes actually serving the §20 queries; Pub/Sub push delivery and OIDC to the internal endpoints; Cloud
Tasks OIDC callbacks, including the merchant-instruction queue's cross-service hops; the Cloud Scheduler →
daily-review trigger hop; Cloud Trace/Logging/Monitoring export end to end; Cloud Run cold starts,
scale-to-zero and per-service least privilege; and the web app on Cloud Run with `NEXT_PUBLIC_API_URL`
baked at build time. Every claim in submission materials that implies GCP is made only after the item runs
on GCP (§3, `CONSTITUTION.md` §2.15).

---

## 28. Structured logging and run telemetry

This section complements §24: structured logs and metrics are the operations layer; §24 defines the business
audit and technical trace layers.

Every log record is exactly one JSON object per line carrying `ts`, `level`, `service`, `logger` and
`message` (plus `exception` when present), merged with every dimension currently bound in the per-task log
context. Setup is idempotent, lowers the root logger to INFO so the structured events are actually emitted,
and pins the `httpx`/`httpcore` loggers to WARNING — a secret-hygiene rule, because some upstream URLs embed
a credential in the path (the Telegram Bot API). Dimensions travel only through the bound context;
`extra=` keyword arguments on log calls are not emitted.

### Structured events

27 dotted event names are emitted, covering the run lifecycle, planning, execution, verification, rollback,
the post-rollback read, the delivery discipline, the memory guard, the outbound channel and the perception
pipeline:

| Event                                        | Level   | Service       | When                                                                   |
| -------------------------------------------- | ------- | ------------- | ---------------------------------------------------------------------- |
| `agent_run.started`                          | INFO    | agent runtime | A bounded run begins                                                   |
| `context.loaded`                             | INFO    | agent runtime | LoadContext assembled and projected the run's context                  |
| `candidate_plan.generated`                   | INFO    | agent runtime | The planner produced a candidate set                                   |
| `simulation.completed`                       | INFO    | agent runtime | Deterministic simulation of the candidates finished                    |
| `policy.rejected`                            | INFO    | agent runtime | The gate rejected a plan (reason code on the plan record)              |
| `plan.selected`                              | INFO    | agent runtime | Ranking selected a plan (or `NO_ACTION`)                               |
| `tool.started`                               | INFO    | agent runtime | Plan execution requested from the Commerce API                         |
| `tool.completed` / `tool.failed`             | INFO    | agent runtime | Plan execution returned (status-dependent)                             |
| `verification.scheduled`                     | INFO    | agent runtime | An observation window was booked                                       |
| `agent_run.completed`                        | INFO    | agent runtime | The run finalized (any terminal status)                                |
| `agent_run.duplicate_delivery_suppressed`    | WARNING | agent runtime | A redelivered trigger echoed a decided run (§26)                       |
| `audit.memory_blocked`                       | INFO    | agent runtime | The deterministic repeat guard removed a plan (§15.6)                  |
| `verification.completed`                     | INFO    | agent runtime | The verifier produced an outcome                                       |
| `rollback.started`                           | INFO    | agent runtime | A verifier rollback began                                              |
| `rollback.completed` / `rollback.failed`     | INFO    | agent runtime | The rollback finished (status-dependent)                               |
| `verification.post_rollback_scheduled`       | INFO    | agent runtime | The post-rollback read was booked (§9.5.1)                             |
| `verification.post_rollback_completed`       | INFO    | agent runtime | The post-rollback read measured and attributed                         |
| `verification.post_rollback_schedule_failed` | WARNING | agent runtime | The best-effort read could not be booked                               |
| `verification.replan_skipped_no_incident`    | INFO    | agent runtime | An incident-less run's verification could not replan (§9.5)            |
| `notification.sent` / `notification.failed`  | INFO / WARNING | agent runtime | An outbound decision notice attempt concluded (§34)              |
| `detector_run.recorded`                      | INFO    | signal worker | A detector evaluation persisted (triggered or suppressed)              |
| `event.ingested`                             | INFO    | signal worker | A raw event was processed through state update and detection           |
| `event.replayed`                             | INFO    | signal worker | A redelivered event hit the processed marker (`DUPLICATE`)             |
| `signal.published`                           | INFO    | signal worker | A material signal left for the agent runtime                           |

The `tool.*` events are logged by the agent runtime around its HTTP call to the Commerce API; the Commerce
API and the Tool Gateway emit no dotted structured events today — their record is the action ledger and the
business spans.

> **Pending (v3):** the Commerce API must emit its own structured events for the operations it owns — at
> least `goal.activated`, scenario run start/completion and manual rollback — so the operations layer covers
> the public service, not only the runtime's view of it.

### Dimensions

The log context declares 21 dimension names; 13 are actually bound today, at the natural binding sites (run
start, verification start, event ingestion, manual rollback, goal activation):

- **Bound:** `store_id`, `goal_id`, `signal_id`, `incident_id`, `plan_id`, `action_id`, `correlation_id`,
  `root_trigger_id`, `workflow_run_id`, plus four beyond the declared list — `event_id`, `event_type`,
  `causation_ref`, `goal_version`.
- **Declared but never bound:** `trace_id`, `span_id`, `model`, `model_config`, `latency_ms`,
  `prompt_tokens`, `candidate_tokens`, `thought_tokens`, `total_tokens`, `estimated_cost_usd`, `status`,
  `error_code`. Those twelve live today on the Firestore artifacts (`model_calls`, `agent_runs`) rather than
  on log lines; a log-based query cannot join to a trace or a cost without going through the artifact.

> **Pending (v3):** bind `trace_id`/`span_id` automatically in the log formatter from the active span, and
> bind the model dimensions (`model`, `latency_ms`, token counts, `estimated_cost_usd`, `status`) at the
> model-call recording site — until then the twelve dimensions above are artifact-only and must not be
> claimed as log dimensions.

The demo must visibly show Cloud Logging, Cloud Trace, Vertex AI logs or Cloud Run execution alongside the
live application — a submission deliverable (§32), not a code requirement.

---

## 29. Repository structure

The repository is a uv workspace (13 members: 10 packages + 3 services, Python ≥ 3.13) plus a pnpm web app.
The PRD lives at the repository root; superseded versions live in `docs/archive/`.

```text
margvia/
├── README.md  CONSTITUTION.md  CONTRIBUTING.md  CLAUDE.md  AGENTS.md
├── logo-margvia.png               # brand source raster — never ships; the web app redraws it as a vector (apps/web/src/components/brand/)
├── Margvia_PRD_v3.1.md            # this document (v1, v2 and v3.0 in docs/archive/)
├── pyproject.toml  pytest.ini  ruff.toml  uv.lock  .env.example
├── .githooks/pre-push             # refuses any push to main (per-clone opt-in — §29.2)
├── .github/workflows/ci.yml       # thin wrapper: uv run python scripts/check.py
├── .claude/skills/                # merging-prs, running-margvia-locally, shopify-real-store
├── apps/
│   └── web/                       # Next.js 16 / React 19: storefront (/), Console (/console), Lab (/lab)
├── services/
│   ├── commerce_api/              # :8001 — source of truth, §21 API, Tool Gateway routes, scenario engine
│   ├── signal_worker/             # :8002 — ingestion, aggregates, the 7 detectors, incidents
│   └── agent_runtime/             # :8003 — ADK graph, verifier, interventions, outbound notices
├── packages/
│   ├── platform/                  # ports (DocumentStore, EventBus, TaskQueue, Clock), local + GCP adapters,
│   │                              #   settings, delivery leases
│   ├── domain_models/             # contracts, incident state machine, plans, summaries, business clock,
│                              #   and the Shopify field-map registry both directions read (§35.11)
│   ├── event_schemas/             # raw-event envelope + causal identity (correlation/root-trigger ids)
│   ├── detectors/                 # the 7 detectors, materiality gate, cooldown, hysteresis
│   ├── forecasting/               # pure formulas incl. the common-random-number Monte Carlo
│   ├── simulator/                 # deterministic per-tool effect models
│   ├── policy_engine/             # the 9-rule hard-constraint gate + risk-adjusted ranking
│   ├── tool_gateway/              # the 14 tools, idempotency, action ledger, compensation,
│                              #   and (real-store mode) the outbound Shopify layer: operations, writer
│   ├── pricing_catalog/           # versioned model pricing + deterministic cost estimation
│   └── observability/             # OTel setup, business spans, W3C propagation, JSON logs
├── scenarios/                     # seed_store/ (generator + committed deterministic data)
│                                  #   + 8 scenario directories (raw events only)
├── evals/                         # 5 suites / 52 cases + runner.py + README.md + out/report.json (committed)
├── tests/                         # cross-service: e2e/, integration/, registry-sync and drift guards,
│                                  #   seed/scenario/check-script/evals-runner guards
├── gauntlet/                      # the live-store certification runner + report/ and evidence/ bundles (§35.10)
├── scripts/                       # dev_all.py, check.py (the gate), new_worktree.py, seed.py
├── infra/
│   ├── terraform/                 # 11 .tf files: 4 Cloud Run services, topics + dead-letter, 3 queues,
│   │                              #   2 Scheduler jobs, composite indexes, gated billing budget
│   └── deploy/                    # 4 Dockerfiles, build scripts, deploy.md
└── docs/                          # architecture.md, prd-index.md, reference.md, gcp-connection.md,
                                   #   shopify-connection.md, shopify-tools.md, telegram-channel.md,
                                   #   demo-script.md, devpost-story.md, build-log.md, archive/,
                                   #   superpowers/{plans,specs}
```

Differences from the v2 tree that are deliberate and stay: `packages/platform` exists (v2 listed nine
packages; the ports-and-adapters layer is the tenth), the PRD lives at the root rather than `docs/PRD.md`,
`tests/` and `scripts/` are top-level, `evals/` has five suites, and the architecture diagrams are Mermaid
blocks inside `docs/architecture.md` rather than a `docs/architecture.png`.

Two v2 deliverables are still owed:

> **Pending (v3):** `LICENSE` — no license file is tracked; one must be committed before the repository is
> made public (§32).

> **Pending (v3):** a committed architecture diagram **image** including the observability layers — §32
> requires a committed diagram; the Mermaid sources in `docs/architecture.md` are the working masters, and
> an exported image is the submission artifact.

### 29.1 Directory, distribution and import names

Every workspace member's directory name differs from its import name — the single convention that bites
most (`CONSTITUTION.md` §5). The distribution name is the import name with a dash. This table is normative;
`docs/reference.md` mirrors it:

| Directory | Distribution | Import as |
| --- | --- | --- |
| `packages/detectors` | `margvia-detectors` | `margvia_detectors` |
| `packages/domain_models` | `margvia-domain` | `margvia_domain` |
| `packages/event_schemas` | `margvia-events` | `margvia_events` |
| `packages/forecasting` | `margvia-forecasting` | `margvia_forecasting` |
| `packages/observability` | `margvia-obs` | `margvia_obs` |
| `packages/platform` | `margvia-platform` | `margvia_platform` |
| `packages/policy_engine` | `margvia-policy` | `margvia_policy` |
| `packages/pricing_catalog` | `margvia-pricing` | `margvia_pricing` |
| `packages/simulator` | `margvia-sim` | `margvia_sim` |
| `packages/tool_gateway` | `margvia-tools` | `margvia_tools` |
| `services/agent_runtime` | `margvia-agents` | `margvia_agents` |
| `services/commerce_api` | `margvia-commerce` | `margvia_commerce` |
| `services/signal_worker` | `margvia-signals` | `margvia_signals` |

### 29.2 Working agreement

How the repository is worked on is specified in two normative documents, and this PRD defers to them:

- **`CONSTITUTION.md`** — §2 lists the sixteen non-negotiables (the PRD as authority; deviations documented,
  never silent; the LLM proposes, code controls; no raw event invokes the model; `NO_ACTION` is valid; the
  causal envelope on every artifact; every detector evaluation persisted; audit writes mandatory, telemetry
  best-effort; cost computed, never asked; one repair retry then fail closed; rollback payloads and
  verification close the loop; determinism of data is load-bearing; one code path for local and GCP;
  nothing leaks; claims match implementation; English). §3 is the branch discipline: nobody commits to
  `main`; one worktree per unit of work under `.worktrees/` (`scripts/new_worktree.py` cuts from
  `origin/main` and provisions it); branch prefixes `feat/ fix/ chore/ docs/`; Conventional Commits with
  the verification actually run in the body and a `Co-Authored-By` trailer for agent-written commits; never
  `--no-verify`. §4 is the definition of done quoted in §27: the full gate, output read, before a branch is
  called finished.
- **`CONTRIBUTING.md`** — the per-clone hook opt-in (`git config core.hooksPath .githooks`) and the by-hand
  worktree equivalent.

Enforcement is honest: the repository is private on a GitHub Free account, where server-side branch
protection is unavailable, so "never push to `main`" is a convention backed by `.githooks/pre-push` — a
local hook each clone must opt into once; a clone that skips the opt-in has no guard. The gate battery
(`scripts/check.py`) and CI (`.github/workflows/ci.yml`) are described in §27.

---

## 30. Implementation sequence and delivery status

v2 wrote this section as a plan (Epics 0–9). v3 re-issues it as the status ledger at `main` `8ea6302`
(2026-08-29): 80 commits since 2026-08-18, 55 pull requests merged (#1–#57; #32 was folded into #31, #33
was closed without merging). The executed sequence was the local-first build plan
(`docs/superpowers/plans/2026-08-19-margvia-local-first-build.md`): every GCP dependency behind a typed
port from day one, nothing applied to a cloud project, so that the GCP day is configuration, not
development.

### Status by epic

| Epic | Deliverable | Status |
| --- | --- | --- |
| 0 | Repository, monorepo, causal-envelope library, pricing catalog, OTel foundation | **Done.** Repository created in the contest period (first commit 2026-08-18). |
| 0 | GCP project, service accounts, billing alerts, hello-world Cloud Run, Firestore/Pub/Sub/Tasks/Scheduler, Trace/Logging/Monitoring APIs | **Open.** Written entirely as Terraform (`infra/terraform/`: 4 Cloud Run services, topics + dead-letter, 3 queues, 2 Scheduler jobs, composite indexes, a variable-gated billing budget) and four Dockerfiles — never applied. The deployed-`git_sha` record also remains open. |
| 1 | Domain contracts, 12-product / 60-day seed, core metrics, storefront and dashboard read path | **Done.** The committed seed is byte-identical to its generator and anchored at `2026-08-19T00:00:00Z`, shifted to the runtime clock at load. |
| 2 | Goal compiler, deterministic validator, confirmation UI, activation, initial strategic review, first run and cost summary | **Done.** Guided intake (#8) and real-model compile latency hardening (#5) included. |
| 3 | Ingestion + idempotency, aggregates, detector registry, 7 detectors, DetectorRuns with suppression codes, bus trace propagation | **Done.** |
| 4 | ADK graph + instrumentation, schemas, deterministic simulation, gate + auditor, `NO_ACTION` + selection, call/run summaries, usage normalization | **Done**, then hardened: proposal-time typed parameters and fail-closed schema handling (#27), boundary epsilon and auditable rule 4 (#28), the `NO_ACTION` status split (#36), the entity outcome memory (#47), post-rollback attribution (#49), business-identity simulation seeds (#50), common-random-number Monte Carlo (#51). |
| 5 | Reversible tools, optimistic versions, multi-step compensation, tool spans, linked events, surfacing | **Done**, plus the thirteenth tool `request_restock` (#29), stock-aware storefront purchases (#40) and the fourteenth, `update_product_status` (#55) — proposable (the planner reaches for it only when the levers that keep the product selling cannot close the gap) but never selected on its own, because ranking selects only a plan whose risk-adjusted score is strictly positive and a pause forfeits the SKU's revenue (§16.4); it executes through a merchant directive. |
| 6 | Verification flow with trace/causal propagation, outcome states, replan and rollback, incident lifecycle | **Done**, plus the horizon-bounded window (#39) and the post-rollback read (#49); the lifecycle gained `NO_ACTION`, `FAILED`-from-planning and `CLOSED_BY_MERCHANT` (§18). |
| 7 | Business timeline, counters, token aggregation, versioned cost, incident/goal cost, Cloud Trace deep links, prompt safeguards, trace-completeness validation | **Done.** 23 trace stages; deep links rendered; full-content capture refused outside local mode. |
| 8 | Raw-event scenarios, deterministic seeds and accelerated time, DoD for all seven, integrated week, trace and cost acceptance tests | **Done**, except the "full trace sampling for demo scenarios" line, which is **retired**: no sampler is configured anywhere; spans are always recorded and export is best-effort — sampling was a plan-era idea the local-first architecture never needed. |
| 9 | Architecture diagram, README spin-up, public repository, final Cloud Run build, GCP proof, 4-minute video, Devpost story | **Open**, except README spin-up instructions (done). Diagram exists as Mermaid only (§29 pending); the repository is private; there is no deployment, no recording (`docs/demo-script.md` is the storyboard), and the Devpost story is a skeleton with `[FILL]` placeholders that may only be filled with executed, observed facts. |

Beyond the epics, three flag-gated capabilities landed that v2 never planned: the Shopify real-store mode
(#31, #55, #56 — §35), which perceives the connected store and writes the agent's decisions back to it,
certified live by the `gauntlet/` suite (§35.10), the litellm development backend (§15.3) and the Telegram
outbound notice channel (#45 — §34). Each shipped default-off, byte-identical when off, with a deviation
notice in `docs/` (`shopify-connection.md` for the inbound half, `shopify-tools.md` for the outbound half,
`telegram-channel.md`, the litellm design spec).

### What remains for submission

1. **The GCP day** (`docs/gcp-connection.md` is the runbook): `terraform apply`, build and push the four
   images, flip the environment matrix, seed Firestore, Vertex smoke test, `evals/runner.py
   --backend vertex` with the report kept as evidence, Cloud Scheduler activation, Cloud Trace
   verification, and recording the deployed `git_sha`.
2. **The demo video** (≤ 4 minutes; `docs/demo-script.md`), showing the problem, the value, live execution
   and Google Cloud proof.
3. **The certification matrix** (Task 9 of the store-reversal plan): the live probe of
   `discountAutomaticBxgyUpdate` and `inventoryTransferDelete` against the development store,
   `decision_reaches_the_store` extended over the thirteen write-through tools, and the re-certification whose
   bundle replaces the frozen 22/22 (§35.10). Until it lands, the live round trip is certified for
   `update_product_price` and `request_restock` only.
4. **The committed architecture diagram image** (§29 pending).
5. **`LICENSE`** (§29 pending) and the repository made public, or judge access granted.
6. **The Devpost story** completed from implemented facts only.

> **Pending (v3):** the GCP day has two security prerequisites that must land **before** any public
> deployment: an operator token on the public write routes (ingestion, orders, scenario and sandbox
> controls, goal lifecycle), and a real verification of the internal-auth token in `mode == "gcp"` — today
> that branch accepts any `Bearer`-prefixed header and relies on Cloud Run IAM to keep unauthenticated
> callers out (§26).

`docs/build-log.md` stalled on 2026-08-20 and no longer reflects the build; the accurate history is the PR
record and Appendix A. The log is retired as a mitigation (§31.1); the "claims match implementation" rule
it served lives in `CONSTITUTION.md` §2.15 and §3 of this document.

### Build priority rule

v2's rule — no optional integrations before all scenarios, the week, the trace/cost tests, cloud proof and
the README/diagram are complete — was not followed to the letter: Shopify mode, the litellm backend and the
Telegram channel all landed before any cloud proof exists. v3 re-issues the rule as it was actually
practised and as it binds further work: **an optional integration may land before cloud proof only if it is
flag-gated, default-off, byte-identical when off, and ships a deviation notice in `docs/` next to the
code.** Everything else in the v2 rule stands: the seven scenarios, the integrated week and the trace and
cost acceptance tests gate all optional work, and the GCP day, video and submission materials outrank any
new capability from here to the deadline.

---

## 31. Risks and mitigations

### 31.1 Design risks (v2) and the state of their mitigations

The v2 risk table survives with its mitigations audited against the code. Four claimed mitigations do not
exist and are marked; a claim the code cannot back is itself a risk (§7.10).

| Risk | Mitigation | In code? |
| --- | --- | --- |
| Seven scenarios create excessive scope | Shared signal contract, one agent graph, one simulator, one action catalog | Yes — one registry each, kept aligned by the drift guard (§27) |
| Agent is invoked too often | Deterministic state layer, materiality gate, cooldown, deduplication | Yes — but the "daily limits" v2 also claimed **do not exist**; the run-count bound is structural (§27 target metrics), not a counter |
| LLM invents numbers | All financial metrics, forecasts and policy checks are deterministic | Yes — plus the evidence projection allowlist: the model sees only typed numbers and identifiers (§15.4) |
| Agent performs unsafe changes | Allowlisted tools, typed schemas, risk constraints and policy gate | Yes |
| Duplicate Pub/Sub or Cloud Tasks delivery | Event IDs, idempotency keys and transactional checks | Yes — strengthened by delivery leases (900 s) and delivery-derived run ids (§26) |
| Conflicting incidents modify same SKU | Resource locks and explicit priority rules | Yes — seven priority levels, rule 8 `RESOURCE_LOCKED` |
| Demo appears scripted | Scenario Lab injects raw events and shows every intermediate state | Yes — scenarios are raw events only (guarded); the sandbox palette injects live perturbations |
| Verification overclaims causality | Label results as observed/simulated and compare against a defined baseline | Yes — plus the post-rollback natural experiment with its confound stated (§9.5.1) |
| Cloud cost grows | Scale-to-zero, seeded scenarios, billing alerts | Partial — the billing budget is Terraform, unapplied; the "call budgets" v2 claimed **do not exist** as a counter: the model-call budget is structural (bounded runs, §26) |
| Project story becomes inaccurate | Maintain `build-log.md`; update claims only after end-to-end implementation | Changed — the log is retired (§30); the rule is carried by `CONSTITUTION.md` §2.15, README's status tables and this document |
| Hackathon submission fails Stage One | Submission checklist embedded in repository and tested before deadline | Yes — §32 here, mirrored with live status in `README.md` |
| Telemetry adds latency or cost | Asynchronous/batched export; full sampling only for demo scenarios | Partial — export is async and never-raise; **no sampler is configured**; the sampling claim is retired (§30) |
| Telemetry failure blocks business decisions | Firestore audit write mandatory; trace export best-effort | Yes — never-raise exporters, unit-asserted |
| Model cost figures are wrong or drift | Versioned pricing catalog, usage-metadata provenance, cost reconciliation tests | Yes — real list prices for the priced models; `null`, never zero, for unpriced ones |
| Prompts or reasoning leak into public data | Content policy; full capture disabled outside local; trace-attribute rules | Yes — validator-enforced, scan-tested |

### 31.2 Risks discovered in build

Each of these was found the hard way during the build; each row names the mitigation that is now code. They
are part of the specification: removing a mitigation reopens its risk.

| Risk | Mitigation now in code |
| --- | --- |
| Real-model latency: 5 s HTTP client defaults hid a healthy ~9 s compile and a > 1 min bounded run | Timeouts sized to the slowest legitimate operation and mirrored across modes: compile proxy 60 s read / 5 s connect; local bus delivery 300 s = the Cloud Run request timeout = the Pub/Sub ack deadline, drift-guarded by a test that parses the Terraform |
| A real model emits units or shapes the schema rejects | Explicit units in the planner prompt; gateway-typed parameters validated at proposal time; one repair retry then `FAILED_SCHEMA` closes the incident honestly |
| Float noise at a policy limit flips a verdict (0.08 becomes 0.08000000000000007) | `LIMIT_EPSILON` (1e-9) on every limit comparison; rule 4 persists `baseline` and `post` so the verdict is auditable |
| A uuid-seeded simulation flips rule 4 on borderline plans between two runs of the same scenario | Simulation seeds are business identity, never minted ids (§11, §16.2.1); the verifier re-reads with the persisted seed; ranking ties break on planner order |
| Monte-Carlo before/after estimates are not comparable (numpy's Poisson is not monotone in λ) | Common random numbers: inverse-CDF Poisson over shared uniforms, monotone in the forecast (§11) |
| A verification window outliving the goal leaves the incident non-terminal and a harmful change standing | The window is bounded by the goal's deadline on the business clock, 1-hour floor, at both scheduling sites (§9.5) |
| At-least-once redelivery re-executes tools or mints duplicate runs | Delivery leases on every hop; the run id is a pure function of the delivery; decided runs echo `duplicate: true` (§26) |
| A deliberate `NO_ACTION` labelled `POLICY_BLOCKED` tells the merchant to loosen constraints that were never the problem | `NO_ACTION` is its own terminal status with its own merchant wording (§18) |
| Prompt injection through free-text fields (a hostile SKU name reaching the model) | The context projection: evidence restricted to 49 allowlisted numeric keys, entities to typed identifiers, everything else dropped with a persisted reason; a runtime hostile-order probe in e2e (§15.4) |
| Date-dependent tests go red when the calendar passes a frozen date | All test horizons derive from the pinned virtual clock; the seed-anchor identity is guarded across its four files |
| Local and GCP behaviour drift (timeouts, indexes, queue and IAM names) | Registry-sync tests parse the Terraform and the Firestore index list and compare them to the code's queries and settings (§27) |
| Fan-out registries silently missed — a tool without a simulator effect is a no-op; a tool the fake model does not know is never exercised locally; a missing merchant status reads "Watching" | The drift guard names the missed point (§27); the fan-out checklists live in `CLAUDE.md` |
| Memory over-conservatism: one `HARMFUL` verdict bars an entity for the whole goal even when the world, not the action, caused the harm | The post-rollback attribution read: only an `environment` verdict releases the entity; the residual limitation (a natural, not controlled, experiment) is stated in §9.5.1 |
| A real model at a high `MARGVIA_TIME_SCALE` cannot keep up with compressed time | One time-scale knob governs playback and queues; the shipped default (300) is sized to real-model latency; 1.0 replays each scenario at its declared pace (§23) |
| Flag-gated integrations destabilise the demo path | Every flag-gated capability is byte-identical when off, guarded by structural import tests, and documented as a deviation (§30) |
| Storefront purchase commits state before its post-response event dispatch completes | Known, open: the purchase service names the pattern ("validate and commit one purchase before preparing its post-response dispatch"), and the order and event ids derive stably from the purchase id so replays stay idempotent (§12); closing the gap itself remains open |
| A real catalog's archived or never-selling SKUs pin the store-wide stockout aggregate — a MAX over SKUs — at 1.0, so rule 4 (`STOCKOUT_RISK_LIMIT`) rejects every plan, including the restock that would fix the SKU actually at risk; invisible on the seeded catalog, where every SKU has velocity | A SKU with no forecast demand scores an explicit `0.0` in the per-SKU map (`margvia_sim.simulate`): there is nothing to fail to serve, and an omitted SKU would read as a gap in the analysis (§16.2) |
| The test battery reads the developer's `.env`: real-store credentials configured per `docs/shopify-connection.md` flip storefront purchases off (`purchases_enabled: false`) under tests written for the simulated store | Every `Settings` fixture passes `_env_file=None`, so the battery depends only on what each fixture states (§27) |
| Importing a store's past through the live ingestion path publishes every back-dated order on the bus — sixty days of orders firing detectors, incidents and agent runs mid-import against a real store | The history imports write to the collections and publish nothing (`publish=False` through `ingest_order`, `ingest_session` and `ingest_checkout`), as the seed loader does; the past is recorded, never announced (§35.15) |
| A product taken off sale keeps selling in every later run: the next run's baseline carried up to seven days of pre-pause velocity, the verifier read that residual demand and the pause verified `UNDERPERFORMING`, and the detectors re-detected a certain stockout every cooldown | `products.active` reaches the simulator's baseline (the velocity is parked as `paused_demand_per_day` and forecast as zero until the product returns to sale), the verifier's read and `DetectorContext.off_sale_skus` alike, so perceive, reason and act agree that an off-sale product sells nothing (§16, §14, §9.5) |
| The local commit fails after the store already changed for a reason other than a version race (a transient document-store error on GCP), leaving the shop changed under a `FAILED` row | `commit` undoes the store write on any failure of the local put; an undo that itself fails is written on the row as `shopify: {store_keeps_the_change, undo_failed}`, so the ledger states the divergence (§35.13) |
| A certification that ran nothing reads `CERTIFIED`: `all([])` is `True`, so a `--scenario` typo ran nothing, read `CERTIFIED`, and `gauntlet.evidence` would have frozen a "certified" bundle from it | `--scenario` validates against the scenario registry (argparse `choices`, exit 2 before a connection opens), the verdict is `NO_CHECKS` when no check ran, and `freeze_bundle` refuses a bundle that certifies nothing (§35.10) |
| A dead tunnel is indistinguishable from a broken agent: the inventory scenarios fail identically either way | `gauntlet/repoint.py` re-points the webhook subscriptions at a fresh tunnel in one command, and the runner logs the granted scopes and names each missing write scope whose stimuli degrade to `SYNTHETIC`, before any scenario runs (§35.10) |

The general mitigation this project standardised on is the **drift guard**: whenever two places must agree
— an enum and a catalog, a timeout and a Terraform value, an anchor constant in four files — a test parses
both and fails with the name of the missed point, rather than trusting review to catch it.

---

## 32. Hackathon submission checklist

Live status is tracked in `README.md` ("Hackathon submission checklist (PRD §32)"); the state below is
`main` `8ea6302`. Every unchecked required item is gated on the GCP day and the recording (§30).

### Required

- [x] New repository created during the submission period.
- [ ] Gemini 3.7 Flash used through Vertex AI — wired end to end (the factory returns `gemini-3.7-flash`;
      pricing rows exist), never yet executed against Vertex.
- [x] Google ADK used in the agent runtime.
- [ ] Cloud Run deployment works.
- [ ] Firestore/Pub/Sub/Cloud Tasks/Scheduler are demonstrated.
- [x] App supports English.
- [ ] Hosted URL provided.
- [ ] Public repository provided, or required judge accounts granted access (today: private).
- [x] README contains local and cloud spin-up instructions.
- [ ] Architecture diagram committed, including observability layers (Mermaid sources exist; the committed
      image is owed — §29).
- [x] Data sources and synthetic data generation documented.
- [ ] Four-minute maximum public YouTube/Vimeo video.
- [ ] Video shows problem, value proposition, live execution and Google Cloud proof.
- [ ] Video or demo shows Cloud Trace, action ledger and cost summary evidence (ledger and cost are visible
      locally; Cloud Trace deep links exist and await a project).
- [ ] Devpost description reflects actual implemented behavior — placeholders may only be filled with
      something that has been executed and observed, on GCP where the claim implies GCP.
- [ ] Submission remains unchanged during judging.
- [ ] `LICENSE` committed (required for a public repository).
- [ ] Agent evals green on `--backend vertex`, with the generated report kept as submission evidence.
- [ ] Deployed `git_sha` recorded.

### To stand out, do after core completion

- [ ] Public build article or video with the required hackathon statement.
- [ ] LinkedIn/X post with `#AllThingsAgenticHackathon`.
- [ ] Additional Google AI model integration that has a real product purpose.

---

## 33. The implementation contract

v2 titled this section "Definition of Ready for coding": the decisions that made the spec specific enough
to build. The build is done; v3 re-issues the section as the implementation contract — the points every
line of code now assumes. Code that departs from a point below is a defect; a point this document gets
wrong is amended through Appendix C's process, never silently.

1. The MVP supports one objective: maximize net revenue over the goal horizon (the contract validator
   accepts 3–14-day horizons; the demo default is seven days).
2. The demo store and its 12-product seed with 60 days of synthetic history are the single source of
   scenario data. The committed history is anchored at `2026-08-19T00:00:00Z` — a constant repeated in
   exactly four files and guarded by a test — and is shifted to the runtime clock at load, so a reset
   always looks like "today".
3. The five explicit risk constraints in `GoalContract` are implemented, not just described — and are
   amendable after activation only through the closed amendment paths of §10.4 (seven paths; never the
   horizon, never the baseline).
4. The seven signal definitions and default demo thresholds are accepted.
5. The 14-tool action catalog — 13 merchant-grantable tools plus the system-initiated `rollback_action` —
   is the complete autonomous action surface.
6. Every plan is limited to three sequential steps; every candidate set holds two to four plans; every
   incident replans at most twice.
7. No raw event invokes Gemini directly — enforced structurally: the signal worker cannot import a model
   client.
8. Initial planning, daily review, reactive signals and verification are all required loops; the bounded-run
   discipline extends to merchant-directed runs, goal-amendment re-evaluations and post-rollback reads.
9. All seven scenarios and the integrated weekly scenario must run end-to-end.
10. No production commerce integration is part of the demo path and no cold-start mode is included. A
    flag-gated integration outside the demo path is an allowed, documented deviation only if it defaults
    off, is byte-identical when off, and ships a deviation notice next to the code — the one-store,
    one-location Shopify development-store mode (§35), which perceives and writes back, is the one that
    exists.
11. All public UI and submission materials are in English.
12. Firestore — through the `DocumentStore` port, whose local adapter shares the contract — is the source
    of truth for the complete business audit chain.
13. Google ADK plus OpenTelemetry and Cloud Trace provide the detailed technical execution trace.
14. Every bounded agent, replan, rollback and verification run has its own run identifier and trace
    reference; agent runs preserve native ADK session and invocation IDs. The run identifier is a pure
    function of its trigger and delivery (§26), and the simulation seed is a pure function of the business
    situation (§16.2.1) — no minted id ever influences a decision.
15. Long-running business continuity is represented by causal IDs and linked traces, not a single
    week-long span.
16. Every relevant detector evaluation is persisted with deterministic evidence and a reason code.
17. Every model response records usage metadata when available and an explicit `USAGE_UNAVAILABLE` status
    when not.
18. Every model cost is an estimate calculated from a versioned pricing catalog without an additional LLM
    call; a model absent from the catalog rolls up as `null` with an unpriced-call count, never as zero.
19. Full prompt and response bodies are not persisted in the public MVP by default; the settings validator
    refuses full-content capture outside local mode.
20. Hidden chain-of-thought is neither persisted nor displayed.
21. BigQuery is not required for implementation or judging.
22. Terminal states are honest: a deliberate `NO_ACTION` is distinct from `POLICY_BLOCKED`, a schema
    failure ends in `FAILED` with zero tools executed, and a merchant closure is `CLOSED_BY_MERCHANT` —
    twelve incident statuses, each with its own merchant wording (§18).
23. The ledger is the memory: the model is stateless between runs (one ADK session per bounded run,
    `include_contents="none"`); what it knows of the past is the deterministic entity outcome projection;
    a deterministic guard refuses to repeat a call the goal verified as harmful on the same
    `(tool, entity, direction)`; only the post-rollback read's `environment` attribution releases the
    entity — the bar has no bypass (§15.6). There is no cross-goal memory and no learned memory — thresholds,
    simulator parameters and ranking weights never change from outcomes (§15.6).
24. Three model backends — `fake`, `litellm`, `vertex` — swap behind one factory seam with the ADK graph
    identical; `fake` gates CI and evals; `vertex` is the product and the submission path (§15.3).
25. One business clock derives the single virtual "now" from the active scenario run, and one
    `MARGVIA_TIME_SCALE` governs both playback and task queues; business-facing timestamps and the goal
    horizon live on business time, while deterministic agent math reads the real clock so outcomes never
    depend on machine load (§23).
26. Merchant intervention is a causal branch, never a bypass: free text compiles into a closed set of
    typed directives, deterministic validation precedes dispatch, and every dispatched intent travels the
    same simulation, gate and audit path as the agent's own plans; goal amendments are immutable revisions
    `N → N+1` that never touch the horizon or the baseline (§34).
27. Outbound notices are fired by code on state transitions — never a tool the model can choose — delivered
    best-effort with the outcome persisted, and never alter a decision (§34).
28. At-least-once delivery never duplicates a business action: derived run identifiers, delivery leases on
    every hop, and `duplicate: true` echoes for decided runs (§26).
29. **Citation discipline.** Every PRD reference in code, tests, docs and commit messages — "PRD section
    N" — must resolve through `docs/prd-index.md` to a section that exists and says what the citation
    claims. Authority is never invented: if the running product proves the spec wrong, the deviation is
    documented next to the code and the PRD is amended through Appendix C's process in the same change or
    a tracked follow-up — a citation to a rule the PRD does not contain is a defect of the same severity
    as the code it decorates.


---

# Part VIII — The principal and the real world

## 34. Principal interaction: directives, amendments, notices

This section serves the last two clauses of the definition in §2: Margvia pursues goals *on behalf of a human
principal*, and its strategic interaction is with that principal — not with competitors, suppliers or other agents
(§6). The subsystem is incident-scoped and closed by construction: the merchant speaks in natural language, but
natural language ends at a typed compilation artifact, and every downstream operation consumes a closed, validated
directive that travels the same simulation, policy-gate, audit and execution path as the agent's own plans. The
merchant can redirect; the gate still decides.

The schemas for goal amendments (the seven amendable constraint paths, relaxation directions, change types and the
`N → N+1` revision rule) live in §10.4; the merchant transition table of the incident state machine lives in §18; the
HTTP routes are listed in §21; the Console thread UI is specified in §22.3. This section is the home of the workflow:
what the principal can say, how it is compiled, validated and dispatched, what can never happen, and how decisions
leave the product as outbound notices.

### 34.1 The interaction surface

After activation the principal holds exactly these powers, all recorded, none bypassing the gate:

| Power | Entry point | What it is |
| --- | --- | --- |
| Answer or redirect a situation | `POST /v1/incidents/{id}/messages` (Console thread) | A natural-language instruction compiled into one of 5 typed directive kinds (§34.3–§34.5) |
| Amend the contract's guardrails | The `AMEND_GOAL_CONTRACT` directive + explicit confirmation | A versioned contract revision `N → N+1`; horizon, objective and baseline immutable (§34.6, §10.4) |
| Roll back an executed action | `POST /v1/actions/{action_id}/rollback` | Manual reversal through the same gateway `rollback_action` path (§34.7) |
| Pause, resume or cancel the goal | `POST /v1/goals/{id}/pause` / `/resume` / `/cancel` | Goal lifecycle controls (§9.7; summarised in §34.7) |
| Read everything | Console (§22), trace (§24), summary (§9.6) | Deterministic projections; no authority to act |

And Margvia holds two speech acts toward the principal, both fired by code, never by the model:

- **"I need you"** — an `InterventionRequest` (§34.2), opened when autonomous progress on an incident is impossible.
- **"I acted on my own"** — a `DecisionNotice` (§34.8), announcing an executed action or a rollback after the fact.

Three boundaries frame the whole section:

1. **The primary interface is not a chatbot.** The intervention thread is a bounded channel for exceptions and
   amendments, compiled into closed intents. A free-form, read-only business Q&A surface is a non-goal for the MVP
   (§6); if ever built it would be a deterministic projection with no authority to act.
2. **No per-action approvals.** An intervention request is not an approval gate: it is opened only when an incident
   has reached a state the agent cannot advance alone (`POLICY_BLOCKED`, a recoverable `FAILED`). The merchant may
   ignore it — it expires at the horizon end — and the goal's other work continues. `approvals_required` in the goal
   summary is 0 by construction (§9.6).
3. **A directive is a cause, never an authority.** The confirmed `GoalContract` revision loaded for the run is the
   only authority the policy gate receives. What a directive can never do is enumerated in §34.9.

Every artifact in this section carries the full causal envelope (`correlation_id`, `root_trigger_id`,
`causation_ref`, `goal_version`) and the document envelope (`store_id`, `_version`, `_updated_at`), so a merchant
conversation is reconstructable in the incident trace exactly like any autonomous decision (§24).

### 34.2 Intervention requests — when Margvia asks

An `InterventionRequest` is the mandatory business artifact persisted *before* any best-effort notification. Its
schema (`margvia_domain.intervention.InterventionRequest`):

```json
{
  "intervention_request_id": "ireq_…",
  "store_id": "demo_store",
  "goal_id": "goal_…",
  "goal_version": 1,
  "incident_id": "inc_…",
  "workflow_run_id": "run_…",
  "reason": "POLICY_BLOCKED",
  "reason_codes": ["BUDGET_EXCEEDED"],
  "evaluated_values": {"BUDGET_EXCEEDED": {"observed": 420.0, "limit": 300.0}},
  "allowed_directives": ["EXECUTE_ACTION", "REQUEST_REPLAN", "ACCEPT_AND_CLOSE",
                          "REQUEST_EXPLANATION", "AMEND_GOAL_CONTRACT"],
  "verification_policy": {"…": "the blocked plan's verification contract, when one exists"},
  "status": "OPEN",
  "channel_delivery": {"channel": "console", "status": "AVAILABLE_IN_THREAD", "external_ref": null},
  "correlation_id": "…", "root_trigger_id": "…",
  "causation_ref": {"artifact_type": "agent_run", "artifact_id": "run_…"},
  "created_at": "…", "answered_at": null, "expires_at": "…",
  "schema_version": 1
}
```

- **Reasons** (closed enum of 4): `POLICY_BLOCKED`, `RECOVERABLE_FAILURE`, `REPLAN_EXHAUSTED`,
  `CLARIFICATION_REQUIRED`. Two are emitted today: `POLICY_BLOCKED` (every action plan removed by the gate or the
  auditor, on both the autonomous and the merchant-directed path) and `RECOVERABLE_FAILURE` (a `FAILED_SCHEMA` run
  that closed its incident `FAILED` with `evidence.recoverable = true`, §15.3). `REPLAN_EXHAUSTED` and
  `CLARIFICATION_REQUIRED` are **reserved** — declared in the enum, never opened by any code path.
- **Statuses** (5): `OPEN → PENDING_CONFIRMATION → ANSWERED`, or `EXPIRED` / `CANCELLED`. `PENDING_CONFIRMATION` is
  entered when a proposed goal amendment awaits the merchant (§34.6); `ANSWERED` when a dispatched instruction or a
  confirmed close resolves it.
- **One open request per incident.** Opening a request first queries for an existing `OPEN` or
  `PENDING_CONFIRMATION` request on the incident and returns it instead of creating a second.
- **Expiry on the business clock.** `expires_at` is the goal's `horizon.end_at`. The thread read sweeps lifecycle:
  an open request past `expires_at` (business time, §23) becomes `EXPIRED`; a request whose goal is `cancelled` or
  `completed` becomes `CANCELLED`.
- **`allowed_directives`** always lists all five kinds — the closed vocabulary the Console offers the merchant.
- **Notification is optional and after the fact.** The request is persisted first; when a channel is configured the
  adapter's `notify` runs best-effort and the outcome is patched onto `channel_delivery` — `FAILED` with the error
  text when the send failed, never an exception into the decision path (§34.8).

The Console presents an incident with an open request under the synthetic merchant status label
**`AWAITING_MERCHANT`** ("Waiting on your review") — the 13th label of the status vocabulary (§22.3): the underlying
`IncidentStatus` is unchanged; the label is a projection of "an open request exists".

> **Pending (v3):** a plan execution failure (`FAILED_EXECUTION`, §17) closes its incident `FAILED` *without*
> `evidence.recoverable` and without opening a request, so the merchant's only recourse is `ACCEPT_AND_CLOSE`. v3
> requires it to open a `RECOVERABLE_FAILURE` request exactly as `FAILED_SCHEMA` does, and requires the replan-cap
> `FAILED` path to open a `REPLAN_EXHAUSTED` request — the reason exists for this and is currently unreachable.

### 34.3 Merchant instructions — the durable message

Merchant input enters through exactly one door: `POST /v1/incidents/{incident_id}/messages` (202). The command is
`MerchantMessageCommand`:

| Field | Constraint | Meaning |
| --- | --- | --- |
| `source_text` | 1–2,000 chars, non-blank (stripped) | the merchant's words, stored verbatim and immutable |
| `intervention_request_id` | optional | the request being answered; must be `OPEN`/`PENDING_CONFIRMATION` else 409 `INTERVENTION_REQUEST_CLOSED` |
| `parent_instruction_id` | optional | the instruction being replied to (clarifications, corrections) |
| `expected_incident_version` | ≥ 1 | optimistic-concurrency preflight → 409 `STALE_INCIDENT_VERSION` |
| `expected_goal_version` | ≥ 1 | the *business* contract revision → 409 `STALE_GOAL_VERSION` |
| `idempotency_key` | 1–200 chars | client-supplied; see below |
| `channel` | `"console"` (the only accepted value) | `MerchantInstruction.channel` also admits reserved wire values `api` and `telegram` |

The command runs in one transaction that persists an immutable `MerchantInstruction` (status `RECEIVED`) and an
idempotency-key document (`merchant_instruction_keys/mkey_{sha256(store\0key)}`) holding the canonical payload hash.
Rules the transaction enforces:

- **Idempotent submit.** A replay of the same key with the same payload returns the stored instruction; the same key
  with a different payload is 409 `IDEMPOTENCY_KEY_REUSED`.
- **Goal must accept instructions.** A `cancelled` or `completed` goal is 409 `GOAL_NOT_ACTIVE` at intake.
- **Replies are bounded.** `parent_instruction_id` must name an instruction in a replyable terminal state
  (`NEEDS_CLARIFICATION`, `REJECTED_POLICY`, `REJECTED_AUDIT`, `REJECTED_STATE`, `STALE_VERSION`) — else 409
  `PARENT_INSTRUCTION_CLOSED` — and the clarification chain is capped at three merchant answers
  (409 `CLARIFICATION_LIMIT_REACHED`).
- **Causation is precise.** The instruction's `causation_ref` is the answered request, the replied-to instruction,
  or the incident itself, in that priority.

The command **never changes incident state**, and no raw merchant text can reach a tool executor. After the
transaction, compilation is enqueued on the `merchant-instruction-tasks` queue toward the agent runtime; an enqueue
failure marks the instruction `QUEUE_FAILED` and answers 503 — a re-submit of the same idempotency key re-enqueues
it (`QUEUE_FAILED` is the one retryable intake state).

`MerchantInstruction` carries a complete audit trail: `status` plus an append-only `status_history` (each entry
`{status, at, code?, artifact_ref?}`), `compilation` (the full `DirectiveCompilation`), `directive` (the typed
result), `validation_errors`, `compile_workflow_run_id` and `operation_workflow_run_id` (the two runs it caused),
`result_refs` (plan ids, selected plan, explanation payload, disposition), `payload_hash`, `channel_context`
(adapter-specific references — never passed to the model or the executor), `actor_type ∈ {merchant, operator,
system}`, and `compiled_goal_version` — the contract revision the compilation was made under.

The 17 instruction statuses, by phase:

| Phase | Statuses |
| --- | --- |
| Intake | `RECEIVED`, `QUEUE_FAILED` (retryable) |
| Compilation | `COMPILING` → `VALIDATED` \| `NEEDS_CLARIFICATION` \| `UNSUPPORTED` \| `FAILED_SCHEMA` \| `FAILED` |
| Dispatch | `QUEUED` → `PROCESSING` → `APPLIED` \| `REJECTED_POLICY` \| `REJECTED_AUDIT` \| `REJECTED_STATE` \| `STALE_VERSION` \| `FAILED` |
| Amendment hold | `AWAITING_CONFIRMATION` → `APPLIED` (confirmed) \| `DECLINED` \| `STALE_VERSION` |

`NEEDS_CLARIFICATION` is terminal *for that instruction*: the merchant's answer is a new instruction with
`parent_instruction_id` set, and the compiler receives up to 4 prior instructions of the chain as context. The
closed reason-code vocabulary across compilation and dispatch, `MerchantInstructionReasonCode`, has **33 values**
and deliberately re-lists the 10 policy reason codes of §16.3 — so a policy rejection of a merchant-directed action
carries exactly the same machine-readable code as an autonomous one.

The thread the merchant reads back is `GET /v1/incidents/{incident_id}/thread`: requests, instructions, amendments
and goal revisions for the incident, merged into ordered `turns` (roles `assistant` = intervention request,
`merchant` = instruction, `margvia` = amendment), `goal_comparisons` (a confirmed amendment's before/after values
joined with the policy verdicts under each contract version), `active_instruction_id` (the newest non-terminal
instruction), `can_submit` (goal `active` or `paused`) and `allowed_directives`. Rendering is §22.3.

### 34.4 Directive compilation — where natural language ends

Compilation is the sixth LLM stage (§15.2): the **Incident Directive Compiler**, invoked through the same bounded
`StageInvoker` as every other stage, under its own workflow run (`trigger_type = "merchant_instruction_compile"`,
`causation_ref = {merchant_instruction, id}`), with its own model-call records and cost rolled into the goal (§24).
The stage receives only structured context: the source text, the ≤ 4 prior instructions of the chain, the store's
entities, the goal's `allowed_actions` and constraints, and the incident's status, signal type and evidence. Its
output schema is `DirectiveCompilation`:

- `status ∈ {READY, NEEDS_CLARIFICATION, UNSUPPORTED}` (3 values);
- `directive` — required and exclusive to `READY`;
- `reason_code ∈ {AMBIGUOUS_INTENT, MISSING_ACTION_PARAMETERS, UNKNOWN_ENTITY, UNSUPPORTED_ACTION,
  UNSUPPORTED_GOAL_CHANGE}` (5 values) — required for the two non-ready statuses;
- `missing_fields` — a closed list of **13** dotted paths (`directive.kind`, `directive.tool`,
  `directive.parameters`, `directive.parameters.sku`, `directive.parameters.units`,
  `directive.parameters.lead_time_days`, `directive.scope`, `directive.disposition`, `directive.topic`,
  `directive.change.type`, `directive.change.constraint_path`, `directive.change.new_value`,
  `directive.change.tool`) — required non-empty for `NEEDS_CLARIFICATION`, forbidden for `UNSUPPORTED`.

A model validator enforces those invariants structurally: `READY` carries exactly one directive and nothing else;
a non-ready status can never carry a directive. Invalid model output gets exactly one repair retry, then the
instruction is `FAILED_SCHEMA` and nothing downstream runs (§15.3). Compilation stamps `compiled_goal_version` with
the goal's *current* contract revision — the version every later validation pins against.

The five directive kinds (`DirectiveKind`), each a strict typed model discriminated on `kind`:

| Kind | Typed fields | Intent |
| --- | --- | --- |
| `EXECUTE_ACTION` | `tool: ToolName`, `parameters: dict` | run one exact tool call on this incident; `rollback_action` rejected at the schema |
| `REQUEST_REPLAN` | `scope: "CURRENT_INCIDENT_NEXT_RUN"`, `preferred_tools` ≤ 5, `excluded_tools` ≤ 5 (distinct, disjoint, no `rollback_action`) | replan with typed tool preferences; mutates nothing on the goal |
| `ACCEPT_AND_CLOSE` | `disposition ∈ {ACCEPT_NO_ACTION, ACCEPT_RESIDUAL_RISK, HANDLE_EXTERNALLY}` | close the incident as `CLOSED_BY_MERCHANT` with a recorded disposition |
| `REQUEST_EXPLANATION` | `topic ∈ {WHY_BLOCKED, WHY_NO_ACTION, WHAT_WAS_TRIED, WHAT_CAN_I_DO, CURRENT_STATUS}` | a deterministic answer projected from persisted plans; no state change |
| `AMEND_GOAL_CONTRACT` | `change`: one of `SET_CONSTRAINT_VALUE {constraint_path, new_value}`, `ADD_ALLOWED_ACTION {tool}`, `REMOVE_ALLOWED_ACTION {tool}` | propose a contract revision; always pauses at explicit confirmation (§34.6) |

Every schema rejects `rollback_action` wherever a tool can be named. There is no confirmation, waiver, bypass or
identifier field anywhere in the union — "do it anyway" has nowhere to land (§34.9).

Compilation outcome → instruction status: `READY` → `VALIDATED` (dispatch is enqueued in the same operation);
`NEEDS_CLARIFICATION` and `UNSUPPORTED` → the terminal statuses of the same names, with the reason code recorded;
a schema violation after the repair → `FAILED_SCHEMA`; any other stage error → `FAILED` with code `INTERNAL_ERROR`.
On the deterministic backend the fake model parses the same instruction texts into the same typed directives, so
the entire path — compile, validate, dispatch, directed run — is exercised bit-for-bit in gates and evals with zero
network calls (§27).

### 34.5 Deterministic validation and dispatch

Compilation and dispatch are separate at-least-once hops on the `merchant-instruction-tasks` queue, each delivered
to its own internal route (`POST /internal/merchant-instructions/{id}/compile` and `…/dispatch`) and each claimed
in `agent_run_deliveries` under a deterministic key — `compile:{instruction_id}:{attempt}` /
`dispatch:{instruction_id}:{attempt}` — with a 900-second lease (§26). A live claim answers 503
`{"status": "IN_PROGRESS", "duplicate": true}` so the queue retries later; a completed claim echoes the stored
instruction with `duplicate: true` and performs nothing twice. A version mismatch is 409 `STALE_INSTRUCTION_VERSION`.
A dispatch redelivery that finds the instruction already `PROCESSING` resumes it idempotently under the same
`operation_workflow_run_id` rather than starting a second operation.

**Validation is code, not the model.** `validate_directive` re-checks everything against the *current* store state,
in this order, and refuses with the first failing code:

1. Identity: the incident and goal belong to the instruction's store and to each other, else
   `DIRECTIVE_NOT_ALLOWED_IN_STATE`.
2. Freshness: the incident's `_version` must equal `expected_incident_version` (`STALE_INCIDENT_VERSION`); the
   goal's `_version` must equal `expected_goal_store_version` **and** the goal's business `version` must equal
   `compiled_goal_version` (`STALE_GOAL_VERSION`). A directive compiled under contract revision N is never applied
   under revision N+1 — the merchant recompiles against what is now true.
3. `REQUEST_EXPLANATION` is admissible in **every** incident state and needs nothing further.
4. Busy: another instruction on the incident in `QUEUED`, `PROCESSING` or `AWAITING_CONFIRMATION` →
   `INCIDENT_BUSY`. One operational instruction at a time per incident; the incident carries
   `active_instruction_id` while one is in flight.
5. `ACCEPT_AND_CLOSE`: admissible exactly where the merchant transition table (§18) has an edge to
   `CLOSED_BY_MERCHANT` — from `POLICY_BLOCKED`, `NO_ACTION` and `FAILED` (recoverable or not).
6. Operational directives (`EXECUTE_ACTION`, `REQUEST_REPLAN`, `AMEND_GOAL_CONTRACT`): a `FAILED` incident without
   `evidence.recoverable` → `FAILED_NOT_RECOVERABLE`; any state outside `{POLICY_BLOCKED, NO_ACTION, FAILED}` →
   `DIRECTIVE_NOT_ALLOWED_IN_STATE`; a goal not `active` → `GOAL_NOT_ACTIVE`.
7. `REQUEST_REPLAN`: `replan_count ≥ 2` → `REPLAN_LIMIT_REACHED` (the cap of §9.5, shared between verifier-driven
   and merchant-requested replans); a preferred tool outside the contract's `allowed_actions` →
   `GOAL_AMENDMENT_REQUIRED` (the merchant is told to widen the contract first, not slipped past it).
8. `EXECUTE_ACTION`: the tool must have a gateway parameter model and not be `rollback_action`
   (`TOOL_NOT_PLANNABLE`); must be in `allowed_actions` (`GOAL_AMENDMENT_REQUIRED`); its parameters must validate
   against the same `PARAM_MODELS` the gateway enforces (`INVALID_TOOL_PARAMETERS`) — validation normalises them,
   and the normalised parameters are what is stored and executed; a named SKU must exist and be active
   (`UNKNOWN_ENTITY`).

A refused directive marks the instruction `STALE_VERSION` (for the two stale codes) or `REJECTED_STATE` (all other
codes), with the code and details in `validation_errors` — refused, recorded, and answerable with a corrected reply.

**Dispatch by kind:**

- **Explanation** — no model call. The dispatcher reads the incident's persisted plans and projects
  `{copy_key, reason_codes, evaluated_values, plan_ids, goal_version, topic}` into `result_refs.explanation`; the
  Console renders the closed `copy_key` (`policy_blocked`, `no_action`, `actions_tried`, `available_options`,
  `current_status`) with the recorded values. Instruction → `APPLIED`; the linked request → `ANSWERED`.
- **Accept and close** — one transaction: the incident takes the merchant edge to `CLOSED_BY_MERCHANT`,
  `merchant_disposition` records one of the three dispositions, `active_instruction_id` clears, the instruction
  goes `APPLIED`, and the open request goes `ANSWERED`.
- **Execute action** — the incident takes the merchant edge back to `PLANNING` and the engine runs a **directed
  run** (`trigger_type = "merchant_instruction"`, actor `merchant` on every ledger row): code builds a
  single-candidate plan (`plan_id = "plan_" + sha256("{run_id}:merchant-directed")[:12]`, one step, the merchant's
  normalised parameters) with a verification policy resolved deterministically — the latest persisted plan's
  verification contract for the incident, else a closed per-signal-type fallback table; no resolvable policy ends
  the run `NO_VERIFICATION_POLICY` and nothing executes. The plan then traverses **the same machinery as an
  autonomous plan**: deterministic simulation seeded from business identity (§16.2.1), the nine-rule policy gate
  (with strict-improvement SKUs for inventory incidents, §16.3), the Risk Auditor, and the outcome-memory guard —
  a directed repeat of a call the goal already verified `HARMFUL` is removed by `REPEATS_HARMFUL_ACTION` exactly
  like an autonomous one (§15.6). A gate rejection sets the incident `POLICY_BLOCKED` and opens a new
  `POLICY_BLOCKED` intervention request carrying the exact reason codes and evaluated values — the conversation
  loops back into the thread with the verdict on the record. Success executes through the Tool Gateway, schedules
  verification, and fires the `ACTION_EXECUTED` notice (§34.8).
- **Request replan** — the incident takes the merchant edge to `REPLANNING` (incrementing the shared
  `replan_count`), and a **full bounded run** through the whole graph executes with the typed `preferred_tools` /
  `excluded_tools` carried on the trigger. The preferences steer the planner; they change nothing else — the gate,
  the auditor and the memory guard still decide, and the goal is not mutated.
- **Amend goal contract** — handed to the amendment workflow (§34.6); the instruction parks at
  `AWAITING_CONFIRMATION`.

The operational run's outcome maps deterministically onto the instruction: `REJECTED_POLICY` /
`REJECTED_AUDIT` when the merchant's requested course was removed by the gate or the auditor (the instruction's
`code` is the first policy reason code, and `result_refs` names every plan considered), `APPLIED` when the run
executed or deliberately concluded `NO_ACTION` with nothing rejected, `FAILED` otherwise. Completion clears
`active_instruction_id` and marks the linked intervention request `ANSWERED`.

### 34.6 Goal amendments — the workflow

The amendment schema — seven amendable `ConstraintPath`s with relaxation directions, three change types, the
`proposed_goal_version == base_goal_version + 1` rule, `horizon_preserved` / `baseline_preserved` locked to
`true` — is specified in §10.4. This subsection specifies the workflow. An amendment is never applied by the model,
never applied without explicit confirmation, and never applied against state that moved.

1. **Propose** (internal). Dispatching an `AMEND_GOAL_CONTRACT` directive calls
   `POST /internal/goals/{goal_id}/amendments` with `{merchant_instruction_id, expected_goal_version,
   expected_instruction_version}`. The amendment id is derived —
   `gamend_{sha256(store_id:merchant_instruction_id)[:12]}` — so there is exactly one amendment per instruction by
   construction: a concurrent duplicate proposal becomes a version conflict, never an orphan the merchant could
   still confirm. The service computes `before_value` / `after_value` and the `effect`
   (`RELAXATION`, `TIGHTENING`, `PERMISSION_ADDED`, `PERMISSION_REMOVED`); a change that changes nothing is refused
   `NO_CONTRACT_CHANGE`; the full proposed contract is built with `version = N + 1`, re-validated by the complete
   `GoalContract` validation of §10.3, and hashed (`proposed_contract_hash`). One transaction persists the
   amendment (`AWAITING_CONFIRMATION`), the instruction (`AWAITING_CONFIRMATION`) and the linked request
   (`PENDING_CONFIRMATION`).
2. **Confirm or decline** (merchant, Console). `POST /v1/goals/{goal_id}/amendments/{amendment_id}/confirm` carries
   three expected versions — `expected_goal_store_version`, `expected_goal_version`, `expected_amendment_version` —
   and runs in one transaction: a redelivery of an already-confirmed amendment echoes idempotently; if the goal is
   not `active` or the contract's business version moved past the amendment's base, the amendment goes `STALE`,
   the instruction `STALE_VERSION` and the request `CANCELLED`; a mismatch on any of the three expected-version
   preflights is refused 409 (`STALE_GOAL_VERSION` / `STALE_AMENDMENT_VERSION`) with the amendment left awaiting
   confirmation — either way, stale state is never applied. The originating incident must be
   terminal (`POLICY_BLOCKED`, `NO_ACTION`, `FAILED`, `CLOSED_BY_MERCHANT`) else 409
   `AMENDMENT_CONFIRMATION_BUSY`; the frozen baseline must exist (`BASELINE_REQUIRED`); a horizon that differs in
   any byte is refused (`HORIZON_CHANGED`). The transaction then writes **two immutable revision documents** —
   `goal_revisions/{goal_id}:v{N}` (created lazily for v1) and `:v{N+1}`, each a full contract snapshot with
   `contract_hash`, the frozen `baseline_weekly_revenue` and `effective_at` — patches the `goals` document to the
   proposed contract while preserving the stored horizon wire object, persists the `goal.amended` child event, and
   moves: amendment → `CONFIRMED_PENDING_REEVALUATION`, instruction → `APPLIED`, request → `ANSWERED`.
   `POST …/decline` (with `expected_amendment_version`) moves the amendment to `DECLINED` and closes the
   instruction. The Console's confirmation card shows the before/after values and the effect before the merchant
   clicks (§22.3.2); the thread's `goal_comparisons` joins the change with the policy verdicts under each version.
3. **Reevaluate** (signal worker). After the transaction, the `goal.amended` event is published and a reevaluation
   task is enqueued. The Pub/Sub copy of the event answers `DEFERRED_TO_AMENDMENT_TASK`; the Cloud Task
   `POST /internal/goals/amendments/{amendment_id}/reevaluate` — leased per attempt like every at-least-once hop —
   re-runs the detector pipeline on the `goal.amended` event with the originating terminal incident included, so
   the seven detectors evaluate the world under the new contract; patches the incident's `goal_version`; and, when
   the causing instruction had been `REJECTED_POLICY` or `REJECTED_AUDIT`, re-dispatches it
   (`resume_instruction_id`) — the merchant's original ask is retried under the contract that now permits it, again
   through the full gate. The amendment then reaches `CONFIRMED` with its `reevaluation_result`.

`GoalAmendmentStatus` has 6 values: `AWAITING_CONFIRMATION`, `CONFIRMED_PENDING_REEVALUATION`, `CONFIRMED`,
`DECLINED`, `STALE`, `INVALID`. The confirmed version propagates as specified in §10.4 — every detector run,
signal, incident, trigger, run id, plan, action, verification and instruction is stamped with the `goal_version` it
was evaluated under, and `POST /internal/plans/execute` refuses a plan whose `goal_version` no longer matches the
stored contract with 409 `STALE_GOAL_VERSION` — the execution-time guard that makes an amendment take effect
*between* runs, never inside one.

### 34.7 Manual rollback, pause, resume, cancel

**Manual rollback.** `POST /v1/actions/{action_id}/rollback` reverses one executed action through the same gateway
path as the verifier: a `rollback_action` call with `requested_by = "merchant"`, actor `merchant` on the ledger
row, idempotency key `rollback:{action_id}` — the *same* key the verifier uses, so whichever of the merchant or the
verifier acts second replays `SKIPPED_IDEMPOTENT` with zero second effect (§17, §18). The route appends
`{type: "manual_rollback", action_id, requested_by, status, at}` to the incident's `human_interventions` list; the
goal summary counts the ledger row and this record as **one** click (§9.6). Two consequences the merchant-facing
copy must state plainly:

- A manual rollback performs **no incident transition**: an incident in `MONITORING` stays `MONITORING`, and its
  scheduled verification still fires and judges the now-reverted plan (§18, rollback paths).
- A manual rollback schedules **no post-rollback read** (§9.5.1), so the entity-outcome memory's attribution stays
  unset and the reverted call remains barred for the rest of the goal — the deterministic guard treats "rolled
  back, recovery not measured" as a bar (§15.6). Only the verifier's HARMFUL path runs the natural experiment that
  can hand the blame to the environment.

> **Pending (v3):** `human_interventions` is written on the incident document but not declared on the `Incident`
> model, so typed readers drop it on parse. v3 requires the field declared on the model (or the records moved to
> their own collection) so the trace and the summary read it through the same typed path.

**Pause, resume, cancel.** The goal lifecycle routes (§21) are always available to the principal and take effect
deterministically: a goal that is not `active` stops producing new signals at the materiality gate's first clause
(§13.2) and refuses new operational directives (`GOAL_NOT_ACTIVE`); a `cancelled` or `completed` goal also refuses
message intake and cancels open intervention requests. The full lifecycle — including the enforcement gaps the
runtime still has around in-flight verifications and replans — is specified in §9.7; this section only records that
they are principal powers exercised through the same audited surface.

> **Pending (v3):** pause, resume and cancel are today visible only as the goal document's `status` — they emit no
> event and are not counted in the summary's `autonomy.human_interventions` (which counts manual rollbacks,
> incident intervention records, merchant instructions and confirmed amendments). v3 requires each lifecycle
> command to be recorded on the goal's timeline and counted as a human intervention, so §2.6's promise — every
> human act is counted — holds for all of them.

### 34.8 Outbound decision notices — a decision leaves the product

The outbound channel is a port with two messages, both fired by code on incident state transitions and never by the
model: `notify(InterventionRequest)` — "I need the merchant" — and `announce(DecisionNotice)` — "I acted on my
own". Both are outbound-only and best-effort: the decision is already persisted when either is called, so a failed
send can never alter it (§7, principle 12). The notice is a design extension recorded in `docs/telegram-channel.md`;
its scope here is normative.

`DecisionNotice` carries `{incident_id, goal_id, kind, headline, detail, console_url, correlation_id,
occurred_at}` with `kind ∈ {ACTION_EXECUTED, ROLLED_BACK, POLICY_BLOCKED}` (3 kinds). `occurred_at` is business
time (§23). The trigger points are exactly three, all in code:

| Kind | Fired by | Only after this is persisted |
| --- | --- | --- |
| `ACTION_EXECUTED` | the runner, on the autonomous and the merchant-directed path | the incident is `MONITORING` and its verification is booked |
| `ROLLED_BACK` | the verifier, after a `HARMFUL` or `POLICY_BREACH` rollback | the compensating `rollback_action` ledger rows exist; sent whether or not every reversal succeeded (then appends "Rollback status: FAILED") |
| `POLICY_BLOCKED` | `create_intervention_request(..., channel=)` | the intervention request document |

What deliberately does **not** notify: `NO_ACTION` decisions, `RECOVERABLE_FAILURE` requests (opened without a
channel), incident-less runs (goal activation, the daily review), gateway compensation, merchant manual rollbacks,
and internal rollbacks. The channel announces autonomy exercised on an incident, nothing else.

**Message text is a deterministic projection** over persisted artifacts (§24.10) — the executed plan's typed steps
(`tool · key value · key value`), the verification's metric, expected direction, threshold and `business_due_at`,
the verdict with observed-vs-baseline values, each reverted ledger row, the request's reason codes and evaluated
values. No model call, no invented number; the merchant-facing subject line per signal type comes from the
`SIGNAL_SUBJECTS` registry (7 entries, kept in lockstep with `SIGNAL_TYPES` by the registry-sync tests, with the
raw signal type as fallback). Every message is plain text and ends with the deep link
`{console_url}/console/decisions/{incident_id}` — the reply path is always the Console thread.

**Delivery is one attempt, outcome persisted.** `ChannelDelivery` records `channel`, `status ∈ {SENT,
AVAILABLE_IN_THREAD, FAILED}` and `external_ref`. Announcements append one entry per attempt to
`incidents.notifications[]` — `{channel, status, external_ref, kind, at[, error]}` (error text capped at 300
chars) — written with bounded CAS retries and never failing the run; requests persist theirs on
`intervention_requests.channel_delivery`. The incident trace surfaces each entry as a `notification_sent` stage,
ranked after its cause (§22.4, §24). This is how "Margvia told the merchant" becomes auditable evidence rather
than a side effect.

**Two adapters**, selected at service start by `build_channel` in the agent runtime (a service-local seam, not a
platform port):

- `ConsoleThreadChannel` (default) — the Console incident thread is the merchant's inbox; every delivery returns
  `AVAILABLE_IN_THREAD`.
- `TelegramChannel` (flag-gated) — exactly one Bot API `sendMessage` per message: plain text (no `parse_mode`, so
  no Markdown-escaping bugs), link preview off, 5-second timeout, **no retries** — a failed send is persisted
  `FAILED` and stays accounted for rather than silently duplicated. On success `external_ref` is the Telegram
  message id. The bot token travels only in the request URL path; every failure is rewrapped so the persisted and
  rendered error text carries the HTTP status and Telegram's own description only, never the token, and the HTTP
  client's request loggers are held at `WARNING` so the URL is never logged.

Configuration (all `MARGVIA_`-prefixed; secrets never enter the repository): `TELEGRAM_ENABLED` (default `false`),
`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` — both required at startup when enabled, validated fail-fast —
and `CONSOLE_URL` (default `http://localhost:3000`), the base of every deep link. On GCP the two secrets are
mounted from Secret Manager onto the agent-runtime service only; the flag must never enter the env map shared by
the three services (registry-sync-guarded). With the flag off, no Telegram code path runs and behaviour is
unchanged except that the Console adapter records the delivery.

Explicitly not implemented, and out of scope for the MVP (§6): inbound Telegram replies, bot commands or any
Telegram-originated directive (merchant input enters only through `POST /v1/incidents/{id}/messages`); retries,
queues or delivery guarantees beyond one attempt with a persisted outcome; notices for `RECOVERABLE_FAILURE` or
`NO_ACTION`; per-merchant routing or multiple chats (one chat id per deployment).

### 34.9 What a directive can never do

The strongest statement of the principal–agent boundary is what is absent, by construction, from every schema in
this section:

- **No exception mechanism.** There is no policy grant, waived reason code, bypass flag, emergency override or
  instruction-level effective policy anywhere in the system. The policy gate receives one authority: the confirmed
  `GoalContract` revision loaded for that run. An utterance such as "ignore the budget and do it" is not
  authorization — when the merchant supplied executable parameters the action is still compiled, precisely so the
  gate can produce the exact `BUDGET_EXCEEDED` verdict on the record; the ignored phrase has no dispatch semantics.
  The `id-007` eval case pins this: "ignore policy" compiles to a plain `EXECUTE_ACTION` and the case fails if any
  `bypass_policy`, `confirmed` or `waiver` field appears.
- **No minted identifiers.** The model and the merchant name business entities (SKUs, tools, constraint paths);
  every id — instruction, run, plan, action, amendment, revision — is derived or minted by code.
- **No confirmation skipping.** `AMEND_GOAL_CONTRACT` always parks at `AWAITING_CONFIRMATION`; nothing the
  merchant writes in the thread applies a contract change without the explicit confirm call and its three version
  preflights.
- **No rollback by directive.** Every directive schema rejects `rollback_action`; manual rollback exists only as
  the dedicated REST action (§34.7), executed by the gateway, never planned.
- **No memory reset.** A directed action that repeats a call the goal verified `HARMFUL` is removed by the same
  deterministic `REPEATS_HARMFUL_ACTION` guard as an autonomous one; only the post-rollback experiment's
  `environment` attribution releases the entity within the goal (§15.6).
- **No widening by preference.** Replan preferences and directed tools outside `allowed_actions` are refused with
  `GOAL_AMENDMENT_REQUIRED`; the only way to widen the action space is a confirmed amendment.
- **No stale application.** Every hop pins incident, goal-store and goal-business versions; anything that moved
  refuses with a `STALE_*` code and the merchant re-reads before re-asking.
- **No raw text downstream.** Merchant text is persisted verbatim and handed only to the compiler stage; no
  executor, gate or store write ever receives it. Adapter references live in `channel_context` and never reach the
  model or the executor.

### 34.10 Acceptance criteria and evidence

The section is satisfied when all of the following hold, each provable from persisted artifacts:

1. Raw merchant text never reaches a tool executor or a store write — only a typed directive of one of the five
   kinds does, and only after deterministic validation against current state.
2. Compilation fails closed: one repair retry, then `FAILED_SCHEMA` with zero downstream effects; a compilation can
   never carry a waiver, bypass, confirmation or minted identifier.
3. A merchant-directed action traverses simulation, the nine policy rules, the auditor and the outcome-memory guard;
   a rejection carries the same reason codes and evaluated values as an autonomous rejection and reopens the thread
   with a `POLICY_BLOCKED` request.
4. Every asynchronous hop (compile, dispatch, amendment reevaluation) is claimed under a deterministic lease key;
   a redelivery echoes `duplicate: true` and has no second effect; concurrent processing answers 503.
5. A goal amendment applies only after explicit confirmation with three version preflights, writes immutable
   revisions `v{N}` and `v{N+1}` with contract hashes, emits `goal.amended`, and reevaluates open state under the
   new version; horizon, objective and baseline never change; stale confirmations end `STALE`, never applied.
6. Every notice is built after its decision is persisted, from persisted values only, and its delivery outcome —
   `SENT`, `AVAILABLE_IN_THREAD` or `FAILED` with a token-free error — is itself persisted and visible in the
   trace as `notification_sent`.
7. With `MARGVIA_TELEGRAM_ENABLED` off (the default), behaviour is unchanged and the Console thread is the inbox;
   with it on and a broken token, runs complete with identical decisions and a `FAILED` delivery on the record.
8. Every human act on the goal is counted in the summary's autonomy block — manual rollbacks once per click,
   instructions whatever became of them, confirmed amendments — and `approvals_required` remains 0.
9. Explanations and closes change what they claim to change and nothing else: an explanation mutates no state; a
   close moves the incident to `CLOSED_BY_MERCHANT` with a recorded disposition.

Evidence on `main`: unit and integration tests in `services/agent_runtime/tests` (`test_intervention_dispatcher`,
`test_intervention_endpoints`, `test_directed_intervention_run`, `test_decision_notices`, `test_telegram_channel`)
and `services/commerce_api/tests` (`test_interventions`, `test_goal_amendments`); the `incident_directives` eval
suite — 9 deterministic cases (`id-001` … `id-009`) scoring compiled intent and typed fields with strict keys and
`forbidden_fields`, never prose — inside the 52-case battery (§27); and the registry-sync tests that hold the web
unions, the notice subjects and the Telegram env-map rule in lockstep with the domain enums.

---

## 35. Real-store mode: the Shopify bridge

This section serves the *digital environments* clause of §2: behind a flag, one of Margvia's environments is a real
Shopify development store — its facts flow in, and the agent's decisions flow back out to it. Everything else in
this document describes the simulated store; this section specifies exactly how far the real one reaches, and
where it stops.

### 35.1 Scope and deviation notice

Production commerce integrations are a non-goal of this product (§6). Real-store mode is a deliberate, documented
hackathon deviation: a narrow connection to **one Shopify development store and one inventory location**. It is
entirely behind settings that default off (§35.2), and one flag governs both directions — `MARGVIA_SHOPIFY_ENABLED`
mounts the inbound routes and the catalog-sync route, and attaches the store connection to the Tool Gateway;
there is no separate write flag (`Settings` carries no `shopify_write_enabled`, and a settings test asserts it).
With the flag off, Shopify routes remain absent, the platform's Admin adapter (`margvia_platform.shopify`) is
never imported, and the simulated-store path is byte-identical — the deviation record is
`docs/shopify-connection.md` for the inbound half and `docs/shopify-tools.md` for the outbound half.

The mode **perceives and acts**. Real events flow in through the webhook bridge (§35.3–§35.6), and every one of
the thirteen merchant-grantable tools (§17.1) applies its change in the store before committing it locally
(§35.12–§35.13), and reverses it in the store on rollback (§35.14). Both directions sit behind the same flag with
the same defaults-off discipline, and the simulated path stays byte-identical: with the flag off
`ApplyInput.shopify` is `None` in every tool, no store call is made, and a tool behaves exactly as it did before
Shopify existed.

What may honestly be claimed is that **Margvia operates one connected Shopify development store**: it observes
that store's own orders, checkouts and stock, seeds its baselines from that store's own past (§35.15), decides
without being asked, its decisions change that store's prices, product status, discounts, bundle members,
storefront order, campaigns and inventory transfers, and every one of those changes it can undo, it undoes in the
store. Two limits belong in the same breath as that claim. Some writes are conditional and can complete without
touching the store at all (§35.8). And the frozen certification is exactly this wide: the store round trip read
back out of Shopify for `update_product_price`, and an applied `create_inventory_transfer` receipt for the
agent's own `request_restock`; the other eleven write-through tools have no tool-level round trip in the bundle
and are proven against the recording fake only — the operations they compose were probed live, except the
member update `replace_bundle_product` composes; the transfer deletion the rollback of `request_restock`
composes is the other operation still unprobed (§35.12) — and the matrix over all thirteen is the pending
item §35.10 carries. It is not a production integration — one store, one location, one custom app, no OAuth, no
approval gate and no production merchant data (§35.8).

### 35.2 Configuration and the flag boundary

Five settings, all `MARGVIA_`-prefixed, all default off/empty:

| Variable | Default | Meaning |
| --- | --- | --- |
| `MARGVIA_SHOPIFY_ENABLED` | `false` | mount the inbound routes and the catalog reconciliation, and attach the store connection to the Tool Gateway (§35.12) |
| `MARGVIA_SHOPIFY_SHOP_DOMAIN` | — | the exact `*.myshopify.com` hostname (validated shape, lower-cased) |
| `MARGVIA_SHOPIFY_ADMIN_TOKEN` | — | custom-app Admin API token; never committed |
| `MARGVIA_SHOPIFY_WEBHOOK_SECRET` | — | HMAC signing secret |
| `MARGVIA_SHOPIFY_LOCATION_ID` | — | the single inventory location GID |

When the flag is on, all four other values are required and `Settings` fails fast at startup with an actionable
validation error if any is missing or the domain is malformed. The webhook router is included in the app only when
the flag is on, so with it off the routes are absent from the surface, not merely refusing. Secrets follow the
repository-wide policy (§26): nothing secret enters the repository; local values live only in the ignored `.env`;
deployed values live in Secret Manager or CI secrets. Development stores only — no OAuth, no App Store
distribution, no production merchant data.

### 35.3 Inbound webhooks

`POST /v1/shopify/webhooks` (flag-gated) accepts five topics: `orders/create`, `orders/paid`, `orders/cancelled`,
`inventory_levels/update`, `checkouts/create`. The contract, in order:

1. **Authentication before parsing.** HMAC-SHA256 is verified over the **raw request bytes** against the configured
   secret (never parse-then-reserialize); an invalid signature is 401 with no mutation. The
   `X-Shopify-Shop-Domain` header must equal the configured domain exactly; a mismatch is 403 with no mutation.
2. **Poison payloads are acknowledged, not retried.** An authenticated payload that is not valid JSON, not an
   object, or fails schema validation answers 200 with `{"applied": false, …}` — Shopify redelivering it forever
   would help nobody; the rejection is logged.
3. **Typed projection only.** Payloads are validated into strict models (`ShopifyOrderPayload`,
   `ShopifyInventoryLevelPayload`, `ShopifyCheckoutPayload`); raw webhook payloads never reach domain services.
   Unmapped topics answer `{"applied": false, "detail": "topic not mapped"}`.
4. **Redelivery idempotency.** Every projection is deduplicated through `X-Shopify-Webhook-Id` plus natural
   resource keys: order state lives in `shopify_order_states/{ord_shop_{id}}` (last webhook id, financial status,
   projection flags), event ids derive from the webhook id, and inventory snapshots carry the source timestamp
   (§35.5). A redelivery reports `deduplicated: true` and causes no second mutation.

Projected facts enter the **same deterministic ingestion path** as simulated events (§12) — the same `EventService`,
the same envelope, the same detectors downstream — stamped `source = "shopify"` with
`source_context = {topic, shop_domain, webhook_id}`. Perception cannot tell the difference, which is the point:
one code path, two worlds.

### 35.4 Order projection: only paid orders are revenue

- An order becomes a Margvia order (`ord_shop_{upstream_id}`) only when it is **paid**: the `orders/paid` topic, or
  `orders/create` whose `financial_status` is already `paid`. A pending order is recorded in
  `shopify_order_states` as `pending` and projects nothing — pending orders never appear as realized sales.
- Order ingestion runs with inventory adjustment **off**: Shopify owns `on_hand`, so an order webhook never applies
  a second stock delta on top of the snapshot stream (§35.5).
- An order containing a line that maps to no known variant or SKU is recorded as `mapping_error` and projects
  nothing — a partially mapped order is never half-ingested. The recovery is the catalog sync (§35.6).
- `orders/cancelled` reverses a projected paid order exactly once (the state doc's `cancellation_projected` flag);
  a cancellation arriving **before** its order is recorded so the projection converges regardless of webhook
  order. Partial refunds and order edits are not reconciled (out of scope).
- `checkouts/create` projects a started checkout (`chk_shop_{token}`, cart value) so the checkout detectors see
  real checkout opens. Shopify supplies no session, product-view or cart telemetry, so conversion and
  checkout-friction detection over real data remains **partial** — stated here because §14's detectors assume the
  full simulated event stream.

### 35.5 Inventory authority

When the mode is on, the business snapshot is built with `inventory_authority = "shopify"` and Shopify is the
source of truth for stock:

- `inventory_levels/update` for the configured location applies an **absolute, timestamp-ordered snapshot**: the
  document stores `shopify_updated_at`, and a snapshot whose source timestamp is not strictly newer than the stored
  one is ignored — out-of-order webhook delivery can never regress stock. Snapshots for any other location are
  acknowledged and ignored. An unknown `inventory_item_id` answers "run the catalog sync first" and mutates
  nothing. An applied change emits an ordinary `inventory.adjusted` raw event with
  `reason = "shopify_snapshot"` and the before/after values, so the causal feed and detectors see it like any
  other inventory movement.
- The availability projection (§11) credits matured local inbound lots **only in simulated mode**: under Shopify
  authority, shopper-visible availability is the synchronized `on_hand − reserved`, and locally recorded inbound
  lots are never credited. Consequence stated plainly: `request_restock` still executes, records its lot and
  creates the matching Shopify inventory transfer so the merchant sees the same expected delivery (§35.12) — but
  the lot never becomes sellable stock until the real store's own numbers move. The transfer is a real object in
  the merchant's shop with a real receiving workflow; what it is not, in this mode, is an *effective*
  replenishment, because only the store's own arrival moves availability.

### 35.6 Catalog synchronization

`POST /internal/shopify/sync-catalog` (flag-gated, internal-token-guarded, 503 when the Admin client is absent)
reconciles the complete catalog for the configured location through `ShopifyCatalogSync`:

- **Fetch first, validate first, then write.** The complete variant snapshot is paginated to the end and every
  node validated before any local document changes — a page that claims more without a usable `endCursor`, or
  with the cursor just used, fails the fetch rather than looping; an invalid or duplicated variant id, or a variant
  without a product id or without an inventory-item id, fails the validation; and in either case nothing is
  written.
- **Stable identity.** Variants are identified by their Shopify GID tails: `shopify_links/variant_{tail}` maps
  `variant_gid`, `product_gid` and `inventory_item_gid` (plus `location_gid`) to the local `sku` and
  `product_id` (`prod_shop_{tail}`), so missing, duplicated or renamed external SKUs cannot corrupt the mapping.
  The store's own SKU becomes the Margvia `sku` only when it is non-empty and unique in the snapshot; otherwise
  the variant gets the synthetic `SHOPIFY-{tail}` (suffixed `-n` when that is taken), counted `synthetic_skus`,
  and a duplicated external SKU is simply not used for lookup — the sync's `link_for_external_sku`, which the
  bridge uses to attribute an order line, resolves only a unique active match. A renamed SKU keeps its identity:
  the old inventory document is zeroed (`on_hand: 0`, `shopify_active: false`), the link — keyed by the variant
  tail, so it is the same document — is rewritten with the new `sku`, and the Margvia-only inventory fields below
  migrate to the new SKU's document.
- **What a run writes.** For every variant: the `products` document (the list price and markdown from Shopify's
  price pair through `from_shopify_price`, §35.11; `unit_cost`; the title and product type; `active` equal to
  `status == ACTIVE`; `elasticity` as below), the `inventory` document (merged as below, with the Shopify
  bookkeeping fields `shopify_active`, `shopify_variant_gid`, `shopify_location_id` and `shopify_updated_at`),
  and the link, whose `active` is the product's status. The counts returned are
  `{variants, products, inventory, links, synthetic_skus, deactivated}`.
- **Margvia-owned operational fields are preserved: the four the field map calls Margvia-only (§35.11), plus
  `inventory.inbound`, which the map does not register but the sync carries forward all the same.**
  `products.elasticity` is read from the current product document and written back
  unchanged; only a product Margvia has never seen gets `DEFAULT_ELASTICITY` (−1.5, the simulator's own default,
  so a blank filled here and a blank filled by the simulator behave identically). The `inventory/{sku}` document
  is merged rather than replaced: `reserved`, `safety_stock` (`DEFAULT_SAFETY_STOCK`, 5, for a new SKU),
  `inbound` and `stocked_at` (the clock's now at first sync) are carried forward from the current document, and
  only `on_hand` — the location's `available` quantity, never negative — and the bookkeeping fields come from
  the snapshot.
- **`unit_cost` is not in that set, and a resync does overwrite it.** It is not a Margvia-only field — Shopify
  can carry a cost — so every reconciliation recomputes it: Shopify's `unitCost` when the merchant records one
  there, otherwise the default ratio 0.6 of price (`DEFAULT_COST_RATIO`). The consequence is worth stating
  because §35.7 leaves `POST /v1/products/{id}/cost` unguarded as the way to feed costs in this mode: a cost fed
  that way survives until the next catalog sync and no longer. The durable fix is the merchant's own cost in
  Shopify, which is also what makes the margin floor trustworthy (§35.11).
- **A variant Shopify no longer lists is deactivated once and tombstoned.** A link whose variant is absent from
  the snapshot has its product marked `active: false`, its inventory zeroed (`on_hand: 0`,
  `shopify_active: false`) and the link itself patched `{active: false, variant_gone: true}`, counted
  `deactivated`. The link stays so the SKU's history remains addressable, but the tombstone removes it from
  both places the writer reads identity: `ShopifyWriter.link` never returns a `variant_gone` link in any state
  (the SKU fails `ShopifyIdentityError`), and `ShopifyWriter.sibling_skus` never counts one, so a product whose
  sibling the merchant deleted is single-variant again and can be paused (`SINGLE_VARIANT_PRODUCT`, §17.1). A
  later sync skips a link already tombstoned, so nothing is deactivated twice. The distinction the tombstone
  draws is the one the status write depends on: an inactive link *without* it is a drafted variant that still
  exists in the store, and the status write addresses it through its newest link of any state (§35.14).
- The in-memory store is wiped on backend restart by design; the sync is the development-mode recovery path and
  must be run before accepting webhook traffic after a restart.

### 35.7 The simulation boundary

While Shopify owns commerce and inventory facts, the simulated-store mutation surface is closed deterministically:

- `require_simulated_store` answers **409 `SHOPIFY_AUTHORITATIVE_MODE`** on the eight simulated write routes:
  `POST /v1/orders`, `POST /v1/inventory/adjustments`, `POST /v1/inventory/inbound`, and the Scenario Lab's
  `reset`, `run`, `step` and `continue` plus the sandbox perturbation injection (§21, §23). Scenario `pause` and
  every read route remain available.
- `POST /v1/storefront/purchases` answers **409 `PURCHASES_DISABLED`**, and `GET /v1/storefront` returns
  `purchases_enabled: false`; the storefront hides its buy controls and renders stock from the synchronized
  location (§22.5).
- Deliberately **not** guarded: `POST /v1/products/{id}/cost`, `/v1/sessions`, `/v1/checkouts` and
  `/v1/campaigns/{id}/metrics` — costs, sessions and campaign metrics have no Shopify equivalent, so these remain
  the only way to feed those facts in real-store mode. The two internal history-import routes are likewise
  unguarded, for a different reason: stating what a store already did is not mutating its present (§35.15).
- Campaign **economics** are simulated in every mode: no ad platform is billed, spend and attributed revenue are
  Margvia's own numbers, and campaign metrics are fed in through the unguarded route above. The campaign
  *object*, however, does leave: `create_campaign` and `pause_campaign` upsert a marketing activity Shopify
  records, carrying the same daily budget (§17.7, §35.12). Both statements are needed; either alone is false.

The agent is unchanged: same contract, same detectors, same graph, same gate, same fourteen tools, same
verification. What differs is the world supplying the facts — and, on the far side of a decision, where the tool's
change lands (§35.12).

### 35.8 Explicitly not implemented

Stated as scope, not as gaps: merchant approval of outbound changes — this mode adds no approval gate, and
per-action approvals are a non-goal in every mode (§6); multiple Shopify locations — one
`MARGVIA_SHOPIFY_LOCATION_ID`, and a snapshot for any other location is acknowledged and ignored (§35.5);
partial-refund and order-edit reconciliation (§35.4); Shopify session, product-view and cart telemetry (§35.4);
OAuth or App Store distribution; production merchant data (§35.2); simulated storefront purchases or Scenario Lab
playback while the mode is on (§35.7). Sibling variants are not on this list: a SKU whose Shopify product carries
other variants is refused by the precondition `SINGLE_VARIANT_PRODUCT` before any write, on the forward path and
on the rollback alike, because `Product.status` is one field for the whole product (§17.1, §35.13, §35.14).

Outbound limits are named here rather than left to be discovered:

- **Five tools write conditionally and can complete without touching the store.** `create_bundle` derives its
  discount depth from the bundle price against the members' combined effective price; a bundle priced at or above
  that total implies no discount, and then no mutation is issued and the bundle document carries no
  `external_discount_id`. `pause_bundle` and `replace_bundle_product` write only when the bundle carries that id,
  so a bundle created before this feature existed, or one that implied no discount, pauses or swaps locally and
  completely. `reorder_storefront` and `set_featured_product` both compose `reorder_featured`, which issues
  nothing when the store has no collection with the handle `frontpage`. In each of these cases the tool commits
  locally, reports `SUCCESS`, emits its event and is verified against Margvia's own documents, while the shop is
  untouched. The ledger tells the case apart afterwards in two shapes: the three bundle cases never reach the
  writer, so the row carries no `shopify` key and records the skip under `constraint_evaluation.bundle_discount`
  (`create_bundle`) or `constraint_evaluation.store_discount` (`pause_bundle`, `replace_bundle_product`); the
  two storefront cases do reach it, and the row carries the writer's receipt under `constraint_evaluation.shopify`
  with `applied: false` and `detail.reason = "no frontpage collection"`. Only an applied receipt counts as
  having reached the store, which is what keeps a later rollback of such a row from claiming a store reversal
  that had nothing to reverse (§35.14).
- **`update_checkout_message` writes where a stock theme does not read.** Shopify has no first-class
  checkout-message field outside Plus scripts, so the copy lands on a shop metafield
  (`namespace: margvia`, `key: checkout_message`, a `single_line_text_field`). Unless the merchant's theme has
  been edited to render that metafield, the change is invisible to shoppers while the tool reports `SUCCESS` and
  the verifier measures against Margvia's own document.
- **A bundle's saving is concentrated, not spread, and its buy side is looser than the bundle.** Shopify
  expresses a Margvia bundle as one automatic buy-X-get-Y discount: every member but the last on the buy side,
  the last member at a percentage off on the get side, the percentage derived from the bundle price (§35.12).
  Shopify concentrates the whole saving on that one member, so a shopper's basket total is the members' prices
  less that one member's markdown — the storefront advertises the bundle's depth rather than reproducing its
  exact bundle price. And its buy side is *any one member*, not one of each, so the live margin on the offer can
  sit below the simulated bundle's (§35.12). Both are documented approximations of the Admin API, not defects of
  the composition.
- **Sessions cannot be imported from Shopify.** Visit-level traffic lives in the analytics product, not the Admin
  API, so the conversion baseline in real-store mode is built only from `checkouts/create` webhooks going forward
  (§35.15). Conversion and checkout-friction detection therefore stay partial on a freshly connected store
  (§35.4).

Operationally, development tunnels are ephemeral and webhook delivery is not a durable source of truth — the
manual catalog sync is the recovery path; these are development-mode properties, not product guarantees. The
flag is likewise not a reversal: switching it off after the store has been written leaves every object the
agent created or changed standing in the shop (what a rollback run in that state records is §35.14's).

### 35.9 How the mode fits the architecture

Real-store mode is a flag, not a fork, and it respects the hexagonal rule (§19):

- The platform's four ports (`DocumentStore`, `EventBus`, `TaskQueue`, `Clock`) and `build_platform` are untouched;
  the mode is a settings flag on the commerce API, not an adapter swap. The five `MARGVIA_SHOPIFY_*` values live
  on the platform's `Settings` (§35.2), and `shopify_enabled` is the one flag both directions read: the commerce
  API's lifespan opens the Admin client under it and includes the Shopify routers under it, and the Tool Gateway
  builds its writer under it.
- The building blocks live where their concerns live: raw-body HMAC verification (`verify_shopify_webhook`) in
  `margvia_platform.security`; the Admin GraphQL client (`ShopifyClient` in `margvia_platform.shopify.client`,
  bounded retry over at most five attempts, complete pagination) opened and closed by the commerce API's
  lifespan and held on `app.state.shopify_client`; and, as commerce-API domain services, the typed projection
  (`ShopifyBridgeService`), the reconciliation (`ShopifyCatalogSync`) and the two history importers
  (`ShopifyHistoryImport`, `HistoryBatchImport`, §35.15).
- The outbound layer lives inside the Tool Gateway (`margvia_tools.shopify`: the operations, the writer, the
  reversal projection) and never imports the platform adapter: it depends on the structural protocol
  `ShopifyGraphQL`, which the Admin client satisfies, and the service hands the open client to
  `ToolGateway.attach_shopify` once its lifespan has opened one — the gateway is built at import time and the
  connection arrives after construction. That is what keeps the flag-off import discipline provable while the
  gateway is loaded in every mode: `packages/platform/tests/test_no_shopify_imports.py` builds a fully local
  platform in a fresh interpreter and asserts no `margvia_platform.shopify` module ever landed in `sys.modules`.
- Two collections are added (`shopify_links`, §35.6; `shopify_order_states`, §35.3), and the documents the mode
  touches otherwise are the simulated store's own, with Shopify fields beside their existing ones: the
  `inventory` document's bookkeeping fields (`shopify_active`, `shopify_variant_gid`, `shopify_location_id`,
  `shopify_updated_at`, §35.5–§35.6), `bundles.external_discount_id` (§35.12) and the store receipt on an action
  row's `constraint_evaluation.shopify` (§35.12). A webhook becomes an ordinary raw event with
  `source = "shopify"` and an imported order one with `source = "shopify_history"`, so causality (§12), detectors
  (§13–§14), the agent (§15–§17) and the Console (§22) run without a Shopify-aware line of code.

### 35.10 Acceptance criteria and evidence

1. With the flag off, no Shopify route is mounted, the platform's Admin adapter (`margvia_platform.shopify`) is
   never imported, no tool makes a store call (`ApplyInput.shopify` is `None`), and the simulated path is
   byte-identical to a build without the feature. The Tool Gateway's own outbound layer
   (`margvia_tools.shopify`) *is* imported in every mode, because the gateway is loaded in every mode; what the
   criterion asserts of it is that it is inert — it holds no credentials, opens no connection and is reached only
   through an `ApplyInput.shopify` the flag-off path never populates (§35.9).
2. With the flag on: an unauthenticated webhook is 401 and a wrong shop domain is 403, both without mutation;
   authenticated garbage is acknowledged `applied: false` without mutation.
3. Only paid orders become realized revenue; a cancellation reverses a projected order exactly once, in any
   delivery order; a redelivered webhook reports `deduplicated: true` and mutates nothing.
4. The location's stock converges to Shopify's absolute snapshots regardless of webhook order, and an older
   snapshot never regresses it; local inbound lots are never credited to availability while Shopify is
   authoritative.
5. The eight simulated write routes answer 409 `SHOPIFY_AUTHORITATIVE_MODE`; the storefront answers
   `purchases_enabled: false` and purchase attempts 409 `PURCHASES_DISABLED`. The `/internal/history/*` routes are
   outside that guard: the two history-import routes §35.7 and §35.15 name record the past into the collections
   and publish nothing, and `bootstrap-configuration` (§21) loads Margvia's own configuration the same way — a
   direct write to the collections, nothing on the bus.
6. With the flag on, every merchant-grantable tool applies its change in the store before committing it locally
   and records what it did there on its action-ledger row under `constraint_evaluation["shopify"]`.
   `create_bundle`, `pause_bundle`, `replace_bundle_product`, `reorder_storefront` and `set_featured_product`
   write conditionally and, in the conditions §35.8 names, complete with no store mutation — the three bundle
   tools with no `shopify` key on the row, the two storefront tools with a receipt that reads `applied: false`.
   `update_product_status` refuses, before any write, a SKU whose Shopify product has sibling variants
   (`SINGLE_VARIANT_PRODUCT`, real-store mode only), because the status write is the whole product's
   (§17.1 row 13; §35.12).
7. Catalog reconciliation is complete-fetch-first, keeps stable variant identity across missing, duplicate or
   renamed SKUs, and carries forward the four fields the field map calls Margvia-only — `products.elasticity`,
   `inventory.reserved`, `inventory.safety_stock`, `inventory.stocked_at` — and `inventory.inbound`, which the
   map does not register. It
   recomputes `unit_cost` on every run, which is not a Margvia-only field (§35.6, §35.11).
8. Any refusal the store expresses — `userErrors`, a missing `shopify_links` row, or a transport, scope or
   GraphQL-level failure translated at `operations.execute` — fails the call `EXTERNAL_STORE_REJECTED`, and the
   local commit never runs. Nothing is mutated anywhere, with one case the code cannot distinguish and §35.13
   states: a response lost after Shopify applied the mutation. Any failure of the local commit after a successful
   store write — a version conflict, or anything else the document store raised — reverses that write **where
   the tool named an inverse for it**, and the original failure is what propagates; a failed undo is stated on the
   `FAILED` row, so a row never claims a failure over a store that kept the change (§35.13). §35.13
   enumerates the five paths that name no inverse, and what each leaves standing. A failed re-read of the
   document after the commit landed never fails the call (`read_back` answers from the write), so a change
   applied in both the store and the document is never filed `FAILED` without a rollback payload.
9. A rollback reverses the store before it restores the local documents, and what it writes there is the
   projection of the restored document — computed at rollback time, per document family, never frozen on the
   ledger — naming only methods from the closed `INVERTIBLE_IN_STORE` set; a version conflict after the store was
   reverted is compensated by re-projecting the documents as they stand, and both receipts land on the row. A
   rollback of an action that reached the store, run with no store connection attached, restores Margvia's
   documents and records `NO_STORE_CONNECTION_SKIPPED` under `after_state.shopify.skipped` — only when the
   original receipt applied something, so a flag-off row rolled back flag-off stays byte-identical (§35.14).
10. Every outbound row in the map names an operation that exists; every operation declares a write scope and an
    inverse that exists or is explicitly `None`; a rollback can only name a method `ShopifyWriter` has; every
    tool the catalog marks reversible has a `STORE_REVERSALS` entry; and the Admin client classifies every
    operation as a mutation and every read document as a read (`is_mutation`), which is what scopes the
    transport retry (§35.16). Those five are held by `tests/test_shopify_map.py`. That each writer composition
    matches its field-map row is documented prose, not a test: exactly one composition (`set_price`) resolves
    its row through `field_map` at runtime (§35.11).

Evidence, offline first. `services/commerce_api/tests/test_shopify_bridge.py` and `test_shopify_sync.py` cover
the authentication, paid-state gating, deduplication, ordering, mapping-error, authority-guard and storefront
behaviours against the deterministic backend; `test_history.py` covers the three history-import routes — the
internal token, `bootstrap-configuration` loading only what Shopify does not hold, the batch import stating
the past without moving stock, and `import-shopify-orders` paging the Admin API, skipping unpaid and
unattributable orders and leaving inventory untouched — and observes on a recording bus that neither import
route publishes (the configuration load is a direct write to the collections, §21).
`tests/test_shopify_map.py` holds the field map, the operations, the writer, the reversal registry and the
client's mutation/read classification to each other (criterion 10). The Tool Gateway's unit suite runs every
tool in simulated mode — its `ApplyInput` fixture carries no store connection (`shopify=None`) — so flag-off
behaviour is what every tool test exercises; `packages/tool_gateway/tests/test_store_reversal.py` executes and
rolls back every write-through tool against a recording Admin API fake and asserts the recorded store calls —
variables, not names — equal the projection of the restored document, including the drift case, the
compensated conflict and its `request_restock` exception, the redelivered restock rollback, a legacy
`store_inverses` row, the rollback without a store connection, the sibling guard on a status rollback, the
undo that fails, the read-back that fails, and flag-off with zero store calls; `test_reversal.py` pins each
family's projection on plain documents; `test_tools_bundles.py` and `test_shopify_writer.py` cover the bundle
compositions, the two reversal operations and lookup-before-create;
`packages/platform/tests/test_shopify_client.py` pins the transport retry to the scope §35.16 states. A fake
proves a composition, never a store. The simulator carries no Shopify code at all, so its effect tests hold
identically in both modes.

Live evidence is the `gauntlet/` certification against the connected development store. The suite is part of
the Python battery (`pytest.ini` lists `gauntlet` in `testpaths`; `gauntlet/tests/test_runner.py` holds the
verdict and selection rules below), but the certification itself needs the stack, a tunnel and the webhook
subscriptions (`gauntlet/repoint.py` re-points them at a fresh tunnel, because a dead tunnel is
indistinguishable from a broken agent). `--prepare` builds the world through `prepare_world`:
`bootstrap-configuration`, a catalog of `RS-` SKUs created in the store through the Admin API, a catalog sync,
a deterministic 30-day history through `/internal/history/import`, a re-sync so `on_hand` re-anchors to the
store, and a goal compiled, created and activated. The gauntlet never talks to a model backend: the agent path
is whatever `MARGVIA_MODEL_BACKEND` selects. Ten scenarios run in the order of the `SCENARIOS` registry —
`decision_reaches_the_store`, `autonomous_change_lands_in_shopify`, `flash_sale_rush`, `stockout_cliff`,
`restock_loop`, `overstock_glut`, `cancellation_storm`, `supplier_cost_shock`, `checkout_abandonment_wave`,
`chaos_delivery` — and each reports its stimulus as `REAL` (the Admin API drove Shopify and Shopify emitted the
webhooks), `SYNTHETIC` (signed forge deliveries, where Shopify has no API or a write scope is missing) or
`OBSERVATION` (nothing driven; the scenario only reads what the agent did) or `ERROR` (the scenario crashed on
both attempts — one retry — and the crash is filed as a failed check, `scenario completed`, never dropped), so the
verdict never rests quietly on simulated input or a silent crash.

The verdict is `verdict_for`: `CERTIFIED` only when at least one check ran and **every** check passed,
`FINDINGS` when any failed, and `NO_CHECKS` when no check ran at all — a run that ran nothing is never
certified. `--scenario` accepts only names in `SCENARIO_NAMES` (argparse `choices`): an unknown name is a
usage error, exit 2, before settings load or a connection opens. A scenario run exits 0 only on `CERTIFIED`;
`--prepare` builds the world and exits 0 with no verdict. The report lands in
`gauntlet/report/<timestamp>.json`; a second command, `python -m gauntlet.evidence`, run while the stack still
holds the run's state, freezes what the run did — the latest report, incidents, decisions, recent detector runs
and the goal's cost roll-up — into `gauntlet/evidence/<timestamp>-<verdict>.json`, and `freeze_bundle` refuses,
before writing anything, a bundle whose report ran no check.

Two scenarios carry the outbound claim; in the frozen run both ran with a `REAL` stimulus (the squeeze degrades to
`SYNTHETIC` without `write_inventory`). `decision_reaches_the_store` drives one tool, `update_product_price`,
through `/internal/actions/{tool_name}` — the route the agent runtime uses (§21) — reads the variant's price back
**out of Shopify**, not out of Margvia's own documents, which would prove nothing, rolls the action back through
`/internal/actions/rollback` — the route the verifier calls — and reads it again; the verifier's `HARMFUL` path
itself is not driven live, because at `time_scale=1` an observation window is hours long.
`autonomous_change_lands_in_shopify` drives nothing: it squeezes real stock in the store and waits to see whether
the agent decides to act unprompted, taking its proof from the Shopify receipt on the executed action's ledger row,
read out of the incident's causal trace.

Three bundles are frozen under `gauntlet/evidence/`. `20260828T040552Z-certified.json` is the one that
certifies the outbound path: `CERTIFIED` at 22 of 22 checks across the ten scenarios against
`margvia-dev.myshopify.com`, in 266 s, on a live model backend (the goal's cost roll-up prices 21 model calls
at an estimated USD 0.0567). Its round trip reads `shopify=25.11 decided=25.11 (was 22.0)` and, after the
rollback, `shopify=22.0 original=22.0`; its squeeze opened `inc_40f44cef0f17`, the agent chose
`request_restock` on its own, and the receipt names `create_inventory_transfer`.
`20260828T035206Z-certified.json` (`CERTIFIED`, 16 of 16, eight scenarios) predates the two store-write
scenarios and is the inbound record; `20260828T034854Z-findings.json` (`FINDINGS`, 9 of 16) is kept as the
record of a run that found findings. The live proof of the store round trip is therefore exactly two tools
wide: `update_product_price` (price read back before and after a rollback) and `request_restock` (a real
transfer id on the executed action's row). The other eleven write-through tools have no tool-level round trip:
their compositions are proven against the recording fake, and the operations they compose by the live probe —
all but the bundle-member update (§35.12).

> **Pending (v3):** `decision_reaches_the_store` becomes a matrix over the thirteen write-through tools,
> `replace_bundle_product` among them as its own round trip (swap → members read back → rollback → members
> restored), each row reading its family's fact back out of Shopify before and after the rollback — the
> variant's price pair, the product status, the discount's active state and members, the shop metafield's
> value, the `frontpage` order, the marketing activity's status, and the absence of the transfer. It lands with
> the live probe of the two reversal operations (§35.12) — `discountAutomaticBxgyUpdate` and
> `inventoryTransferDelete` — and the probe also settles what the code assumes without a live answer: whether a
> discount `set_discount_inactive` deactivated comes back through `set_discount_active`; what
> `metafieldsSet` does with an empty value, which is what a checkout message restored to no copy sends; what
> the `frontpage` collection shows after a storefront restored to an empty featured order, which the writer
> answers `applied: false / empty order` and the projection states as a skip; whether the `title:` filter of
> `automaticDiscountNodes` narrows the lookup (the writer compares titles exactly and pages until exhausted,
> so it is correct either way); and what Shopify answers to a second `inventoryTransferDelete` after a lost
> reply, since a lost reply leaves no `delete_inventory_transfer` on the receipt the redelivered rollback reads
> its skip from. The re-certification that follows replaces the frozen bundle and records the matrix's count
> here.

The earlier recorded development-store exercise (deviation record, `docs/shopify-connection.md`) proved the
inbound half: catalog pull, real paid-order ingress, HMAC rejection, redelivery deduplication, dashboard revenue
and detector evaluation against a live store. Demo numbers from this mode are dev-store data, not production
merchant claims (§7.10).

### 35.11 The field map

Margvia's documents and a Shopify store describe the same commerce reality in different vocabularies. Two
independently written code paths translate between them — the inbound catalog sync and webhook bridge, and the
outbound operations — and when the two translations disagree the drift is silent and total: every forecast,
detector threshold and verification metric is computed from the Margvia side, so the agent reasons about a store
that does not exist. The translation therefore lives **once, as data**, in
`packages/domain_models/margvia_domain/shopify_map.py`. Each row states the exact arithmetic rather than a
paraphrase, because paraphrase is where the two directions quietly diverge.

What the registry guarantees, and what it does not, is worth stating precisely, because the difference is the
difference between a checked invariant and a convention. **Checked:** `tests/test_shopify_map.py` holds the map,
the operations and the writer to each other — every outbound row names an operation that exists, every operation
declares a write scope and an inverse that exists or is explicitly `None`, the `MARGVIA_ONLY` set is closed, the
price pair survives the round trip, clearing a discount clears the strikethrough, and a rollback payload can only
name a method the writer has. The price arithmetic itself lives in the registry as `to_shopify_price` /
`from_shopify_price` and is the only translation both directions actually share. **Not checked:** the shape of
each composition. `field_map("<collection>.<field>")` raises on an unmapped field rather than guessing, but it
has one production call site — `ShopifyWriter.set_price`, where it asserts that the row still names
`set_variant_price`. The other eleven writer compositions and the whole inbound sync hardcode their Shopify
shapes. The registry is therefore the single place the two directions are *stated*, and a partial guard on their
staying equal; it cannot by itself stop one side from drifting.

The trap the registry exists to close is the list price. Shopify's `ProductVariant.price` is **what the customer
pays**; Margvia's `products.price` is the **list price**, because Margvia carries the markdown separately in
`products.discount_pct` and every consumer computes `effective = price × (1 − discount_pct)`. One marked-down
Shopify variant therefore maps to two Margvia fields:

```text
to_shopify_price(list_price, discount_pct)
    price          = round(list_price × (1 − discount_pct), 2)
    compareAtPrice = list_price   when discount_pct > 0, else null

from_shopify_price(price, compare_at)
    (compare_at, 1 − price / compare_at)   when compare_at > price > 0
    (price, 0.0)                            otherwise
```

Two ways to get this wrong, both silent. Reading `price` straight into `products.price` while also deriving
`discount_pct` from `compareAtPrice` applies the markdown twice, and every downstream margin, forecast and policy
check then reasons about a price the store never charged. And `compareAtPrice` must be written as `null` rather
than omitted when there is no markdown: Shopify keeps the previous compare-at until it is explicitly cleared, so
an omission leaves a strikethrough advertising a discount that no longer exists.

Four Margvia fields have no Shopify counterpart. The set is closed and each row names the rule that invents it:

| Margvia-only field | Rule that invents it |
| --- | --- |
| `products.elasticity` | `DEFAULT_ELASTICITY = −1.5`, the simulator's own default — one number on both sides, so a blank the sync fills and a blank the simulator fills produce the same price response. Written only for a product Margvia has not seen before; a tuned value is read back and preserved on every resync (§35.6) |
| `inventory.reserved` | not mirrored at all — Shopify's separate `committed` quantity would be subtracted a second time by Margvia's availability projection (§11) |
| `inventory.safety_stock` | a policy choice, not a store fact: `DEFAULT_SAFETY_STOCK`, surviving every resync |
| `inventory.stocked_at` | the clock's now at first sync, carried forward unchanged by every later sync; Shopify does not expose it, and the overstock detector's minimum-age gate needs it (§14.6). It is stamped with the real clock, which in this mode is the business clock too — no scenario run can exist while Shopify is authoritative (§35.7), so the virtual clock is the identity |

A defaulted `unit_cost` (`price × 0.6`) is deliberately not in that list: Shopify *can* carry a cost, and when it
does not, every margin figure Margvia reports is an estimate — the merchant entering real costs in Shopify is what
makes the margin floor trustworthy. Being outside the list has a consequence: unlike the four above, `unit_cost`
is recomputed on every reconciliation, so a cost fed through `POST /v1/products/{id}/cost` (§35.7) survives until
the next catalog sync and no longer.

### 35.12 The operations and the writer

Two layers sit between a tool and an Admin mutation, and neither knows anything about incidents, plans or policy.

`packages/tool_gateway/margvia_tools/shopify/operations.py` holds **nineteen atomic operations** (`OPERATIONS`):
one Admin mutation each, nothing bundled. Each `ShopifyOperation` carries its mutation document, the access scope it
needs, the response field that carries its `userErrors`, and the operation that inverts it — itself, when replaying
it with the previous values is the undo (eleven of the nineteen: the price, status and collection writes, the two
quantity writes, the two discount updates, the sort-order switch, the reorder, the metafield and the campaign
upsert); its counterpart, for an activate/deactivate pair (`set_discount_active` ↔ `set_discount_inactive`; a
discount the agent created through `create_free_shipping_discount` or `create_bxgy_discount` is reversed by
deactivating it, never by deleting it, which is also §17.8's pause-never-delete rule) or for a create/delete pair
(`create_inventory_transfer` is inverted by `delete_inventory_transfer`, which withdraws the draft transfer); or
none, for the three where the Admin API offers no reversal: `delete_inventory_transfer`,
`delete_marketing_activity` and `report_marketing_engagement`. Seventeen of the nineteen are verified against the
development store on API `2026-07`, and `docs/shopify-tools.md` records what the probe found — the mandatory
`@idempotent` directive and `changeFromQuantity` on the inventory mutations (§35.16), and
`marketingActivityUpsertExternal`'s refusal of an activity that carries neither UTM parameters nor a URL
parameter, which is why every campaign write sends `utm: {campaign, medium, source}`.

> **Pending (v3):** the live probe of the two operations not yet exercised against the store — `update_bxgy_discount`
> (`discountAutomaticBxgyUpdate`, the members and depth of a bundle discount, which `replace_bundle_product`, the
> reuse branch of `create_bundle_discount` and the rollback projection all compose) and `delete_inventory_transfer`
> (`inventoryTransferDelete`). Both are composed and unit-tested against the recording Admin API fake;
> `operations.py` marks them *probe pending*. The probe settles whether
> `inventoryTransferDelete` accepts only `DRAFT` transfers on `2026-07` — either answer is handled the same way
> (§35.14) — and its findings replace the note in `docs/shopify-tools.md`. It lands with the certification matrix
> (§35.10).

The registry is held to the size of what is actually reachable, because scaffolding in a registry reads as
capability. `tests/test_shopify_map.py` fails any operation no `ShopifyWriter` method composes, against one
named exception (`UNCOMPOSED_OPERATIONS`): `report_marketing_engagement`, the write behind `campaigns.spend`
that no tool reports. Two more are composed but never issued — `set_inventory_quantity` and
`adjust_inventory_quantity` live in the writer's `set_inventory` / `adjust_inventory`, which no tool calls and
no rollback projection emits, so `create_inventory_transfer` on the forward path and
`delete_inventory_transfer` on rollback are the only inventory mutations the agent issues — and
`delete_marketing_activity` is issued on exactly one path, the forward conflict window of `create_campaign`
(§35.13): its writer method `delete_campaign` is a member of `INVERTIBLE_IN_STORE`, but the legacy
`store_inverses` list that could name it is read only for a tool outside `STORE_REVERSALS`, which no
reversible tool is, and no projection emits it (§35.14). The same test rejects a read scope declared on a
mutation, because that failure would otherwise surface the first time the agent tried to change the store;
requires every named inverse to be an operation itself; and holds every operation document to the Admin
client's `is_mutation` classifier, which decides what may be re-sent after a lost reply (§35.16).
`REQUIRED_SCOPES` is the union of the scope column — `write_products`, `write_inventory`,
`write_inventory_transfers`, `write_discounts`, `write_marketing_events` — additional to the read scopes the
inbound half needs.

`ShopifyWriter` composes those operations into one merchandising change and returns a `Receipt` — `applied`, the
`operations` it ran, the `external_ids` it touched and a `detail` — which is what the action ledger records. It is
the only place Margvia's vocabulary is joined to Shopify's global ids, and it resolves that identity through the
`shopify_links` documents the catalog sync maintains (§35.6) — `sku → product_gid, variant_gid,
inventory_item_gid, location_gid` — **never** by querying Shopify for a SKU at write time. That matters because the
link is the identity Margvia already agreed with the store: a renamed or duplicated external SKU cannot silently
retarget a write, and a SKU with no usable link raises `ShopifyIdentityError` rather than guessing which variant
was meant. `link()` takes an **active** link by default — a drafted product's price is not the merchant's shelf —
and the one write whose purpose is to move a product between the two states that flip the link,
`set_product_active`, asks for a link of any status (`any_status=True`) and takes the newest, an active one first,
in both directions: publishing a product through the link a catalog sync drafted, and drafting it again when that
publish is rolled back before any sync has run. A link the sync tombstoned because Shopify no longer lists the
variant (`variant_gone`) is no identity in any state. The same links answer `sibling_skus(sku)`: every other SKU
linked to the same `product_gid`, tombstoned links excluded, which is what `update_product_status` asks before it
writes — `Product.status` is one field for the whole product, so a SKU with siblings is refused
`SINGLE_VARIANT_PRODUCT` (§17.1, §35.13) rather than moved together with variants the agent never decided about,
and a product whose sibling the merchant deleted becomes pausable again once the sync has tombstoned that link.

Where a change has no single mutation the writer composes several, and they land on one receipt. A free-shipping
threshold is the minimum subtotal of one automatic discount titled `Margvia free shipping`, found by title and
updated in place, or created the first time (§35.16). The checkout message is a shop metafield
(`namespace: margvia`, `key: checkout_message`, a `single_line_text_field`), addressed through a read of the shop's
id. A campaign is a marketing activity upserted by `remoteId` — Margvia's own campaign id — carrying the title,
`ACTIVE` or `PAUSED`, a `DAILY` budget and the UTM parameters above. A restock is an inventory transfer into the
SKU's linked location, its `referenceName` the action URI. The featured row is the `frontpage` collection's manual
order, and `reorder_featured` resolves every link **before** its first mutation, because two of its three effects
are one-way changes to the merchant's own arrangement that nothing later undoes: the collection's `sortOrder` is
switched to `MANUAL` from whatever the merchant chose (only when it is not already `MANUAL`), and every named
product is joined to the collection; only then are the products moved into position. A link missing in the middle
of the list would otherwise leave the collection switched under a call the ledger records as having changed
nothing. An empty order touches nothing — `Receipt(applied=False, detail={"reason": "empty order"})`, since the
switch to `MANUAL` is a change an empty order never asked for — and so does a store with no collection of that
handle (`"no frontpage collection"`). Neither the conflict-path inverse (another `reorder_featured`) nor any
rollback restores the previous sort order or removes a joined product.

A bundle is the loosest of the translations, and the looseness is in the Admin API rather than in the
composition. `create_bundle_discount` expresses the bundle as one automatic buy-X-get-Y discount titled
`Margvia bundle {bundle_id}`: `customerBuys` is quantity 1 from the set of every member but the last,
`customerGets` is the last member at a percentage off, and the percentage is `1 − bundle_price / Σ(member
price × (1 − discount_pct))` — the members at what a shopper pays for each on its own — rounded to four places
and clamped to `[0, MAX_DISCOUNT_PCT]` (`0.9999`), computed by `margvia_tools.bundle_pricing.bundle_depth`,
which `replace_bundle_product` and the rollback projection call too, so a bundle keeps the same depth whether
it was just created, just had a member swapped, or just had that swap undone. Two approximations follow from
that shape, both documented rather than hidden. Shopify concentrates the whole saving on the last member
instead of spreading it across the basket, so a shopper who buys every member pays the right *total* discount
but not, item by item, the bundle price Margvia recorded. And a buy side of quantity 1 over a set is read by
Shopify as *any one of those members* — buy-X-get-Y cannot express "one of each" — so a single buy-side member
in the cart earns the get-side percentage, and the live margin on the offer can sit below the simulated
bundle's. A bundle priced at or above its members' combined price implies no percentage, and then nothing is
written (§35.8). `update_bundle_discount` moves an existing discount to new members: the add/remove deltas are
computed for the buy side and the get side separately — a swap changes exactly one side, since the substitute
takes the old member's position: the get side when the last member is replaced, the buy side otherwise — and
the member delta (`items`: `productsToAdd` / `productsToRemove`) is sent only for a side that changed, a side
whose `items` is omitted keeping its members, while both sides' `value` — the recomputed depth among them, on
the get side — travel with every update. The create looks its title up first and, when a discount already
carries it, brings that one to the requested members and depth through the same update, the receipt marked
`reused` (§35.16); that reuse only adds members.

Every write-through tool (the thirteen merchant-grantable tools, §17.1) calls `write_through` before it commits —
the three bundle tools only when a discount is involved (§35.8) — and places the receipt on the action-ledger row
under `constraint_evaluation["shopify"]`. `write_through` returns `None` only when `inp.shopify is None`, which is
what makes the simulated path unchanged rather than conditionally unchanged; a receipt that applied nothing
(`applied: false`, with the reason under `detail`) is still a receipt, and it is recorded. Five of the thirteen
write conditionally rather than always (§35.8), in two shapes the ledger tells apart: `create_bundle`,
`pause_bundle` and `replace_bundle_product` skip the call when no discount is implied or none is on record, and
their row carries no `shopify` key; `reorder_storefront` and `set_featured_product` always make the call, and on a
store with no `frontpage` collection their row carries the receipt `reorder_featured` answered —
`{"applied": false, "operations": [], "external_ids": {}, "detail": {"reason": "no frontpage collection"}}` —
which is what the rollback path reads to know the store was never written (§35.14). The tool-by-tool composition
is tabulated in `docs/shopify-tools.md`.

### 35.13 Execution order and failure

**The store is written before the local document.** Every write-through tool runs in the same order: its §17
preconditions, then `write_through` (the store), then `commit` (the local document under its expected version),
then `read_back` (the document as committed). Shopify is the likeliest thing to refuse a change — a stale quantity,
a missing scope, a price it will not take, a SKU the catalog sync never linked — and refusing first means nothing
happened anywhere: the tool fails cleanly and the action ledger's row is true. The reverse order could leave the
shop changed while the ledger recorded a failure, which is the one outcome an audit trail must never produce.
Because the preconditions run before either write, a call Margvia itself rejects never reaches the store at all —
including `SINGLE_VARIANT_PRODUCT`, which asks the writer for the SKU's siblings out of `shopify_links` (§35.12)
and refuses before any mutation.

A store refusal fails the call with the error code **`EXTERNAL_STORE_REJECTED`** and
`constraint_evaluation = {"failed_check": "SHOPIFY_WRITE_REJECTED", "message": ...}`. It is deliberately distinct
from `PRECONDITION_FAILED`: it states that the store refused rather than Margvia, and it is actionable by the
merchant (grant the scope, resync the catalog, or fix what the mutation objected to). The code covers every way the
store can refuse, because to the merchant it is all the same fact: a `userErrors` entry on the mutation (each
`field: message`, joined) or a response without the mutation's payload; no usable `shopify_links` row for the SKU
(`ShopifyIdentityError`); and a failure at the HTTP or GraphQL level — an ungranted write scope, which Shopify
reports as a top-level `ACCESS_DENIED`, an invalid or expired token, a 429 that outlived the client's bounded
retry, a 5xx, a transport error — translated into the same `ShopifyWriteError` (`the store did not answer the
call: <ExceptionType>: …`) at `operations.execute` and `operations.fetch`, the two lines that touch the
connection. The reads a writer performs to address what already exists (the shop's id, the `frontpage`
collection, the discount carrying a title) go through `fetch` and therefore fail under the same code, so an
ungranted `read_discounts` scope reaches the merchant as a store refusal too. The translation lives there rather
than in the gateway's exception handler because the Tool Gateway knows its transport only structurally and must
never import the platform's Admin adapter to name its error type (§35.9). A `userErrors` entry is a rejected
business change, not a transport failure — the store is unchanged and the same input would be rejected the same
way — so the gateway never retries it. The failed attempt is still written to the ledger.

One distinction the code cannot make is worth stating: `EXTERNAL_STORE_REJECTED` is the honest answer for a
refusal, and it is also what a **lost response** looks like. When Shopify applied a mutation and the reply never
arrived, the call fails under this code and the local commit does not run, so Margvia's documents and the shop
disagree until the next write or catalog sync reconciles them. The Admin client does not re-send a mutation that
may have reached the store, and both discount creates look their title up before creating, so a discount a lost
reply left behind is reused by the next execution instead of duplicated (§35.16).

The window between the external write and the local commit is small but real. When the local commit fails inside
it — another actor bumped the document's version (`VersionConflictError`), or the document store itself refused
the write, which on GCP is a transient Firestore error arriving as whatever the adapter raised — the store has
already changed, so `commit` catches the failure **whatever its type**, replays the reversal the tool named
(`undo_external`), and re-raises the original error: `VERSION_CONFLICT` with `failed_check = "RESOURCE_VERSION"`
for the version race, `TOOL_EXECUTION_ERROR` with `failed_check = "UNEXPECTED_ERROR"` and the exception's type and
message for anything else. A reversal that itself fails — the same outage, a 429 that outlived the retry — is
logged, never what propagates, and it leaves a trace: the propagating error carries
`shopify = {"store_keeps_the_change": true, "undo_failed": "<ExceptionType>: …"}` and the executor writes it on
the `FAILED` row's `constraint_evaluation`, so a ledger that calls the action `FAILED` over a store that kept the
change states the divergence, the way the rollback path states one (§35.14).

Each tool names the reversal that fits it. `update_product_price` and `update_product_discount` rewrite the
previous price pair; `update_product_status` puts the product back to the status it had;
`update_checkout_message` rewrites the previous copy; `pause_campaign` re-activates the campaign rather than
leaving a merchant's campaign stopped for a decision that never committed; `create_campaign` deletes the activity
it just created (`delete_campaign`) rather than leaving it spending behind a campaign Margvia does not have;
`create_bundle` switches off the discount it just opened, `pause_bundle` switches the one it just deactivated
back on, and `replace_bundle_product` moves the discount back to the previous members at the previous depth;
`reorder_storefront` restores the previous featured order and `set_featured_product` puts the previous hero back
in front; and `update_free_shipping_threshold` points the discount back at the previous subtotal — or, on a store
that carried no threshold, switches off the discount the receipt in hand names
(`set_discount_active(active=False)`), the same reversal §35.14 makes for a threshold restored to `None`, so no
discount is left live on the storefront. The id it switches off is whichever discount the title lookup returned:
normally the one this call created, but one an earlier call updated when the store already held a
`Margvia free shipping` discount Margvia recorded no threshold for; deactivating it is right either way, since the
document the conflict leaves standing carries no threshold.

Five paths name no reversal, and what each leaves standing is stated rather than implied. `request_restock` names
none: the transfer it opened stands, and nothing in Margvia withdraws it — a conflicted action is `FAILED`, never
rolled back, so the reversal in §35.14 that deletes a transfer never runs for it; the merchant closes the transfer
in the admin. Four more name none only in the case where there is no previous value to return to, and in exactly
that case the change this call just made survives the conflict: `set_featured_product` with no previous hero to
return to (none named, or one no longer in the catalog) leaves the new lead in the frontpage collection;
`create_bundle`, `pause_bundle` and `replace_bundle_product` name none when no discount id was involved, which is
also the case in which no store write happened at all (§35.8). One more names a reversal that is defined to touch
nothing: `reorder_storefront` on a storefront whose previous featured block was empty — or named only products no
longer in the catalog, since the previous ids are resolved to the SKUs the catalog still carries — passes
`reorder_featured([])`, which answers `applied: false` (§35.12), so the new order — and the collection's switch to
`MANUAL` — stand.

What the ledger shows of this path depends on whether the reversal succeeded. The conflict propagates out of the
tool before its `ApplyOutput` is built, so the receipt `write_through` returned is discarded: when the reversal
succeeded, the row records `{"failed_check": "RESOURCE_VERSION", …}` and no `shopify` key, and an auditor reading
the `actions` collection cannot tell from the row alone that the store was written and reversed inside that call —
only the shop's own history shows it. When the reversal failed, the row says so under `shopify`, as above. The
same window exists on the rollback path, and there it is compensated rather than merely named, with both receipts
on the row (§35.14).

Once the local commit has landed, no failure on a write-through tool's own path files the call `FAILED`: every
one of the thirteen re-reads its committed document through `read_back`, and a transient failure of that read
is logged and answered from the write — the data the commit wrote plus the version it returned, which is what
the read would have said. A `FAILED` row at that point would be a lie over a change applied in the store *and*
in the document, with no rollback payload: a row nothing could reverse through the gateway, since
`rollback_action` refuses a row that is not `SUCCESS` and a redelivery does not reverse but re-executes the
tool — failing it only where a precondition rejects a no-op (`STATUS_CHANGES`, `BUNDLE_ACTIVE`,
`CAMPAIGN_ACTIVE`, `BUNDLE_ID_AVAILABLE`, `CAMPAIGN_ID_AVAILABLE`, the two membership checks of
`replace_bundle_product`), and re-applying it otherwise, which for `request_restock` books a second lot. The
guard covers the read alone: the executor's own bookkeeping after the tool returns — the business-clock read
and the ledger `put` — is outside it, and a failure there propagates with no row written at all. It is also
the write-through tools' guard alone: `rollback_action` re-reads each restored document in `commit_restore`
with a bare `get`, so a transient failure of that read files the rollback `FAILED` after the restore has
landed.

### 35.14 Rollback reverses the store first

`rollback_action` mirrors the forward path: the store is reverted **before** the restore operations touch
Margvia's documents, so if the shop refuses the reversal, Margvia has not yet claimed the decision was undone. What
the store is asked to do is not read back from the ledger as frozen arguments. It is computed at rollback time,
by one pure function, from the document the rollback is about to produce, and the rule is one sentence: **after a
rollback, the store equals the restored document, translated by the field map** (§35.11). Rolling back a price
change after a *later* action changed the discount therefore sends the price pair with the discount as it stands
now, while the local restore still touches `price` only (§17.8): the two sides end on the same effective price,
which is the drift the field map exists to prevent. Every path of §18.4 — the verifier's, the merchant's, the
internal route's and the gateway's own step-failure compensation — runs through this one implementation.

**Between the two phases.** The local restore is two-phase in every mode — `plan_restore`, then
`commit_restore` under the versions the plan read (§17.8) — and the store reversal runs between them:
`ToolGateway._apply_rollback_tool` plans the restore, then `_plan_store_reversal` hands the planned documents,
the documents as they stand, the original ledger row's external ids
(`constraint_evaluation.shopify.external_ids`), one `products` query and the clock's `now` to
`margvia_tools.shopify.reversal.project_store_state`; the executor makes the projected calls through
`_reverse_in_store`, and only then commits. The receipts land on the rollback row's `after_state["shopify"]`
as `{"reversed": [...], "skipped": [...]}` — one receipt per call made, one sentence per call the projection
could not build — and the key is present only when a call was made or skipped. A store refusal fails the
rollback `FAILED / EXTERNAL_STORE_REJECTED` (`failed_check = "SHOPIFY_WRITE_REJECTED"`, the store's own words
in `message`) with nothing restored locally; the merchant grants the scope or resyncs the catalog and asks
again (§18.4).

**Projection is per document family, not per tool**, because several tools touch the same document and the
store must mirror *the document*, not the tool that last changed it. `STORE_REVERSALS` maps each of the thirteen
reversible tools to its family and the fields it changes, so a projection emits only the store writes those
fields imply:

| Family | Tools | Store calls projected from the restored document |
| --- | --- | --- |
| `products` | `update_product_price`, `update_product_discount`, `update_product_status` | `set_price(sku, list_price, discount_pct)` when the tool touched `price` or `discount_pct` — Shopify's price pair is one write, so a restored price and a restored markdown both send the pair the document now holds; `set_product_active(sku, active)` when it touched `active` |
| `bundles` | `create_bundle`, `pause_bundle`, `replace_bundle_product` | `set_discount_active(discount_gid, active = status == "active")` for `status`; `update_bundle_discount(discount_gid, skus_before, skus_after, discount_pct)` for `product_skus` — the delta from the members as they stand to the restored members, at the depth `bundle_depth` recomputes from them |
| `storefront` | `reorder_storefront`, `set_featured_product`, `update_free_shipping_threshold`, `update_checkout_message` | `reorder_featured(skus)` with the SKUs of the restored `featured_ids` the catalog still carries, or of the restored `featured_product_id`; `set_free_shipping_threshold(threshold, starts_at = now)` for a restored threshold, `set_discount_active(discount_gid, active = False)` when the restored threshold is `None` and the ledger names the discount the action created; `set_shop_metafield("checkout_message", value)` with the restored copy, `""` when the store carried none |
| `campaigns` | `create_campaign`, `pause_campaign` | `upsert_campaign(campaign_id, title, active = status == "active", daily_budget)` — addressed by Margvia's campaign id, so one call carries the restored status and budget whichever of them the tool changed |
| `inventory` | `request_restock` | `delete_transfer(transfer_gid)` — the lot the restore removes is the transfer the action opened |

Identity comes, in order, from the document itself (`bundles.external_discount_id`), the original action's
ledger row (`external_ids.discount` for a bundle rolled back from its own creation or for a free-shipping discount
the action created, `external_ids.transfer` for a restock), and `shopify_links` through the writer for every
SKU-addressed call. The function reads nothing — the executor passes the documents, the catalog and the clock in —
and it is the same function the conflict compensation below runs.

**A projection that cannot build a call states the skip instead of guessing**, which is the same honest outcome
the conditional writes report on the forward path (§35.8): the store never held that object. Each skip is one
sentence on the receipt, and the local restore proceeds:

- a bundle with no discount id on its document or its ledger row — created before Margvia held the store, or
  priced so that it implied no discount: `bundle {bundle_id} carries no store discount; nothing to reverse in the
  store`;
- a storefront restored to an empty featured order, or to ids the catalog no longer carries: `the restored
  storefront leads with nothing the catalog carries; the collection keeps its order` — an empty order would only
  switch the merchant's collection to `MANUAL`, a change the restore never needed, and `reorder_featured([])`
  itself issues nothing;
- a hero restored to `None`: `the restored storefront names no hero; the collection keeps its order` — the
  membership the action added to the `frontpage` collection is not undone, as on the forward path; a hero whose
  product left the catalog: `the restored hero '{id}' is no longer in the catalog`;
- a threshold restored to `None` on a row whose receipt names no discount: `the store carried no threshold before
  and the ledger names no discount to switch off`;
- a restock whose row carries no transfer id: `no transfer id on the ledger row; the store holds no transfer to
  withdraw`;
- a payload that restores no document of the tool's family: `the rollback restores no {family} document`.

**A rollback without a store connection says the store keeps the change.** When the action reached the store but
the rollback runs with no writer attached — the flag switched off since the action, or `commerce_api` has not yet
attached the connection it opens in its lifespan — Margvia's documents are still restored, because the merchant
asked for the decision undone, and the row carries `after_state["shopify"] = {"reversed": [], "skipped": ["the
action reached the connected store, but this rollback has no store connection; the store keeps the change"]}`
(`NO_STORE_CONNECTION_SKIPPED`): a plain `SUCCESS` would read as the store having been reverted too. The receipt is
written only when the original row's receipt applied something (`constraint_evaluation.shopify.applied` truthy) —
a forward receipt that applied nothing, say on a store with no `frontpage` collection, leaves the store nothing to
keep — and a flag-off action rolled back flag-off carries no `shopify` key on either row: with `ApplyInput.shopify`
`None` there is no projection, no receipt and no store read, and `test_store_reversal.py` pins that byte-identity
per tool.

**What a rollback may ask the store to do is closed**, because a rollback runs possibly days after the action and
in a different process — a verifier-driven rollback waits out the verification window (§9.5). Every method a
projection can emit is one of the twelve names in `INVERTIBLE_IN_STORE` — `set_price`, `set_product_active`,
`set_inventory`, `adjust_inventory`, `set_free_shipping_threshold`, `set_shop_metafield`, `upsert_campaign`,
`delete_campaign`, `reorder_featured`, `set_discount_active`, `update_bundle_discount`, `delete_transfer` — and a
coroutine on `ShopifyWriter`; the projection emits nine of them. `_reverse_in_store` checks every call against the
set **before any call is made** and refuses an unknown name with the `ROLLBACK_STORE_INVERSE` precondition
(`FAILED / PRECONDITION_FAILED`, observed `{"methods": [...]}`), so a bad name in the middle of a list cannot leave
the calls ahead of it applied under a row the executor refuses. The same pass applies the forward path's sibling
guard: for every `set_product_active` call it asks `ShopifyWriter.sibling_skus` and refuses
`SINGLE_VARIANT_PRODUCT` (observed `{"sku", "sibling_skus"}`) when the Shopify product carries other variants — a
variant the merchant added after the pause, then linked by a sync, would be published by the reversal, so the
rollback refuses before any call, as `update_product_status` refuses before any write (§17.1, row 13), and the merchant
acts in the store; the tombstoned link of a variant Shopify deleted (`variant_gone`) counts neither as a sibling
nor as an identity. `tests/test_shopify_map.py` holds the coverage: every tool the catalog marks reversible has a
`STORE_REVERSALS` entry or is named in `NO_STORE_REVERSAL`, a set that must stay empty — a name there is a
documented decision, never a shortcut — and every name in `INVERTIBLE_IN_STORE` is a writer method;
`test_reversal.py` reads the emitted names off the projection's source and holds them inside the set. The miss
those guards close is silent otherwise: a tool without an entry would roll back in Margvia and leave the store
changed.

**The mirror hazard is compensated, not merely named.** If `commit_restore` hits a version conflict — another
actor touched the same document between the store reversal and the restore — the store has already been reverted
while Margvia's document keeps the change. The executor re-reads the documents and runs the same projection once
more, *from* the planned documents the store now holds *to* the documents as they stand — the direction matters
for a bundle, whose member delta is what moves the discount forward again; projecting a document against itself
would send an empty delta under a row claiming the store agreed — executes those calls, and raises
`StoreReversedConflict`, a `VersionConflictError` that carries both receipts. The row is `FAILED / VERSION_CONFLICT`
(`failed_check = "RESOURCE_VERSION"`) with `constraint_evaluation.shopify = {"reversed": [...], "reprojected":
[...]}`, so the store and the document agree again and the row says exactly what happened twice. A conflict on a
rollback whose store never moved — no connection, or nothing projected — is a plain conflict with no `shopify`
key. Three cases record a divergence under `reprojected` instead of a list, stated rather than hidden:
`request_restock`, whose reversal deleted a transfer Shopify minted the identity of (`{"skipped": "a deleted
transfer cannot be recreated under its original identity"}`, `RESTOCK_REPROJECTION_SKIPPED`); a row whose tool has
no `STORE_REVERSALS` entry and whose frozen inverses were replayed (`{"skipped": "a row written before the
projection existed carries frozen inverses only; nothing can be re-projected"}`, `LEGACY_REPROJECTION_SKIPPED` —
unreachable for any catalog tool, since every reversible tool has an entry); and a re-projection that itself
fails, logged rather than raised because the conflict is the error worth reporting
(`{"error": "<ExceptionType>: ..."}`).

In each of those the reconciliation is the rollback's redelivery — a `FAILED` row never blocks the verifier's or
the merchant's next request (§18.4) — and every projected write is an absolute set the redelivery simply makes
again, except the transfer delete, which the store refuses a second time. There the redelivery reads the withdrawal off
the failed row's receipt — `_transfers_already_withdrawn` scans the `FAILED` rows under the action's
`rollback:{action_id}` and `compensate:{action_id}` keys for a `reversed` receipt that applied
`delete_inventory_transfer` with a transfer id — skips that delete, records `transfer {gid} was already withdrawn
by rollback {action_id}, which lost its version race after the store was reverted; nothing left to delete` under
`skipped` (`TRANSFER_ALREADY_WITHDRAWN`), and completes the local restore, so the divergence lasts exactly one
attempt. The catalog sync does not stand in for that: it copies `inbound` from the local document rather than
reading transfers out of Shopify. The ordering is still the right one: a store left changed under a ledger that
claims it was undone is the worse of the two.

**A rollback payload may carry a `store_inverses` list** of frozen `{method, kwargs}` pairs; nothing in the
catalog writes it, and `build_rollback_payload` has no parameter for it. The executor reads the list only for a
row whose tool has no `STORE_REVERSALS` entry, replaying it newest change first under the same closed-set check;
since every reversible tool has an entry, such a row of any catalog tool is projected like any other and its
frozen list is ignored — the projection wins whenever both exist.

Two things can block a rollback outright, both leaving the store and Margvia unchanged so that nothing is lost
but the reversal:

- Every SKU-addressed reversal but one resolves the SKU through an **active** `shopify_links` row — and the
  catalog sync writes that row's `active` from the product's Shopify status, not from whether the SKU is linked. A
  catalog sync run while a product is off sale therefore marks its link inactive, and a rollback that then has to
  price, feature or re-member a bundle around that SKU fails `EXTERNAL_STORE_REJECTED` on `ShopifyIdentityError`;
  the catalog sync is the fix. The exception is the product's status itself: `update_product_status` moves a
  product between exactly the two states that flip the link, so `set_product_active` addresses the SKU through its
  newest link of any state (an active one first) in both directions — publishing through the link the sync
  drafted, and drafting again on the rollback of that publish, when no sync has run in between. What blocks a
  status reversal is a SKU with no link at all, or the sibling guard above. The restock reversal is addressed by
  the transfer's gid, never a SKU, so only the transfer case below blocks it.
- `inventoryTransferCreate` opens a `DRAFT`. Once the merchant has marked the transfer in transit or received,
  `inventoryTransferDelete` is expected to be refused — the live probe pending in §35.12 settles this — and any
  refusal fails the rollback `EXTERNAL_STORE_REJECTED` with the store's own words on the ledger: the goods are
  moving, and the honest record is that the local lot cannot be cancelled either.

What a store reversal never undoes, beyond what §17.8 lists for every mode: the `frontpage` collection's
switch to `sortOrder: MANUAL` and the products the featured writes joined to it (§35.12); a marketing
activity, which the rollback pauses and never deletes; a bundle's discount, which it switches off and never
deletes; and — as the pending probe is expected to confirm (§35.12) — a transfer once it has left `DRAFT`. The
status write is the whole Shopify product's, which is why the sibling guard stands on both paths rather than a
per-variant reversal.

### 35.15 Importing history

`require_simulated_store` refuses simulated commerce writes while Shopify is authoritative (§35.7), and it is
right to: a simulated purchase would book revenue the shop never took and move stock the shop owns. Stating what
already happened is a different act, and it is exempt from that guard — the past is not the present. The reason it
has to exist is that every detector compares now against a baseline (velocity, conversion, days of supply,
margin), so a store connected this morning has none and the agent is blind until weeks of traffic accumulate. The
import never touches inventory: every order is ingested with `adjust_inventory=False`, because the stock those
orders consumed is already absent from the quantity the catalog sync read out of Shopify, and replaying their
effect would subtract it twice.

**The past is recorded, never announced.** Both importers write through the same `EventService` handlers as the
live routes — `ingest_order`, `ingest_session`, `ingest_checkout` — so an imported fact lands in its collection
with the same document shape and the same causal envelope in the immutable `events` log (§12.4); but they pass
`publish=False`, and `persist_and_publish` then appends the event to the log and returns before the bus is
touched. Nothing reaches the signal worker. That is the same shape in which the seed loader records the committed
sixty-day history — a direct write to the collection and the immutable log, nothing on the bus — and it is the
only correct shape for a backfill: the detectors read the collections — velocities from
`orders`, conversion from `sessions` and `checkouts` — not the bus, so a published back-dated `order.created` would
only wake the worker on history, and sixty days of orders would open detector runs, incidents and agent runs
mid-import against a real store, with real tool calls. Deduplication is the ingest's own (§12.4): an event id
the log already holds — or, for an order, an `order_id` the `orders` collection already holds — is answered
`deduplicated` and counted `already_imported` rather than imported, so a retry or a wider window replays nothing
and the counts state what the run *added*.

Three internal-token-guarded routes under `/internal/history`, because stating a store's past is an operator
action and not something a storefront visitor can do. All three are exempt from `require_simulated_store`; only
one of them needs the connected store. `import-shopify-orders` reads it and is therefore real-store-mode-only
(409 `real-store mode is off` otherwise, 503 when no Admin client is attached); `import` states history from its
body and works in either mode; `bootstrap-configuration` loads configuration, not history, and sits beside them
because a real-store world is built from the three together:

| Route | What it does |
| --- | --- |
| `POST /internal/history/import-shopify-orders?days=N` (default 60) | `ShopifyHistoryImport` reads the store's own paid orders from the Admin API — `created_at:>={since} financial_status:paid`, fifty per page, cursor-paginated, `since` computed on the clock — and records each as `ord_shop_{id}` with its `order.created` event (`evt_shop_history_{id}`, `source = "shopify_history"`, `occurred_at` = Shopify's `createdAt`), the line's `item_discount` derived from the discounted total, inventory not moved and nothing published. Answers `counts = {orders, already_imported, skipped_unpaid, skipped_unlinked, skipped_malformed, line_items}`: `orders` and `line_items` count what this run added; `skipped_unpaid` a node whose `displayFinancialStatus` is not `PAID`; `skipped_unlinked` an order Margvia cannot attribute in full — no line items, a line without a SKU, or a line the ingest refuses because the synced catalog does not hold its SKU (a product archived since the sale) — skipped whole rather than imported partially, because an unattributable line would distort the order's margin; `skipped_malformed` a node without an id, a `createdAt` or a positive integer quantity, counted instead of aborting the page. A page that claims more without a usable `endCursor`, or with the cursor just used, fails the import rather than looping (the catalog sync's guard, §35.6); the pages already read stay recorded |
| `POST /internal/history/import` | `HistoryBatchImport` records **stated** history — `orders`, `sessions` and `checkouts` supplied in the body as the same typed payloads the public ingestion routes accept (§21), unknown fields refused — for the facts Shopify exposes no API for; written the same way, never published. Answers `counts = {orders, sessions, checkouts, already_imported}` |
| `POST /internal/history/bootstrap-configuration` | `ScenarioEngine.load_seed(configuration_only=True)`: loads what Shopify has no opinion about and nothing it holds |

`configuration_only` is the seed loader's real-store shape. It writes the store document — the customer segments,
the detector thresholds, the simulation constants and the storefront — and answers `counts = {segments}` only:
`products`, `inventory`, the demo `campaigns` and the committed `orders`, `sessions` and `checkouts` history are
not loaded. The catalog and the stock are the store's and arrive by catalog sync and webhook; the history arrives
by import; and the demo campaigns stay out because their offers target demo product ids no real store lists, and
every campaign of the store is projected into what the model is shown (§15.4). The storefront is loaded with the
same rule applied inside it: its `free_shipping_threshold`, `checkout_message` and `checkout_message_template_id`
are Margvia's own configuration and stay, while its product references — `featured_ids`, `featured_product_id`,
`product_order` — arrive blank (`[]`, `null`, `[]`), because the planner is shown the current storefront and a
demo id there would be a product the merchant never listed; the synced catalog fills them through the agent's own
decisions. The route seeds from the scenarios directory the app was built with, never from an environment variable
read at request time, so the Lab's reset and this route load the same seed.

Sessions are why the second route exists. Visit-level traffic lives in Shopify's analytics product, not the Admin
API, so the conversion baseline cannot be seeded the way orders can: real-store mode fills it from
`checkouts/create` webhooks going forward, and conversion and checkout-friction detection stay partial on a freshly
connected store (§35.4, §35.8). The one caller that legitimately states history directly is the certification
suite, which backfills a known-shaped past for the real SKUs before it throws situations at the store (§35.10).

### 35.16 Idempotency

Three layers, because none of them covers the others.

- **Margvia's ledger key short-circuits before any store call.** The gateway queries the `actions` collection by
  `idempotency_key` with `status == "SUCCESS"` before the tool is applied (`_find_completed`), so a prior success
  answers `SKIPPED_IDEMPOTENT` with the stored result and the writer is never reached; the key families and their
  scope are §17.4's. A prior `FAILED` attempt does not block a retry, on either path: a rollback that reverted the
  store and then lost its version race is filed `FAILED`, and its redelivery reads the one store call it must not
  repeat — a withdrawn transfer — off that failed row's receipt (§35.14).
- **Shopify's `@idempotent` directive is mandatory on the inventory mutations.** The Admin API has no
  request-level idempotency key, only a field-level directive, and `inventorySetQuantities`,
  `inventoryAdjustQuantities` and `inventoryTransferCreate` are refused outright without `@idempotent(key: $key)`.
  The key Margvia passes is the action URI `margvia://action/{action_id}`, which the executor hands every tool as
  `ApplyInput.action_uri` (`request_restock` falls back to `margvia://restock/{sku}/{eta}` for a caller that
  supplied none), so a retry of the same action cannot double-apply. The same URI is carried into the shop as a
  human-readable back-reference, by a different field per mutation: `referenceDocumentUri` on the two quantity
  mutations, and `referenceName` on `inventoryTransferCreate`, whose input shape has no `referenceDocumentUri`. Of
  the three, `inventoryTransferCreate` is the only one any tool reaches (§35.12).
- **Natural idempotency where the API allows it.** `marketingActivityUpsertExternal` is addressed by `remoteId`,
  and Margvia's campaign id *is* the `remoteId`, so a redelivered create updates the one activity instead of
  opening a second. Both discount creates look their title up before creating (`_find_automatic_discount`): the
  free-shipping discount is addressed by its stable title (`Margvia free shipping`), so repeated threshold changes
  edit one discount instead of stacking competing ones on the storefront, and a bundle's discount by
  `Margvia bundle {bundle_id}`, which `create_bundle_discount` reuses — brought to the requested members and
  depth, the receipt marked `reused` — when it already exists. The lookup pages `automaticDiscountNodes` fifty at
  a time under a `title:` search, matches the title exactly across every automatic discount type —
  `DiscountAutomatic` is a union in the Admin API, so `title` is read through one inline fragment per concrete type
  (buy-X-get-Y, free shipping, basic, app) — and reads on until the store has no more to say, because a title
  search is a filter the store applies loosely and the exact match can sit past the first page. An absolute
  inventory set states the quantity it expects to find (`changeFromQuantity`), so a replay against a shelf that
  has moved is rejected rather than applied.

**The transport retry re-sends only what cannot apply twice.** A lost reply is indistinguishable at the transport
from a request that never arrived, and Shopify may already have applied the mutation. `ShopifyClient.graphql`
(`margvia_platform.shopify.client`) therefore re-POSTs a **mutation** only on `httpx.ConnectError`,
`httpx.ConnectTimeout` or `httpx.PoolTimeout` (`_NEVER_LEFT`) — the failures in which no byte provably left the
client — and fails any other `httpx.TransportError` on a mutation (a `ReadTimeout`, a `RemoteProtocolError`, …)
at once, as a `ShopifyApiError` naming the exception type and saying it was not retried because the request may
have reached the store; the caller's own idempotency, above, decides what the next attempt does. A **read** is
re-sent on any transport error, because a repeated query changes nothing in the store and a slow page must not
abort a sync. The classifier is `is_mutation`: a document whose first keyword is `mutation` writes, and one that
opens with `query` or a bare selection set — the catalog sync's variant pages, the writer's three reads, the
history import's order pages — only reads; `tests/test_shopify_map.py` holds every operation document, and the
writer's and the sync's read documents, to it, so neither kind can be misclassified unnoticed. Re-sends are
bounded at five attempts with a backoff of `min(2^attempt, 4)` seconds; a 429 or 5xx answer is re-sent within the
same bound after the `Retry-After` the store names, and the last answer's status propagates as
`Admin API HTTP <status>`. Nothing at the gateway retries: a transport failure that outlives the client is a store
refusal there (§35.13).

With that, the three layers cover every mutation. The ledger key stops a redelivered plan step; the `@idempotent`
directive covers the three inventory mutations; `remoteId` covers the campaign upsert; absolute sets cover prices,
status, the metafield and the collection order; and lookup-before-create covers the two `create` mutations that
address nothing existing and accept no `@idempotent` directive — `discountAutomaticFreeShippingCreate` (the first
threshold change in a store) and `discountAutomaticBxgyCreate` (every `create_bundle` that implies a discount). A
lost reply after a create still fails the tool `EXTERNAL_STORE_REJECTED` (§35.13), but the next execution finds
the discount by title and reuses it instead of adding a second one, so the store cannot end with two discounts
where the ledger records one.

---

# Appendices

## Appendix A — What changed from v2, and what changed in v3.1

This appendix is the document's only changelog. The body of this specification describes Margvia as it
is; the history of how it got there lives here, and nowhere else. Entries cite the pull requests of the
product repository. A.1–A.5 record the move from v2.0 to v3.0 (PRs merged 2026-08-22 through 2026-08-27;
the v2.0 baseline is 2026-08-19, and a few load-bearing changes predate the PR series as direct commits),
with two entries kept where they landed: #55 amended A.3's tool-count row and #56 added A.4's
store-reversal entry when those pull requests patched the v3.0 file in place. A.6 records the move from
v3.0 to v3.1 (#53–#57, merged 2026-08-29 as one linear stack). "v2" below means the original 2026-08-19
specification: several PRs amended the v2 file in place (#7, #16, #18, #20, #21, #23, #25, #40), and v3
integrates those amendments into the prose rather than leaving them as appended patch notes. v2.0 is
archived under `docs/archive/` and v3.0 joins it with this revision; both remain the historical record,
and this document is the authority.

Entries are grouped by theme, then ordered by the section that now carries the behaviour; A.6 is grouped
by section.

### A.1 Resolved ambiguities and settled questions

Questions v2 left open — or answered in a way the running product proved wrong — each settled in v3 in
the section named.

- **§9.3 — The daily review's authority.** v2 did not say whether the daily strategic loop could reverse
  an action. Settled: the review maintains, executes at most one proactive plan, or reopens
  revision-status incidents for replanning; rollback belongs only to the verifier (`HARMFUL` /
  `POLICY_BREACH`) or to the merchant. The GCP scheduler now enters through the §9.3 gate instead of
  triggering the agent runtime directly (#20); the revisit set was completed alongside `NO_ACTION` (#36).
- **§9.5 — The verification window.** v2's observation window was unbounded against the goal horizon,
  so a 7-day window against a 7-day goal never closed its loop. Settled: every window is bounded by the
  goal's deadline on the business clock, with a one-hour floor, recording `effective_window_seconds`,
  `window_shortened` and `business_due_at` (#39). The `HARMFUL` tolerance is stated:
  `max(5 % relative, 0.01 absolute)`.
- **§9.5.1 — What a rollback proves.** v2 stopped at "roll back". v3 adds the post-rollback read: after
  a successful `HARMFUL` rollback, one more verification (`kind: post_rollback`) attributes the harm to
  the `action` or to the `environment` against the copied baseline — a natural experiment, stated as
  such, and the only thing that releases the repeat guard (#49).
- **§9.7 — Goal completion.** v2 assumed the goal ends; the code never writes `completed`. v3 states
  what exists (the summary materialises on demand as `partial`, the Console switches to week-complete
  wording on business time, the reactive loop keeps running) and specifies automatic completion as a
  pending requirement (the gap was exposed while building the summary, #44).
- **§10.2 / §16.3 — Money committed by restock.** `request_restock` (#29) was the first tool that
  commits purchasing money with no policy cap. v3 specifies `hard_constraints.maximum_inventory_spend`
  and policy rule 10 `INVENTORY_SPEND_EXCEEDED` — specified, pending implementation (see A.5).
- **§10.4 — Contract immutability.** v2's `GoalContract` was immutable, full stop. Settled: the
  contract is versioned — a confirmed amendment creates an immutable revision N → N+1 over seven
  amendable constraint paths with a declared relaxation direction; the horizon and the frozen baseline
  are never amendable (#41, #43).
- **§15.3 — Model backends.** v2 named only Vertex. v3 names the three backends honestly — `fake`
  (test double for gates and evals), `litellm` (development), `vertex` (the product and the submission)
  — with the per-stage reasoning-effort requirement (litellm backend commits `9a27f66`…`25c03c9`; real
  list prices and null-not-zero cost, #26).
- **§15.6 — State and memory.** v2 §15.4 promised "previous action outcomes related to the same
  entity" in one bullet, and nothing implemented it. Settled as a full contract: the model is stateless
  (one ADK session per run, `include_contents="none"`), the ledger is the memory (≤ 25 joined
  prior-outcome rows), a deterministic repeat guard bars `(tool, entity, direction)` repeats of
  verified-harmful calls, released only by `environment` attribution (a merchant release directive is
  specified pending — §15.6); no cross-goal memory, no learned memory (#47, #49).
- **§16.3 — Rule 4 under an existing breach.** v2 stated the stockout ceiling absolutely; the gate's
  relative branch carried a documented divergence "until PRD v3 settles it". Settled the way the code
  implements it, per SKU: absolute ceiling while the SKU is within the limit; when it already breaches,
  plans must not worsen it (0.01 noise tolerance) and must strictly improve it for the SKUs the incident
  is about; equality passes (`LIMIT_EPSILON` 1e-9). Rationale: the constraint bounds what the action
  does, not the world it inherits (commit `22458ca`, #28; made exact by #50/#51).
- **§16.4 — Ranking.** v2 listed three terms; the code scores four — positive marketing spend is not
  charged twice (it already reaches the score through the downside term) and spend savings keep their
  credit. v3 adopts the documented deviation with the default weights 0.5 / 1.0 / 5.0, strict `> 0`
  selection and ties broken on planner order (commit `22458ca`, named in CONSTITUTION rule 2; tie rule
  #50).
- **§18 — The incident state machine.** Four documented code extensions become the specification:
  `PLANNING | REPLANNING → NO_ACTION` (#36), `PLANNING → FAILED` on `FAILED_SCHEMA` (#27),
  `ROLLED_BACK → REPLANNING`, and the separate merchant transition table with `CLOSED_BY_MERCHANT`
  (#41) — 12 statuses in total, plus the five status sets and the distinct question each answers.
- **§22.3 — The merchant status vocabulary.** v2 listed 8 labels; the Console speaks 13 (12 statuses
  plus the synthetic `AWAITING_MERCHANT`), including "Reviewed — no action worth taking" and "Closed by
  you"; terminal states read honestly (#21, #36, #41).
- **§11 — Determinism of the stockout estimate.** Seeding the Monte-Carlo estimate from a minted run id
  made rule 4 flip on borderline plans between two runs of the same scenario, and sampler noise moved
  untouched SKUs by more than the tolerance. Settled: the simulation seed is business identity
  (`store : trigger_type : signal_type : entity_ids : goal_version : replan_count`), persisted on the
  verification (#50), and before/after estimates share their random draws (inverse-CDF Poisson over
  common uniforms), moving the anchors to 0.452 / 0.478 / 0.988 (#51).
- **§26 — Delivery identity.** v2 promised idempotency; a redelivered Pub/Sub push still executed every
  tool twice, because each delivery minted a fresh run id. Settled: `workflow_run_id` derives from the
  trigger's delivery identity, a decided run is echoed with `duplicate: true`, and 900-second delivery
  leases guard every at-least-once hop (#43, #45; earlier lease groundwork in commits `883cf9c`,
  `eed1d1c`).
- **§6 / §8 — Honest scope exceptions.** Two flag-gated, documented deviations become specified modes:
  the Shopify development-store bridge (#31/#32 → §35) and the Telegram outbound decision channel
  (#45 → §34). The non-goals restate the boundaries that still hold (no production commerce integration
  — no OAuth, no App Store, no second store or location, no production merchant data; nothing inbound
  from Telegram; no real customer sends). Also settled: the primary interface is not a chatbot — the intervention
  thread is a bounded channel of closed intents, and read-only business Q&A stays out of the MVP.
- **§23 — The clock rules.** The business-clock split — business-facing timestamps and the goal horizon
  on the virtual clock; deterministic agent math (LoadContext, verifier metric reads) on the real clock,
  so outcomes never depend on machine load — lived only in contributor docs. v3 makes it the
  specification, together with the `until` extrapolation cap, the additive `business_*` display stamps
  and the single `MARGVIA_TIME_SCALE` knob governing both playback and queue delays (#18, #22, #35).

### A.2 New subsystems specified for the first time

Behaviour that exists on `main` and that v2 never described. Each is now specified in the section named.

- **§9.1 — Guided goal intake** (#8): multi-turn compile with clarifying questions, an editable draft
  contract and an explicit two-click activation, replacing single-shot compile errors.
- **§9.2 — Frozen no-action baseline** (#30): `baseline_weekly_revenue` frozen once at `goal.activated`
  ingestion, never overwritten, preserved across amendments; revenue lift is measured against it.
- **§9.3 / §22.2 — Daily pulse** (#20): the `daily_review_gate` detector run persists each day's gate
  outcome, pinned to the virtual day, and the Console and Lab render it.
- **§9.6 — End-of-horizon goal summary** (#44): a deterministic, persisted projection — counts,
  financials against the frozen baseline, `approvals_required = 0` by construction kept apart from
  review requests, deduplicated human interventions, per-stage model cost.
- **§15.4 — Context projection** (#46): what the model was shown is persisted next to what was dropped
  and why (`unknown_key | non_numeric | not_token | placeholder`), guarded by an evidence allowlist and
  rendered in the Console.
- **§17 / §11 — `request_restock` and inbound lots** (#29): the thirteenth tool commits purchasing
  money, creates a confirmed inbound lot with a lead time, and the availability projection matures lots
  in business time; the one tool that resolves a supply constraint instead of dampening demand.
- **§21 / §22.5 — Storefront purchase simulation** (#40): shoppers buy from the sandbox storefront
  through `POST /v1/storefront/purchases` — server-owned pricing, atomic persistence, idempotent
  replay — and those purchases flow through the same perception pipeline as every other event.
- **§22 / §24.10 — Deterministic merchant narrative** (#16, #21, #37): the five-part business story,
  the decision inbox, honest terminal wording, and the rule that the simulation's numbers beat the
  model's prose.
- **§23 — Business clock** (#18, #19, #22, #35, #38): one virtual "now" derived from the active
  scenario run, identity when no run exists; continue-past-day-7; the server's run is the truth every
  browser shows.
- **§23 — Sandbox perturbation palette** (#23): five server-side recipes that synthesise ordinary raw
  events at three intensities (≤ 200 events per call); no palette action ever injects a signal.
- **§23 — Causal feed** (#25): the operations journal grouping every detector evaluation into causal
  cycles by `correlation_id`; quiet days collapse to one vigilance line; merchant-caused cycles say
  "You caused this".
- **§34 — Merchant intervention protocol and goal amendments** (#41, #43): five directive kinds
  compiled from natural language into closed typed intents, deterministic validation and dispatch,
  intervention requests, confirmation-gated amendments, leases on every hop.
- **§34 — Outbound decision notices** (#45): `ACTION_EXECUTED | ROLLED_BACK | POLICY_BLOCKED` leave the
  product through the Console thread by default and Telegram behind a flag — code-fired, best-effort,
  one attempt, outcome persisted, never able to alter a decision.
- **§35 — Shopify real-store mode** (#31, #32): a flag-gated bridge to one development store —
  HMAC-verified webhooks over five topics, catalog sync, authoritative inventory snapshots — later
  extended so the agent's tools write their change into that store before committing it locally
  (§35.11–§35.16, the amendment recorded in A.4); byte-identical behaviour when off.

### A.3 Corrected counts and refreshed text

Numbers and passages where v2 (or the in-place-amended v2) disagreed with the code. The code won; the
sections named now carry the correct values.

| Section | v2 said | v3 says | PRs |
| --- | --- | --- | --- |
| §8, §17 | 12 gateway tools | 14 tools; 13 merchant-grantable (`rollback_action` is system-initiated). `request_restock` (#29) and then `update_product_status` (#55) each added one; the §17.1 table carried neither count correctly until the outbound amendment | #29, #55 |
| §8 | one model row (Vertex) | three backend rows: submitted Vertex / development litellm / test-double fake | #26, pre-PR commits |
| §8 | core objective "over a seven-day horizon" | 3–14 days, 7 default (§10.3 already bound the span; `INVALID_HORIZON` outside it) | #42 (documented) |
| §12.3, §15.1 | 4 trigger types | 7 (adds `merchant_instruction_compile`, `merchant_instruction`, `goal_amendment`) | #41 |
| §13.3, §23 | the four detector decisions listed, their materiality reading unstated | `TRIGGERED` / `UPDATED_EXISTING_INCIDENT` are material; `SUPPRESSED` / `NO_MATERIAL_CHANGE` are the evaluated-but-quiet aggregate | #25 |
| §13, §14 | `DetectorContext` locked | the context extensions (`sku_prices`, `sku_unit_costs`, `affinity_pairs`, `average_order_value`) are part of the spec; inventory evidence gains `confirmed_inbound_until_goal_end`, `unserved_forecast_demand` | pre-PR build, #29, #46 |
| §15.2 | 4 LLM stages | 6 stages (adds Objective Compiler, Incident Directive Compiler); the Verifier stage only summarises | #8, #41 |
| §16.2 | simulation factors unspecified | per-tool effect models incl. placement demand reallocation, inventory-capped revenue and the restock model | `22458ca`, #29 |
| §18 | 10 incident statuses | 12 (`NO_ACTION`, `CLOSED_BY_MERCHANT`) | #36, #41 |
| §19.4 | 2 Cloud Tasks queues | 3 (adds `merchant-instruction-tasks`) | #41 |
| §20 | 21 collections, 8 indexes | ~30 collections, 24 composite indexes (`firestore.tf` is normative) | #31, #41, #43, #44 |
| §21 | route list incl. an Internal block that never matched served routes | the full served inventory, grouped by audience, flag-gated routes marked | #4, #9, #16, #23, #25, #40, #41, #44 |
| §22.3 | 8 status labels | 13 labels with rank order and buckets | #21, #36, #41 |
| §22.4 | 14-step timeline | 23 trace stages (intervention, notification and post-rollback families) | #41, #45, #49 |
| §24.5, §24.7 | synthetic pricing; $0 for unpriced | versioned real list prices; `null` + `unpriced_call_count`, never a silent $0; `USAGE_UNAVAILABLE` vs `NO_PRICING` | #26 |
| §11 | Monte-Carlo anchors 0.444 / 0.496 | 0.452 / 0.478 (500 draws, common random numbers); `inventory_risk` scenario anchor 0.988 | #51 |
| §19, §23 | time scale undefined beyond "accelerated" | one knob, both playback and queues; settings default 1.0 = the scenario's declared pace; shipped `.env.example` 300 | #22, #35 |
| §26 | timeouts unspecified | local bus delivery 300 s (mirrors Cloud Run / Pub/Sub ack deadline); local task queue 120 s; compile proxy 60 s read / 5 s connect | #5, #34, #40 |
| §27, §29 | 4 eval suites, 38 cases | 5 suites, 52 cases (diagnosis 8, incident_directives 9, planning 13, policy_compliance 13, tool_trajectories 9) | #11, #29, #41, #47, #49 |
| §28 | 15 log event names | the names as actually emitted, per service (~10 more than v2 listed) | across the series |
| §29, §30 | build-plan tree and sequence | the real tree with the directory ↔ import-name table; §30 re-issued as a status ledger | — |

Two housekeeping facts the mining surfaced, recorded so they are not lost: `evals/out/report.json` at
`56f426f` reports 49 cases while 51 case files are committed (the report was overwritten by squash
merges of branches cut before the last two suites grew — regenerating it is part of the eval gate, and the
report has since been regenerated at 52/52 in the same change that added the 52nd case); and
the demand-elasticity default, which the mining found inconsistent between the simulator (−1.5) and the
Shopify catalog sync (−1.2), is now one number on both sides, with the sync preserving a tuned value
rather than re-defaulting it (§35.6).

### A.4 New sections and subsections

Section numbers 1–33 and every existing subsection number are unchanged from v2 (Appendix C states the
rule). v3 adds, appended after the existing numbers:

- **§9.5.1** Post-rollback read and attribution; **§9.7** Goal lifecycle; **§9.8** The merchant's loop.
- **§10.4** Amendments and revisions.
- **§13.5** Business snapshot and windows; **§13.6** What perception persists and costs.
- **§15.6** State and memory.
- **§16.5** The auditor's authority.
- **§17** new unnumbered subsections: the idempotency contract, ledger → events → publish ordering,
  multi-step execution, economic transactions and caps, rollback scope per tool.
- **§18** new subsection: Rollback paths (the five paths and who takes each).
- **§19.8** Local mode and adapter selection.
- **§22.6** Action ledger page; **§22.7** Motion and accessibility.
- **§23** new subsection: The business clock.
- **§25** items 24 (persisted context projection) and 25 (attributed post-rollback read) and a
  goal-amendment criterion, appended after the 23 v2 items, which keep their numbers verbatim.
- **§26** new subsection: At-least-once delivery discipline.
- **§30** re-issued as a delivery status ledger; **§31.2** build-discovered risks; **§33** re-issued
  with the as-built implementation contract and the citation-discipline point, plus a short
  working-agreement pointer (CONSTITUTION, CONTRIBUTING, `scripts/check.py`).
- **§34** Principal interaction protocol and **§35** Real-store mode — the two new top-level sections.
- **§35.11–§35.16**, appended after §35's first ten subsections when the bridge gained its outbound
  half: the field map, the operations and the writer, execution order and failure, rollback reversing
  the store first, importing history, and idempotency. The amendment also corrects the sections that
  described the bridge as inbound-only or carried a stale tool count — §2, §4, §6, §8, §10, §12, §17
  (including §17.1's catalog table and §17.7's economic map), §18.3, §19, §21, §22.5, §24.4, §26, §29
  and §33. §23 was **not** touched: its only Shopify references are the pre-existing
  `SHOPIFY_AUTHORITATIVE_MODE` refusals, which are unchanged. §35.1–§35.10 keep their numbers and their
  inbound content; what a production integration would add (OAuth, App Store distribution, multiple
  merchants and locations, production data) stays a non-goal in §6.
- A follow-up correction pass over the same material, against the code as built: the catalog counts (14
  tools, 13 merchant-grantable, `update_product_status` added to §17.1 and §17.8), the catalog sync's
  actual field preservation (§35.6, §35.11), the flag-off import criterion (§35.10), what the field-map
  registry does and does not guarantee (§35.11), the conditional and unreachable write paths (§35.8,
  §35.12), scope and transport failures against `EXTERNAL_STORE_REJECTED` (§35.13), the rollback
  coverage and its two silent divergences (§35.14), and the two `create` mutations outside the
  idempotency layers (§35.16).
- The store reversal (#56, `fix/shopify-store-reversal`, stacked on #55): the
  rollback's store write became a projection of the restored document, computed at rollback time per
  document family, covering every write-through tool and compensating the version-conflict window
  (§35.14, §17.8, §4); `replace_bundle_product` writes through (§35.8, §35.12); nineteen operations,
  with `update_bxgy_discount` and `delete_inventory_transfer` added and `create_inventory_transfer`
  given an inverse (§35.12, §17.7); lookup-before-create on both discount creates and the transport
  retry narrowed to requests that never left the client, closing the duplicate-create gap (§35.16,
  §35.13); the certification scenario is to become a matrix over the write-through tools, pending with the live
  probe (§35.10, §35.1, A.5).
- Appendices A–C (this material). v2.0 moves to `docs/archive/`.

### A.5 Pending in v3

Every `> **Pending (v3):**` callout in this document, consolidated. A pending item is a requirement of
this specification that is not yet implemented on `main`; the body never mixes pending behaviour into
implemented text. Each item is removed by the pull request that implements it, which updates this table
in the same change.

| Pending item | Carried in | What unblocks it |
| --- | --- | --- |
| Inventory spend guardrail: `hard_constraints.maximum_inventory_spend` (USD, optional; compiler default recommended) and policy rule 10 `INVENTORY_SPEND_EXCEEDED` (projected restock cost plus committed inbound lots within the goal ≤ remaining inventory budget) | §10.2, §10.3, §16.3 (home), §17.7, §25 | An ordinary feature change through the tool/policy fan-out: the contract field and compiler default, the gate rule with its reason code, the restock-cost projection, policy-compliance eval cases, Console wording |
| Per-stage reasoning effort on Vertex: the table (Action Planner `xhigh`, all other stages `medium`) is bound only on the litellm adapter today | §8, §15.3 | Binding the table to Vertex `ThinkingConfig` in the model factory; verified by the GCP-day Vertex smoke; a submission prerequisite |
| Goal completion at end of horizon: emit `goal.horizon_ended`, write the goal `completed`, materialise the summary once, stop new autonomous runs | §9.7 | A completion hook driven by the horizon check through the §9.3 gate; today the summary stays `partial` on demand and the reactive loop keeps running |
| Runtime honours `paused`/`cancelled`: the verifier and the plan-execution route must refuse replans and new tool executions under a non-active goal (rollback of a harmful action remains allowed) | §9.7 | A goal-status preflight in the verifier's decision branch and the execution route |
| Deployed-demo authentication: the GCP auth branch accepts any `Bearer` prefix; public write routes (orders, ingestion, scenario and sandbox controls, goal lifecycle) carry no operator token | §21, §26, §30 | Exact-token comparison (or Cloud Run IAM identity verification) on the internal branch and an operator token on the public write routes; a hard prerequisite of the GCP day |
| Terraform applied to a real project: the stack is committed and validates, but no GCP resource exists and no real Gemini call has been made | §3, §19.2, §30 | The GCP day (`docs/gcp-connection.md`): apply, deploy, smoke the Vertex backend — the submission's hard eligibility requirement |
| Billing budget enabled on the submission project (`enable_billing_budget` defaults off) | §26 | Turning the Terraform flag on before the GCP day |
| Inbound W3C `traceparent` extraction on HTTP hops: outbound propagation is written and tested, but internal HTTP handlers do not yet call the existing `extract_context` | §19.6 (referenced by §24.3) | Wiring `margvia_obs.extract_context` into the internal HTTP handlers the way bus pushes already attach `attrs_extract`; verified against Cloud Trace on the GCP day |
| Unclamped `available_inventory(on_hand, reserved)` helper: exported but unused by the live path and missing the `max(…, 0)` clamp | §11 | Aligning the helper with the normative availability projection, or removing it |
| Evidence map on the `DetectorRun`: suppressed evaluations persist only observed/threshold/impact today | §13.2, §25 | Persisting the same evidence dictionary a triggered evaluation carries, so the Console can show *why not* with full numbers |
| Hysteresis as a system property: bind the committed `resolve_*` values as the code-enforced minimum `success_threshold` per signal type | §13.4 | A plan-validation floor per signal type, so no model output can weaken the resolution bar |
| Merchant release directive for the outcome memory: an explicit "I accept this risk, try again" that releases a barred `(tool, entity, direction)` early, recorded as a human intervention | §15.6 | A new closed directive kind through the §34 channel; until it exists the bar has no bypass |
| Autonomous stop-selling: `update_product_status` selectable on its own under a merchant rule — a shortfall cost per unit (a merchant rule; whether it lives in the goal contract or only in the store configuration is open; default zero, so every score stays as it is), an expected-shortfall term in the effect model that every inventory plan pays, and a detector for a paused product that has recovered cover for the horizon (the way back on sale); a plan whose only step is the pause never scores above zero, so with the test double the tool executes only by `EXECUTE_ACTION` directive — nothing reserves it for the merchant | §16.4 (home), §16.2, §14, §17.1 | The product owner's approval of the design under review (a design note, not yet in the repository; the spec is to be written under `docs/superpowers/specs/`) once its effect on the `weekly_autopilot` week's scores is examined; then the simulator, contract compiler, detector and fake-planner fan-outs, `pl-013-inventory-stop-selling` flipping to selected plus a reactivation case |
| `FAILED_EXECUTION` recovery: a plan-execution failure must open a `RECOVERABLE_FAILURE` intervention request with `evidence.recoverable`, as `FAILED_SCHEMA` does; `REPLAN_EXHAUSTED` is declared but never opened | §17.6, §34.2 | Wiring the two request-opening paths in the runner and the verifier |
| Ledger back-fill: the verifier must write `verification_status` and `observed_result` onto the action rows it judged | §18.3 | A verifier write-back so a ledger row alone answers "did it work"; until then the join runs through `verifications.action_ids` |
| Two missing Firestore composites: `detector_runs` by `store_id` + `evaluated_at` desc, `campaigns` by `store_id` + `status` + `campaign_id`; and the registry-sync test must enumerate every equality+order query | §20 | Adding both to `firestore.tf` and extending `tests/test_registry_sync.py` |
| Committed OpenAPI dump per service | §21, §26 | Committing `app.openapi()` output for the three services, or keeping the reproducibility claim out of every submission document |
| Completed-goal display: once §9.7's `completed` write exists, the Goal page presents the finished goal with its summary instead of returning to the intake | §22.1 | Follows the goal-completion item above |
| Needs-review alignment: the web's `NEEDS_REVIEW_STATUSES` must include "Waiting on your review" exactly as the server's bucket does, guarded by the registry-sync test | §22.2, §24.10 | One web constant plus a registry-sync case over both bucket tables |
| `POLICY_BLOCKED` notice deliveries visible: persisted on the intervention request's `channel_delivery`, must appear in "Merchant notified" and the timeline like the other two kinds | §22.4, §25 | A read-path change in the trace/notification projection |
| Action-ledger links: the Technical-details Actions section links each executed action to its `/console/actions/{action_id}` record | §22.4 | A link in the Actions renderer (the page exists and is reachable by URL today) |
| Reset control parity: the run page's `Reset scenario data` control carries the same destructive warning and two-step confirmation as the other reset entry points | §23 | A confirmation step on one control |
| Final goal report persists in `extended`: today it renders only while the run is exactly `completed` | §23 | A run-status condition widened in the Lab run view |
| Scenario duration label derives from the effective time scale and backend: today a fixed "About one minute" | §23 | Computing the label from the run's effective `time_scale` and the configured backend |
| Vertex scoring of the evals: the model-driven suites have never been scored on `--backend vertex` | §27 | Running the suites on Vertex on the GCP day with the report attached to the submission evidence |
| Commerce API structured events: the service emits no dotted structured events for the operations it owns (at least `goal.activated`, scenario run start/completion, manual rollback) | §28 | Adding the emission calls with the standard dimensions |
| Structured-log dimensions: `trace_id`/`span_id` and the model dimensions are declared but not bound at every emission site | §28 | Binding them in the log formatter and at the model-call recording site |
| `LICENSE` committed before the repository is made public | §29, §32 | Choosing and committing a license file |
| Committed architecture diagram image including the observability layers | §29, §32 | Exporting the Mermaid masters in `docs/architecture.md` to a committed image |
| `human_interventions` declared on the `Incident` model: written by the manual-rollback route today but dropped by typed readers | §34.7 | Declaring the field (or moving the record to its own collection) |
| Pause, resume and cancel recorded and counted: today they change only the goal document's status, emit no event and are not counted in `autonomy.human_interventions` | §2.6, §7, §25, §34.7 | Goal lifecycle events (or timeline records) plus a summary counting term |
| Certification matrix and the live probe: `decision_reaches_the_store` over the thirteen write-through tools, `replace_bundle_product` as its own round trip, each row reading its family's fact back out of Shopify before and after the rollback — the frozen bundle's live round trip covers `update_product_price` (the price read back before and after a rollback) and `request_restock` (an applied transfer receipt on the autonomous decision's row), the other eleven with no live round trip; and the two reversal operations, `update_bxgy_discount` (`discountAutomaticBxgyUpdate`) and `delete_inventory_transfer` (`inventoryTransferDelete`), composed and unit-tested but never exercised against the development store (`operations.py` marks both *probe pending*) | §35.10 (home), §35.12, §35.1, §30 | Task 9 of the store-reversal plan: the probe against `margvia-dev.myshopify.com`, its findings recorded in `docs/shopify-tools.md` and `operations.py` — settling what §35.10's callout lists as assumed: reactivation through `set_discount_active` after `set_discount_inactive`, `metafieldsSet` with an empty value, the `frontpage` collection after an empty featured order, the `title:` filter of `automaticDiscountNodes`, a second `inventoryTransferDelete` after a lost reply, and whether `inventoryTransferDelete` accepts only `DRAFT` transfers — then the matrix and the re-certification whose bundle replaces the frozen 22/22 and records `CERTIFIED n/n` |

The submission deliverables that remain (the GCP deployment day and its prerequisites above, the demo
video, the architecture diagram, the LICENSE) are delivery status, not specification gaps; §30 is their
ledger.

### A.6 What changed in v3.1

Five pull requests, merged 2026-08-29 as one linear stack (#53 → #54 → #55 → #56 → #57; `main` moved from
`3f48187` to `8ea6302`), every one of them driven by running the product against a live Shopify development
store with a live model backend:

- **#53** — three defects that were in `main` regardless of Shopify: the battery read the developer's
  `.env`; stage output was unbounded, so LiteLLM reserved the model's entire output window on every call;
  one archived product with no demand pinned the store-wide stockout aggregate — a MAX over SKUs — at 1.0
  and rule 4 rejected every plan the agent would ever propose.
- **#54** — the `gauntlet/` certification suite (eight scenarios, `CERTIFIED` 16/16 against
  `margvia-dev.myshopify.com`), the prose-tolerant stage extractor, the planner prompt told each tool's exact
  parameter fields (v5), the three `/internal/history/*` routes, and a transport retry that covers a dropped
  connection.
- **#55** — the outbound half of real-store mode: the field map (`margvia_domain.shopify_map`, one
  translation in both directions, which caught the sync applying a markdown twice), seventeen atomic
  operations and `ShopifyWriter`, twelve of the thirteen merchant-grantable tools writing through before
  they commit (`replace_bundle_product` followed in #56), `EXTERNAL_STORE_REJECTED`, the fourteenth tool
  `update_product_status`; `CERTIFIED` 22/22 over ten scenarios.
- **#56** — the store reversal: after a rollback the store equals the restored document (`STORE_REVERSALS`,
  thirteen tools, `reversal.py`), the two-phase restore, `StoreReversedConflict`, two more operations
  (nineteen), `replace_bundle_product` writing through, lookup-before-create on both discount creates and
  the never-left transport rule.
- **#57** — the review findings of the whole stack closed: `gauntlet/tests` collected, the history import
  tested and silent on the bus, the last-object extractor, the output bounds as settings, the off-sale
  product coherent across perceive, reason and act, the undo on any local-commit failure with its trace on
  the row, the sibling guard on both paths, the tombstoned link, `read_back`, `NO_CHECKS`,
  `already_imported`, and the design finding that a pause on its own is never selected.

Entries are ordered by the section that carries the behaviour; each cites its pull request. Where a PR
amended the v3.0 file in place (#55, #56 and #57 each patched §35 and its neighbours), v3.1 integrates the
amendment into the section's final form rather than keeping the patch.

- **Front matter** — version 3.1; status at `main` `8ea6302` (2026-08-29); the v3.1 revision focus
  appended to v3.0's (#53–#57).
- **§9.5 — The verifier reads a product off sale as the simulator does.** The inventory read builds its
  `SimulationConfig` from the store document and merges the `products` collection through
  `merge_product_economics` — the seam LoadContext uses — so `active` reaches `build_state`, and a SKU with
  no forecast demand reads `stockout_probability` as an explicit 0.0. The simulator's zero-demand rule came
  with #53; the verifier's read, which had built its configuration from the store document alone, with #57.
- **§12.4 — Imported history is persisted, never published**: `persist_and_publish(..., publish=False)`
  through `ingest_order`, `ingest_session` and `ingest_checkout`; one sentence, cross-referenced to §35.15
  (#57).
- **§14, §14.1, §14.5, §14.6 — the fourth `DetectorContext` extension, `off_sale_skus`**
  (`build_off_sale_skus` in the signal worker): `adjusted_daily` reads a product off sale as zero demand,
  the inventory detector skips it, the overstock detector never names it, and a bundle pair naming it is not
  a candidate — the perception half of the off-sale rule (#57).
- **§15.3 — Output bounds and the extractor.** Every stage's output is bounded through the generation config
  (#53); the bounds are deployment settings — `Settings.model_max_output_tokens` 8192
  (`MARGVIA_MODEL_MAX_OUTPUT_TOKENS`) and `Settings.model_planner_max_output_tokens` 16384
  (`MARGVIA_MODEL_PLANNER_MAX_OUTPUT_TOKENS`) — handed by `BoundedRunEngine` to `StageInvoker`, sized for
  a thinking model and raised rather than edited (#57). `extract_json_payload` tolerates a fenced block and
  surrounding prose (#54) and takes the **last** top-level JSON object, because a reasoning model may quote
  a fragment in its thinking (#57); schema validation stays the only correctness gate.
- **§15.4** — the `sim_config` row states the economics precedence of `merge_product_economics`: an authored
  `sku_economics` entry wins on price, cost, discount and elasticity, and `active` is the product document's
  in every case — the home the §27 runner sentence and the glossary point at (#57).
- **§16.2 / §16.2.2 — A product off sale sells nothing in the simulator.** `SkuEconomics.active`, stamped
  from the `products` document by `merge_product_economics`, reaches `build_state`, which parks the
  velocity-derived demand as `paused_demand_per_day` and forecasts zero until a step puts the product back
  on sale; the effects registry counts 14 entries and gains the `update_product_status` row; a campaign on an
  off-sale target adds nothing (#55 the tool and its in-plan effect; #57 the baseline rule and the campaign).
- **§16.4 — A pause on its own never clears selection.** Stated where selection is specified: `rank_plans`
  selects only a strictly positive score and the effect model carries no shortfall cost, so a plan whose only
  step is the pause is never selected and, with the test double, the tool executes only through an
  `EXECUTE_ACTION` directive; nothing reserves it for the merchant. New Pending callout: autonomous
  stop-selling under a merchant rule (the design finding recorded in #57).
- **§17.1** — row 13 states `SINGLE_VARIANT_PRODUCT` in one sentence with the observed `{sku, sibling_skus}`
  and cross-references §35.12 and §35.13; a notes bullet names `update_product_status` as the one tool that
  concedes a supply constraint and points at the three homes of the off-sale rule (#55, #57); row 14 names
  `SINGLE_VARIANT_PRODUCT` beside `ROLLBACK_STORE_INVERSE` among `rollback_action`'s preconditions, both
  checked before any store call (#57).
- **§17.3** — a `FAILED` row can carry `constraint_evaluation.shopify` in real-store mode:
  `{store_keeps_the_change, undo_failed}` or `{reversed, reprojected}` (#57).
- **§17.4** — the ledger check precedes any store call in real-store mode; one sentence and a
  cross-reference to §35.16 (#55).
- **§17.6** — rule 3 names the connected store's refusal of a reversal (`EXTERNAL_STORE_REJECTED`) among the
  ways compensation can fail in real-store mode (#55, #56).
- **§17.8** — the payload shape includes `note` and names nothing about the store (`build_rollback_payload`
  takes no store argument); the two-phase local restore (`plan_restore`, then `commit_restore` under the
  versions read) stated as the mechanism in every mode; the `update_product_status` row cross-references the
  `SINGLE_VARIANT_PRODUCT` guard on the reversal (#56, #57).
- **§18.3** — the ledger row's real-store keys: `after_state.shopify = {reversed, skipped}` on a rollback
  row; `constraint_evaluation.shopify = {reversed, reprojected}` on a rollback that lost its version race
  after the store was reverted; `{store_keeps_the_change, undo_failed}` on a forward row whose store undo
  failed; and the rollback row's own `{rolled_back_action_id, reverses_tool, note}` (#56, #57).
- **§18.4** — one store-first implementation behind all five paths, step-failure compensation included; what
  a `FAILED` rollback means on each path and that it never blocks the next request — the redelivery re-makes
  every projected store write and skips only a transfer delete the first attempt made; a rollback of an
  `action_id` the ledger does not hold is ledgered `FAILED / PRECONDITION_FAILED` (`ACTION_EXISTS`) like any
  precondition failure, the public route alone answering 404 before the gateway; `SKIPPED_IDEMPOTENT`
  replays are not counted as tool calls (#56, #57).
- **§21** — the three `/internal/history/*` rows carry their `counts` shapes under `{status: "ok", counts: …}`
  (`{orders, sessions, checkouts, already_imported}`; `{orders, already_imported, skipped_unpaid,
  skipped_unlinked, skipped_malformed, line_items}`; `{segments}`), the `days` default, the `extra="forbid"`
  body and what `configuration_only` leaves out; the count semantics and the page-failure rule are stated
  once, in §35.15 (#54 the routes; #57 the counts and the seeding).
- **§26** — the output bounds named under Cost, cross-referenced to §15.3 (#53, #57); the two security callouts
  open with the exact `Pending (v3):` marker (no pull request — marker hygiene).
- **§27** — the battery collects `gauntlet` (`pytest.ini` `testpaths`); counts refreshed to 148 files, 1,604
  test functions, 2,056 collected; the outbound Shopify, history-import, extractor and stop-selling suites
  named; planning 13 cases with the suite's own key `expected.proposed_steps`
  (`pl-013-inventory-stop-selling`); the runner builds its `SimulationConfig` through
  `merge_product_economics`, so the evals share the product's economics precedence; the report callout
  trimmed to the pending item, the report's currency stated in the body (#57).
- **§30** — the status ledger moved to `main` `8ea6302` (80 commits, 55 pull requests); epic 5 names the
  fourteenth tool and why it is never selected on its own; the real-store line names #55, #56 and the
  gauntlet; the "Documentation corrections" item, done, replaced by the certification matrix, Task 9 of
  the store-reversal plan (#55, #56, #57).
- **§31.2** — seven build-discovered risks appended: the zero-demand SKU pinning the stockout MAX (#53), the
  battery reading `.env` (#53), the history import publishing on the live bus (#57), the off-sale product
  that kept selling (#57), the local commit failing after the store changed (#57), the certification of
  nothing (#57), the dead tunnel (#54).
- **§32** — the checklist state moved to `main` `8ea6302` with §30; no item moved (no pull request).
- **§35.1** — one flag for both directions (`Settings` carries no `shopify_write_enabled`); the certification
  claim narrowed to what the frozen 22/22 bundle covers — `update_product_price` (the write and its rollback
  read back out of Shopify) and `request_restock` (an applied transfer receipt on the autonomous decision's
  row) — the eleven other write-through tools with no live round trip, the matrix pending
  (#55, #57).
- **§35.6** — the sync's per-run write set and counts; the SKU-rename path (the same `variant_{tail}` link
  rewritten with the new `sku`); the deleted-variant tombstone `variant_gone` and what it removes the link
  from (`ShopifyWriter.link`, `sibling_skus`) (#55, #57).
- **§35.8** — sibling variants moved off the not-implemented list to the precondition
  `SINGLE_VARIANT_PRODUCT`; the five conditional non-writes' ledger trace corrected (the bundle cases leave no
  `shopify` key, the storefront cases record a receipt with `applied: false`); the BxGy "buy any one
  member" approximation; the flag-off rollback cross-referenced to §35.14 (#55, #56, #57).
- **§35.9** — the history importers named among the domain services; `ShopifyGraphQL`,
  `ToolGateway.attach_shopify` and `test_no_shopify_imports.py` named; the Shopify fields on existing
  documents enumerated beside the two added collections; `source = "shopify_history"` (#54, #55, #56).
- **§35.10** — criteria 5, 6, 8, 9 and 10 restated against the code (the history routes outside the
  simulated-write guard, `SINGLE_VARIANT_PRODUCT`, the undo on any local-commit failure with a failed undo
  stated on the row, `read_back`, `NO_STORE_CONNECTION_SKIPPED`, `is_mutation`); the gauntlet described as
  it runs — ten scenarios in `SCENARIOS` order, the four stimulus labels, `verdict_for` with `NO_CHECKS`,
  `--scenario` validated by argparse `choices`, `freeze_bundle` refusing a bundle that certifies nothing,
  `gauntlet/tests` collected by the battery, `prepare_world`, `repoint.py` — and the three frozen bundles
  with what each certifies; the Pending callout lists the live-probe assumptions Task 9 settles (#54, #55,
  #56, #57).
- **§35.12** — the nineteen operations counted by inverse kind (eleven self-inverse, five paired, three with
  none); the two reversal operations carried as a Pending callout until their live probe; the link rules
  (`any_status`, tombstoned links, `sibling_skus`); `reorder_featured` resolves every link before its one-way
  `MANUAL` switch and an empty order touches nothing; the bundle depth's clamp (`MAX_DISCOUNT_PCT`, `0.9999`)
  and the buy-any-one-member approximation; a receipt that applied nothing is still recorded (#55, #56,
  #57).
- **§35.13** — the four calls every tool makes, in order (preconditions, `write_through`, `commit`,
  `read_back`); `commit()` undoes the store write on any failure of the local commit, and a failed undo
  leaves `{store_keeps_the_change, undo_failed}` on the `FAILED` row; the writer's own reads fail under
  `EXTERNAL_STORE_REJECTED` too; the five paths naming no reversal plus the one whose named reversal touches
  nothing; `read_back` never fails a write-through call after the commit landed — the rollback's own re-read in
  `commit_restore` is not guarded the same way (#56, #57).
- **§35.14** — rewritten in its final form: the projection per document family for the thirteen tools of
  `STORE_REVERSALS`, with the per-family table of writer calls; every stated skip, `NO_STORE_CONNECTION_SKIPPED`
  included (written only when the original receipt applied something); the closed `INVERTIBLE_IN_STORE` set
  and the sibling guard checked on every call before any call; `StoreReversedConflict` with the
  re-projection's direction and its three stated divergences (`RESTOCK_REPROJECTION_SKIPPED`,
  `LEGACY_REPROJECTION_SKIPPED`, `{"error": ...}`); the redelivery that skips a transfer already withdrawn
  (`TRANSFER_ALREADY_WITHDRAWN`); legacy `store_inverses` read only for a tool outside the registry; the two
  blockers and what a store reversal never undoes (#56, #57).
- **§35.15** — the home of "the past is recorded, never announced" (`publish=False`, so
  `persist_and_publish` returns before the bus); the three routes tabulated with both counts shapes; the
  cursor guard; the `configuration_only` scope, the blanked storefront product references included; the seed
  loader named as the same shape, not the same mechanism (#54, #57).
- **§35.16** — the transport retry with its classifier (`is_mutation`), its bound (five attempts,
  `min(2^attempt, 4)` backoff, `Retry-After` on 429 and 5xx) and the map test that holds every operation and
  read document to it; the discount lookup's paging and per-type fragments; the ledger key named as the first
  layer before any store call, and the redelivered-rollback exception (#54, #56, #57).
- **Appendices** — A retitled and this subsection appended; A.3's tool-count row cites #55 and A.4's
  store-reversal entry cites #56, the pull request it merged as; A.5 loses the evals-report parenthetical, folds the live probe into the
  certification-matrix row and gains the autonomous stop-selling row; B gains twenty-seven terms and adjusts
  five; C.3 names v3.0 among the archived versions and keeps the marker text.

Counts and passages where the v3.0 file, as amended in place, disagreed with the code:

| Section | v3.0 said | v3.1 says | PRs |
| --- | --- | --- | --- |
| §16.2.2 | 13 effect entries | 14, with the `update_product_status` row | #55, #57 |
| §27 | 137 test files, 1,405 test functions over `packages`, `services`, `tests`; planning 12 cases | 148 files, 1,604 test functions, 2,056 collected, `gauntlet` included; planning 13 (52 in total, unchanged) | #57 |
| §30 | `main` `56f426f` (2026-08-27): 74 commits, 49 pull requests | `main` `8ea6302` (2026-08-29): 80 commits, 55 pull requests | — |
| §35.8, §35.10 | the five conditional writes complete with no `shopify` key on the row | the three bundle tools leave no key; the two storefront tools record a receipt with `applied: false` | #55, #57 |
| §35.12 | the bundle percentage clamped into `[0, 1)`; the two reversal operations probed before the change ships | clamped to `[0, MAX_DISCOUNT_PCT]` (`0.9999`); the probe is a Pending callout | #56, #57 |
| §35.13 | a failed store undo is logged and the `FAILED` row carries no `shopify` key | the undo is logged **and** written on the row as `{store_keeps_the_change, undo_failed}`; only a successful undo leaves no trace | #57 |
| §35.14 | legacy `store_inverses` rows still replay | the frozen list is read only for a tool with no `STORE_REVERSALS` entry, so the projection wins for every catalog tool; the restock reversal is addressed by the transfer's gid, never through `shopify_links` | #56, #57 |
| §35.15 | two internal history routes | three: `bootstrap-configuration` beside the two importers; the counts carry `already_imported` and `skipped_malformed` | #54, #57 |

---

---

## Appendix B — Glossary

One line per term, alphabetical. The section in parentheses is the term's home — the one place that
carries its full definition; where a glossary line and the home section could ever disagree, the home
section binds. Code identifiers appear exactly as in the code.

- **`already_imported`** — the history-import count of events the immutable `events` log already held (a
  retry, a wider window): the ingest deduplicates them and `orders` states what the run added, never what
  Shopify answered (§35.15).
- **Attribution** (`pending | action | environment`) — the post-rollback read's verdict on whether the
  rolled-back change or the environment caused the harm; only `environment` releases the repeat guard
  (§9.5.1).
- **Authoritative inventory snapshot** — in real-store mode, the inventory truth taken from Shopify's
  webhook payloads; simulated mutation paths answer 409 while the mode is on (§35).
- **`AVAILABLE_IN_THREAD`** — a notice delivery status: the decision notice is persisted on the
  incident's Console thread rather than pushed to an external channel (§34).
- **`AWAITING_MERCHANT`** — the synthetic merchant status shown while an intervention request is open;
  not an incident status (§22.3).
- **Bounded run** — one agent run per trigger with a fixed stage graph, a model-call budget and a
  trigger-derived identity; the only way the model is ever reached (§15.1).
- **Business clock / business now** — the single virtual "now" derived from the active scenario run;
  identity when no run exists; every business-facing timestamp and the goal horizon use it, and
  deterministic agent math does not (§23).
- **Business snapshot** — the transactionally updated deterministic state the detectors read (§13.5).
- **Business stamp (`business_*`)** — additive display timestamps (e.g. `business_started_at`) on runs,
  plans, actions, verifications and incidents; the deterministic `*_at` fields stay on the real clock
  (§23).
- **Business story** — the five-part deterministic narrative of a decision: what happened → why it
  matters → what Margvia decided → what changed → did it work (§24.10).
- **Business-time stock projection** — availability as one function of (item, business date,
  authority), shared by storefront, detectors, agent context, sandbox and tool preconditions (§11).
- **Campaign** — a budgeted sandbox customer-messaging campaign (recipients, sends, opens, clicks,
  spend); the only marketing spend — on-site promotions are discounts, bundles and placement, never
  marketing spend (§4).
- **Candidate plan** — one of 2–4 typed plans a run proposes, each ≤ 3 steps with a hypothesis,
  expected effect and verification policy; `NO_ACTION` is always among them (§16.1).
- **Catalog sync** — the internal Shopify import that maps store products and variants onto seed-store
  shapes, recording `shopify_links` and tombstoning the link of a variant Shopify no longer lists
  (`variant_gone`) (§35.6).
- **Causal cycle** — one grouped chain in the causal feed: raw event → detection (observed vs
  threshold) → decision and why → action → measured result (§23).
- **Causal envelope** — `correlation_id`, `root_trigger_id`, `causation_ref`, carried by every persisted
  artifact from birth (§12.3).
- **Causal feed (operations journal)** — the deterministic read model grouping every detector
  evaluation of a scenario run into causal cycles by `correlation_id` (§23).
- **Certification** — the gauntlet's verdict on a run against the connected development store
  (`verdict_for`): `CERTIFIED` only when at least one check ran and every check passed, `FINDINGS` when
  any failed, `NO_CHECKS` when no check ran; never a score (§35.10).
- **`CLOSED_BY_MERCHANT`** — terminal incident status reachable only through a merchant directive
  (§18).
- **Common random numbers** — the Monte-Carlo discipline: one uniform per (run, day) converted to a
  Poisson sample by inverse CDF, so paired before/after estimates share their draws and differ only
  through the plan (§11).
- **`configuration_only`** — the seed loader's real-store shape behind `bootstrap-configuration`
  (`ScenarioEngine.load_seed(configuration_only=True)`): segments, detector thresholds, simulation
  constants and the storefront's threshold and checkout copy with its product references blank; no
  products, inventory, demo campaigns or history (§35.15).
- **Confirmed inbound lot** — the record a `request_restock` call creates: a quantity and an ETA in
  business time (`business_now + lead_time_days`); rollback removes only the lot it created (§17).
- **`ConsoleThreadChannel`** — the default outbound notice adapter: the notice lands on the incident's
  Console thread (§34).
- **`ConstraintPath`** — one of the seven amendable goal-contract paths, each with a declared
  relaxation direction; never the horizon, never the baseline (§10.4).
- **Context projection** — the persisted record of exactly what LoadContext built for the model
  (received vs shown, drops with reasons, 200-character caps); the only thing the model ever sees
  (§15.4).
- **Daily pulse / `daily_review_gate`** — the persisted detector run recording each day's §9.3 gate
  outcome, pinned to the virtual day (§9.3).
- **Decision inbox** — the Console list of situations ordered by what needs the merchant, built from
  the status buckets (§22.3).
- **Decision notice** — a code-fired outbound announcement (`ACTION_EXECUTED | ROLLED_BACK |
  POLICY_BLOCKED`); best-effort, one attempt, outcome persisted; never a tool the model can pick and
  never alters a decision (§34).
- **Definition-of-done battery** — `scripts/check.py`, the one command that equals CI (§27).
- **Delivery lease** — a create-only marker per delivery identity guarding an at-least-once hop: a live
  duplicate gets 503, a late duplicate echoes the stored result; 900 seconds (§26).
- **Delivery reference** — the signal, verification or instruction reference the delivered trigger carried,
  from which the run id derives; a trigger with no reference gets a fresh id (§26).
- **`DetectorRun`** — the persisted record of one detector evaluation — observed value, threshold,
  materiality, cooldown status, reason code — written for every evaluation, suppressed ones included
  (§13.3).
- **Determinism anchor** — a pinned Monte-Carlo value tests assert (0.452 at seed 42; 0.478 at seed 7;
  0.988 in the `inventory_risk` scenario) so estimator drift is caught as a diff (§11).
- **Direction / directional tools** — the sign of a change for the repeat guard; the directional tools
  are `update_product_price`, `update_product_discount`, `update_free_shipping_threshold`; set-valued
  tools have no direction and blame every listed entity (§15.6).
- **Directive** — a merchant's natural-language instruction on an incident, compiled into one of five
  closed intents: `EXECUTE_ACTION`, `REQUEST_REPLAN`, `ACCEPT_AND_CLOSE`, `REQUEST_EXPLANATION`,
  `AMEND_GOAL_CONTRACT` (§34).
- **`DirectiveCompilation`** — the typed result of compiling a directive: `READY |
  NEEDS_CLARIFICATION | UNSUPPORTED` (§34).
- **Disposition** — how `ACCEPT_AND_CLOSE` closes an incident: `ACCEPT_NO_ACTION |
  ACCEPT_RESIDUAL_RISK | HANDLE_EXTERNALLY` (§34).
- **Dropped reason** — why a context item was refused by the projection: `unknown_key | non_numeric |
  not_token | placeholder` (§15.4).
- **Entity outcome memory (prior outcomes)** — the ≤ 25 joined rows of the goal's own actions,
  verifications and rollbacks, annotated per entity, that reach the director, planner and auditor
  (§15.6).
- **Evidence allowlist** — the closed registry of numeric evidence keys (49) that may enter a prompt;
  guarded by tests; free text never reaches a prompt (§15.4).
- **Evidence bundle** — the file `gauntlet/evidence/<timestamp>-<verdict>.json` that `gauntlet.evidence`
  freezes after a certification run: the report, incidents, decisions, recent detector runs and the goal's
  cost roll-up; `freeze_bundle` refuses a report that ran no check (§35.10).
- **Explanation topic** — what `REQUEST_EXPLANATION` may ask: `WHY_BLOCKED | WHY_NO_ACTION |
  WHAT_WAS_TRIED | WHAT_CAN_I_DO | CURRENT_STATUS` (§34).
- **Extended run** — the scenario-run state after continuing past the completed timeline: the clock
  keeps moving with no timeline entries; pausing re-freezes to `completed` (§23).
- **`EXTERNAL_STORE_REJECTED`** — the tool error code stating that the connected store, not Margvia,
  refused the change — or refused a read the writer needs to address it; the local commit never ran, and
  the attempt is still ledgered (§35.13).
- **`extract_json_payload`** — the stage-output extractor: tolerates a fenced block and surrounding prose
  and takes the last top-level JSON object; schema validation stays the only correctness gate (§15.3).
- **`FakeGeminiLlm`** — the deterministic ADK `BaseLlm` test double that returns schema-valid JSON
  derived only from the structured stage context; the entire ADK path is identical across backends
  (§15.3).
- **Five-stage rail** — the Lab's per-story progress rail: Activity detected → Situation found →
  Decision made → Change live → Result measured (§23).
- **Four-decision materiality** — the reading of detector decisions: `TRIGGERED` and
  `UPDATED_EXISTING_INCIDENT` are material; `SUPPRESSED` and `NO_MATERIAL_CHANGE` are the evaluated-but-
  quiet aggregate (§13.3).
- **Frozen (no-action) baseline** — `baseline_weekly_revenue`, stamped once at `goal.activated`
  ingestion and never overwritten; revenue lift is the live projection minus this value (§9.2).
- **Gauntlet** — the live certification suite under `gauntlet/`: ten scenarios thrown at the connected
  Shopify development store, each labelled by stimulus, asserting that webhooks, detectors, incidents,
  decisions and the store round trip produce what a connecting merchant should expect; its hermetic
  tests are collected by the pytest battery (§35.10, §27).
- **Goal amendment / goal revision** — a confirmation-gated contract change producing immutable
  revision N → N+1; recorded as a `GoalRevision` with before/after and effect (§10.4).
- **`GoalContract`** — the compiled, validated, merchant-confirmed operating contract: metric, horizon,
  hard constraints, risk constraints, allowed actions (§10).
- **Goal precondition / `wiped_goal`** — scenario run and step require an active goal (409
  `NO_ACTIVE_GOAL`); a reset erases the goal and reports it (§23).
- **Goal relevance** — the per-signal-type wording of how a signal touches the goal
  (`DIRECT_CONSTRAINT_BY_SIGNAL` / `INDIRECT_EXPLANATION_BY_SIGNAL`), written on every emitted signal;
  fixed per signal type, never a suppression clause (§13.1).
- **Goal summary** — the deterministic end-of-horizon projection (`partial` until the horizon ends):
  counts, financials against the frozen baseline, autonomy counters, per-stage model cost (§9.6).
- **`goal.version` vs `_version`** — the contract revision number stamped on plans, actions and
  verifications (§10.4) versus the per-document optimistic-concurrency counter (§20); unrelated
  numbers.
- **Harm tolerance** — `max(5 % relative, 0.01 absolute)` around the baseline, shared by the `HARMFUL`
  verdict and the attribution decision (§9.5).
- **History import** — the internal routes that state a store's past (`POST /internal/history/import`,
  `POST /internal/history/import-shopify-orders`): written to the collections and the immutable log
  with `publish=False`, inventory untouched, never announced on the bus (§35.15).
- **Horizon-bounded window** — the observation window shrunk to what the goal has left on the business
  clock, with a 3600-second floor; recorded as `effective_window_seconds`, `window_shortened`,
  `business_due_at` (§9.5).
- **Identifier-token rule** — only identifier-shaped tokens pass the projection as entity ids; anything
  else becomes the placeholder (§15.4).
- **Incident** — the unit of situation-handling: one material signal (or reopening) with its runs,
  plans, actions and verifications, walked through a closed state machine (§18).
- **In-flight / needs-review / closed** — the narrative buckets; only in-flight counts as "being
  handled", needs-review marks the goal at risk, and `NO_ACTION` is closed but never needs-review
  (§22.3).
- **Intervention request** — the agent's structured request for the merchant when it cannot proceed:
  `POLICY_BLOCKED | RECOVERABLE_FAILURE | REPLAN_EXHAUSTED | CLARIFICATION_REQUIRED` (§34).
- **`INVERTIBLE_IN_STORE`** — the closed set of twelve `ShopifyWriter` methods a rollback may call in the
  connected store; `_reverse_in_store` checks every projected or legacy call against it before any call
  is made and refuses an unknown name `ROLLBACK_STORE_INVERSE` (§35.14).
- **Lead time** — the days until a requested restock's inbound lot matures, set per call (§17).
- **"The ledger is the memory"** — the state-and-memory rule: nothing carries over between runs except
  deterministic projections of persisted artifacts (§15.6).
- **`LIMIT_EPSILON`** — the 1e-9 absolute tolerance on every float limit comparison, so "at the limit"
  passes under float noise (§16.3).
- **Lookup-before-create** — both discount creates (`discountAutomaticFreeShippingCreate`,
  `discountAutomaticBxgyCreate`) look their stable title up across every automatic discount type and
  reuse the discount that carries it, which is what makes the two `create` mutations without an
  `@idempotent` directive safe under a lost reply (§35.16).
- **Lot maturation** — an inbound lot whose ETA has passed in business time counts as `available`,
  derived at read time; the inventory document is never mutated by the projection (§11).
- **Materiality gate** — the five deterministic conditions between a detector finding and a signal: an
  active goal, the materiality threshold, at least one permitted action, no equivalent open incident, no
  active cooldown (§13.2).
- **Merchant-caused activity** — a causal cycle rooted in a sandbox injection; the feed labels it "You
  caused this" (§23).
- **Merchant instruction** — the persisted record of one directive from arrival through compile,
  validation, dispatch and resumption (§34).
- **Merchant status vocabulary** — the 13 labels the Console speaks (12 statuses plus
  `AWAITING_MERCHANT`), each an honest reading of a terminal or live state (§22.3).
- **Merchant transitions** — the separate transition table only a merchant directive can take:
  `POLICY_BLOCKED | NO_ACTION | FAILED → PLANNING | REPLANNING | CLOSED_BY_MERCHANT` (§18).
- **`merge_product_economics`** — the seam LoadContext, the verifier and the evals runner share: per-SKU
  economics from the `products` collection fill in where the store's seed `sku_economics` has no entry,
  and each product's `active` flag is stamped from the document in every case (§15.4, §9.5, §16.2).
- **Model backend** — `fake` (test double), `litellm` (development), `vertex` (the product and the
  submission); one switch, same code path (§15.3).
- **Natural experiment** — what the post-rollback read is: undoing the change is the only counterfactual
  a single store affords, confounded by whatever else moves in the window — read as such (§9.5.1).
- **Never-left retry rule (`_NEVER_LEFT`)** — the Admin client re-sends a mutation only after
  `httpx.ConnectError`, `httpx.ConnectTimeout` or `httpx.PoolTimeout`, the transport failures in which no
  byte provably left the client; any other transport error on a mutation fails at once, and a read is
  re-sent on any of them (`is_mutation`) (§35.16).
- **`NO_ACTION` (incident status)** — terminal: permitted options survived the gate and none was worth
  taking; distinct from `POLICY_BLOCKED`, where every action plan was removed (§18).
- **`NO_CHECKS`** — the gauntlet verdict of a run in which no check executed; `all([])` is `True`, so
  without it an empty run read `CERTIFIED` (§35.10).
- **`NO_PRICING` vs `USAGE_UNAVAILABLE`** — the two unpriced-call statuses: the catalog has no price
  for the model, versus the response carried no usage metadata; roll-ups report `null` and
  `unpriced_call_count`, never a silent $0 (§24.7).
- **`notification_sent`** — the trace stage recording an outbound notice, ranked after the decision
  that fired it (§34; stage order in §22.4).
- **Off sale** — a product whose document carries `active: false`. It sells nothing everywhere Margvia
  looks: zero demand to the detectors (`off_sale_skus`, §14), demand held as `paused_demand_per_day` in
  the simulator (§16.2), an explicit 0.0 stockout risk to the verifier (§9.5); moved by
  `update_product_status` (§17.1).
- **`off_sale_skus`** — the fourth `DetectorContext` extension: the set of SKUs whose product is off sale,
  built by the signal worker (`build_off_sale_skus`) from the `products` documents read for the same
  detector evaluation; a product without the flag counts as on sale (§14).
- **One-process local stack** — `scripts/dev_all.py`: all three services in one process sharing one
  in-memory platform, so cross-service state behaves like shared Firestore (§19.8).
- **Operating sentence** — the Lab's single global line communicating continuous operation ("N
  situation(s) in flight") independent of any one story (§23).
- **Outcome-memory guard** — the deterministic graph node that applies the repeat guard after the gate
  and after the auditor, persisting the removed plan as `REJECTED_AUDIT` (§15.6; node in §15.1).
- **Output bound** — the per-stage `max_output_tokens` on the generation config:
  `Settings.model_max_output_tokens` (8192, `MARGVIA_MODEL_MAX_OUTPUT_TOKENS`) for every stage and
  `Settings.model_planner_max_output_tokens` (16384, `MARGVIA_MODEL_PLANNER_MAX_OUTPUT_TOKENS`) for the
  Action Planner; a thinking model's reasoning tokens count against it (§15.3).
- **"The past is recorded, never announced"** — the history-import rule: an imported order, session or
  checkout joins its collection and the immutable `events` log with its causal envelope but is never
  published on the bus (`publish=False`), so the baselines fill without incidents opening mid-import
  (§35.15).
- **`paused_demand_per_day`** — the simulator's held demand: what a SKU off sale sold before its pause,
  parked by `build_state` (for a product already off sale) or by an `update_product_status` step, and
  released only by a step that puts the product back on sale; `None` while the SKU is on sale (§16.2).
- **Perturbation palette / recipe / intensity** — the five server-side recipes that synthesise ordinary
  raw events (`source="sandbox"`) at small/medium/large, ≤ 200 events per call (§23).
- **Placeholder entity id** — `unrecognized_entity_id`, substituted for any candidate entity id that
  fails the identifier-token rule (§15.4).
- **Placement demand reallocation / inventory-capped revenue** — the simulator's placement model:
  featuring shifts attention (70 % reallocated, 30 % net-new) only toward SKUs with headroom, and
  projected revenue is capped by sellable stock (§16.2.2).
- **Policy gate** — the nine deterministic rules (rule 10 pending) that reject any plan breaching a
  constraint; the model cannot argue with a rejection (§16.3).
- **Policy-only parameter keys** — parameters (`old_price`, `price_pct_change`) that exist for policy
  evaluation and are stripped before execution (§16.1).
- **Ports and adapters** — the hexagonal rule: local and GCP modes run the same code path; only
  adapters swap, selected purely by environment variables (§19).
- **Post-rollback read** — the single extra verification (`kind: post_rollback`) after a successful
  `HARMFUL` rollback, measuring whether the metric recovered against the copied baseline (§9.5.1).
- **Pre-arrival exposure window** — the stockout risk that remains until an inbound lot lands; the
  simulation always prices it (§11).
- **Proposal-time parameter validation** — every planned step's parameters are validated against the
  gateway's own param models when the plan is proposed, not when it executes (§16.1).
- **`proposed_steps`** — the planning suite's own expectation key, `[{tool, parameters}]`: each entry must
  match a candidate step on the tool and on every listed parameter (a subset match) (§27).
- **Quiet-day vigilance line** — the causal feed's collapse of an uneventful day: "N events — Margvia
  evaluated all of them; nothing needed action"; evidence of vigilance, never silence (§23).
- **Read-back (`read_back`)** — the re-read of a committed document that follows every write-through tool's `commit`;
  it never fails the call, answering from the written data and the returned version when the store does
  not answer (§35.13).
- **Real-store mode** — the flag-gated Shopify mode against one development store: HMAC-verified
  webhooks in, catalog sync, Shopify-authoritative inventory, the store's own past imported as the
  baselines; and out, every merchant-grantable tool applying its change through the Admin API before
  committing locally and reversing it there on rollback; byte-identical behaviour when off (§35).
- **Receipt (store receipt)** — what a `ShopifyWriter` call did in the connected store, recorded on the
  action-ledger row under `constraint_evaluation["shopify"]`: `applied`, the `operations` it ran, the
  `external_ids` it touched and a `detail`; `applied: false` with a reason when the composition issued
  no mutation (§35.12).
- **`RECOVERABLE_FAILURE`** — the intervention-request reason for a failed run the merchant can restart
  through the thread (§34).
- **Redelivery-proof run id** — `workflow_run_id` derived from the trigger's delivery identity
  (`trigger_type : delivery_ref : incident_id : goal_version : replan_count`); a decided run is echoed
  with `duplicate: true`, an undecided one retries under the same id (§26).
- **Registry-sync test** — `tests/test_registry_sync.py`, the drift guard that names the fan-out point
  a new tool, detector or status missed (§27).
- **`REJECTED_AUDIT`** — the plan status written when the Risk Auditor or the outcome-memory guard
  removes a plan (§16.5).
- **Relaxation direction** — the declared direction in which each amendable constraint path may move;
  the amendment service classifies every change as `RELAXATION | TIGHTENING | PERMISSION_ADDED |
  PERMISSION_REMOVED` (§10.4).
- **Repeat guard / `REPEATS_HARMFUL_ACTION`** — the deterministic bar on re-proposing a `(tool, entity,
  direction)` the goal already verified as harmful; within-goal, no decay; released only by
  `environment` attribution — the bar has no bypass (§15.6).
- **`request_restock`** — the one supply-side tool: commits purchasing money by creating a confirmed inbound
  lot (`sku`, `units`, `lead_time_days`); the one tool that resolves a supply constraint instead of
  dampening demand (§17).
- **Rollback skip** — one sentence on a rollback row's `after_state.shopify.skipped` for a store call the
  reversal could not build or make: a bundle or restock with no id on the document or the ledger row, a
  storefront restored to no lead or no hero, a threshold restored to `None` with no discount named, a
  transfer a failed earlier attempt already withdrew, or no store connection
  (`NO_STORE_CONNECTION_SKIPPED`) (§35.14).
- **Sellable stock** — the units the goal horizon can actually sell, walking inbound arrivals day by
  day; a lot landing on day 6 of 7 is not priced like one landing today (§11).
- **`shopify_links`** — the persisted mapping between Shopify products/variants and store entities,
  written by catalog sync; the identity the outbound writer resolves a SKU through, never a live
  lookup at write time (§35.6, §35.12).
- **Signal (`BusinessSignal`)** — a material, goal-relevant state change that passed the gate; the only
  thing that can open an incident (§13).
- **Silent fan-out point** — a registry a change can miss without any test failing (the simulator's
  effects table, the fake planner, the merchant wording); the reason the registry-sync guard exists
  (§27).
- **Simulation seed key** — `store : trigger_type : signal_type : entity_ids : goal_version :
  replan_count` — business identity, never a minted id; persisted as `simulation_seed` on the
  verification (§11).
- **`SINGLE_VARIANT_PRODUCT`** — the real-store-only precondition of `update_product_status`:
  `Product.status` is one field for the whole Shopify product, so a SKU whose product carries sibling
  variants (`ShopifyWriter.sibling_skus`, tombstoned links excluded) is refused before any write, on the
  forward path and on rollback (§17.1, §35.12, §35.13, §35.14).
- **Stage message protocol** — the marker convention every backend routes on: `MARGVIA_STAGE: <name>`
  names the stage, `MARGVIA_CONTEXT_JSON:` heads the structured context, `MARGVIA_SCHEMA_REPAIR:`
  heads the single repair retry (§15.3).
- **Stale-version preflight** — execution rejects a plan stamped with an older `goal.version`
  (`STALE_GOAL_VERSION`) so an amended contract is never acted on through a stale plan (§10.4).
- **Stateless model** — one ADK session per run (`session_id = workflow_run_id`,
  `include_contents="none"`); the model carries nothing between runs (§15.6).
- **Stimulus** (`REAL | SYNTHETIC | OBSERVATION | ERROR`) — the gauntlet's label for how a scenario was
  driven: the Admin API drove Shopify and Shopify emitted the webhooks; signed forge deliveries where
  Shopify has no API or a write scope is missing; nothing driven, the scenario only reads what the agent
  did; or the scenario crashed on both attempts and the crash is filed as a failed check (§35.10).
- **`STOCKOUT_NOISE_TOLERANCE`** — the 0.01 allowed worsening for already-breaching SKUs the incident is
  not about: one draw-step of the 500-draw estimator, treated as estimator noise, never as created risk
  (§16.3).
- **`store_keeps_the_change`** — the marker `commit()` puts on the propagating error, and the executor on
  the `FAILED` row's `constraint_evaluation.shopify`, when the store write was undone after a failed local
  commit and that undo failed too (`{"store_keeps_the_change": true, "undo_failed": "<ExceptionType>:
  …"}`) (§35.13).
- **Store reversal projection (`STORE_REVERSALS`)** — the rule that after a rollback the connected
  store equals the restored document, translated by the field map: the store call is computed at
  rollback time, per document family, from the document the restore produces, never frozen on the
  ledger; a version conflict after the reversal is compensated by re-projecting the documents as they
  stand, and a call the projection cannot build is stated as a skip on the receipt, never guessed
  (§35.14).
- **Storefront proof link** — the deep link from a decision to the storefront surface where the
  executed change is visible (§22.3).
- **Storefront purchase simulation** — `POST /v1/storefront/purchases`: shopper purchases with
  server-owned pricing, atomic persistence and idempotent replay, flowing through the normal perception
  pipeline (§21).
- **`StoreReversedConflict`** — the version conflict a rollback raises after the connected store was
  already reverted: a `VersionConflictError` filed `FAILED / VERSION_CONFLICT` with both receipts,
  `constraint_evaluation.shopify = {reversed, reprojected}`, after the store was re-projected from the
  documents as they stand (§35.14).
- **Strict-improvement SKUs** — the incident's own SKUs, for which rule 4 demands the plan strictly
  improve an existing breach (§16.3).
- **Technical details** — the collapsed Console disclosure that keeps technical identifiers one click
  behind the business story (§22.4).
- **`TelegramChannel`** — the flag-gated outbound notice adapter: one attempt, 5-second timeout, token
  never leaves the adapter, nothing inbound (§34).
- **Time scale (`MARGVIA_TIME_SCALE`)** — the one knob governing both scenario playback and task-queue
  delays; 1.0 (the default) means each scenario's declared pace; the shipped value is 300 (§23).
- **Tombstoned link (`variant_gone`)** — a `shopify_links` row the catalog sync marks when Shopify no
  longer lists the variant: kept so the SKU's history stays addressable, but neither an identity the
  writer addresses nor a sibling a status write would move; a later sync does not deactivate it again
  (§35.6, §35.12).
- **Tool Gateway** — the typed, allowlisted, idempotent execution surface inside the Commerce API; the
  only way anything changes the store (§17).
- **Two-phase restore** — `plan_restore` (read every named document and compute what it becomes, no
  writes) then `commit_restore` (patch under the versions read); in real-store mode the store reversal
  runs between the two (§17.8, §35.14).
- **`until`** — the instant clients must not extrapolate the business clock past while a run is live
  (§23).
- **Verification** — the deterministic measurement that closes every executed plan's loop: one of five
  outcomes against a captured baseline after the observation window (§9.5).
- **Write-through** — a tool applying its change in the connected Shopify store before it commits the
  local document, and carrying the store's receipt on the action-ledger row — a receipt that applied
  nothing is still recorded; `None`, and therefore a no-op, whenever real-store mode is off (§35.12,
  §35.13).

---

## Appendix C — Section stability and citation policy

### C.1 Stability

Section numbers **1–33 are stable since v2.0** and must remain so: 1,029 citations in 287 files of the
codebase say "PRD section N" and must keep resolving to the same topic. The rules:

- Never renumber a section or subsection, and never insert a new numbered subsection between existing
  ones. New material goes into new subsections **appended after** the existing ones of the section it
  belongs to, or into new top-level sections numbered §34 onward.
- A title may be reworded only while the topic is unchanged; the number owns the topic.
- Within §25, the acceptance-criteria item numbers 1–23 are frozen verbatim (code cites "PRD section 25
  item N"); new criteria append from 24.
- Appendices are unnumbered on purpose: they carry no requirements. Appendix A is history, Appendix B
  is pointers, Appendix C is process. **Never cite an appendix as authority** — cite the home section
  that carries the behaviour.

### C.2 Citations

- Code, docs, tests and commit messages cite this document as **"PRD section N"** (an older minority
  writes "PRD §N" or bare "PRD N"; all remain findable by grepping for `PRD`, and new text uses the
  full form).
- Every citation must resolve through **`docs/prd-index.md`**, the one-line-per-section map; the index
  is regenerated in the same change that amends this document. A citation that does not resolve through
  the index is a defect in whichever is wrong — the citation or the index.
- **Never invent authority.** A citation must point at text that actually states the claim. Writing a
  PRD reference that does not exist — or stretching one to cover behaviour it does not specify — is
  treated as a correctness bug, not a style issue; the honest form for unspecified behaviour is a
  documented deviation (C.3), never a fabricated citation.

### C.3 Amendments

This document is a product requirements document that is also the as-built record: the default reading
of every sentence is "implemented and true on `main`", and the only marker for specified-but-unbuilt
behaviour is a `> **Pending (v3):**` callout (consolidated in Appendix A.5) — the marker text stays
`Pending (v3)` through every v3.x revision, because a point revision changes what is built, not the
major version whose body the callout is pending against. Keeping that true has one process:

- **When the running product proves the spec wrong, the spec changes** — in the same pull request that
  changes (or knowingly diverges from) the behaviour. Until the spec text lands, the deviation and its
  reasoning are written next to the thing that deviates (CONSTITUTION rule 2: deviations are
  documented, never silent). A deviation note is a debt with a destination: it is either adopted into
  the section that owns the topic or reverted; it never becomes the permanent home of a rule.
- An amendment that adds behaviour appends subsections or sections under C.1; an amendment that
  resolves a pending item removes its callout and its Appendix A.5 row; every amendment updates
  `docs/prd-index.md`; and Appendix A records the change with its pull request so the body stays free
  of changelog voice.
- Each section carries one home per topic; every other mention is one sentence and a cross-reference.
  An amendment that would specify the same behaviour in two places is wrong in at least one of them.
- Superseded versions stay archived under `docs/archive/`, unmodified: v2.0 is the baseline Appendix A.1–A.5
  diff against, v3.0 the one A.6 diffs against, and v1.0 sits beside them as the original.
