# Margvia — Product Requirements Document (PRD)

**Version:** 4.0
**Status:** Authoritative — describes Margvia as built on `main` (`e3a32dc`, 2026-08-30) and binds further work
**Updated:** 2026-08-30
**Revision focus:** v4.0 describes the week Margvia runs, not only the store it can operate. It absorbs daily
operations — the morning brief the daily review writes for the merchant whichever way its gate went (§9.3.1),
the marketing budget scoped to the goal and audited per campaign (§11), the activation plan and every daily
review listed as a decision the owner can open (§18.5), the 08:00 business day every surface cuts on (§23),
broad merchant guidance compiled into typed replanning preferences (§34.4), the sold-out notice and the
restock hand-off (§34.8), and the Overview read back as the goal's own contract above the record of how
Margvia got here (§22.2). It also records four verification defects found in review as **open**, never as
resolved (§9.5, §16.1, §22.3.1, §34.5).
**Lineage:** v2.0 specified a system to build; v3.0 specifies the system that exists and reframes it around
what an agentic system is — it perceives, reasons and acts in a digital environment to achieve a goal on
behalf of a human principal; v3.1 consolidated real-store mode after the outbound half and the store reversal
landed. Appendix A is the full changelog (A.7 for this revision); **Appendix A.5 is the live consolidation of
everything still open** — the one section to read to know what is *not* built.
**Section numbering:** §1–§33 are unchanged from v2.0, so every `PRD section N` citation in the codebase keeps
its meaning. §34–§35 and the appendices are v3.0's; v3.1 added only Appendix A.6; v4.0 appends §9.3.1, §11's
marketing-ledger subsection, §18.5 and Appendix A.7. Every open requirement carries a `Pending (v4)` callout.
**Product:** Margvia — The Autonomous Commerce OS
**Track:** Taskmaster — All Things Agentic Hackathon
**Primary model:** Gemini 3.7 Flash through Vertex AI
**Agent framework:** Google ADK
**Target deployment:** Google Cloud Run + Firestore + Pub/Sub + Cloud Tasks + Cloud Scheduler + Cloud Trace/Logging/Monitoring

---

# Part I — Vision and mandate

## 1. Executive summary

Margvia is a 24/7 autonomous commerce operator for small and medium online stores that are already operating and have enough recent activity to establish a baseline. What it takes over is the loop the owner runs by hand today — notice, decide, change, come back and check whether it worked (§2.1).

The merchant states one commercial objective and its boundaries — for example:

> "Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts."

Margvia compiles that sentence into an explicit operating contract (§10). The merchant reviews and confirms it once. From that moment, and until the horizon ends, Margvia runs the store's commercial loop without asking for another approval:

- **It perceives.** Every order, session, checkout, inventory movement, cost change and campaign metric updates a deterministic state. Seven detectors evaluate that state and persist a record of every evaluation — including the ones that decided nothing was material. No raw event ever reaches the model (§11–§14).
- **It reasons.** When a detector finds a material, goal-relevant change with at least one permitted action, one bounded agent run diagnoses the situation, proposes two to four candidate plans (doing nothing included), simulates each deterministically, rejects every plan that violates the merchant's constraints, audits the survivors and ranks them (§15–§16). The model proposes; code controls.
- **It acts.** The best feasible plan executes through typed, allowlisted, idempotent and reversible tools — prices, discounts, bundles, storefront placement, campaigns, checkout economics, restock orders — with before-state captured for every step (§17–§18). Execution is not completion: after an observation window bounded by the goal's own deadline, a deterministic verifier measures the result and Margvia maintains, replans or rolls back (§9.5).
- **It answers to a principal.** The merchant can read every decision as a business story — a detected situation and a strategic review alike (§18.5) — redirect a running situation with a natural-language directive, from an exact action to broad guidance (§34.4), amend the contract's guardrails, roll back a change by hand, pause or end the goal — and hears about material changes through an outbound channel, a product selling out included (§22, §34). Every business day closes with a written account of it, the morning brief (§9.3.1). None of that bypasses the gate: a merchant's directive travels the same simulation, policy and audit path as the agent's own plans.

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

Margvia is the thing that runs that loop, which makes "agentic" a claim worth checking rather than a label. MIT Sloan defines agentic AI as *"autonomous software systems that perceive, reason, and act in digital environments to achieve goals on behalf of human principals, with capabilities for tool use, economic transactions, and strategic interaction."* Margvia is built to that definition, clause by clause, and this document is organised by it. The table is the map of the specification and is meant to be read as a checklist: each row names what happens, who is responsible for the decision — deterministic code or the model — where the behaviour is specified and what proves it exists.

| Clause | What Margvia does | Who decides | Specified in | Proven by |
| --- | --- | --- | --- | --- |
| **Perceive** | Ingests raw commerce events into a versioned state; computes forecasts, margins and rolling metrics; seven deterministic detectors evaluate every relevant state change and persist a `DetectorRun` for every evaluation, suppressed ones included; a material, goal-relevant change becomes a signal and an incident. Before the model is called, code assembles a bounded, persisted **context projection** — the only thing the model ever sees — including the goal's own prior outcomes per entity. | Code only. No model call anywhere in perception. | §11–§14, §15.4, §15.6 | One scenario per detector; detector unit tests; the Lab's causal feed; the Console's "What the model was shown" |
| **Reason** | One bounded ADK run per incident or review: Commerce Director (diagnosis) → Action Planner (2–4 candidate plans, `NO_ACTION` among them, ≤ 3 typed steps each) → deterministic simulation seeded from business identity → policy gate (nine rules the model cannot override) → Risk Auditor (may remove a plan, never resurrect one) → deterministic ranking. Two to three model calls per run (the auditor runs only when a plan survives the gate), and a daily review adds one short call for the morning brief (§9.3.1); invalid output gets one repair, then the run fails closed. | The model proposes; code controls. | §15–§16 | `evals/` (6 suites, 57 deterministic cases); policy-gate tests; alternatives and reason codes in every decision |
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
- **The account.** A daily review ends with one more short call that turns the day's deterministic facts into the merchant's morning brief — prose that proposes nothing, gates nothing and may name only the entities it was shown (§9.3.1).
- **Fail closed.** Every model output is validated against a strict schema; one repair retry is allowed; a second failure ends the run as `FAILED_SCHEMA` and no tool executes (§15.3).

### 2.5 How Margvia acts

Action is mediated, reversible and verified.

- **Mediated.** The model never writes to the store. The selected plan runs through the Tool Gateway inside the Commerce API: fourteen allowlisted tools with typed parameters, an idempotency key, an expected resource version and the full causal envelope on every call (§17). A stale version or a repeated key has no second effect.
- **Economic.** The tools move money and price: they change prices and discounts within per-action limits, start and pause campaigns that spend the marketing budget, create and reshape bundles, change the free-shipping threshold, and — the one tool that resolves a supply constraint instead of dampening demand around it — request a restock, which commits purchasing money. Each of those has a cap the gate enforces (§16.3, §17).
- **Reversible.** Every step captures its before-state and a rollback payload; steps run sequentially and a failure compensates the completed ones in reverse order; a plan whose compensation fails stays `FAILED_PARTIAL` and is never silently marked successful.
- **Verified.** Every executed plan names a primary metric, a captured baseline, an expected direction and an observation window; the window is bounded by the goal's deadline so that no decision waits past the goal it serves. A deterministic verifier produces one of five outcomes; harmful changes are reversed immediately, underperforming ones replanned at most twice (§9.5).
- **Attributed.** A harmful verdict is a before/after comparison with no counterfactual. Undoing the change is the natural experiment the ledger can afford: one more read after the rollback attributes the harm to the change or to the environment, and only the latter frees the entity for another attempt within the goal (§9.5, §15.6).
- **Announced.** A successful execution, a rollback and a blocked situation each leave the product as a notification to the merchant — the Console thread by default, Telegram when configured — delivered best-effort and recorded either way (§34). So does a product selling out: a business fact code announces without any run, naming the situation already handling it (§34.8).

### 2.6 On behalf of a human principal

The merchant is the principal, and the contract is the mandate.

- **The contract comes first.** Nothing runs before a validated `GoalContract` is activated by an explicit confirmation, and nothing runs outside its allowed actions and constraints. One goal is active per store.
- **No per-action approval, full per-action accountability.** Autonomy within the contract means the merchant is not asked again; it also means every decision is a business story the merchant can read in one pass — what happened, why it matters for the goal, what Margvia decided, what changed, whether it worked — with the complete technical proof one click away (§22). The decisions Margvia takes on the goal itself — the activation plan and each daily review — are listed beside the situations it detected, never disguised as one (§18.5).
- **The merchant can steer.** A situation can be redirected in natural language: execute a specific action, replan with different preferences, accept and close, ask for an explanation, or amend the contract's guardrails. The directive is compiled by the model into a closed set of typed intents, validated by code and dispatched as a new causal branch through the same simulation, gate and audit (§34). Guidance that names a method without naming the exact call — "lower prices" — becomes a replan with typed tool preferences; the planner never reads the merchant's words (§34.4). A directive can never create a waiver, mint an identifier or bypass a rule.
- **The merchant can stop.** Pause, resume, cancel, and manual rollback of any executed action are always available. Manual rollbacks, merchant messages and confirmed amendments are each counted once as human interventions in the goal's summary (§9.6); recording pause, resume and cancel there as well is a pending requirement (§34.7).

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
- Use at least one Google agent framework. Margvia uses **Google ADK** (pinned 2.7.1): the submission selects
  native ADK 2 **Graph-based Workflow** roots, with seven schema-constrained `LlmAgent` stage contracts across
  the bounded decision and auxiliary workflows, one repair retry, then fail closed (§15).
- Use at least one Google Cloud infrastructure service, demonstrably deployed. Margvia's Terraform stack
  provisions **Cloud Run** (4 services), **Firestore** (the database and its composite indexes), **Pub/Sub**
  (3 topics plus a dead-letter topic, each with its push subscription), **Cloud Tasks** (3 queues),
  **Cloud Scheduler** (2 jobs, the second disabled by default), **Artifact Registry**, **Cloud Monitoring**
  (alert policies, a notification channel and a billing budget) and the per-service least-privilege service
  accounts. The **Secret Manager** secrets are created out of band, so no secret value ever enters Terraform
  state; the stack reads them and grants the accessor bindings (§19.2). **Cloud Build**, **Cloud Trace** and
  **Cloud Logging** are enabled as APIs and used by the deploy path and the runtime rather than declared as
  resources — 16 enabled APIs in total (§19).
- The project code must be newly created during the submission period. No code from prior projects is copied
  into the repository; design patterns from prior work may be re-derived and are credited in docstrings where
  that happened, never copied as source.
- The application and submission materials must support English.
- The repository must include reproducible spin-up instructions and an architecture diagram.
- The video must be no longer than four minutes and must show unedited proof of action and visible proof that
  the backend runs on Google Cloud.

### Model backends and the submission path

Two real model backends exist behind the runtime switch (`MARGVIA_MODEL_BACKEND`), and the ADK graph is
identical across both. A third model implementation exists only as an injected test/eval double (§15.3):

- **`vertex`** — Gemini 3.7 Flash via Vertex AI. The product and the only submission path.
- **`litellm`** — a real model over ADK's `LiteLlm` transport (default `openai/gpt-5.6-luna`). A development
  convenience that lets the full graph run against a real model with no GCP credentials. It is excluded from
  every submission claim.
- **Test/eval injection** — `FakeGeminiLlm`, a deterministic `BaseLlm` double (model id `fake-gemini`). It is
  constructed directly by tests and `evals/runner.py --backend fake`, never accepted by runtime settings or
  returned by the production factory. It makes the deterministic 95 % of the system testable bit-for-bit.

Only behaviour that runs on the `vertex` path may appear in Devpost, README or video claims about the model
(§7, principle 10).

### Judging strategy

The MVP is explicitly optimized for the three weighted judging dimensions. Two facts about how judging works
shape the build order: judges may score from the video, the text and the repository alone, and each project
can win at most one prize — so every capability that is not visible in those three artifacts is worth
nothing, and demo proof precedes infrastructure proof.

| Criterion                             | Weight | Margvia proof                                                                                                                                                                                                                                                                                                                                                              |
| ------------------------------------- | -----: | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Innovation & Operational Utility      |    40% | Goal ownership with zero approvals after activation, closed by a merchant-readable number: the end-of-horizon summary headline "N days · N decisions · 0 approvals required · gross margin · model cost" (§9.6). Seven end-to-end signal workflows; a loop that verifies, attributes every harmful rollback and remembers per entity; a live perturbation palette the judge can poke; decisions that leave the product as notices; merchant directives that travel the agent's own gate (§34). |
| Architectural Discipline & Tech Stack |    30% | Deterministic perception (zero model calls per raw event); 2–3 model calls per planning run (plus one brief call per daily review, §9.3.1), each schema-validated with one repair then fail-closed; 14 typed, idempotent tools, thirteen of them reversible; a 9-rule policy gate the model cannot override; entity outcome memory with a deterministic repeat guard; redelivery-proof run identity and delivery leases; business-identity simulation seeds with common random numbers; hexagonal one-code-path local/GCP; full causal traceability including a persisted context projection of exactly what the model was shown. |
| Demo & Production Readiness           |    30% | A reproducible Scenario Lab on one business clock; the causal feed (an operations journal in which every raw event is accounted for); the action ledger; "What the model was shown" and "Merchant notified" on every decision; Cloud Trace and cost evidence; unedited execution in the demo. Public Cloud Run deployment pending the GCP day (§30).                                             |

The video's spine is the demo doctrine: **hit the live system and watch it react** — the integrated week
runs on autopilot, the presenter perturbs the store through the sandbox palette, and one "star incident" is
followed from raw event to verified outcome, with the reaction visible within seconds on a real model
(latency budget in §23 and §26).

### Submission honesty

Claims must match implementation (§7, principle 10), applied to the submission itself:

- Devpost, README and the video describe only behaviour that runs end to end at submission time.
- Google Cloud claims are made only after the corresponding services actually run on Google Cloud; until the
  Terraform stack is applied, deployment is described as pending, never as done.
- Demo numbers are results on the synthetic seeded store and are labelled as such — never real-world claims.
- The `litellm` development backend is never presented as the product's model path.

> **Pending (v4):** The Terraform stack is written but has never been applied: no GCP resource exists yet and
> no real Gemini call has been made (real-model runs to date used the development `litellm` backend). The GCP
> day — apply, deploy, Vertex smoke run, evals `--backend vertex` — is a hard prerequisite of submission
> (§30, §32).

---

## 4. Target user and product scope

### Primary user

A small or medium online merchant — the demo persona is the owner of a medium-sized store, the same person
who does the buying, the merchandising and the marketing — who:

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
4. Detect seven material business signal types from raw events with zero model calls in perception, so
   watching the store continuously costs nothing per event and the model is spent only where economic
   judgement is required.
5. Execute safe, reversible, multi-step actions through constrained, allowlisted tools.
6. Verify every executed plan and maintain, replan or roll it back — and measure every harmful rollback with
   an attributed post-rollback read. A change that hurt the business is something Margvia undoes, not
   something the merchant discovers.
7. Make every important system decision inspectable in the Merchant Console, including exactly what the model
   was shown.
8. Provide deterministic, reproducible scenarios that judges can run end-to-end.
9. Record a complete causal and execution history — including model calls, tools, token usage and estimated
   model cost — for every material decision, so nothing Margvia did has to be taken on trust.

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
- List the activation plan and every daily review that planned as decisions the merchant can open — each
  under its run id, each with a headline and a status derived from its own verification, and none of them
  reading "Measuring results" once any verdict other than `INCONCLUSIVE` — the one verdict that schedules
  another read — has landed (§18.5).
- Finish with gross margin at or above 30%.
- Stay within the $300 marketing budget, measured as the goal's own spend since activation, per campaign —
  never the store's lifetime campaign spend (§11).
- Attribute every marketing dollar charged to the goal: the ledger behind the marketing clause adds up to the
  goal's spend, the goal carries its frozen `marketing_spend_baseline`, and every campaign that spent
  since activation names the decision that kept, paused or created it (§11, §22.2).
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
`bundle_opportunity_detected`); the other three are proven by their individual scenarios (§23). The
compressed week writes one morning brief per daily review, but no bar above asserts it: the brief's
contract is proven on the scheduler path and per run by its own tests and eval suite (§9.3.1, §27), not by
the week.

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
  and can intervene, but is never asked. Notices fire on exactly four trigger points, all in code — three decision
  transitions (`ACTION_EXECUTED`, `ROLLED_BACK`, `POLICY_BLOCKED`) and one business fact (`STOCK_EXHAUSTED`,
  §34.8); `NO_ACTION` decisions, schema-failed runs and incident-less runs (the activation, the daily review)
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

These are the rules the rest of the document is checked against, and each is written to be applied to a
concrete proposal rather than agreed with in general: a design that violates one is wrong, and where a
principle is enforced by code, a test or a gate, the section that owns the topic names what enforces it.

1. **Outcome, not tasks.** The merchant provides a goal and boundaries, not a list of operational steps. The
   one exception is explicit: a merchant may direct a single exact action through a directive — and it still
   travels the same simulation, policy gate, memory guard and audit as the agent's own plans (§34).
2. **Continuous does not mean always-running.** Margvia is continuous because its state is persistent and its
   reviews are scheduled, not because a process is always thinking. No design may depend on an always-on loop
   or on anything held in memory between runs: every unit of work is a bounded execution that reconstructs
   what it needs from persisted state, so it can be replayed, scaled to zero, and paid for only when it runs.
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
21. **A written account never gates a decision.** The daily review's gate decides whether Margvia plans,
    never whether the merchant is told how the store is doing (§9.3): the morning brief is written after the
    run has decided, from a `finally`, and a brief that fails its schema is persisted as a failed brief —
    never as a failed decision (§9.3.1). The same order binds every account Margvia gives of itself — the
    narrative (§24.10), a decision notice and the sold-out fact (§34.8): each is projected or written
    downstream of the persisted artifacts it describes, and is an input to none of them.

---

## 8. Locked MVP decisions

Every row below is settled: a choice already made, not a question left open for implementation time. Changing
one is a change to this document, and the section cited in a row is where that choice is specified in full.

| Decision                          | MVP choice                                                                                                                                                                                                                                              |
| --------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Product name                      | Margvia — The Autonomous Commerce OS                                                                                                                                                                                                                     |
| Track                             | Taskmaster                                                                                                                                                                                                                                               |
| Core objective                    | Maximize net revenue over a 3–14-day horizon; seven days is the default ("this week" compiles to 7)                                                                                                                                                       |
| Number of active goals            | One per store; an amendment creates an immutable goal revision N → N+1, never a second goal (§10.4)                                                                                                                                                       |
| Autonomy mode                     | `autonomous_within_policy` — autonomous within confirmed constraints; approvals required after activation are zero by construction                                                                                                                        |
| Submitted model                   | Gemini 3.7 Flash via Vertex AI (`gemini-3.7-flash`)                                                                                                                                                                                                      |
| Development model backend         | `litellm` (ADK `LiteLlm` transport; default `openai/gpt-5.6-luna`); real-model iteration without GCP; excluded from submission claims                                                                                                                     |
| Deterministic test double         | `FakeGeminiLlm` (model id `fake-gemini`), privately injected by gates/evals; it is not a runtime backend; deterministic evals must be 100% green                                                                                                          |
| Reasoning effort per stage        | Requirement: Action Planner `xhigh`, the other six stages `medium` (the LiteLLM adapter binds six of the seven stages; the Morning Brief Writer runs at the provider's default effort there). Stage temperatures on the Gemini path: Objective Compiler 0.1, Incident Directive Compiler 0.1, Commerce Director 0.2, Action Planner 0.7, Risk Auditor 0.2, Verifier Summary 0.1, Morning Brief Writer 0.2 (§15.3) |
| Agent framework                   | Google ADK 2.7.1 — native `Workflow` graph roots + `FunctionNode` control nodes + recorded `LlmAgent` stages under `App`/`Runner`; one in-memory session id per bounded run (`session_id = workflow_run_id`), no conversation history between runs (§15.1) |
| LLM stages                        | 7: Objective Compiler, Incident Directive Compiler, Commerce Director, Action Planner, Risk Auditor, Verifier Summary, Morning Brief Writer — the last writes prose the merchant reads and gates nothing (§9.3.1, §15.2)                                   |
| Model calls per run               | Structural, never a counter (§15.1): two to three per planning run, plus one for the morning brief on every daily review — a review whose gate suppressed planning costs exactly that one call; one per verification; zero per post-rollback read and per raw event |
| Store integration                 | Custom sandbox storefront with shopper purchases; flag-gated Shopify development-store mode — webhooks in, tool writes out — off by default (§35)                                                                                                         |
| Historical data                   | 60 days, synthetic and seeded; anchor `2026-08-19T00:00:00Z`, shifted at load to 00:00 UTC of the reset day (`utc_day_start`) while the run itself opens at 08:00 (§23)                                                                                  |
| Business day                      | 08:00 → 08:00 UTC (`OPEN_HOUR`), anchored on the scenario run's `virtual_start`; the UTC calendar day when no run exists — identity, so production is unchanged (§23)                                                                                     |
| Store size                        | 12 products, three categories                                                                                                                                                                                                                            |
| Currency                          | USD                                                                                                                                                                                                                                                      |
| Interface language                | English                                                                                                                                                                                                                                                  |
| Tool catalog                      | 14 gateway tools: 13 merchant-grantable plus the system-initiated `rollback_action` (§17)                                                                                                                                                                |
| Maximum plan size                 | Three sequential atomic actions                                                                                                                                                                                                                          |
| Maximum replans per incident      | Two — a shared budget across verifier-driven and merchant-requested replans                                                                                                                                                                              |
| Reactive signals                  | Seven detectors, seven signal types                                                                                                                                                                                                                      |
| Trigger types                     | Seven: `signal`, `daily_review`, `goal_activated`, `verification`, `merchant_instruction_compile`, `merchant_instruction`, `goal_amendment` (`stock_exhausted` is a bus message the runtime answers without a run, §34.8, not a trigger type)             |
| Incident statuses                 | Twelve, including the deliberate `NO_ACTION` and the merchant's `CLOSED_BY_MERCHANT` (§18)                                                                                                                                                               |
| Decision kinds                    | Three: `incident`, `goal_activation`, `daily_review`; a strategic run has no incident status — its merchant status derives from its verification — and the Objective Compiler run is never a decision (§18.5)                                            |
| Merchant directives               | Five closed kinds; seven amendable constraint paths; horizon and baseline immutable (§34)                                                                                                                                                                |
| Marketing budget scope            | Spend incurred since activation, per campaign, against `marketing_spend_baseline` frozen on the goal at `goal.activated`; the store's lifetime campaign spend is never charged to the goal; campaigns running at activation are decided on by the activation plan (§11, §9.2) |
| Verification                      | Cloud Tasks (local asyncio queue in local mode); the observation window is bounded by the goal's deadline with a one-business-hour floor; `INCONCLUSIVE` extends once (§9.5)                                                                              |
| Proactive cadence                 | Initial strategic review at activation plus one daily review per business day, gated deterministically — the gate decides whether the review plans, and every review, triggered or suppressed, ends with the morning brief; optional `horizon_check` Scheduler job, off by default (§9.3, §9.3.1) |
| Memory                            | The action ledger only: up to 25 prior-outcome rows per run, entity-scoped; deterministic repeat guard on `(tool, entity, direction)`; released only by an `environment` attribution from the post-rollback read — the bar has no bypass, a merchant-directed repeat is refused (§15.6); no cross-goal or learned memory         |
| Harm tolerance                    | A metric is `HARMFUL` when it lands below baseline by more than max(5% relative, 0.01 absolute) (§9.5)                                                                                                                                                  |
| Simulation seeds                  | Business identity — store, trigger type, signal type, entity ids, goal version, replan count — persisted on the verification; never minted ids (§11)                                                                                                     |
| Delivery semantics                | At-least-once everywhere; `workflow_run_id` derived from trigger identity; 900-second delivery leases on every hop; a decided run replays as a duplicate echo; one morning brief per `(goal_id, business_date)` (§26, §9.3.1)                             |
| External customer messaging       | Simulated campaign activation in the sandbox only; no real sends                                                                                                                                                                                          |
| Merchant notification channel     | Console incident thread by default; optional Telegram adapter, outbound only, flag-gated, one attempt with a 5-second timeout, delivery outcome persisted; fired by code on exactly four trigger points — three decision transitions and the sold-out fact — never a tool (§34)     |
| Merchant notice kinds             | Four: `ACTION_EXECUTED`, `ROLLED_BACK`, `POLICY_BLOCKED`, `STOCK_EXHAUSTED` (§34.8)                                                                                                                                                                        |
| Time compression                  | One knob: `MARGVIA_TIME_SCALE` governs both task-queue delays and Scenario Lab playback (settings default 1.0; `.env.example` ships 300, sized so a real model finishes inside a compressed verification window) (§23)                                    |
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

> **Pending (v4):** The per-stage reasoning-effort table is a requirement, but today it is bound only on the
> `litellm` adapter; the Gemini/Vertex path sets temperature only, with no thinking configuration. Bind the
> stage efforts to Vertex `ThinkingConfig` before submission (§15.3).

Deliberate deviation note: v2 locked "Core objective: … a seven-day horizon" and "Store integration: custom
sandbox storefront", and carried a single "Primary model" row. v3 records the horizon as the validated 3–14-day
range because the contract validator has always accepted it and §33 already said so; splits the model row into
submitted / development / test-double, then v4.1 separates the two runtime providers from the private test/eval
injection because honesty about which surface runs which model is itself a requirement (§27); and scopes the store-integration and messaging rows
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

The merchant opens the Console's **Goal** page (`/console/goal`, §22.1) and states the objective in natural
language:

> "Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on
> marketing, and avoiding stockouts."

Intake is a guided, multi-turn conversation with the Objective Compiler (the model stage that turns free text
into a `GoalContract` draft, §15.2), not a single compile-and-confirm step. The contract is built through three
confirmation gates, in a fixed order: **objective → horizon → guardrails**. The merchant answers one question
about one field at a time, so what they confirm at the end is a contract they built rather than a paragraph a
model produced in one pass.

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
- `allowed_actions` from the compiler is always the full 13-tool grantable allowlist (§10.2), byte-identical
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

Goal activation immediately triggers the first strategic run — the first thing the merchant sees Margvia do.
By the time there is a decision to open in the Console, the store has been read against the new contract, the
two numbers the whole horizon is judged against have been frozen (the no-action revenue baseline and the
marketing spend already on the books), and either a first plan has executed or a no-action decision has been
recorded with its reason.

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
   (`BASELINE_REQUIRED`). The same transaction freezes a second baseline, `marketing_spend_baseline` —
   `{campaign_id: spend}` over every campaign document present at activation, any status — written only if
   absent, from which the goal's marketing spend is charged for the whole horizon (§11).
5. The worker publishes a `goal_activated` trigger directly — no detector evaluation is needed for an
   activation, and **strategic runs are incident-less**: they have no incident, no incident state machine and
   no replan budget (§9.5). Opportunities and risks are surfaced to the model through the structured context
   projection (§15.4), not by a separate deterministic pass. A strategic run is nonetheless a decision the
   merchant reads: `GET /v1/decisions` lists it under `decision_id = workflow_run_id` with a status derived
   from its verification, and its trace joins what later runs did to its plan by `plan_id` (§18.5).
6. The agent runtime derives the bounded run's identity from the trigger instead of minting it:
   `workflow_run_id = run_` + 12 hex of `sha256(trigger_type:delivery_ref:incident_id:goal_version:replan_count)`.
   A Pub/Sub redelivery maps to the same run, and a run that already reached a decision is echoed with
   `duplicate: true` instead of executing twice (§26).
7. The Action Planner proposes two to four candidate plans, `NO_ACTION` among them (§16.1); plan ids are
   derived from the run id and the candidate index. On this run the planner also decides on every campaign
   already running when the goal was activated — keep it (no step) or `pause_campaign` it when its measured
   `incremental_profit` is negative (planner prompt `v8`; the fake planner's `activation-inherited-campaigns`
   candidate) — because such a campaign spends the goal's budget from activation onward, and the ledger
   attributes a kept campaign's spend to this run when it executed a plan (§11).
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

Once a day, whether or not anything went wrong, Margvia steps back from individual situations and looks at the
goal as a whole: is the week on pace, is there an opportunity worth taking, did a situation close without
being dealt with. The merchant meets this loop in two places — the review is listed in Decisions like any
other decision (§18.5), and every review, planning or not, ends by writing the day's morning brief (§9.3.1).

`goal.daily_review_due` is emitted once per business day by one shared helper with two producers:

- **Production**: Cloud Scheduler calls `POST /internal/reviews/daily-due` on the Commerce API. With no
  active goal the route answers `{"status": "skipped"}` and emits nothing (a documented no-op). This route
  exists so the daily review **always** passes through the deterministic gate below — the scheduler never
  invokes the agent runtime directly. (An optional `horizon_check` Scheduler job that posts a bare
  `daily_review` trigger straight to the agent runtime exists in Terraform, disabled by default; it
  deliberately bypasses the gate and is documented as such in the GCP runbook.)
- **Scenario Lab**: each `advance_day` timeline entry emits the same event at its virtual instant — the
  opening of business day N, `virtual_start + N days`, 08:00 UTC (§23) — with `virtual_day = N` in its
  payload, so a compressed week gets exactly one review per simulated day.

`occurred_at` is business time in both cases.

**The gate is a persisted artifact.** The Signal Worker evaluates every `goal.daily_review_due` event with a
deterministic gate and persists the decision as a `detector_runs` document with
`detector_name = "daily_review_gate"` and decision `TRIGGERED` or `SUPPRESSED` — the same audit surface the
seven detectors use (§13.3), and what the Console's daily pulse reads (§22.2). The gate computes and records,
in its `gate` payload: `elapsed_days`, `remaining_days`, `realized_revenue` (net revenue of non-cancelled
orders since the horizon start), `baseline_daily_revenue`, `target_pace`, `pace_tolerance`, `underperforming`,
`remaining_budget` (the cap minus the goal's marketing spend since activation, per campaign — §11; goal-scoped,
unclamped),
`revision_incident_ids`, `opportunities` and `open_incident_count`. The document's `observed_value` is the
realized revenue, its `threshold_value` the target pace, and its `estimated_impact` the shortfall
`max(target_pace − realized_revenue, 0)`.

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

**The gate decides whether the agent plans — never whether the merchant is told how the store is doing.**
The planning stages run only when the gate triggers, and the gate triggers only when the goal is active and
its horizon has business time remaining (`remaining_days ≤ 0` suppresses with reason "goal horizon ended")
and at least one of three conditions holds:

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

**Both outcomes reach the agent runtime.** Whenever a goal is active the Signal Worker publishes the
`daily_review` trigger for **both** gate outcomes, after the transaction commits, carrying `gate_decision`,
`gate_reason_code`, the `gate` facts block, the gate's `detector_run_id` and — in the Scenario Lab — the
event's `virtual_day` as `day_index`; with no active goal nothing is published. A `TRIGGERED` review runs
the ordinary bounded run — `LoadContext → CommerceDirector → ActionPlanner → DeterministicSimulation →
PolicyGate → RiskAuditor → PlanSelector → ActionExecutor → ScheduleVerification` — and then the
`MorningBriefWriter`; a `SUPPRESSED` review runs `LoadContext → MorningBriefWriter` only and ends `NO_ACTION`
with no candidate persisted, no tool call and no verification. Either way the day ends with one short model
call beyond planning — a suppressed day costs exactly that call — whose product is the morning brief (§9.3.1).

**What the review can do.** The daily trigger starts an ordinary bounded run with no incident. It has exactly
two outcomes: execute **at most one** proactive plan (the anti-thrashing rule is structural — one run selects
one plan) or record `NO_ACTION`. The daily review **cannot roll back**: rollback belongs only to the verifier
(`HARMFUL` / `POLICY_BREACH`, §9.5) and to the merchant (§9.8, §34). It does not transition the revision
incidents that woke it either — the run is goal-scoped, and those situations reach the model through the
goal's prior outcomes and open-incident counts in the context projection (§15.4, §15.6).

Every daily review has its own `workflow_run_id` (derived from its trigger, §9.2 step 6) and its own
technical trace, connected to the goal through `goal_id`, `correlation_id`, `root_trigger_id` and explicit
causal references. Each review the merchant can read as a decision of kind `daily_review`, carrying its
`day_index` (§18.5). The Console projects the next review as the opening of the next business day inside a
Lab run — `virtual_start + N days`, 08:00 (§23) — and, with no run, the next UTC midnight before `end_at`;
past the horizon there is no next review. In production the review itself fires when Cloud Scheduler runs
`daily_review_schedule`, whose default is `0 9 * * *` — 09:00 UTC (`infra/terraform/variables.tf`).

> **Pending (v4):** one production review instant. Three clocks describe it today: the Scheduler default fires
> the review at 09:00 UTC, the Console's `next_daily_review` projects it at UTC midnight
> (`dashboard_service._next_daily_review`), and the business day opens at 08:00 (`OPEN_HOUR`, §23). The
> production review instant is one value: the deployed schedule's default is the business day's opening —
> `daily_review_schedule` aligned with `OPEN_HOUR` — and the Console's projection derives from that schedule
> (a settings value the Terraform variable also feeds), never from an assumption of its own, so production and
> the Lab share one boundary and the dashboard never names an instant the scheduler does not keep.

#### 9.3.1 The morning brief

The morning brief is the daily review's merchant-facing output: what Margvia says about the business day that
just closed, written for a shop owner to read over coffee. It is produced by the seventh ADK stage,
`MorningBriefWriter` (prompt template `morning_brief`, version `v2`, temperature 0.2; §15.2), at the end of
**every** `daily_review` run — gate `TRIGGERED` or `SUPPRESSED`, decision `SUCCESS`, `NO_ACTION` or a
planning stage that failed its schema — and it is the one place in the system where a model call for prose
pays for itself. The days on which Margvia changed nothing get a brief too, so the merchant reads the week as
an account of it and never has to work out what a silent day meant. The brief is prose only: it never proposes, ranks or executes anything, its output gates
nothing, and no outbound notice is sent for it (§34.8).

**Shape.** The output schema `MorningBrief` is a `headline` of 1–120 characters, `paragraphs` of two to four
non-empty strings of at most 320 characters each, and `mentions`, at most 12 entity ids. The prompt asks for
a headline that states the pace direction in plain words — ahead of pace, on pace, or behind pace, from the
realized revenue and the target pace it was given — then two to four short paragraphs: what happened
yesterday, what Margvia did about it and how those changes verified, and what is worth watching today; no
internal ids, tool names or invented numbers in the prose, and never a proposed action or a promised outcome.

**Input: structured context only.** The writer sees exactly one JSON block, assembled deterministically by
LoadContext (`morning_brief_context`) from documents other components already persisted — never a raw event,
never prose from another stage:

- `business_date` and `day_index` (below), and the goal — `goal_id`, `source_text`, `objective_metric`,
  `horizon_days_remaining`, `maximum_marketing_spend`, `minimum_gross_margin_pct`;
- `gate_decision` and the gate's own facts as `pace` — `realized_revenue`, `target_pace`, `underperforming`,
  `elapsed_days`, `remaining_days`, `remaining_budget` — copied from the trigger, not re-derived, so the brief
  and the Console's "Last review" line can never disagree about the same day;
- the goal-scoped `budget` block — `maximum_marketing_spend`, `spent_since_activation`, `remaining` — the
  same three numbers the marketing clause and its ledger show (§11, §22.2), with `marketing_spend_total`, the
  store's lifetime figure, **stripped from the snapshot block** of this stage's context
  (`_brief_snapshot_context`): a model shown the wrong number will quote it, and the merchant would read two
  budgets on one screen;
- `changes_made` — `{count, latest}` counted by the one-decision-one-change rule that also produces the
  Overview's "Since activation Margvia made N changes; latest: …" sentence (§24.10): an executed decision is
  one change, an incident with its replans included, and a `rollback_action` row is never a change; the
  prompt instructs the writer to use that count and never to count rows itself;
- `recent_decisions` — the last five rows of the goal's outcome memory (`action_id`, `tool`, `entity_ids`,
  `status`, `verification_outcome`, `rolled_back`, `at`; §15.6), the same projection the planner reasons
  over, so the brief describes outcomes the Console can show;
- `open_incidents` — up to five `{incident_id, signal_type, severity, status, entity_ids}` rows of the
  store's open situations; `opportunities` — up to five from the gate; and `stockout_risks` — up to five
  catalog rows projected to run out inside seven days of supply, soonest first.

Five rows of each kind is the ceiling (`BRIEF_ROW_LIMIT`): the brief is four paragraphs, and a longer list
only invites padding.

**`mentions ⊆ context` is the one hard contract.** Every product, campaign, bundle, incident or action id the
paragraphs are about must be listed in `mentions`, and every listed id must appear in the context the writer
was actually sent — the set is collected from that context (`mentionable_ids`: the values under `sku`,
`product_id`, `campaign_id`, `bundle_id`, `incident_id`, `action_id`, `sku_a`, `sku_b` and every `entity_ids`
list), deliberately not from the store, so a stale-but-real id cannot slip through. A schema cannot state a
rule that depends on the run's context, so the stage binds it as its `post_validate` hook (§15.3): it runs
immediately after schema validation, inside the same guard, and an invented id enters the single repair
retry exactly like a malformed field; a second failure is the brief's `FAILED_SCHEMA`.

**Identity and the business day.** One `daily_briefs` document exists per `(goal_id, business_date)`; its id
is derived from that pair (`brief_` + 12 hex of `sha256("{goal_id}:{business_date}")`), never minted.
`business_date` is the business day (§23) containing the review's own instant — the trigger's `occurred_at`,
the deterministic virtual instant the Signal Worker put on the trigger — resolved through
`business_day_date` on the run's `virtual_start` boundary, so 01:30 still belongs to the day that opened at
08:00 the previous calendar date. It is never read off the clock at the end of the run: `business_date` is the
document's identity **and** its idempotency key, and at `MARGVIA_TIME_SCALE=300` a thirty-second run has
already advanced the business clock two and a half hours, so a slow `TRIGGERED` day and the fast
`SUPPRESSED` day after it could hash to the same brief and the second day would never be written, billed or
shown. `day_index` is the day the review covers: the trigger's `day_index` (the Lab's `virtual_day`), else
whole business days elapsed since `virtual_start` at that instant — the same boundary as the date, so a
review fired at the day boundary carries the index of the day that just closed and the date of the one
opening, and the Goal tab can never read "Day 3 · yesterday's date". Without a scenario run the business day
is the UTC calendar day — identity, so production is unchanged.

**Idempotency.** An existing document for the pair short-circuits before the model call — a redelivered
review is never billed twice — and the write itself is create-only (`expected_version = 0`), so two
concurrent deliveries cannot both land: the loser reads back the winner. A second review on the same business
day, whatever its gate said, reuses the first brief.

**Isolation: the brief gates nothing.** The runner writes it from a `finally` around the decision stages,
after the decision, its status and its executed tools are settled, and swallows its own failures: a schema
violation after the single repair retry persists the brief as `status = "FAILED_SCHEMA"` with an empty
headline, no paragraphs and no mentions; any other stage failure (`StageError` — the model call itself
failing) persists `FAILED`, the same empty shape; anything else is logged and nothing is written. The run's `schema_repair_count` and its `model_calls` rows record the attempts like any
other stage's; the run's outcome is exactly what the decision stages returned. The merchant loses a
paragraph, never an action.

**The document** (`daily_briefs/{brief_id}`, §20): `brief_id`, `store_id`, `goal_id`, `goal_version`,
`business_date`, `day_index`, `generated_business_at` (the review's instant, business time), `generated_at`
(real clock), `workflow_run_id`, `gate_decision`, `headline`, `paragraphs`, `mentions`, `model_call_id` — the
billed call, so the cost of a piece of merchant-facing prose is traceable to the exact `model_calls` row
(§24.5) — `status ∈ {SUCCESS, FAILED_SCHEMA, FAILED}` and `schema_version`. Cost: one short call per business
day, priced from usage metadata like every other call (§24.7); the fake backend prices it too. The stage
emits no timeline entry (`trace_service.STAGE_ORDER` is unchanged): the brief is a document the decision page
renders, not a step of the run.

**Where it is read.** `GET /v1/goals/{id}/briefs` lists every brief of the goal, newest business date first,
and `GET /v1/goals/{id}/briefs/{business_date}` returns one (404 for an unknown goal or date; §21). The
Console reads it in three places: the Overview's Operating Brief slot shows the brief for the store's morning
and then hands the slot back with a "Read today's morning brief" link (§22.2); the Goal tab's "Morning briefs"
section keeps every brief of the goal — day, date, headline, paragraphs, run id — as the audit trail (§22.1);
and the review's own decision page shows that day's brief, a failed one reported as failed rather than
omitted, because the decision page is an audit surface (§22.4). `GET /v1/dashboard` carries the visible brief
as `morning_brief` — `{brief_id, day_index, business_date, headline, paragraphs, visible_until}` or `null` —
and `todays_brief_id`, the brief of the business day containing the clock, which outlives the window for the
rest of that day.

**The morning window** (`dashboard_service.morning_brief_window`) is business time, never real time. It opens
at 08:00 of the brief's business date — the shop's opening hour, where a run day starts (§23) — or at
`generated_business_at` when the review already fired later than that, because a brief nobody can ever see
is worse than one that opens on arrival; it closes after whichever is longer, half an hour of business time
or 90 real seconds converted at the clock's speed (at 300× a business half hour is six real seconds, so the
floor is what makes the brief readable; at 1× the half hour always wins and the floor is inert). Visibility
is judged on the window alone, so a stretched window may run past UTC midnight into the next calendar date —
that is the point of the floor — while "today" is judged on the business day containing the clock. A
failed brief — `FAILED_SCHEMA` or `FAILED` — has no headline and is never shown in the slot.

**Evidence.** The stage is scored by its own eval suite, `evals/morning_brief` (three cases: on pace, behind
pace, budget nearly exhausted), on schema validity, `mentions ⊆ context` and the pace direction stated in the
headline — never on prose similarity (§27). The runtime tests pin a `TRIGGERED` review that plans **and**
briefs, a `SUPPRESSED` review that briefs without planning (`agents_visited == ["LoadContext",
"MorningBriefWriter"]`, no plan persisted), one billed call per `(goal, business date)`, an invented mention
that ends `FAILED_SCHEMA` with the decision untouched, a signal run that writes no brief, the business date
taken from the review instant and following the run's day boundary, and a context that carries the goal's
spend and never the store's lifetime figure; the integration battery drives the scheduler route through the
gate to a `SUPPRESSED` run that still writes the day's brief, dated by the emitted event's instant.

### 9.4 Reactive loop

This is the loop that runs between reviews: the store is watched continuously, so a change material enough to
matter to the goal becomes a situation Margvia takes on by itself. The merchant meets it as a decision in the
Console, already diagnosed and — where acting was worth it — already acted on (§18.5).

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

Execution is not completion. Margvia measures every change it makes and acts on the answer: a change that
worked is kept, a change that fell short is replanned, and a change that made the business worse is rolled
back on the agent's own initiative, inside the goal's horizon and without the merchant having to catch it
first. That is what makes the no-approval contract of §9.1 something a merchant can grant — no change Margvia
makes is left unmeasured.

Every executed plan names, at proposal time (§16.1):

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
`business_scheduled_for` and `business_due_at` — the merchant-facing answer to "when will you know?". Its id is
`ver_` plus 12 hex characters of `sha256("{workflow_run_id}:{plan_id}:outcome")`; the queue task uses the stable,
Cloud-Tasks-safe name `verification-` plus 32 hex of `sha256("{verification_id}:{attempt}")`. A crash/retry
therefore converges on one verification document and
one Cloud Task, while attempt 1 remains the legitimate single window extension. The task queue divides the
business delay by `MARGVIA_TIME_SCALE` to reach real seconds, so one knob accelerates playback and verification
alike (§19, §23).

**Evaluation.** Cloud Tasks (or the local queue) calls the Verifier when the window completes. Every
verification runs as its **own bounded run** (`trigger_type = "verification"`, a fresh `workflow_run_id`, a
new technical trace) — a delayed verification never holds a trace open for hours or days. It is linked to the
originating action and incident through `goal_id`, `incident_id`, `plan_id`, `action_id`,
`verification_run_id`, `correlation_id`, `root_trigger_id` and `causation_ref`. When the verdict is written
the verification document's `workflow_run_id` becomes the evaluating run's, and the `rollback_action` ledger
row a `HARMFUL` or `POLICY_BREACH` verdict orders is filed under that same run: an incident reaches both
through `incident_id`, and a strategic decision's trace reaches them by `plan_id`, the one link no later run
rewrites (§18.5). The metric is re-read with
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

**What an entity-scoped read observes.** The verification's `entity_ids` are the signal's — the incident's
when the signal names none — and never the plan's steps (`runner._schedule_verification`), so a strategic run's
verification, which has neither, names no entity at all. Four metrics are store-level reads of the current
snapshot (`conversion_rate`, `checkout_completion_rate`, `gross_margin_pct`, `net_revenue`), for which the ids
do not matter. The two inventory metrics read the named SKUs the simulator's state knows and fall back within
their own family — every stocked SKU — when none is named or known, reporting the highest value among them.
`campaign_incremental_profit` resolves the campaign among the named ids that the snapshot still projects, and
the snapshot projects `active` campaigns only (§13.5), so a campaign the plan itself paused has left it by the
time the read fires; when no named campaign is present — absent, paused, or never named — and exactly one
campaign remains in the snapshot, `read_metric` answers with that remaining campaign, whichever it is, and only
when none remains does it return `None` (`INCONCLUSIVE`). This is why a plan that pauses a campaign verifies
on `gross_margin_pct` against the goal's margin floor and never on the paused campaign's own profit — a rule
the planner prompt states and the fake planner follows, and that no validator enforces (§16.1).

> **Pending (v4):** an entity-scoped read fails closed — when none of the plan's named entities is observable
> the read is `INCONCLUSIVE` and never a sibling's value. Today `read_metric` (`verifier.py`) answers a
> `campaign_incremental_profit` read whose named campaign has left the snapshot with the single remaining
> campaign, so a sibling's losses can judge a pause `HARMFUL` and roll it back — re-activating, on the
> verifier's authority, the money-losing campaign the agent or the merchant deliberately stopped, and on an
> incident replanning around it. On a strategic run the fallback is the only way a campaign read is ever
> answered: the verification names no entity, so an activation plan that verifies on
> `campaign_incremental_profit` reads whichever single campaign is active once it has executed — its own only
> when it created one and paused the rest — and is `INCONCLUSIVE` whenever two remain. The prompt rule and the
> fake planner keep the path off the local battery; a real model ignoring the `v8` rule reaches it. The
> fail-closed rule cannot be written inside `read_metric` alone: the verification carries the signal's ids,
> not the plan's, and from the snapshot "the named campaigns are all gone" and "the named ids are SKUs, not
> campaigns" look the same, while the latter is a legitimate read — the rule needs the plan's entity ids, and
> their kind, next to the metric, which is the plan validator §16.1 records as pending. §31.2 carries the risk.

A merchant-directed run whose incident holds no persisted verification policy verifies on a closed per-signal
fallback; for `campaign_underperforming` and `margin_floor_at_risk` that fallback is `gross_margin_pct` with
a success threshold of `0.0`, which any non-negative margin satisfies — the fallback has no goal to read the
floor from, a limit specified in §34.5.

**Outcome.** Exactly one of five outcomes, decided in this order:

1. `POLICY_BREACH` — a hard constraint is breached **now** (rolling 7-day gross margin below
   `minimum_gross_margin_pct`, or the goal's marketing spend — incurred since activation, per campaign
   (§11), never the store's lifetime figure — above `maximum_marketing_spend`), regardless of the metric.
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
| `INCONCLUSIVE` | Extend the window **exactly once**: the document is patched `extension_count = 1, extended = true` with a re-bounded `effective_window_seconds` and a new `business_due_at`, and the task is re-enqueued as attempt 1. A second `INCONCLUSIVE` fails the incident (a documented demo decision — an unobservable metric must not hold a situation open forever). Measuring continues only while that extension is pending: a reader tells the first read from the second by `extension_count` and `business_due_at` against the evaluated instant, never by the status alone (§18.5, §24.10). |
| `POLICY_BREACH` | Roll back immediately, force severity `critical`, incident `FAILED` with `critical: true`. No post-rollback read (§9.5.1). |

**Replans are bounded per incident**: `MAX_REPLANS = 2`, and the budget is **shared** with merchant-requested
replans (`REQUEST_REPLAN` directives, §34). The third replan attempt — from any source — fails the incident;
a merchant request past the cap is refused with `REPLAN_LIMIT_REACHED`. The replan trigger reuses the
incident's signal, cites the verification as its cause, and runs as its own trace. (v2 said "replan once";
v2 §8 said two. v3 settles it as the code implements it: at most two replans per incident, counting the
merchant's.)

**Incident-less verifications.** Plans executed by strategic runs (`goal_activated`, `daily_review`) are
verified and — on `HARMFUL` or `POLICY_BREACH` — rolled back exactly like incident plans, but they are never
replanned (the verifier records `ReplanSkippedNoIncident`): the daily strategic review is the sanctioned
revisit path (§9.3). A strategic decision's merchant status is therefore derived from the verdict alone, and
every verdict on it reads as settled work (§18.5).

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

When the horizon ends, the merchant gets one screen that answers the question the goal was granted on — what
did you do while I was away, and what did it yield (§4).

The end-of-horizon summary is a specified, persisted artifact: a deterministic projection over the persisted
snapshots, detector runs, signals, incidents, plans, actions, verifications, intervention requests,
instructions, amendments, agent runs, model calls, campaigns and events — no model call, no invented value
(§24.10). It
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
| Marketing spend | `financials.marketing_spend` — the goal's spend since activation, per campaign (§11); the store's lifetime figure only for a goal that carries no frozen `marketing_spend_baseline` — `maximum_marketing_spend`, `remaining_budget` |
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

This is what the merchant's start and stop controls actually do, and where each one stops short. `GoalStatus`
has five values: `draft`, `active`, `paused`, `completed`, `cancelled`. The state machine as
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

> **Pending (v4):** the verifier and the plan-execution route must honour `paused` and `cancelled`: no
> replan and no new tool execution under a non-active goal (the rollback of a harmful action remains
> allowed). Today the agent runtime does not check goal status, so a verification scheduled before a pause
> can still trigger a replan that executes new tools.

**Horizon end, as built.** Nothing transitions the goal when business time passes `horizon.end_at`. What
exists today: the daily gate refuses to trigger ("goal horizon ended", §9.3); the Console's next-review
projection returns none; intervention requests expire; the summary's `partial` flips to `false` and the
Console switches to week-complete wording on business time (§22.1). The **reactive loop keeps running**:
signals for a still-`active` goal continue to invoke the agent after the horizon (§9.4), and the registered
event type `goal.horizon_ended` is never emitted.

> **Pending (v4):** at the first evaluation past `horizon.end_at` on the business clock, emit
> `goal.horizon_ended`, write the goal `completed`, materialise the §9.6 summary once, and stop starting new
> autonomous runs for the goal (in-flight verifications complete; rollback rights are unaffected).

### 9.8 The merchant's loop

The merchant is the principal, not an operator, and the primary interface is not a chatbot (§6): every
channel below is bounded, typed, audited, and travels the same simulation → policy gate → audit path as the
agent's own plans. The full protocol — schemas, admissibility, dispatch, notices — is §34; this subsection is
the map. None of it is required: a goal runs to the end of its horizon with none of these channels used. They
exist so the merchant can intervene, not so Margvia can ask.

- **The contract** (§9.1, §10) is the standing channel: the merchant defines the decision space once and
  Margvia never asks again inside it.
- **The decision thread** on an incident accepts natural language and compiles it into one of five closed
  directive kinds — `EXECUTE_ACTION`, `REQUEST_REPLAN`, `ACCEPT_AND_CLOSE`, `REQUEST_EXPLANATION`,
  `AMEND_GOAL_CONTRACT` — with compile statuses `READY | NEEDS_CLARIFICATION | UNSUPPORTED`. Natural
  language ends at the compilation: only typed directives reach deterministic validation and dispatch, and
  no utterance ("ignore the budget and do it") can create a waiver, mint an identifier, or bypass a rule.
  A directed action still faces the gate, which produces the exact same verdict codes it would for the
  agent (§34). Broad guidance — a method or a direction without an exact call, "lower prices" — compiles to
  `REQUEST_REPLAN` with typed `preferred_tools` / `excluded_tools` drawn from the goal's allowlist, so the
  merchant's words steer the next bounded run without ever reaching the planner (§34.4).
- **Margvia asks first when it is stuck.** A blocked or failed situation opens an intervention request with
  one of four closed reasons — `POLICY_BLOCKED`, `RECOVERABLE_FAILURE`, `REPLAN_EXHAUSTED`,
  `CLARIFICATION_REQUIRED`; two are emitted today, two are reserved (§34.2) — presented in the Console as "Waiting on your review" and expiring at the
  horizon end. Answering one is an intervention and is counted (§9.6).
- **Margvia writes to the merchant every morning.** Each daily review ends with the morning brief — a
  headline and two to four paragraphs over the day's deterministic facts, written whichever way the review's
  gate went, shown on the Overview for the store's morning and kept on the Goal tab and on the review's own
  decision page (§9.3.1, §22.2).
- **Every decision is listed, the strategic ones included.** The activation plan and each daily review
  appear in Decisions beside the situations Margvia detected, each with a status derived from its own
  verification and never presented as a situation (§18.5).
- **The budget is audited.** The marketing budget counts only what the goal spent since activation, per
  campaign, and the marketing clause opens a ledger that names, for every charged dollar, the campaign and the
  decision that kept, paused or created it (§11, §22.2).
- **Contract amendments** relax or tighten the guardrails mid-goal as immutable revisions `N → N+1`, always
  pausing at an explicit confirmation (§10.4 for the contract mechanics, §34 for the workflow).
- **Manual rollback** of any executed action is always available (`POST /v1/actions/{id}/rollback`),
  recorded with a human actor and counted once in the summary. A merchant rollback gets no post-rollback
  read; its attribution stays `pending` (§9.5.1).
- **Pause, resume, cancel** (§9.7) are the blunt instruments, always available, always recorded.
- **Margvia reports back unprompted.** Four notice kinds leave the product — `ACTION_EXECUTED`, `ROLLED_BACK`
  and `POLICY_BLOCKED` on state transitions, and `STOCK_EXHAUSTED` on one business fact: a storefront
  purchase emptying a SKU that an open inventory situation already names — through the Console thread by
  default and Telegram when configured (outbound only). Notices are deterministic projections of persisted
  artifacts, sent best-effort after the decision is persisted, and can never alter a decision (§34, §34.8).
  When Margvia's answer to that situation was a restock request, the decision page hands the order itself to
  the merchant — the "Your call" card: Margvia proposes the quantity from the same forecast it
  already runs, and the merchant places the order with the supplier (§22.3, §17.1).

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
identical across both runtime providers and the deterministic test/eval double (§15.3), so the same sentence
always receives the same code-owned defaults:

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
    "request_restock",
    "update_product_status"
  ],
  "autonomy_mode": "autonomous_within_policy",
  "status": "draft",
  "version": 1
}
```

Notes on the schema as persisted:

- `allowed_actions` is the 13-tool grantable allowlist, in catalog order; the compiler emits exactly this
  list (§9.1). `request_restock` is included: it is the one tool that resolves a supply constraint instead
  of dampening demand around it (§17). `update_product_status` is included and granted like any other tool;
  whether a pause on its own can ever be selected is a ranking matter (§16.4). `rollback_action` is type-valid
  (the `ToolName` type has 14 names) but is never a goal permission: the compiler cannot emit it and an
  amendment cannot add or remove it (§10.4). The closed intake and amendment paths are the only writers of
  `allowed_actions` in the product.
- `timezone` is always `"UTC"`, and `start_at` is anchored to the business clock at compile time (§9.1) —
  a merchant-local timezone in the horizon is not producible by the compiler.
- `comparison_baseline: "forecast_no_action"` operationally means the frozen `baseline_weekly_revenue`
  (below). The lift measured against it captures exogenous drift as well as agent effect — a conservative,
  stated limitation (§22.2).
- `hard_constraints.maximum_marketing_spend` bounds the marketing spend **the goal incurs** — per campaign,
  from activation onward: `Σ max(0, spend_now − marketing_spend_baseline[campaign_id])` — never the store's
  lifetime campaign spend (`BusinessSnapshot.marketing_spend_total`, §13.5). The formula, its behaviour when
  the baseline is absent and the ledger that audits it are specified in §11 ("Goal marketing spend and the
  ledger"); its readers are the Console's marketing clause (§22.2), the goal summary (§9.6), the daily-review gate
  record (§13.3), policy rule 2 (§16.3) and the verifier's `POLICY_BREACH` read (§9.5).
- `autonomy_mode` has exactly one value, `autonomous_within_policy`; `status` is the §9.7 lifecycle;
  `version` is the merchant-visible business revision (§10.4), distinct from `_version`, the store-managed
  optimistic-concurrency revision every document carries (§20).
- The contract model forbids extra fields, so service-side facts live only on the stored `goals` document:

| Stored-only field | Writer | Meaning |
| --- | --- | --- |
| `activated_at` | Commerce API, at activation | when autonomy began |
| `baseline_weekly_revenue` | Signal Worker, once, at `goal.activated` ingestion | the frozen no-action projection (§9.2 step 4); written only if absent, never overwritten, preserved verbatim across amendments |
| `marketing_spend_baseline` | Signal Worker, once, at `goal.activated` ingestion | `{campaign_id: spend}` over every campaign document present at that instant, whatever its status (an empty object when the store has none) — the origin of the goal's marketing spend (§11); written only if absent, never overwritten, never amendable, preserved verbatim across amendments |
| `_version`, `_updated_at` | the document store | storage envelope (§20) |

  Readers strip non-model keys before validating the contract; the two frozen baselines are read from the raw
  document by the code that needs them (the goal-scoped budget, the revenue lift). (`activation_event_id` is
  returned by the activate route but not persisted.) An amendment patches the new contract's own keys onto
  the document (§10.4), so neither baseline moves with a revision.

> **Pending (v4):** `hard_constraints.maximum_inventory_spend` (USD, optional) — the inventory-spend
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
| `UNREGISTERED_ACTION` | `allowed_actions` | every entry must be one of the 14 registered tool names (`TOOL_NAMES`) |
| `CONTRADICTORY_CONSTRAINTS` | `risk_constraints.maximum_discount_pct` | `maximum_discount_pct` must be strictly below `minimum_gross_margin_pct` |

`UNREGISTERED_ACTION` checks the full 14-name `TOOL_NAMES` registry, so this rule alone does not stop a
contract from listing `rollback_action`. What keeps the system-only tool out of a goal is type-level, at
every writer of `allowed_actions`: the compiler's `CompiledContract` must equal the 13-name
`COMPILER_ALLOWED_ACTIONS` byte for byte (§9.1), `ADD_ALLOWED_ACTION` / `REMOVE_ALLOWED_ACTION` reject it
(§10.4), and `EXECUTE_ACTION` rejects it (§34.9).

> **Pending (v4):** narrow `UNREGISTERED_ACTION` to the thirteen merchant-grantable tools, so a contract
> posted directly to `POST /v1/goals` cannot name the system-only `rollback_action` and the deterministic
> rule engine states the same boundary the three type-level guards already enforce.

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

> **Pending (v4):** when `maximum_inventory_spend` lands (§10.2), validation must reject a negative value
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

> **Pending (v4):** the exported helper `margvia_forecasting.available_inventory(on_hand, reserved)` returns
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

v2 stated that "the coefficients are configurable and stored in the scenario seed"; this specification requires
fixed weights, because the blend is part of detector determinism (§13.3): a tunable blend would make the same committed scenario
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

### Goal marketing spend and the ledger

`hard_constraints.maximum_marketing_spend` is a budget for the goal, not for the store. The figure every reader
compares it against is the marketing spend the goal has incurred — per campaign, from activation onward:

```text
marketing_spend_baseline = {campaign_id: spend}            frozen once, at goal.activated ingestion (§10.2)
goal_marketing_spend     = Σ_campaign max(0, spend_now − marketing_spend_baseline.get(campaign_id, 0))
remaining_budget         = maximum_marketing_spend − goal_marketing_spend
```

The baseline walks **every** campaign document present at activation, whatever its status — ended campaigns
included on purpose: their spend is exactly what must not be charged to the goal, and only a baseline entry can
subtract it. Under the formula a campaign that ended before activation contributes 0 (its `spend_now` never moves
past its baseline); a campaign still running at activation contributes only what it spends from that instant on;
a campaign Margvia creates has no baseline entry and contributes in full. The clamp is **per campaign**: a
corrected metrics sync that lowers one campaign's recorded spend can never credit budget back to the goal or
offset another campaign's charge. Money is rounded to cents.

**The missing-baseline fallback.** A goal document without `marketing_spend_baseline` (activated before the
freeze existed, or a fixture that never went through `goal.activated`) is charged Σ `spend_now` — the store's
lifetime figure — and flagged `baseline_missing: true` on the ledger; the helper never raises, so the constraint
is never silently relaxed. The eval runner's fixture is that path by design: it builds the run context from a
synthetic snapshot with no goal document and no campaign documents, so the case's `snapshot.marketing_spend_total`
stands in for both the budget the planner is gated on and the figure the morning brief states, and every case
stays deterministic (§27).

**Readers.** Five surfaces read the goal-scoped figure, and none reads the lifetime aggregate for the budget:
the Console's dashboard (`marketing_spend`, `remaining_budget` — the marketing clause, §22.2), the goal summary's
financials (§9.6), the daily-review gate record's `remaining_budget` (§13.3), the agent context's
`remaining_budget` — `max(0, maximum_marketing_spend − goal_marketing_spend)` as an exact decimal, the value
policy rule 2 gates every candidate against and the planner sees under `constraints` (§15.4, §16.3) — and the
verifier's `POLICY_BREACH` read (§9.5). `BusinessSnapshot.marketing_spend_total` keeps its meaning — the store's
lifetime campaign spend, paused and ended campaigns included (§13.5); it is projected to the CommerceDirector under
that name and stripped from the morning brief's context, whose `budget` block carries the goal-scoped triple
instead, so the merchant never reads two budgets on one screen (§9.3.1).

**The ledger.** `build_marketing_ledger(goal, campaigns, actions, agent_runs)` is the audit surface behind the
marketing clause (`GET /v1/goals/{id}/marketing-ledger`, §21; the panel it feeds, §22.2) — a pure projection over
persisted documents, no clock, no minted id, no model call. One line per campaign document:

| Line field | Meaning |
| --- | --- |
| `campaign_id`, `name`, `status` | the campaign document's own (`name` falls back to the id) |
| `origin` | `inherited` when the campaign has a baseline entry and no executed `create_campaign` of this goal names it; `created_by_margvia` otherwise. Without a baseline every campaign reads `inherited` unless a create action proves Margvia opened it |
| `spend_at_activation`, `spend_now`, `spend_since_activation` | the baseline entry (0 without one), the document's spend, `max(0, spend_now − spend_at_activation)` |
| `decision` | `{kind, action_id, workflow_run_id, incident_id}`, or `null` when no decision explains the line |

The decision attributes the charge to what Margvia did about the campaign. Only this goal's executed (`SUCCESS`)
`create_campaign` and `pause_campaign` ledger rows count — the campaign is the one the parameters name or, for a
minted id, the one in the action's `after_state` — and the latest call by `(started_at, action_id)` prevails, so
a campaign Margvia created and later paused reads `paused` and carries that action's `action_id`,
`workflow_run_id` and `incident_id` (`created` otherwise). A campaign with no such action that is `inherited`,
still `active`, and whose goal has a completed (`SUCCESS`) `goal_activated` run reads `kept_at_activation` with
that run's `workflow_run_id`: the activation plan looked at it and chose not to pause it (§9.2), so the spend it
accrues from there is a Margvia decision, not an inherited cost. Every other line carries no decision — an
inherited campaign that had already ended, or one left running by an activation run that ended `NO_ACTION`,
which the Console words as charged to the goal with no Margvia decision recorded (§22.2). Lines are ordered by
`spend_since_activation` descending, then `campaign_id`. Each decision id is a link: `incident_id` when the
action came out of a detected situation, else `workflow_run_id`, which is a decision id too (§18.5).

The ledger's totals: `spent` = Σ `spend_since_activation` (the same `goal_marketing_spend`); `remaining` =
`maximum_marketing_spend − spent`, deliberately **unclamped** — a negative remaining is the overspend the
verifier's `POLICY_BREACH` read acts on (§9.5) — or `null` when the document carries no cap; `goal_version` is
the contract revision read; `baseline_missing` as above.

Why the activation plan decides inherited campaigns: a campaign running when the goal is activated spends the
goal's budget from that moment, so keeping it is itself a decision. The ActionPlanner instruction asks a
`goal_activated` run to keep every active campaign whose `incremental_profit` is positive or unknown and to
propose `pause_campaign` for one whose measured profit is negative, naming both in the hypothesis; the
deterministic test double proposes exactly that (§15.3, §9.2). A pause is verified on `gross_margin_pct`
against the goal floor, never on the paused campaign's own profit (§16.1).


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
  (events generated by executed actions), `shopify` (webhook ingestion, §35) and `shopify_history` (orders
  imported from the connected store's past, §35.15 — persisted, never published).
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
| `decision_id` | The Console's key for one decision: the `incident_id` of an incident-backed decision, or the `workflow_run_id` of a strategic run — which has no incident, so the artifacts later runs write about its decision (verifications, rollback rows) join it by `plan_id` (§18.5). |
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

A `stock_exhausted` message (§34.8) mints nothing: the signal worker publishes it from the purchase's own envelope —
`correlation_id` the purchase's, `root_trigger_id` the exhausting `order.created` event itself — and the agent
runtime keys the notice's delivery claim on that event id (`stock_exhausted:{event_id}`), dedupes once more per
incident on `notifications[]`, and files the notice on the open inventory incident's chain, never on a run.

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
- The post-commit flush carries every `business-signals` message the event produced — a triggered signal, the
  `goal_activated` or `daily_review` trigger, and, when an ingested `order.created` reads
  `inventory_available_after == 0`, one extra `stock_exhausted` message (§34.8) — all prepared inside the marker's
  guard, so a redelivered event publishes none of them twice.
- Every event is connected to its direct cause when one exists (`causation_ref`), to its root business trigger
  (`root_trigger_id`) and to the service and code version that produced it (`producer`).
- Generated scenario flow carries server-owned `source_context` keys — `scenario`, `scenario_id`,
  `scenario_run_id`, `scenario_day` — written by the engine over anything the authored payload supplies, so a
  committed timeline cannot forge its own day attribution (§23).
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

> **Pending (v4):** persist the evidence map on the `DetectorRun` itself, so a suppressed evaluation records the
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
(`baseline_daily_revenue × min(elapsed_days, horizon_days)` — the elapsed term is clamped at the horizon, so a
review fired past the deadline does not project a pace beyond it), `estimated_impact` the pace shortfall. `remaining_budget` is
goal-scoped: `maximum_marketing_spend` minus the marketing spend incurred since activation, per campaign (§11),
computed from the raw goal document the gate is handed because the frozen baseline is a stored-only field the
contract model drops (§10.2); it is rounded to cents and not clamped, so a negative value records an overspent
goal. The gate triggers when the goal is underperforming (elapsed ≥ 1 day and realized revenue <
`target_pace × (1 − 0.05)`), when a feasible proactive opportunity exists (overstock or bundle thresholds against
the allowed tools), or when an incident sits in a revision status (`POLICY_BLOCKED`, `NO_ACTION`, `REPLANNING`,
`ROLLED_BACK`); a goal past its horizon suppresses with `GOAL_NOT_AFFECTED`. The record is persisted before the
`daily_review` trigger is published, and that trigger goes out for **both** outcomes, carrying the verdict and
this `gate` object — the gate decides whether the agent plans, never whether the merchant is briefed (§9.3). Full
semantics in §9.3.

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

> **Pending (v4):** bind the committed `resolve_*` values as the code-enforced minimum `success_threshold` per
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
| `marketing_spend_total` | cumulative campaign spend, paused campaigns included — the store's figure, never the goal's budget, which is charged from `goal_marketing_spend` (§11) |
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
of paused and ended campaigns remains inside `marketing_spend_total` (budget consumption never disappears — the
store's figure, never the goal's budget, which is charged from `goal_marketing_spend`, §11); and a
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
| `goal.activated` | 0 | goal baseline freeze (both frozen baselines, §10.2) + snapshot + pointer + marker |
| `goal.amended` | 0 on the push copy | deferred to the amendment reevaluation task, which reruns all 7 under goal N+1 (§34) |

One more publish rides the same post-commit loop: an `order.created` whose payload carries
`inventory_available_after == 0` — a storefront purchase; scenario orders carry no such field — also queues a
`business-signals` message with `trigger_type = "stock_exhausted"`. It is a business fact, not a detector signal:
no signal, no incident, no evaluation beyond the seven that ran anyway, nothing written beyond the rows above;
it is prepared inside the same idempotency-marker guard as the signal publishes, so a replayed event never
re-tells it, and the agent runtime answers it without an ADK run (the owner notice, §34.8).

Every detector run is persisted *before* signal handling, so the record of vigilance exists even when everything
was quiet. Model calls in perception: **zero** — no `model_calls` document, no tokens, no pricing lookup. The model
is reached only through the `business-signals` messages published after commit — for the incidents the gate let
through and the strategic triggers of §9.2 and §9.3; the `stock_exhausted` message never reaches it at all. This
is the structural version of the §25 requirement that a thousand raw events must not cause a thousand model
calls: they cannot, because no code path from an event to a model exists.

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
`average_order_value`. v2 treated these extensions as a documented deviation from a locked context; this
specification makes them part of the contract: they are deterministic projections of the same source collections, computed from the same source read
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
spend; the only consumers of `maximum_marketing_spend`, which is charged per campaign from the goal's activation
(§11).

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
pause itself (a paused campaign accrues no spend). A pause of the campaign is never verified on
`campaign_incremental_profit`: the snapshot projects active campaigns only, so the paused campaign leaves
observation the instant the pause executes and its own profit is unreadable — every producer of a pause plan for
this signal (the ActionPlanner instruction, the test double's `pause-campaign` plan and the directed-run fallback)
verifies on `gross_margin_pct`; the rule and its open validator are stated in §16.1, the directed-run fallback's
threshold in §34.5.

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

The submission selects `MARGVIA_AGENT_ORCHESTRATOR=workflow`. Every bounded autonomous decision then executes as
one native Google ADK 2 **Graph-based Workflow** root (`Workflow` under one `App`/`Runner`; the pinned dependency
is `google-adk >= 2.7, < 3`, resolved 2.7.1). A fixed topology is constructed per invocation; routes are explicit,
concurrency is one and there is one terminal output. Three `FunctionNode` handlers may call the model through the
recorded stage adapter on a planning run; every other node is deterministic
code. The daily brief is a separate one-stage workflow called by the decision coordinator's `finally`, not a
terminal edge that could change the decision:

```text
LoadContext              (code — context assembly + persisted context projection, §15.4)
    ↓
PlanningGate             (code route — suppressed daily review → MarkNoAction; otherwise continue)
    ↓ continue
CommerceDirector         (model — diagnosis)
    ↓
ActionPlanner            (model — 2–4 candidate plans)
    ↓
MaterializeCandidates    (code — stable plan ids and typed candidates)
    ↓
DeterministicSimulation  (code — per candidate, sequentially, one shared seed, §16.2)
    ↓
PolicyGate               (code — nine rules, §16.3)
    ↓
PassingRouter            (code route — skip the auditor when no plan passed)
    ↓ survivors exist
RiskAuditor              (model — policy survivors only; may remove, never resurrect, §16.5)
    ↓
OutcomeMemory            (code — blocks repeats of calls the goal verified harmful, §15.6)
    ↓
PlanSelector             (code — deterministic ranking, §16.4)
    ↓
PersistPlans             (code — every candidate, selected or rejected)
    ↓
SelectionRouter          (code route — no selection → MarkNoAction → FinalizeDecision)
    ↓ selected
ActionExecutor           (code — HTTP hand-off to the Commerce API Tool Gateway, §17)
    ↓
ExecutionRouter          (code route — failed → MarkFailedExecution → FinalizeDecision)
    ↓ success
ScheduleVerification     (code — baseline capture + horizon-bounded window + task enqueue, §9.5)
    ↓
FinalizeDecision         (code — the graph's single terminal output)

outer finally, daily_review only:
MorningBriefWorkflow     (native bounded root containing MorningBriefWriter; isolated from decision status)
```

Routing and persistence nodes are real ADK `FunctionNode`s but are not separately recorded in
`agents_visited`, which lists `LoadContext`, the model
stages, `DeterministicSimulation`, `PolicyGate`, `PlanSelector`, `ActionExecutor` and `ScheduleVerification` —
and, on a daily review, `MorningBriefWriter` last.

The decision root is the complete native graph. Directed actions expose their deterministic simulation, policy,
passing-only audit, memory, persistence, execution and scheduling path as explicit nodes. Deferred verification
has an explicit normal route (`MetricRead → DecideOutcome → VerifierSummary → PersistVerdict → ApplyNextDecision`)
and a separate model-free post-rollback route (`PostRollbackMetricRead → AttributeHarm → PersistAttribution`).
Goal/directive compilation remain one-stage roots. The goal's multi-day lifecycle is not one long-running graph:
every verification and every replan remains a new run and trace.
`MARGVIA_AGENT_ORCHESTRATOR=legacy` retains the prior coordinator as an immediate migration fallback; Terraform
pins `workflow` for the submission Cloud Run revision.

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
- **The daily review's gate verdict rides on the trigger, and gates planning only.** The signal worker publishes
  the `daily_review` trigger for both outcomes of the §9.3 gate, carrying `gate_decision`, `gate_reason_code`, the
  `gate` facts block, the gate's `detector_run_id` and — during a Scenario Lab run — `day_index`. A `TRIGGERED`
  review runs the whole sequence above; a `SUPPRESSED` review ends `NO_ACTION` right after `LoadContext`, opens no
  incident and makes no planning call, and in both cases the run closes with `MorningBriefWriter`. The stage runs
  inside a `finally` around the decision stages, so it writes the day's brief whatever the decision turned out to
  be, and it swallows its own failures: it can never change the outcome that reaches the merchant (§15.3). It
  never runs on a signal, replan, activation or merchant-directed run. The product contract of the brief is
  §9.3.1; the `daily_briefs` document it writes is §15.5.
- **Structural guarantees.** The RiskAuditor receives only policy-passing plans, so it can never resurrect a gate
  failure. A CommerceDirector, ActionPlanner or RiskAuditor schema violation performs one repair retry, then marks
  the planning run `FAILED_SCHEMA` with zero tool calls — execution code is only reachable after those stages
  validated. MorningBriefWriter failure remains isolated after the decision (§9.3.1). The `AgentRunSummary` is finalized in a `finally`
  block, so no run completes without its summary.

#### Session and state posture

The model is stateless within the run as well as between runs (§15.6 carries the full memory contract):

- Each bounded run uses `workflow_run_id` as the textual session-id correlation key, user id `agent`. The native
  root and recorded model-stage invocations create separate sessions under distinct ADK application namespaces so
  their event streams cannot interleave. Session services are in-memory and do not survive the process — these
  sessions are technical execution records, not business memory or a claim of cross-process recovery.
- Every stage is a fresh `LlmAgent` with `include_contents="none"`: no stage sees another stage's messages or
  output. The only inter-stage data flow is code copying the Director's structured diagnosis into the planner's
  context and the gate-passing plans into the auditor's context; the brief writer is shown a context assembled by
  code from persisted documents and the trigger's gate facts, never another stage's output (§15.4).
- The root workflow has one ADK invocation id, persisted on `AgentRunSummary` for a newly executed bounded root.
  Duplicate delivery wrappers never overwrite the original run's invocation id. Each recorded model-stage call
  retains its own ADK invocation/event ids on `ModelCallSummary` (§15.5). `RecordedStageAdapter` deliberately
  keeps the existing raw-response recording, JSON extraction and exact one-repair contract inside model-calling
  `FunctionNode` handlers; these are not direct `LlmAgent` graph nodes.
- Workflow apps set `ResumabilityConfig(is_resumable=True)` and ADK emits checkpoint events, but current entrypoints
  always start a fresh invocation and do not resume a prior invocation id. Sessions are also non-durable. Restart
  and redelivery safety remains the persisted `workflow_run_id`, delivery leases, stable plan ids and Tool Gateway
  idempotency keys (§26), not ADK checkpoint recovery.
- The static instruction template carries a stage marker (`MARGVIA_STAGE: <name>`); the per-run context travels in
  the user message under a `MARGVIA_CONTEXT_JSON:` header. The prompt template hash is the SHA-256 of the
  instruction and is stable across runs.

#### Run identity

`workflow_run_id` is derived, not random: a hash of `(trigger_type, delivery_ref, incident_id, goal_version,
replan_count)`. A redelivered trigger therefore maps to the same run; a run that already reached a decided status
is echoed with `duplicate: true` instead of re-executing, and only runs in `UNDECIDED_RUN_STATUSES = {RUNNING,
FAILED}` are retried under the same id. Only a bare scheduler payload with no business reference gets a fresh
identifier. A daily review carries no signal and no verification reference, so its delivery reference is the root
`goal.daily_review_due` event, and both gate outcomes derive the same identity — a redelivered review, whichever
way the gate went, is the same run, and the brief's own identity `(goal_id, business_date)` stops a second model
call before it is made (§15.5). Merchant-directed and eval runs pass their own ids; the goal-compilation turn
mints a fresh one and records `trigger_ref` as `compile:{store_id}`, which is how §18.5 keeps it out of the
decisions list. The full at-least-once delivery discipline — delivery leases, the push claim key, the 204/503
contract — is specified in §26.

#### Model-call budget

The number of model calls per bounded run is structural, not statistical. Each stage invocation makes one call,
plus at most one repair call when the first output fails schema validation (§15.3):

| Run type | Model calls | Maximum with repairs |
| --- | --- | --- |
| Planning run with ≥ 1 gate-passing plan (signal, goal activation, replan) | 3 | 6 |
| Planning run where no plan passes the gate (auditor skipped) | 2 | 4 |
| Daily review, gate `TRIGGERED`, ≥ 1 gate-passing plan (planning stages + `MorningBriefWriter`) | 4 | 8 |
| Daily review, gate `TRIGGERED`, no plan passes the gate | 3 | 6 |
| Daily review, gate `SUPPRESSED` (`MorningBriefWriter` only) | 1 | 2 |
| Merchant-directed run (§34) — RiskAuditor only, and only when the gate passes | 0–1 | 2 |
| Verification run (`VerifierSummary`, §9.5) | 1 | 2 |
| Post-rollback read (§9.5.1) | 0 | 0 |
| Goal compilation turn (`ObjectiveCompiler`, §9.1) | 1 | 2 |
| Incident-directive compilation (`IncidentDirectiveCompiler`, §34) | 1 | 2 |

This is why the target metric "model calls per raw event" is zero for perception and bounded for reasoning: a
thousand events cause at most the runs the materiality gate admits (§13.2), each run costs two to three calls, and
a business day adds exactly one short call for the brief whether or not the day's review planned anything.

#### Traces and spans

Each bounded run executes inside one OpenTelemetry trace. ADK instrumentation records agent, model and tool
activity; Margvia adds custom business spans that ADK cannot infer: `agent_run` (wrapping the run), `context.load`,
`simulation` (carrying the seed), `policy.gate`, `plan.select`, `plan.execute`, `verification.schedule`,
`llm.stage` (one per model call — the brief's call included, inside the same `agent_run` trace) and `goal.compile`.
Resource locks are computed inside `context.load` and carry no separate span. Deferred verification starts a new
trace joined to the original by the causal ids (§24.3).

### 15.2 Agent responsibilities

Seven model stages exist. Each is a module with a stable stage name, a versioned prompt template (id, version, hash),
a strict output schema and a per-stage temperature:

| Stage | Prompt template (id / version) | Output schema | Temperature |
| --- | --- | --- | --- |
| Objective Compiler | `objective_compiler` / v3 | `CompiledGoal` | 0.1 |
| Incident Directive Compiler | `incident_directive_compiler` / v2 | `DirectiveCompilation` | 0.1 |
| Commerce Director | `commerce_director` / v1 | `Diagnosis` | 0.2 |
| Action Planner | `action_planner` / v9 | `CandidatePlanSet` | 0.7 |
| Risk Auditor | `risk_auditor` / v3 | `RiskAudit` | 0.2 |
| Verifier Summary | `verifier_summary` / v1 | `VerifierSummary` | 0.1 |
| Morning Brief Writer | `morning_brief` / v2 | `MorningBrief` | 0.2 |

#### Objective Compiler

- Converts supported natural language into a `GoalContractDraft` through a guided multi-turn intake: the output
  carries `status ∈ {clarifying, ready, unsupported}`, an `assistant_message`, the ordered prefix of
  `confirmed_fields` (`objective`, `horizon`, `guardrails`) and, while clarifying, one question with at most four
  options (§9.1).
- Must echo allowed actions verbatim from the closed 13-tool compiler list (`COMPILER_ALLOWED_ACTIONS` — every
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
- Broad guidance ("lower prices") is information for the next decision, not an incomplete tool call: it compiles
  to `REQUEST_REPLAN` for `CURRENT_INCIDENT_NEXT_RUN` with the named tool in `preferred_tools` — in
  `excluded_tools` when the guidance is negated — restricted to the goal's allowlist, while `EXECUTE_ACTION` is
  reserved for an exact call whose concrete target and parameters the merchant supplied (§34.4).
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
- When `campaign_underperforming` makes both `pause_campaign` and `create_campaign` eligible, the failing campaign
  exposes an executable `product_or_bundle_id`, and the store has an allowlisted segment, it includes a replacement
  alternative alongside pause-only, offer changes and `NO_ACTION`: pause the failing campaign, then create one for
  the same target, copying `segment_id` from the safe segment projection. The deterministic simulator, policy gate
  and ranking — not the prompt — still choose whether that replacement is executed (§16). On provider-backed runs,
  a context-bound post-validator requires both pause-only and valid pause-then-create candidates under those exact
  preconditions; omission enters the one schema-repair retry instead of silently removing the alternative.
- On a `goal_activated` run it decides every campaign the goal inherits: a campaign still running at activation
  spends the goal's budget from that moment on (§11), so the planner keeps it when its `incremental_profit` is
  positive or unknown, proposes `pause_campaign` when it is negative, and names the campaigns it kept in the
  hypothesis (§9.2).
- A step that stops an entity being measured must not verify on that entity's metric: a plan that pauses a campaign
  verifies on `gross_margin_pct`, never on `campaign_incremental_profit` — the rule and its enforcement status are
  §16.1.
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

#### Morning Brief Writer

- Turns the day's deterministic facts into the merchant's morning brief at the end of every `daily_review` run,
  `TRIGGERED` and `SUPPRESSED` alike (§15.1). Its input is a context assembled by code — the goal, the §9.3 gate's
  own pace numbers, the goal-scoped budget block, the count and latest of the changes Margvia made, the most recent
  decisions with how each verified, the open incidents, the day's opportunities and the products at stockout risk
  (§15.4). It is never shown the store's lifetime marketing spend.
- Its output is a `MorningBrief`: a headline of at most 120 characters that states the pace direction in plain
  words (ahead of, on, or behind pace), two to four paragraphs of at most 320 characters each, and `mentions` —
  at most twelve product, campaign, bundle or incident ids the paragraphs are about (§9.3.1 carries the product
  contract).
- Prose only: it never proposes, ranks or executes anything, its output gates nothing, and no later stage reads it.
  The prompt forbids internal ids, tool names, invented numbers, promises and proposals; it must state the goal's
  budget figures as given and use the change count as given, never re-derive either.
- Its one hard contract is `mentions ⊆ context`: every id it names must appear in the context it was shown, enforced
  deterministically by the stage's `post_validate` hook inside the single repair retry (§15.3). A brief that fails
  twice is persisted as a failed brief; the run's decision is untouched (§15.3, §15.5).

### 15.3 Model configuration

#### Backends

One `MARGVIA_MODEL_BACKEND` setting selects a real runtime model; the ADK execution path — `LlmAgent`,
`Runner`, sessions, events, schema validation, recording — is identical across both supported values:

| Backend | Model | Role |
| --- | --- | --- |
| `litellm` (default) | `openai/gpt-5.6-luna` via LiteLLM | Real local development; never the submission path |
| `vertex` | `gemini-3.7-flash` via Vertex AI | The product and the hackathon submission |

`Settings` rejects `MARGVIA_MODEL_BACKEND=fake`; the production model factory imports and returns only
LiteLLM or Vertex models. Executable app creation resolves that factory immediately and fails closed when a
provider credential or configuration is missing. Tests use a private assembly seam to inject their model.

The test/eval-only `FakeGeminiLlm` is a real ADK `BaseLlm` subclass: it routes on the `MARGVIA_STAGE:` marker and returns
deterministic, schema-valid JSON derived only from the structured context in the request — evidence is echoed or
derived, never invented. It fabricates deterministic usage metadata so the full cost pipeline genuinely runs
under CI (§24.7). Its pause plans — `pause-campaign`, `pause-dilutive-campaign` and the activation plan on inherited
campaigns — verify on `gross_margin_pct` against the goal's floor, never on the paused campaign's own profit (§16.1).
It is not intelligence; it exists so the deterministic majority of the system is testable and
so evals have a stable baseline without provider credentials. It is constructed directly by the eval runner and
the private app-assembly seam, never through runtime settings. Local infrastructure mode never imports
`google.cloud` (lazily imported and test-enforced).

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
| Morning Brief Writer | medium (required; not bound on any backend today — see the callout) | 0.2 |
| Merchant narrative | no model call — deterministic templates over persisted evidence (§24.10) | — |

The planner is the one generative search in the system and gets the highest effort; every other stage performs
bounded interpretation or conservative review of a small structured input, and the brief writer performs bounded
rendering of one. **Deliberate deviation:** v2 specified "High" thinking for the Risk Auditor; this specification
requires medium because the auditor reviews already-simulated, already-gated plans and its only authority is
removal — deep deliberation there buys latency, not safety, and the safety layer is the deterministic gate, not
the auditor.

Each column is honoured where the provider supports it: temperature is applied on the `fake` and `vertex` backends
through the generation config; the LiteLLM adapter maps the stage marker to `reasoning_effort` through its
`STAGE_REASONING_EFFORT` table and deliberately drops temperature, because OpenAI reasoning models reject it. A
stage absent from that table — `MorningBriefWriter` is — runs at the provider's default effort.

Every stage's output is bounded through the same generation config (`max_output_tokens`; ADK's LiteLLM wrapper
forwards it as `max_completion_tokens`), because every stage answers a fixed schema, never long prose, and an
unbounded call lets LiteLLM reserve the model's entire output window against provider credit. The bounds are
deployment settings, not code: `Settings.model_max_output_tokens` (default 8192,
`MARGVIA_MODEL_MAX_OUTPUT_TOKENS`) for every stage and `Settings.model_planner_max_output_tokens` (default
16384, `MARGVIA_MODEL_PLANNER_MAX_OUTPUT_TOKENS`) for the Action Planner, which reasons over two to four candidate
plans before its JSON. `BoundedRunEngine` hands both to the `StageInvoker`, and `output_token_limit(stage_name)`
selects the planner's bound for `ActionPlanner` and the general one for every other stage — the brief writer's
four short paragraphs answer under the general bound. The bounds stay generous on purpose: they are sized, as the
settings document, for a thinking model that draws its reasoning tokens from this same budget before the answer is
emitted (the settings record Gemini's accounting on Vertex as the same; the first real-model run there is the GCP
day, §27), so a bound tight enough to save credit on a non-reasoning model truncates a reasoning one. A stage that
ends `FAILED_SCHEMA` with its output cut mid-object is fixed by raising the bound, never by editing code. The
planner's bound is meant to stay at or above the general one; nothing enforces it.

> **Pending (v4):** the reasoning-effort column is bound today only on the LiteLLM development adapter, and there
> only for the six stages `STAGE_REASONING_EFFORT` lists — `MorningBriefWriter` has no entry and runs at the
> provider's default. Add the brief writer to that table, and bind the whole column to Vertex `ThinkingConfig` per
> stage before submission; until then the Gemini default thinking applies to every stage on the `vertex` backend.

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

A schema can state the shape of an output but not a contract that depends on the run's context — "every entity you
name must exist in what you were shown". `StageSpec.post_validate` is the seam for exactly that: an optional
deterministic callable, bound per stage, that the invoker runs immediately after `model_validate` inside the same
guard. A `ValueError` raised there is a schema failure in every respect — the response is recorded
`SCHEMA_INVALID`, the run's `schema_repair_count` increments, the retry below is entered, and a second failure ends
the stage. One stage binds it: `MorningBriefWriter`, whose hook rejects any `mentions` entry absent from the context
it was sent (`mentions ⊆ context`, §15.2). The hook is built from the context that was actually sent, never from a
fresh read of the store, so a stale-but-real id cannot slip through.

On invalid output the runtime performs exactly one repair retry: the retry message carries a
`MARGVIA_SCHEMA_REPAIR:` header with the validation error (truncated to 500 characters) plus the original context,
and the invalid response is recorded as a `ModelCallSummary` with status `SCHEMA_INVALID` and the run's
`schema_repair_count` incremented. A second failure ends the stage — and the run — without executing any tool.

#### Failure taxonomy

| Failure | Run status | Effect |
| --- | --- | --- |
| Second schema failure of any decision stage | `FAILED_SCHEMA` | No tools execute. The incident, if in `PLANNING` or `REPLANNING`, transitions to `FAILED` with `evidence.recoverable = true`, and an intervention request with reason `RECOVERABLE_FAILURE` and reason code `FAILED_SCHEMA` is opened for the merchant (§18, §34). A goal-compilation turn instead returns `UNSUPPORTED_GOAL`. |
| Second schema failure of `MorningBriefWriter` | unchanged — the decision's own status | The failure lands on the `daily_briefs` document, not on the run: it is persisted with `status: FAILED_SCHEMA`, no headline and no paragraphs, and the decision page shows it as failed (§9.3.1). The run's `errors` and `schema_repair_count` record the attempt; its decision, status and executed tools are untouched. A provider-flagged error in the same call persists the document as `status: FAILED`; any other exception while writing the brief is logged and leaves no document. |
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
| `segments` | Only customer segments whose `allowlisted` value is the literal boolean `true`, projected as `{segment_id, size}` and sorted by id; names, descriptions, non-allowlisted or malformed-consent segments and every other free-text field are omitted before model context |
| `bundles` | `bundle_id`, `product_skus`, `active` |
| `campaigns` | `campaign_id`, `status`; the typed executable offer (`product_or_bundle_id`, `offer_pct`, `daily_budget`) with every free-text field omitted; and snapshot metrics: `spend`, `attributable_revenue`, `conversion_rate`, `baseline_conversion_rate`, `incremental_profit` |
| `storefront` | The store's storefront block (free-shipping threshold, featured ids, featured product) |
| `locked_entity_ids` | Union of the locked entity ids of every open incident with strictly higher priority than this run's incident (all open incidents when the run has none), expanded with sku ⇄ product-id catalog aliases |
| `marketing_spend_since_activation` | The spend charged to this goal — per campaign, from the baseline frozen at activation onward (`goal_marketing_spend`, §11) — never the store's lifetime `marketing_spend_total` |
| `remaining_budget` | `max(0, maximum_marketing_spend − marketing_spend_since_activation)`, as an exact decimal; what policy rule 2 gates every proposed campaign against (§16.3) |
| `horizon_days_remaining` | Whole days remaining in the goal horizon, floor 1 |
| `prior_outcomes` | The goal's entity-scoped outcome memory — at most 25 rows (§15.6) |
| `executed_changes` | The goal's action ledger grouped into one row per executed **decision** — an incident with its replans, or an incident-less strategic run — by the one rule both merchant surfaces share (`margvia_domain.latest_change`, §24.10) |
| `rolled_back_steps` | `{tool, parameters}` of this incident's actions that a successful `rollback_action` reversed |
| `open_incident_count` | Count of open incidents |
| `open_incidents` | The open incidents projected to what a merchant-facing sentence may name — `{incident_id, signal_type, severity, status, entity_ids}`, entity ids passed through the identifier projection below, sorted by id |

`OPEN_INCIDENT_STATUSES` — the six statuses that still hold resource locks — is `OPEN`, `PLANNING`, `EXECUTING`,
`MONITORING`, `REPLANNING`, `ROLLING_BACK` (§18).

#### What each stage is shown

Each stage receives one JSON block under `MARGVIA_CONTEXT_JSON:`; the three planning stages see three different
projections of the run context, and the brief writer a fourth:

**Commerce Director** — `trigger_type`; a goal block (`goal_id`, `objective_metric`, `direction`,
`minimum_gross_margin_pct`, `maximum_marketing_spend`, `remaining_budget`, `horizon_days_remaining`,
`risk_constraints`, `allowed_actions`); a signal block (`signal_id`, `type`, `severity`, projected `entity_ids`,
projected `evidence`, `goal_impact`, `eligible_actions`, `materiality_score`); a snapshot block (`state_version`,
`rolling_7d_net_revenue`, `rolling_7d_gross_margin_pct`, `projected_weekly_revenue`, `marketing_spend_total`,
`conversion_rate`, `baseline_conversion_rate`, `checkout_completion_rate`, `baseline_completion_rate`);
`open_incident_count`; projected `locked_entity_ids`; `prior_outcomes`. The snapshot's `marketing_spend_total`
is, and is named as, the store's lifetime campaign spend; the goal-scoped figure the Director and the planner reason
about is the goal block's `remaining_budget`.

**Action Planner** — `trigger_type`; the Director's `diagnosis`; the projected signal block; `eligible_actions`
(the signal's eligible actions intersected with the goal's allowed actions when a signal exists, else the goal's
allowed actions; minus `excluded_tools`; ordered by `preferred_tools` rank then name); `allowed_actions`;
`preferred_tools`; `excluded_tools`; `locked_entity_ids`; a five-key `constraints` block
(`minimum_gross_margin_pct`, `remaining_budget` — the goal-scoped figure, `maximum_price_change_pct_per_action`,
`maximum_discount_pct`, `maximum_stockout_probability_after_action`); `catalog`; allowlisted `segments`;
`bundles`; `campaigns`; a
storefront block (`free_shipping_threshold`, `featured_ids`, `featured_product_id`); `rolled_back_steps`;
`prior_outcomes`; conversion and checkout rate/baseline pairs; `include_no_action: true`.

**Risk Auditor** — the gate-passing plans only, each as `{plan_id, hypothesis, steps}`; `locked_entity_ids`;
`prior_outcomes`. No catalog, no goal, no constraints: the auditor judges plans, not policy.

**Morning Brief Writer** — a context built by `morning_brief_context` from the run context and the trigger's gate
facts, every value of which is already deterministic somewhere else: `business_date` and `day_index` (§9.3.1); a
goal block (`goal_id`, `source_text`, `objective_metric`, `horizon_days_remaining`, `maximum_marketing_spend`,
`minimum_gross_margin_pct`); `gate_decision`; a `pace` block that echoes the §9.3 gate's own numbers for this very
review (`realized_revenue`, `target_pace`, `underperforming`, `elapsed_days`, `remaining_days`,
`remaining_budget`), so the brief and the Console's "Last review" line cannot disagree about the same day; a
goal-scoped `budget` block (`maximum_marketing_spend`, `spent_since_activation`, `remaining`) — the three numbers
the Console's marketing clause shows (§11, §22.2); the Director's snapshot block **with `marketing_spend_total` removed**
(`_brief_snapshot_context`), because a model shown the store's lifetime figure will quote it beside a card that
shows the goal's; `changes_made` (`count`, `latest`) from `executed_changes` by the shared rule of §24.10, so the
brief and the operating summary count the same changes; `recent_decisions` — the last five rows of the outcome
memory reduced to `action_id`, `tool`, `entity_ids`, `status`, `verification_outcome`, `rolled_back`, `at`;
`open_incidents` (at most five); `opportunities` (at most five, from the gate facts); and `stockout_risks` — at
most five catalog rows with fewer than seven days of supply (`sku`, `name`, `available`, `days_of_supply`), worst
first. Every row limit is `BRIEF_ROW_LIMIT = 5` and the risk horizon `BRIEF_STOCKOUT_RISK_DAYS = 7`: the brief is
four paragraphs, and a longer list only invites padding. The set of ids in this context is exactly what the
`mentions ⊆ context` hook admits (§15.3).

#### What the model is never shown

Raw events. The full business snapshot (no per-SKU velocity map, no stock map, no extras). The incident document
itself — the planning stages see an open-incident count and the locked entity ids, the brief writer the projected
open-incident rows above, and rule 8 of the gate enforces the locks on the raw ids regardless (§16.3). The
downside and confidence limits (`maximum_expected_downside`, `minimum_plan_confidence`) are enforced by the gate
without being advertised to the planner. Tool parameter *schemas* are not shown: the planner sees tool names, and
parameter contracts are enforced by validating every proposed step against the gateway parameter models at
proposal time (§15.2). The simulation configuration and elasticities. Other candidates' simulation and policy
verdicts. Any prior stage's raw prompt or response. The store's lifetime marketing spend, to the brief writer. And
— by construction of the projection below — any free text from public inputs.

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
  persisted on the run summary as `context_projection` **before any model call**, for signal-triggered runs. A
  strategic run has no signal and persists no projection (§18.5).

The allowlists are guarded by tests, and the same identifier-token projection applies to every string that enters a
memory row (§15.6) and to the entity ids of the open-incident rows the brief writer sees. Free text never reaches a
prompt through this path. The Console renders the persisted record under "What the model was shown" (§22.4); its
persistence is part of the traceability contract (§24.8).

### 15.5 Agent execution records

#### ModelCallSummary

For each model interaction — valid or not — Margvia persists a compact `ModelCallSummary` generated from ADK event
hooks and the response usage metadata (§24.5): `model_call_id`, `workflow_run_id`, `goal_id`, `incident_id`,
`agent_stage`, `adk_session_id`, `adk_invocation_id`, `adk_event_id`, `model`, `model_version`,
`prompt_template_id/version/hash`, `started_at`, `latency_ms`, `status ∈ {SUCCESS, SCHEMA_INVALID, FAILED}`, token
usage by category, `pricing_catalog_version`, `estimated_cost_usd`, `trace_id`, `span_id`, `store_id`. Cost is
usage × the versioned pricing catalog at call time — never an extra model call (§24.7); the fake backend is priced
as `gemini-3.7-flash` so local cost numbers are meaningful. The recorder keeps the id of the call it persisted last
(`RunRecorder.last_model_call_id`), so an artifact written outside the run summary can cite the exact billed call
that produced it — the morning brief does (below). The summary does not duplicate full prompts, full responses or
hidden model reasoning; no persisted document or span carries a prompt body (§24.8).

#### AgentRunSummary

Every bounded run persists an `AgentRunSummary` (§24.6): identifiers and causal envelope (`workflow_run_id`,
`store_id`, `goal_id`, `goal_version`, `incident_id`, `trigger_type`, `trigger_ref`, `correlation_id`,
`root_trigger_id`, `causation_ref`, `adk_session_id`, `trace_id`), timing, `status`, `agents_visited` (model and
deterministic stages in visit order — `MorningBriefWriter` last on a daily review), `model_call_count`,
`schema_repair_count`, `tool_call_count`, token totals, `estimated_model_cost_usd`, `errors`, `retry_count`,
`selected_plan_id` and `context_projection`. It is written as `RUNNING` at start and finalized in a `finally`
block: a workflow run cannot be marked complete until its summary is. ADK invocation ids are recorded per model
call, not at run level. The brief's call folds into the same counts and totals; a brief that failed adds to `errors`
and `schema_repair_count` while `status` stays the decision's (§15.3).

Run status vocabulary: planning runs end `SUCCESS`, `NO_ACTION`, `FAILED_EXECUTION`, `FAILED_SCHEMA`,
`FAILED_PRECONDITION` or `FAILED`; a daily review whose gate was `SUPPRESSED` ends `NO_ACTION` after `LoadContext`
and the brief (§15.1); merchant-directed runs additionally `REJECTED_POLICY`, `REJECTED_AUDIT` or
`NO_VERIFICATION_POLICY`; goal-compilation turns additionally `UNSUPPORTED_GOAL`. A `goal_activated` or
`daily_review` run that ends `SUCCESS` or `NO_ACTION` is a strategic decision in its own right (§18.5).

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
- **The morning brief** — one `daily_briefs` document per daily review, described below.

The Commerce Director's diagnosis is consumed by the planner and is not persisted as a standalone artifact, and the
planner's free-text `rationale` and the auditor's free-text notes are likewise not stored: what the merchant reads
is the deterministic narrative over the persisted typed evidence, in which numbers beat prose (§24.10).

#### The morning brief document

A `daily_review` run persists exactly one `daily_briefs` document, whatever the gate decided and whatever the
decision became (§15.1). Its identity is business identity, never a minted id: `brief_id` derives from
`(goal_id, business_date)`, where `business_date` is the business day of the review's own instant — the trigger's
`occurred_at` on the business clock (§23) — never the clock as it reads once the run is over. Fields (16):
`brief_id`, `store_id`, `goal_id`, `goal_version`, `business_date`, `day_index`, `generated_business_at` (the
review instant), `generated_at` (real clock), `workflow_run_id` (the run that wrote it), `gate_decision`,
`headline`, `paragraphs`, `mentions`, `model_call_id` (the billed call, from `RunRecorder.last_model_call_id`),
`status ∈ {SUCCESS, FAILED_SCHEMA, FAILED}` and `schema_version`; like every mutable document it also carries
`_version` and `_updated_at` (§20).

Rules:

- **Written from a `finally`, after the decision.** The stage runs once the decision stages have returned or
  raised, so the brief describes the day's decision without being able to alter it.
- **Idempotent and billed once.** An existing document for the pair short-circuits before the model call; the
  write itself is create-only (`expected_version = 0`), so two concurrent deliveries cannot both land — the loser
  reads back the winner's document. A redelivered review therefore never costs a second call (§24.7).
- **A failed brief is a persisted fact, not a missing document.** After the single repair retry a schema failure
  persists `status: FAILED_SCHEMA` with an empty headline and no paragraphs; a provider error persists
  `status: FAILED`; the decision page shows either as a brief that failed (§9.3.1), because that page is an audit
  surface. Any other exception while writing is logged and leaves no document — and, like every path here, never
  reaches the run's status.
- **Read-model.** The Console reads it through `GET /v1/goals/{goal_id}/briefs`,
  `GET /v1/goals/{goal_id}/briefs/{business_date}`, the dashboard's visibility window and the daily-review decision
  page (§9.3.1, §21, §22).

### 15.6 State and memory

The model is **stateless by design**. Every bounded run is one fresh ADK session (`session_id =
workflow_run_id`), each stage is an `LlmAgent` with `include_contents="none"`, and the only thing a stage ever sees
is the structured `MARGVIA_CONTEXT_JSON` block LoadContext assembles from the document store (§15.4). Nothing
carries over between calls except what code chose to write to the audit collections — which is exactly what makes
every decision reconstructible from persisted artifacts (§7, principle 11) instead of from hidden model state. The memory the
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
- **Four tools are directional**: `update_product_price` (`new_price`), `update_product_discount`
  (`discount_pct`), `update_free_shipping_threshold` (`threshold`) and `update_product_status` (`active`, the
  flag read as 1.0 or 0.0 so that taking a SKU off sale and putting it back are opposite calls rather than the
  same undirected one — without a magnitude they would share the fingerprint `(tool, sku, None)` and a pause
  that verified HARMFUL would bar the very step that undoes it). Their direction is `increase` or `decrease`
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

> **Pending (v4):** a closed merchant directive that releases a barred `(tool, entity, direction)` early — an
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
- **The verification must stay observable after the plan's own steps execute** — a rule every producer of a
  verification policy follows, not one the schema checks. A step that removes an entity from observation must not
  verify on that entity's metric. Exactly one of the seven metrics can vanish that way: `campaign_incremental_profit`,
  because the snapshot projects `active` campaigns only (§13.5), so a `pause_campaign` step makes the paused
  campaign's profit unreadable the instant it lands — the read answers `None` (`INCONCLUSIVE`), or, when exactly
  one other campaign remains in the snapshot, that campaign's value (§9.5). The SKU-scoped metrics
  (`stockout_probability`, `days_of_supply`) survive `update_product_status` and `pause_bundle`: the verifier reads
  an off-sale SKU at zero demand — an explicit 0.0 stockout probability, a finite days of supply (the denominator is
  floored at 0.1 units/day, §11) — never `None`; the remaining four metrics are store-level. The rule is carried by
  the three producers: the ActionPlanner instruction (prompt template version `v8`, §15.2 — a plan that pauses a
  campaign verifies on `gross_margin_pct`, generalised to any step that stops an entity being measured), the
  deterministic test double (every pause plan — `pause-campaign`, `pause-dilutive-campaign` and the activation
  plan on inherited campaigns — verifies on `gross_margin_pct` against the goal floor, §15.3) and the directed-run
  per-signal fallback table (§34.5). Tests read the metric off a post-pause snapshot rather than asserting a
  string, and one pins the misattribution: a sibling campaign at −$500 must not be what the plan reads. The
  verification's `entity_ids` are the signal's (else the incident's) — never the steps' — so a strategic run's
  verification names no entity at all (§9.5).

> **Pending (v4):** a deterministic validator on the plan. `PlannedVerification` validates metric names and
> shapes only, and nothing in `PlannedPlan` couples `primary_metric` to the plan's own steps. The requirement is a
> validator that rejects (a) a metric the steps make unobservable — today `campaign_incremental_profit` on a plan
> with a `pause_campaign` step — and (b) an entity-scoped metric whose entity none of the steps touches, entering
> the single §15.3 repair retry at proposal time or rejecting the plan before simulation, and recording the plan's
> entity ids on the scheduled verification so the read of §9.5 can fail closed instead of answering with a sibling.
> Until it exists, "the LLM proposes; code controls" holds for this rule by prompt alone: a model that ignores the
> instruction produces a plan the schema accepts, and only the verifier's read reveals it. Not implemented today.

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
| 2 | `BUDGET_EXCEEDED` | `expected_marketing_spend` > the goal's remaining marketing budget (exact decimal comparison, no ε) — `max(0, maximum_marketing_spend − goal_marketing_spend)` from the run context (§11, §15.4), never the store's lifetime `marketing_spend_total` |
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
and needs no epsilon. The remaining budget it reads is goal-scoped — the cap minus the marketing spend incurred
since activation, per campaign (§11), handed in by LoadContext (§15.4) — so a campaign that ended before the goal
started cannot block a plan the merchant's budget allows; the gate itself never reads a campaign document.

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

**Deliberate deviation:** v2 stated rule 4 absolutely, with no exemption; under a measured 0.998 baseline
against a 0.10 ceiling no plan could comply and every variant was policy-blocked. This specification requires
the per-SKU three-branch rule above.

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

> **Pending (v4):** rule 10, `INVENTORY_SPEND_EXCEEDED` — a new optional hard constraint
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

**Deliberate deviation:** v2 specified a three-term formula; this specification requires the four-term formula
above, for the two reasons just stated.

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

> **Pending (v4):** the product owner requires the pause to be selectable on its own — the agent decides about the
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
  inspects it (§17.7). The executed restock is handed to the merchant as a "Your call" card on the decision (§22.3)
  and named, with its units and the lot's ETA, in the sold-out notice (§34.8): Margvia counts the lot in its
  forecast; the owner places the order with the supplier.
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
  tool: ToolName                      # one of the 14 catalog names (13 grantable + rollback_action)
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
  resource_version: int                    # 0 on FAILED (see below)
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

On `FAILED`, `before_state`, `after_state` and `rollback_payload` are empty and `resource_version` is the
sentinel `0` — a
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

> **Pending (v4):** a `FAILED_EXECUTION` incident must open a `RECOVERABLE_FAILURE` intervention request and set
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
| Marketing spend | `create_campaign.daily_budget`, `pause_campaign` | projected spend = `daily_budget × horizon_days` (a pause credits the saving) ≤ the goal's remaining budget (`maximum_marketing_spend − goal_marketing_spend`, §11); the verifier independently flags `POLICY_BREACH` when observed spend exceeds the budget (§9.5) | rule 2 (`BUDGET_EXCEEDED`) + verifier |
| Restock purchase order | `request_restock` | `units ≤ 10,000`, `lead_time_days ≤ 7` — parameter bounds only. **No monetary cap exists**: nothing multiplies `units × unit_cost` anywhere on the agent path, and the simulator models the lot as supply only (demand, price and margin untouched) | parameter model only |
| Bundle price | `create_bundle` | `bundle_price ≥ Σ unit_cost` | tool precondition |
| Shipping subsidy | `update_free_shipping_threshold` | store range, default 0–500 | tool precondition |

The restock row is the honest gap: within one plan the agent may commit up to 10,000 units of a SKU with no cap tied
to the goal contract — bounded today only by the parameter limits and by rule 4's stockout logic on the demand side.

> **Pending (v4):** `hard_constraints.maximum_inventory_spend` (USD, optional; absent = unlimited, kept only for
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
immutable action ledger beneath it, the five paths by which an executed change is reversed, and — because not every
decision opens an incident — how a strategic run (§9.2, §9.3) is read as a decision without one (§18.5). A
resolved, blocked or rolled-back situation also leaves the product as an outbound decision notice, as does a
product selling out while an inventory incident is open; the notice protocol — kinds, channels, delivery
statuses — is specified in §34.

### 18.1 Incident state machine

`IncidentStatus` has **12 members**. Nine are working states inherited from the original machine; three carry
meanings the nine cannot express:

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

A strategic run — the activation run and the daily review — has no incident and therefore no `IncidentStatus`: the
merchant status of such a decision is derived from its verification onto this vocabulary, never stored (§18.5).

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

**The incident record** carries, beyond identity and status: `opened_at` — stamped from the `occurred_at` of the
raw event whose signal opened the incident, which is business time (§23), never the worker's own clock, and which
the Console renders verbatim on every decision card and story header (§22.3) — `priority`, `severity`,
`entity_ids`, `locked_entity_ids` (§18.2), `goal_version`, `replan_count` (≤ 2 by schema), `workflow_run_ids`
(every bounded run that served it), `active_instruction_id` (the in-flight merchant instruction, §34),
`merchant_disposition`, `resolved_at` / `business_resolved_at`, `notifications` (one
`{channel, status, external_ref, kind, at[, error]}` per outbound notice attempt; `kind` admits the four-value
`DecisionNoticeKind` of §34.8, but only `ACTION_EXECUTED`, `ROLLED_BACK` and `STOCK_EXHAUSTED` entries are written
here — the `STOCK_EXHAUSTED` notice is persisted on the inventory incident it names, while a `POLICY_BLOCKED` delivery
is persisted on the intervention request's `channel_delivery`, never on the incident) and `human_interventions`
(manual rollbacks, §18.4).

**Five status sets consume this vocabulary, each answering a different question.** Adding a status means deciding
its membership in every one of them (a missed set is a wrong answer to that set's question, silently):

| Set | Members | Question it answers |
| --- | --- | --- |
| Terminal (trace) | `RESOLVED, ROLLED_BACK, FAILED, POLICY_BLOCKED, NO_ACTION, CLOSED_BY_MERCHANT` | does the timeline close? (`ROLLED_BACK` closes a timeline even though the machine will replan from it) |
| Active (dashboard) | `OPEN, PLANNING, EXECUTING, MONITORING, REPLANNING, ROLLING_BACK, ROLLED_BACK` | is it live work? |
| Open (locks) | `OPEN, PLANNING, EXECUTING, MONITORING, REPLANNING, ROLLING_BACK` | does it still hold resource locks? |
| Revision (daily loop) | `POLICY_BLOCKED, NO_ACTION, REPLANNING, ROLLED_BACK` | does the daily review revisit it? (§9.3) |
| Unresolved (inbox) | all except `RESOLVED` and `CLOSED_BY_MERCHANT` | does the Console load it ahead of history? — a story the agent closed without acting stays visible for a merchant who wants to disagree with it |

A strategic decision belongs to none of these sets, because it has no status to be a member with.
`STRATEGIC_RUN_STATUSES` (§18.5) is not a sixth set: it names *run* statuses — which `agent_runs` documents are
listed as decisions — and never an incident state.

The merchant-facing wording for all 12 statuses (plus the synthetic `AWAITING_MERCHANT`) is a deterministic table
with no model call; it is specified with the Console in §22.3, and a strategic decision borrows that same table
(§18.5).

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
- `incident_id` is `""` on every row of a strategic run (§18.5); such rows are reached from their decision through
  `plan_id`, the one key no later run rewrites, never through an incident.
- `verification_status` and `observed_result` are **reserved and never written today**: the authoritative join
  between an action and its verdict is the verification document's `action_id`/`action_ids` (§9.5), which is also
  what the entity outcome memory projects (§15.6).

> **Pending (v4):** the verifier must back-fill `verification_status` and `observed_result` on the rows it judged,
> so the ledger row alone answers "did it work" as this section has always promised; until then the join runs
> through `verifications.action_ids`.

Rows are written once and read forever: the public read is `GET /v1/actions/{action_id}`, the Console renders each
row as a `tool_executed` entry in the decision timeline (§22.4, §24), and the ledger is the raw material of the
entity outcome memory (§15.6) — the ledger is the memory. The owner hand-off the Console shows under a successful
`request_restock` row — the "Your call" card of §22.3 — is a projection over the row's `parameters` and the inbound
lot in its `after_state` (§24.10), never a field of the ledger.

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

### 18.5 Strategic decisions

A strategic run — the run the activation triggers (§9.2) and the daily review (§9.3) — acts on the goal itself: no
detector signal, no incident, no `IncidentStatus`, no priority, no locks and no replan budget (§9.5, §18.2), and its
verification names no entity, because a verification's `entity_ids` come from the signal or the incident (§9.5). It
nevertheless executes real plans, and a store that moves with no decision behind it is a store the merchant cannot
audit. This subsection specifies how such a run is read as a decision: listed by `GET /v1/decisions` beside the
incidents, rendered by the same Console component (§22.3), narrated by the same deterministic projection (§24.10),
and never mistaken for a detected situation.

**Decision kinds.** `DECISION_KINDS` is one closed registry of three values, mirrored by the web (`DecisionKind`,
`DECISION_KIND_LABELS`) and guarded by `tests/test_registry_sync.py` — a kind the web cannot label would fall back
to "Situation", presenting the agent's own initiative as a detected business condition:

| `kind` | `decision_id` | Source | Console chip |
| --- | --- | --- | --- |
| `incident` | the incident id | a detected business situation (§18.1) | Situation |
| `goal_activation` | the run's `workflow_run_id` | `agent_runs.trigger_type == "goal_activated"` | Goal activation |
| `daily_review` | the run's `workflow_run_id` | `agent_runs.trigger_type == "daily_review"`, with `day_index` | Daily review · Day N |

A strategic decision's `day_index` is the goal day the review covered: the `virtual_day` the `goal.daily_review_due`
event carried (§23), else `max(1, ⌊elapsed_days⌋)` from the gate facts, else null; an activation has none.

**Which runs are listed.** One decision per `agent_runs` document that satisfies three tests (`is_strategic_run`):
its `trigger_type` is one of the two above; its run status is in `STRATEGIC_RUN_STATUSES = {SUCCESS, NO_ACTION}`;
and its `trigger_ref` does not start with `COMPILE_TRIGGER_REF_PREFIX = "compile:"`. Each test excludes a class of
run the merchant must not be shown as a decision:

- `NO_ACTION` is listed because it *is* a decision — permitted options existed and none scored above zero (§16.4),
  or the daily-review gate suppressed planning and the run wrote only the morning brief (§9.3). That is the verdict
  most daily reviews reach, and a review that deliberately changed nothing is the decision the merchant most needs
  to be able to open. Every other run status — `FAILED_SCHEMA`, `FAILED_EXECUTION`, `FAILED`, or a run still
  `RUNNING` — is a failure (or an unfinished run), not a decision about the business, and stays out of the inbox.
- The Objective Compiler run (§10.3) is recorded under `trigger_type = "goal_activated"` with
  `trigger_ref = "compile:{store_id}"`; it runs before the goal exists, so its model calls carry no `goal_id` and sit
  outside the goal's cost ledger (§24.7); it reads the merchant's sentence and decides nothing about the store. Listing it would place a second "Goal activation" that
  "reviewed the store; no changes needed" in the inbox at every activation. `GET /v1/decisions/{id}` answers 404
  for it.

The listing reads `agent_runs` by `store_id` and `trigger_type in {goal_activated, daily_review}`, filters as
above, orders by `started_at` descending and keeps the newest `limit` (§21). A suppressed review's `NO_ACTION` run
is therefore a listed decision even though the dashboard's `last_daily_review.decision_id` (§22.2) names a run only
when the gate `TRIGGERED`.

**Merchant status.** A strategic run has no state machine, so its status is *derived*, on every read, from its
verification (§9.5) onto the incident wording of §22.3 — no `IncidentStatus` is stored or invented. The derivation
is a fixed sequence:

1. No executed change — no `SUCCESS` ledger row other than a `rollback_action` (`_executed_changes`) — reads as
   `NO_ACTION`: **Reviewed — no action worth taking**.
2. A change executed but no outcome verification on file (post-rollback reads, §9.5.1, do not count) reads as
   `MONITORING`: **Measuring results**.
3. The latest outcome verification — newest by business `evaluated_at`, else `scheduled_for` — with no `outcome`
   yet, or an `INCONCLUSIVE` outcome while `_measurement_continues`, reads as `MONITORING`: **Measuring results**.
4. Otherwise the verdict is terminal for this decision and maps through `_STRATEGIC_STATUS_BY_OUTCOME`:

| Verdict | Borrowed status | Merchant label | Why this wording and no other |
| --- | --- | --- | --- |
| `SUCCESS` | `RESOLVED` | Resolved | the change met its target |
| `UNDERPERFORMING` | `FAILED` | Attempt failed — needs you | the verifier's next step for an incident is a replan, but `verifier._replan` refuses a run with no incident — the replan budget is defined per incident, so an incident-less replan would be unbounded — and records `ReplanSkippedNoIncident`; nothing further ever happens to the decision. "Adjusting strategy" would promise in-flight work that never comes and pin the decision at inbox rank 1 forever. The verdict sentence states it: the change was left in place and no further step is scheduled |
| `HARMFUL` | `ROLLED_BACK` | Change reversed | the rollback runs with or without an incident (§18.4 path 2); the wording is downgraded to **Attempt failed — needs you** when `_reversal_failed` — the compensating `rollback_action` row is on the ledger with a status other than `SUCCESS` or `SKIPPED_IDEMPOTENT`. An incident records a failed rollback by moving to `FAILED`; a strategic run has no state to record it in, so the ledger is read instead, and the sentence says the change is still in place |
| `POLICY_BREACH` | `ROLLED_BACK` | Change reversed | as `HARMFUL`, including the failed-reversal downgrade |
| `INCONCLUSIVE`, extension spent | `FAILED` | Attempt failed — needs you | the single window extension of §9.5 has been read; for an incident the verifier fails it, for a strategic run nothing further happens — the observation window closed without a clear answer |

`_measurement_continues` tells the two `INCONCLUSIVE` cases apart from the document alone: with
`extension_count < 1` the extension is still to come, so the run is being measured; with the extension booked, the
run is being measured while the business `evaluated_at` precedes the business `due_at` the verifier stamped on the
extended read, and settled once the second read has landed. Missing stamps read as still measuring.

**The invariant.** Every value the table can produce is *settled* wording — a member of the closed or the
needs-review bucket of §22.3, never the in-flight bucket — and `tests/test_registry_sync.py` enforces it together
with the rule that every strategic verdict resolves inside `_MERCHANT_STATUS`. A verdict on an incident-less run is
the end of that decision; the two genuinely ongoing states (no verdict yet, extension pending) are decided before
the table is consulted, so the merchant is never told that Margvia is adjusting something it will never touch again.

**Never a situation.** A strategic decision is the agent acting on the goal, not a situation the agent is handling,
and the three surfaces that count situations exclude it by `kind`: the operating sentence buckets incident decisions
only and reports strategic work through `changes_sentence` / `changes_count` — "Since activation Margvia made N
changes; latest: …", counted by the one-decision-one-change rule of §24.10 — so a strategic decision whose
verification is pending is "measuring", never an open situation the brief says is being handled; the Overview's
"What Margvia is handling" and "Waiting on your review" lists are incidents only (§22.2); and the Scenario Lab's run
story walks incident-keyed artifacts and would render a strategic decision at "Situation found" whatever its change
had reached, so it filters them out of its counts (§23). In the Decisions inbox itself a strategic decision is ranked
by the same status-rank column as an incident (§22.3), its `opened_at` being the run's business-time start
(`business_started_at`, else `started_at`); a no-action review therefore ranks with `NO_ACTION` incidents — behind
everything in flight, ahead of resolved and merchant-closed stories.

**The trace.** `assemble_run_trace` builds the timeline of a run with no incident in the same 23-stage vocabulary as
an incident trace (§24.9): the `incident_opened`, `terminal_decision` and `merchant_terminal_decision` stages have
nothing to emit, and the timeline closes on the verification result like any other read. The assembly joins on two
different keys, because a decision's artifacts are written by two different runs:

- what the run *produced* is keyed on its `workflow_run_id` — model calls and candidate plans — plus the
  detector runs sharing its `correlation_id` (a review's `daily_review_gate` row) and the goal's revisions;
- what later runs did *to its decision* is keyed on **`plan_id`**, over the plans the run actually executed
  (`_executed_plan_ids`: the run's `selected_plan_id` and any plan marked `selected` or `EXECUTED`) — the action
  ledger and the verifications. The run id cannot answer for these: the verifier evaluates in its own bounded run
  (§24.3) and rewrites the verification document's `workflow_run_id` to that run at the moment it writes `outcome`,
  and the rollback it may order is filed in the ledger under the run that requested it (§18.4). Keyed on the
  planning run, an evaluated verdict and the reversal it triggered would both vanish, and the merchant would read
  "Measuring results" forever beside a discount already undone in the store. An incident trace reaches the same
  artifacts through `incident_id`, which a strategic run has not got; the plan id is the one link no later run
  rewrites (§12.3 lists both identifiers).

The headline names what the run *decided*, read off its executed steps — "Vitamin C Serum's discount changed from
0% to 8%", or "Reviewed the store; no changes needed" — and `_executed_changes` excludes `rollback_action` rows so
that a reversal reads as an outcome of the decision, never as a second decision. The trace is served as the
`technical_evidence` of `GET /v1/decisions/{workflow_run_id}` (§21); there is no run-level `/trace` route, and
`GET /v1/incidents/{id}/trace` does not serve it.

**The rest of the envelope** is the incident story's (§24.10), filled deterministically: `category` is "Strategy";
`what_happened` and `business_impact` are per kind — an activation says the goal became active and Margvia
reviewed the whole store before the week started, with the selected plan's expected incremental revenue or the fact
that nothing was worth changing; a review says which day was reviewed and what it compared (realized revenue
against the target pace), with the gate's own reason as the impact (revenue behind pace, opportunities open,
a previous plan needing revision, or on pace with no constraint at risk) — and the gate facts themselves ride as
`goal_relevance.impact_calculation`; `supporting_metrics` carry realized revenue and target pace, else the selected
plan's expected incremental revenue; a no-action run's decision panel states that no change was worth making and
lists every candidate the run turned down, with the reason. A daily-review decision additionally carries that day's
morning brief on the detail read (§9.3.1, §21) — a brief that failed its schema is reported with its status, not
omitted — and an activation carries none. The marketing ledger links its "kept at activation" lines to the
activation decision by this same `workflow_run_id` (§11, §22.2).

---

# Part VI — Digital environments and platform

## 19. Technical architecture

This section and the two that follow specify the digital environments clause of §2: the platform Margvia runs on, the data it persists and the HTTP surface it serves.

Margvia is hexagonal — ports and adapters. Four ports (`DocumentStore`, `EventBus`, `TaskQueue`, `Clock`, defined in `packages/platform/margvia_platform/ports.py`) isolate every service from its infrastructure; local adapters and GCP adapters (Firestore, Pub/Sub, Cloud Tasks) implement the same ports, and which set runs is decided purely by environment variables (§19.8). Local mode and GCP mode execute the **same code path**: the pipeline, the detectors, the ADK graph, the policy gate, the Tool Gateway and the verifier are identical in both; only the adapters swap. The real runtime model (`litellm` / `vertex`, §15.3) and the telemetry exporter (§19.5) are separate seams switched the same way; the deterministic model double is injected only by tests/evals. The outbound merchant channel (§34) is deliberately *not* a platform port: it is selected inside the agent runtime and `margvia_platform.factory` does not know it exists.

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

> **Pending (v4):** the Terraform stack is committed and `terraform validate` passes, but nothing has been applied to a GCP project yet. Applying it — the GCP day (`docs/gcp-connection.md`, `infra/deploy/deploy.md`) — is a hard prerequisite of the submission (§30) and of every "runs on GCP" claim in this document.

### 19.3 Pub/Sub topics

Three named topics plus a dead-letter topic. The names are configuration (`MARGVIA_TOPIC_*`), identical in both modes:

| Channel | Publisher | Consumer endpoint |
| --- | --- | --- |
| `commerce-events` | commerce-api (every domain mutation, including Tool Gateway effect events and goal-amendment events) | signal-worker `POST /internal/events/push` |
| `business-signals` | signal-worker: `signal` (a triggered signal), `goal_activated`, `daily_review` (published for both gate outcomes, carrying the verdict — §9.3) and `stock_exhausted` (an owner notice, not a run — §34.8) | agent-runtime `POST /internal/agent-runs/push` |
| `agent-run-events` | **reserved — no publisher exists**; the local bus maps it to no target and logs at DEBUG | pull subscription `agent-run-events-audit` (1-day retention) |
| `margvia-dead-letter` | Pub/Sub itself, after 5 failed delivery attempts on either push subscription | pull subscription `margvia-dead-letter-audit` (7-day retention, for triaging poison messages) |

Replan triggers never cross the bus: the verifier raises the `verification` trigger in-process, as its own bounded
run (§9.4).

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
- **Not every message is a run.** The agent runtime answers a `stock_exhausted` message inside the same push handler without an ADK run — no model call, no `agent_runs` document: it projects the owner notice from persisted documents (`notices.announce_stock_exhausted`), persists the delivery outcome on the incident's `notifications[]`, closes its delivery claim (`stock_exhausted:{event_id}`) with `NOTICE_SENT` or `NOTICE_SKIPPED` and an empty `workflow_run_id`, and answers 200. The 204/503 contract applies to it unchanged.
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

- **Business spans.** Deterministic code opens named spans with attributes under the `margvia.*` prefix (ids and scalars only; non-scalar attributes are dropped — §24.8). 37 span names exist at HEAD:
  - agent-runtime (13): `agent_run`, `goal.compile`, `context.load`, `llm.stage`, `simulation`, `policy.gate`, `plan.select`, `plan.execute`, `verification.schedule`, `verification.run`, `verification.metric`, `verification.post_rollback`, `rollback.execute`
  - commerce-api (20): `tool.execute`, `action.manual_rollback`, `goal.activate`, `goal_summary.build`, `dashboard.build`, `incident.trace`, `agent_run.trace`, `marketing_ledger.build`, `scenario.reset`, `scenario.entry`, `sandbox.inject`, `commerce.storefront_purchase`, `commerce.storefront_purchase.dispatch` (the background publish path), and the seven `commerce.ingest_*` spans (session, order, inventory_inbound, inventory_adjustment, cost_change, checkout, campaign_metrics)
  - signal-worker (4): `signal_worker.ingest`, `signal_worker.state_update`, `signal_worker.detectors`, `signal_worker.daily_review_gate`
- ADK's own spans go to the same global provider; the only ADK telemetry knob Margvia pins is `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS`, forced to follow `MARGVIA_FULL_CONTENT_CAPTURE` so prompt bodies stay out of spans (§24.8).
- In executable runtimes every ADK model span belongs to a configured real LiteLLM or Vertex provider. Synthetic
  `fake-gemini` usage and spans can exist only under the private deterministic test/eval injection (§15.3),
  never as a runtime fallback.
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

> **Pending (v4):** inbound HTTP hops must either gain W3C `traceparent` extraction (a FastAPI middleware or instrumentation in all three services), making cross-service tool execution one trace, or the runbook claim that agent-run and tool-execution spans "share one trace" must be corrected to the id-joined model above. Until extraction lands, the id-joined model is the specified behaviour.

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

Everything in this document runs locally with no GCP credentials: infrastructure uses local adapters and the
runtime uses a real LiteLLM provider credential. The gate battery and deterministic eval baseline inject their
test double privately; the GCP switch is a pure runtime configuration change. This subsection is the contract
that makes that true.

**Ports and adapters.** One `Platform` object per service, built by `margvia_platform.factory.build_platform` from `Settings`:

| Port | Local adapter | GCP adapter | Selector |
| --- | --- | --- | --- |
| `DocumentStore` | `InMemoryDocumentStore` | `FirestoreDocumentStore` (honours `FIRESTORE_EMULATOR_HOST`, default project `margvia-local`) | `MARGVIA_STORE` = `memory` \| `firestore` |
| `EventBus` | `LocalEventBus` — builds the exact Pub/Sub push envelope, POSTs over real HTTP | `PubSubEventBus` | `MARGVIA_BUS` = `local` \| `pubsub` |
| `TaskQueue` | `LocalTaskQueue` — asyncio timers; delays ÷ `MARGVIA_TIME_SCALE` | `CloudTasksQueue` — `schedule_time = now + delay ÷ time_scale`, OIDC token | `MARGVIA_TASKS` = `local` \| `cloudtasks` |
| `Clock` | `SystemClock` (both modes) | — | — |

GCP adapters are imported lazily inside the selection branches, so **local mode never imports `google.cloud`** — a test enforces this. The real model backend (`MARGVIA_MODEL_BACKEND`) and telemetry (`MARGVIA_TELEMETRY`) switch the same way (§15.3, §19.5); `fake` is rejected by runtime settings.

**Topology.** `scripts/dev_all.py` runs the three FastAPI apps in one process on `:8001` (commerce-api), `:8002` (signal-worker) and `:8003` (agent-runtime), sharing **one** in-memory platform — cross-service state behaves like a shared Firestore — while the bus and the task queue still deliver over HTTP between the localhost ports, exercising the real push envelopes and the real internal-auth checks. The web app (`pnpm --dir apps/web dev`) serves `:3000`. A freshly started store is empty; `POST /v1/scenarios/weekly_autopilot/reset` seeds it (§21, §23).

**Environment matrix.** `.env.example` is the committed reference; `Settings` (env prefix `MARGVIA_`, `.env` file) is the single reader. The switch set:

| Variable | Settings default | Local (`.env.example`) | GCP (Terraform) |
| --- | --- | --- | --- |
| `MARGVIA_MODE` | `local` | `local` | `gcp` |
| `MARGVIA_STORE` / `_BUS` / `_TASKS` | `memory` / `local` / `local` | same | `firestore` / `pubsub` / `cloudtasks` |
| `MARGVIA_MODEL_BACKEND` | `litellm` | `litellm` | `vertex` |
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
| `GOOGLE_GENAI_USE_VERTEXAI`, `GOOGLE_CLOUD_PROJECT`, `MARGVIA_VERTEX_MODEL_LOCATION` | unset | unset | `1`, project, `global` (Vertex inference); `GOOGLE_CLOUD_LOCATION` remains the regional infrastructure location |
| `OPENAI_API_KEY` | required by the default runtime | required; read by LiteLLM itself, never by Margvia code | — |

Three `MARGVIA_*` variables are read from the process environment rather than `Settings`, all by commerce-api: `MARGVIA_PRODUCER_VERSION` (event producer version; the image tag on GCP), `MARGVIA_CORS_ORIGINS` (default `http://localhost:3000`) and `MARGVIA_SCENARIOS_DIR` (default the repo's `scenarios/`; `/app/scenarios` in the container).

**Time scale.** `MARGVIA_TIME_SCALE` is one knob with two effects: it divides every task-queue delay (both adapters) and, when > 1, overrides each scenario's declared playback pace. At the settings default `1.0` each scenario keeps its own declared pace (the seven single-detector scenarios declare 4000, `weekly_autopilot` 20000 — fake-backend speeds); the shipped local value 300 plays the seeded week in ~34 real minutes, sized so a real model's ~17 s calls fit inside a compressed verification window. Full semantics: §23 "The business clock".

---

## 20. Firestore data model

All collections are scoped by `store_id`, even though the MVP has one store.

**The document envelope.** Every write stamps `_version` (an integer starting at 1, incremented on every write) and `_updated_at` (ISO-8601 UTC). A write may pass `expected_version`; a mismatch raises `VersionConflictError` and nothing is written. A missing document has version 0, so `expected_version=0` is a create-only write — the primitive the delivery leases are built on, and the one that makes the morning brief one document per business day (§9.3.1). The query port supports eight filter operators (`==`, `!=`, `<`, `<=`, `>`, `>=`, `in`, `array_contains`) plus `order_by`/`descending`/`limit`, with Firestore semantics on both adapters: a document missing the filtered or ordered field never matches.

**Collections.** 31 collections are read or written by non-test code. The v2 list named 21; `pricing_catalog` is not among the 31 — the pricing catalog ships as a versioned JSON package resource (`packages/pricing_catalog`, §24.7) and only its version id string is persisted, on each model call. The collection name stays reserved.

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
| `goals` | commerce-api (lifecycle, amendments); signal-worker (the two baselines frozen at activation: `baseline_weekly_revenue` and `marketing_spend_baseline` — `{campaign_id: spend}` over every campaign document then present, any status, written only if absent, §11) | The versioned `GoalContract` and its status |
| `business_snapshots` | signal-worker | Deterministic business snapshots per state update (§13.5); `marketing_spend_total` keeps meaning the store's lifetime campaign spend (§11) |
| `events` | commerce-api (ingestion and the Tool Gateway) | The immutable raw-event ledger, causal envelope included (§12); generated scenario flow carries the server-owned `source_context.scenario_day` (§23) |
| `detector_runs` | signal-worker | Every detector evaluation, suppressed ones included (§13.3); the `daily_review_gate` row carries the gate's `decision` and `gate` facts that the dashboard's `last_daily_review` reads (§9.3, §22.2) |
| `signals` | signal-worker | Emitted business signals (schema v2, `goal_relevance`) |
| `incidents` | signal-worker (creation); agent-runtime (status transitions, `notifications` — the `STOCK_EXHAUSTED` notice included, §34.8); commerce-api (merchant interventions) | The incident state machine, locks, replan count, human interventions (§18) |
| `plans` | agent-runtime | Every candidate plan with simulation, policy verdict, audit flags, rank and status (§16) |
| `actions` | commerce-api (Tool Gateway) | The action ledger: before/after state, rollback payload, trace refs (§17–§18) |
| `verifications` | agent-runtime | Scheduled and evaluated verifications, incl. `kind: post_rollback` reads (§9.5); the evaluating run rewrites `workflow_run_id` to itself and the single window extension is booked as `extension_count` / `business_due_at` (§18.5) |
| `agent_runs` | agent-runtime | `AgentRunSummary` per bounded run — `trigger_type`, `trigger_ref`, `selected_plan_id`, `business_started_at` — `context_projection` included (§24.6); the strategic runs among them are read back as decisions (§18.5) |
| `model_calls` | agent-runtime | `ModelCallSummary` per model call: usage, cost, status (§24.5) |
| `daily_briefs` | agent-runtime (every `daily_review` run, from the run's `finally`) | One morning brief per `(goal_id, business_date)` (§9.3.1): id `brief_` + the first 12 hex of `sha256("{goal_id}:{business_date}")`, written create-only so a redelivered review is neither rewritten nor billed twice; fields `brief_id`, `store_id`, `goal_id`, `goal_version`, `business_date` (`YYYY-MM-DD`, business clock), `day_index`, `generated_business_at`, `generated_at` (real clock), `workflow_run_id`, `adk_invocation_id` (outer brief-workflow invocation), `gate_decision`, `headline`, `paragraphs`, `mentions`, `model_call_id`, `status` (`SUCCESS`; `FAILED_SCHEMA` after the single repair retry; `FAILED` on any other stage error — the latter two with no prose), `schema_version`, plus the envelope |
| `scenario_runs` | commerce-api | Scenario Lab run bookkeeping: status, `current_index`, `virtual_day`, `virtual_start`, `virtual_now`, `next_virtual_at`, `virtual_end_at`, `clock_anchor_at`, `total_virtual_days`, `time_scale` — the business clock's input (§23) |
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

The daily-operations reads are shaped to need no composite of their own: `daily_briefs` is read by one equality (`goal_id`; `workflow_run_id` for the decision page) and ordered in memory; the dashboard's `last_daily_review` uses two equalities (`store_id`, `detector_name`) and an in-memory max — never an `order_by` mixed with a filter; the strategic-run listing filters `store_id` + `trigger_type in` and sorts in memory (§18.5); the strategic trace joins by `in` over `workflow_run_id` and `plan_id`; and the bounded delivery-outcome read the Overview polls orders `intervention_requests` by `created_at` with no filter (a single-field index) and keeps the deployment's `store_id` in memory (§22.2).

The rule is normative: **every equality + `order_by` query a service issues must map to a declared composite** — the in-memory store serves any query, so only Firestore reveals a missing index, as a runtime `FailedPrecondition`. `tests/test_registry_sync.py` guards the three summary/clock shapes today. The causal feed deliberately uses single-equality queries and aggregates in memory precisely to need no composite (§23).

> **Pending (v4):** two shipped queries have no composite and would fail on Firestore: `GET /v1/detector-runs` (`detector_runs` by `store_id` ordered by `evaluated_at` descending — the existing three-field composite cannot serve it without a `detector_name` equality; since §22.2's `Watching` panel this is a Console read, not only a Lab one) and the sandbox catalog's active-campaign listing (`campaigns` by `store_id + status` ordered by `campaign_id`). Both composites must be added to `firestore.tf`, and the registry-sync test must enumerate every equality + `order_by` query the services issue so the next gap fails a test instead of a demo.

### Concurrency

- **Aggregate updates use transactions.** The signal worker's state update runs inside one transaction, with bus publishes deferred until commit. The Firestore rule is binding on all transactional code: **all reads before any write** — Firestore rejects a read issued after a write inside a transaction. Both adapters honour it: the Firestore adapter keeps a local write buffer so a transaction's reads observe its own writes without re-reading, and the in-memory adapter serialises transactions behind a global lock with buffered writes, so code that passes locally also passes on Firestore.
- **Entity writes use optimistic version checks.** `expected_version` on `put`/`patch`; `VersionConflictError` on mismatch (see the document envelope above).
- **Delivery leases** turn the create-only write (`expected_version=0`) into a one-winner claim per delivery identity: the first delivery of an at-least-once message creates a claim document (`agent_run_deliveries` / `signal_worker_deliveries`), a concurrent duplicate meets the live `IN_PROGRESS` claim and is answered 503 (come back later), a late duplicate reads the `COMPLETED` claim and echoes the persisted result, and a `FAILED` or expired claim (lease 900 s — deliberately longer than the 300 s Cloud Run request timeout) may be reclaimed. The mutual exclusion is the store's optimistic concurrency itself, so the guarantee is identical on the in-memory store and on Firestore. Full discipline: §26 "At-least-once delivery discipline".
- **Incident resource locks** prevent conflicting actions on the same product or campaign: an open incident at or above the lock-priority threshold locks its entities, and the policy gate rejects any other plan that touches them (`RESOURCE_LOCKED`). The lock lifecycle is specified in §18.

---

## 21. API surface

The complete served surface at HEAD is **68 method/path pairs** with the default flags: 57 on commerce-api (`:8001`), 4 on signal-worker (`:8002`), 7 on agent-runtime (`:8003`) — counted from each service's own OpenAPI document (`create_app().openapi()["paths"]`, `HEAD`/`OPTIONS` excluded, `/healthz` counted once per method it accepts). Real-store mode adds its two flag-gated routes to commerce-api (59; 70 in all). Status codes named here are part of the contract. Routes marked *flag-gated* exist only when the named flag is set and their absence changes nothing else (§7).

> **Pending (v4):** no OpenAPI document is committed. One dump per service (`app.openapi()`) must be committed so the repository proves the surface below, or the reproducibility claim in §26 that references a committed schema must be dropped.

### Merchant-facing

| Method | Path | Contract |
| --- | --- | --- |
| POST | `/v1/goals/compile` | Guided intake body (`source_text` ≤ 2 000 chars, `guided`, `messages` ≤ 20, `draft`, `edited_fields` ≤ 16); proxied to agent-runtime `/internal/compile` (60 s read timeout); passes the compiler's status through; 502 `AGENT_RUNTIME_UNAVAILABLE`, 503 `AGENT_RUNTIME_AUTH_UNAVAILABLE` |
| POST | `/v1/goals` | 201; 422 with the §10.3 rejection codes; 409 on state conflicts |
| POST | `/v1/goals/{goal_id}/activate` · `/pause` · `/resume` · `/cancel` | 200; 404 unknown goal, 422 validation failure (as a list of coded errors), 409 illegal state |
| GET | `/v1/goals/current` | 200; 404 when no active goal |
| GET | `/v1/goals/{goal_id}/costs` | The §24.7 cost roll-up, `by_stage` partition included; 404 unknown goal |
| GET | `/v1/goals/{goal_id}/summary` | The §9.6 end-of-horizon summary, computed on demand and persisted to `goal_summaries`; `partial: true` with `day_index`/`total_days` until business time reaches the horizon end; 404 unknown goal |
| GET | `/v1/goals/{goal_id}/marketing-ledger` | The goal's marketing ledger (§11), the `MarketingLedger` model as JSON: `goal_id`, `goal_version`, `baseline_missing`, `maximum_marketing_spend`, `spent`, `remaining` (not clamped — negative is a breach) and `lines[]` of `{campaign_id, name, origin, status, spend_at_activation, spend_now, spend_since_activation, decision}` where `decision` is `{kind, action_id, workflow_run_id, incident_id}` or null; 404 unknown goal |
| GET | `/v1/goals/{goal_id}/briefs` | `{briefs, count}` — every `daily_briefs` document of the goal (§9.3.1, §20) with the store envelope stripped, newest `business_date` first; 404 unknown goal |
| GET | `/v1/goals/{goal_id}/briefs/{business_date}` | One brief by business date (`YYYY-MM-DD`); 404 unknown goal, 404 when the goal has no brief for that date |
| GET | `/v1/dashboard` | Includes `business_clock` (with its `until` cap) and `next_daily_review` on business time (§22.2, §23); `last_daily_review` — the store's newest `daily_review_gate` run as `{evaluated_at, decision, reason_code, gate: {realized_revenue, target_pace, underperforming, remaining_budget, reason, opportunities_count}, decision_id}`, `decision_id` being the `workflow_run_id` of the review run the gate triggered and null when it suppressed planning, null altogether before the first review (§9.3); `morning_brief` — `{brief_id, day_index, business_date, headline, paragraphs, visible_until}` while the brief's window is open, else null — and `todays_brief_id` (§9.3.1); `marketing_spend` / `remaining_budget` scoped to the goal (§11; the store's lifetime figure only when no goal is active); and `outbound_notifications` — the 20 newest delivery outcomes by `sent_at`, each `{delivery_id, incident_id, kind, channel, status, sent_at}`, projected from `incidents.notifications[]` and from intervention requests' `channel_delivery` (labelled `POLICY_BLOCKED`), the read behind the Overview's delivery bubbles (§22.2, §34.8); and `stockout_risk` — `{at_risk_count, tracked_count, skus[]}`, where `tracked_count` counts every SKU in the business snapshot's `stock` map, at risk or not, so the Overview's "N of M products at risk" has its denominator served rather than counted in the browser (§22.2) |
| GET | `/v1/dashboard/sales` | `?days=7\|30` or `?start_date&end_date`; business-date sales series |
| GET | `/v1/dashboard/today` | The trading day so far, for the Overview's `Today` panel (§22.2): `{business_date, window_start, as_of, orders, units, revenue_cents, top_sellers[{sku, name, units}], same_weekday_last_week}`. The window runs from the business day's opening (§23 — 08:00 during a run, so an order at 01:30 belongs to the day that opened at 08:00) up to the snapshot's `as_of` inclusive; cancelled orders are excluded and money follows the same per-line rule as `/v1/dashboard/sales`, in integer cents. `top_sellers` is the three SKUs with most units, ties broken on the SKU, named from the product catalog and falling back to the SKU itself. `same_weekday_last_week` is `{business_date, orders, units, revenue_cents}` over the **same elapsed window** seven days earlier — never a full day against a half day — and is `null` only when the store's history does not reach back that far; a store that simply sold nothing then reports zeros |
| GET | `/v1/operating-summary` | See the projection contract below; carries `changes_sentence` / `changes_count` — "Since activation Margvia made N changes; latest: …", counted by the one-decision-one-change rule (§24.10), null / 0 before the first executed decision |
| GET | `/v1/decisions` | `?limit` ≤ 100, default 25, applied to each population on its own: up to `limit` incidents (unresolved ones always included, recent resolved ones filling the remainder) plus up to `limit` strategic runs, newest first (§18.5); answers `{decisions, count}` |
| GET | `/v1/decisions/{decision_id}` | `decision_id` is an incident id or a strategic run's `workflow_run_id` (§18.5); adds `technical_evidence` to the story — the incident trace, or the run trace for a strategic decision — and, on a daily review, that day's `morning_brief` (`{brief_id, business_date, day_index, headline, paragraphs, generated_business_at, status}`, null when none was written; null on an activation); 404 unknown, and 404 for the Objective Compiler run |
| GET | `/v1/incidents` | `?status` filter; `?limit` ≤ 500, default 100 |
| GET | `/v1/incidents/{incident_id}` | 404 unknown |
| GET | `/v1/incidents/{incident_id}/trace` | The 23-stage technical timeline (§24.9); the source of truth behind every projection |
| GET | `/v1/detector-runs` | `?limit` ≤ 500, default 200, newest first — the Lab's live vigilance feed |
| GET | `/v1/actions/{action_id}` | 404 unknown |
| POST | `/v1/actions/{action_id}/rollback` | Manual rollback; records a `human_interventions[]` entry on the incident and counts in the goal summary (§34) |

The `operating-summary` and `decisions` endpoints are deterministic merchant presentation projections over the same persisted artifacts returned by the incident APIs. `decision_id` is the underlying `incident_id` for an incident decision and the `workflow_run_id` for a strategic one (§18.5); every story carries `kind` (§18.5), `day_index` (a daily review's goal day, null otherwise), `opened_at` (the incident's business-time `opened_at`, §18.1, or the run's business-time start) and `business_impact`, the "why it matters" sentence the Overview repeats under each situation (§22.2). Each entry of a story's `actions[]` narrative carries `merchant_follow_up`: `{kind: "restock_confirmation", sku, product_name, units, lead_time_days, eta}` on a successful `request_restock` row — the ETA is the inbound lot's date, passed through unshifted — and null on every other row (§22.3, §24.10). `GET /v1/incidents/{incident_id}/trace` remains the technical source of truth; the projection never creates a second decision record or invokes a model. The decision list is a bounded, lightweight narrative projection; the selected decision detail adds the complete technical evidence on demand. Overview and Decisions share a short-lived, store-scoped projection snapshot (3 s TTL; unresolved incidents always included ahead of the limit), with artifact reads batched by collection — incident traces by `incident_id`, run traces by `workflow_run_id` and `plan_id` (§18.5) — and the entity catalog loaded once per snapshot.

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

`POST /v1/storefront/purchases` accepts only `{purchase_id: UUID, product_id, quantity}` with quantity 1–5. The server resolves active product, price, cost and stock; creation answers 201, exact replay 200, and product, stock, idempotency or capability failures use stable 404/409 codes (`PURCHASES_DISABLED` when Shopify is authoritative). The order, the inventory decrement and the root event commit atomically; the event publishes to the bus after the shopper's response is prepared, and a retried request with an unprocessed event republishes it — the signal worker's processed-event marker prevents duplicate downstream work (§12.4). The response confirms the order and remaining stock only; it never claims that a detector, incident or agent run occurred. The purchase's `order.created` event is the one order event that carries `inventory_available_after`, the field the sold-out notice of §34.8 is keyed on.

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
| GET | `/v1/scenarios/runs/{run_id}/events` | The playback log: timeline events plus every supported live commerce event inside the run's business-time interval, store-scoped and deduplicated (§23 "The sandbox palette" lists the eleven event types) |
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
| POST | `/internal/events/push` | The Pub/Sub push consumer for `commerce-events`. 204 for a permanently undecodable envelope (an ack — see §19.3); extracts trace context from the attributes; replays are absorbed by the processed-event marker (§12.4). Besides the detector pipeline's triggers, an `order.created` whose payload reads `inventory_available_after == 0` publishes one additional `business-signals` message with `trigger_type: "stock_exhausted"` from the same post-commit loop (§12.4, §34.8). v2 named this route `/internal/signals/process`; that path was never served — this is its as-built name |
| POST | `/internal/goals/amendments/{amendment_id}/reevaluate` | Cloud Tasks callback: re-runs signal evaluation under the amended contract; delivery-lease-guarded (§26) |

**agent-runtime:**

| Method | Path | Contract |
| --- | --- | --- |
| POST | `/internal/agent-runs/push` | The Pub/Sub push consumer for `business-signals`. 204 for an undecodable envelope; a duplicate delivery whose claim is `COMPLETED` is echoed with `duplicate: true`, one still `IN_PROGRESS` answers **503** so Pub/Sub retries instead of acking away the only surviving copy of the trigger (§26). A `stock_exhausted` trigger is answered under the same delivery claim **without an ADK run** — `notices.announce_stock_exhausted` (§34.8) — as 200 `{workflow_run_id: "", status: NOTICE_SENT \| NOTICE_SKIPPED, selected_plan_id: null}` |
| POST | `/internal/agent-runs` | Direct trigger: a full trigger payload, or `{trigger_type, ref_id}` to resolve; used by the Lab, the opt-in horizon check and operators |
| POST | `/internal/compile` | The Objective Compiler run behind `POST /v1/goals/compile`; recorded as a `goal_activated` run with `trigger_ref = "compile:{store_id}"` and never listed as a decision (§18.5) |
| POST | `/internal/merchant-instructions/{id}/compile` · `/dispatch` | The two Cloud Tasks hops of the intervention chain (§34); lease-guarded |
| POST | `/internal/verifications/{verification_id}/run` | The deferred verification callback (§9.5); per-attempt idempotent, lease-guarded, starts a new trace (§19.6); the evaluated verification is re-filed under this run's `workflow_run_id` (§18.5) |

### Health

`GET /healthz` on all three services (the signal worker also accepts POST); commerce-api's response includes `mode`. Health routes are unauthenticated.

### Internal authentication

The decision is defined once — `margvia_platform.security.internal_request_allowed` — and each service wraps it in its own enforcement (commerce-api: router dependency, 401; signal-worker: inline check, 401; agent-runtime: `/internal` path middleware, 401):

- A request whose `X-Margvia-Internal` header equals the configured `MARGVIA_INTERNAL_TOKEN` is allowed, in both modes. Locally the default token is `local-dev-token`; on GCP the token lives in Secret Manager.
- In `gcp` mode a request whose `Authorization` header starts with `Bearer ` is *also* allowed, because Pub/Sub push and Cloud Tasks cannot attach custom headers: their OIDC identity is expected to have been validated upstream by Cloud Run ingress + IAM. The application does not verify the bearer token itself. An eleven-row truth table test pins the predicate.

Outbound identity: in `gcp` mode commerce-api mints a Google ID token per target audience (cached, refreshed with 300 s slack) for its calls to the agent runtime — failure surfaces as 503 `AGENT_RUNTIME_AUTH_UNAVAILABLE` on `/v1/goals/compile`; the agent runtime's calls to commerce-api send the shared internal token plus `traceparent`.

The bearer branch is only sound on IAM-gated services. The signal worker and the agent runtime have no public invoker binding, so an unauthenticated bearer never reaches them. commerce-api, however, is deployed with public ingress (the storefront and Console call it directly), so on GCP Cloud Run validates nothing for it.

> **Pending (v4):** before the GCP day, commerce-api's `/internal/*` surface must stop honouring the unverified bearer branch — either the predicate becomes per-service (exact token only on publicly invokable services) or commerce-api is split/IAM-gated; as deployed today, `MARGVIA_MODE=gcp` would let an unauthenticated caller reach `POST /internal/actions/{tool_name}` and its siblings on the public URL. Additionally, the public write routes (`/v1/orders`, ingestion, scenario and sandbox controls, goal lifecycle) must require an operator token on the deployed demo, since the submission environment is world-reachable during the judging window. Both requirements are restated as security NFRs in §26.

CORS: commerce-api allows the origins in `MARGVIA_CORS_ORIGINS` (default `http://localhost:3000`; the deployed web URL on GCP).

## 22. Merchant Console requirements

The Console is where the person who owns the shop meets Margvia. Its job is to answer three questions —
what happened to the store, what Margvia did about it, and what still needs the owner — and to answer them
without asking to be believed: every figure on it is a value the system computed and persisted, and the
evidence behind any of them is one interaction away (§22.4). It is the principal's oversight surface (§2):
where the merchant sets the goal, reads what Margvia perceived, what it decided, what it changed and what
the change yielded, and where the merchant can steer, amend, roll back or stop (§34). It is a merchant
operating surface, not an internal pipeline viewer. Every default view answers the business questions in
this order:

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
| `/console/incidents` and `/console/incidents/{id}` | Legacy routes; temporary redirect (307) to Decisions |
| `/lab` and `/lab/runs/{id}` | Scenario Lab (§23) |

### 22.1 Goal page

The Goal page is where the owner states the outcome they want and reads back the contract Margvia will
operate under. Nothing on it happens implicitly: the goal is compiled, reviewed and only then activated by
an explicit confirmation, and this is also where the owner pauses, resumes or ends it. It is the goal's own
record as well — the closing account of the week and every morning brief Margvia wrote along the way.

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
- `What Margvia may change` using merchant verbs rather than tool identifiers — the catalog's 14 entries
  (the 13 grantable tools plus the system-only rollback, §17) each have a fixed merchant verb; the review
  lists the goal's own allowed actions.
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
- Below the goal card, a **Morning briefs** section — the audit trail of the daily review (§9.3.1). It lists
  every `daily_briefs` document of the goal, newest business date first (`GET /v1/goals/{id}/briefs`,
  polled every 5 seconds through `useMorningBriefs`), one card per brief: `Day N · YYYY-MM-DD` (or
  `Daily review · YYYY-MM-DD` when the brief carries no day index), "Written <business instant>" from
  `generated_business_at`, the headline and its paragraphs. A failed brief (`FAILED_SCHEMA` or `FAILED`, §9.3.1) has no
  prose and reads "Margvia could not write this brief (<status>); the day's decisions were unaffected."
  — a failed brief is reported, never omitted. Before the first review the section reads "No morning brief
  yet — Margvia writes one at the end of each daily review."; a read failure reads "Could not load the
  morning briefs. Margvia will keep trying…". The Overview shows one brief for one morning (§22.2); this
  section is where the merchant reads all of them, which is what makes the daily review auditable rather
  than a line that scrolls away.

The API sequence remains compile → guided clarification → create draft → explicit activation. Presentation
changes must never bypass validation or activate implicitly.

`GET /v1/goals/current` returns the active goal, else the newest paused goal; after `End goal` the card
disappears and the intake composer returns. The summary strip is the surface that closes the story of a
finished week.

> **Pending (v4):** the Morning briefs card must keep the writing run's identifier behind `Technical
> details` like every other identifier in the default merchant layer (§22), and `merchant-copy.test.tsx`
> must render the Goal page with an active goal and at least one brief so that rule is enforced there;
> today each card ends with the brief's `workflow_run_id` in monospace, and the test renders the Goal page
> with no current goal, so neither the goal card nor the briefs are checked.

> **Pending (v4):** once §9.7's `completed` write exists, the Goal page presents the completed goal with its
> summary for the merchant to read, instead of returning directly to the intake — today terminal goals are
> never displayed.

### 22.2 Overview

The Overview is the tab the Console opens on (`/console`) and the owner's first read of the day: how the
goal is doing, how the store is trading today, what might run out, what Margvia has changed, and what is
still waiting on the owner. It answers the questions above in that order, top to bottom, so an owner who
reads only this page still knows where the week stands.

The page renders, in order:

0. The **business-clock strip** (§23 "The business clock") whenever business time diverges from real time —
   the strip is hidden in `real` mode. It shows the business instant, `Day N of M` (or "— simulated week
   complete." / "— the week is over, time keeps running."), the speed as `N× real time`, and carries the
   run controls `Pause`, `Resume`, `Continue the week` and `End simulation` so the merchant can steer the
   simulation without leaving the Console. `End simulation` opens an alert dialog — "This ends the
   simulation: business data returns to today and everything the simulation produced is erased — including
   your active goal." → `Yes, end simulation` — and performs the §23 reset. A fresh `ready` run reads 08:00 on
   the strip — the opening of day 0 and the instant the activated goal starts from — rather than the wall-clock
   time of the reset (§23 "The business clock").
1. The **morning brief**, while its visibility window is open (§9.3.1 — it opens at 08:00 business time of
   the brief's business date, or at the brief's own write instant when 08:00 has passed, and lasts the
   longer of 30 business minutes and 90 real seconds; the day boundary is §23's): `Morning brief · Day N`
   (or `Morning brief` when the brief carries no day index), the headline, the paragraphs and the
   active-goal link, read from `GET /v1/dashboard.morning_brief` — `{brief_id, day_index, business_date,
   headline, paragraphs, visible_until}`, `null` outside the window; a failed brief (`FAILED_SCHEMA` or
   `FAILED` — no headline) is never shown here. When today's brief exists but its window has closed, a
   "Read today's morning brief" link to the Goal page stands under the contract instead (`todays_brief_id`,
   judged on the business day containing the clock, so the link lives exactly as long as the day the brief
   belongs to).
2. The **goal contract** — the merchant's goal read back as the four clauses it is made of, so the Overview
   opens on the promise rather than on a metric strip. Its header carries `This week, day N of M` (from
   `business_clock.day` / `total_days`; `This week` when the clock serves neither) and one health badge —
   "On track", "Needs attention" (`goal_health` is `at_risk`) or "Week complete" (business time is
   completed or extended and past the horizon's end) — and its heading is the merchant's own goal sentence
   (`goal.source_text`). Under it stand four clauses, each a label, a value, a bar and a hint:
   - **Revenue** — realized revenue so far (`revenue_realized`), a bar filled to `revenue_realized /
     current_forecast` with a tick at `baseline_forecast / current_forecast`, and "On pace for $X ·
     baseline $Y". The baseline is the no-action projection frozen on the goal document when
     `goal.activated` was ingested (§9.2) and never overwritten, so the tick is a
     projection-versus-frozen-projection mark, not a causal claim: part of the movement may not have been
     caused by the agent, and Margvia does not present the distance from the tick as attributed revenue
     (§6). What each executed change did is measured per action by its verification (§9.5).
   - **Gross margin ≥ F** — the label states the goal's own floor, `hard_constraints.minimum_gross_margin_pct`
     read from `GET /v1/goals/current`. The value is the projected margin, falling back to the current one,
     and "—" when the API serves neither; it turns alert-red below the floor, the bar's tick is the floor,
     and the hint reads "P% currently" or "Current margin is not available".
   - **Marketing ≤ C** — the label states `hard_constraints.maximum_marketing_spend`. The value is the
     spend charged to the goal since activation (§11 "Goal marketing spend and the ledger") — never the
     store's lifetime campaign spend — alert-red above the cap, with the served `remaining_budget` as "$R
     left". This clause is the Console's budget figure and the entrance to its audit: it is the button
     ("Where the budget went →", `aria-expanded`, `aria-controls="marketing-ledger"`) that opens the
     **marketing ledger panel** below, described further down.
   - **Stockouts: none** — the goal's availability clause, labelled with the constraint itself. The value
     reads "N of M products at risk of stockout" (`stockout_risk.at_risk_count` of
     `stockout_risk.tracked_count`), "0 of M" when none is at risk, and a plain "0" when the snapshot
     tracks no stock at all. A strip beneath it draws one segment per tracked product with the at-risk ones
     red, capped at 40 segments — past the cap the red share stays proportional instead of the strip
     growing. The hint names at most two at-risk products, soonest to run out first, then "and N more",
     then "· N restocks requested" when a decision has already ordered for them, and links to the Stock
     panel's `#stock` anchor.
   With no active goal — or before `GET /v1/goals/current` has answered with the compiled floor and cap —
   this slot holds the **operating brief** instead: the dynamic operating sentence returned by
   `GET /v1/operating-summary`, beneath it the **changes sentence** — "Since activation Margvia made N
   changes; latest: …" (`changes_sentence`, absent until the first executed change; one executed decision
   is one change, by the rule of §24.10, so this sentence and the morning brief can never report two
   different numbers) — and the active goal link. With a goal active the same question is answered in full
   by `How Margvia got here` below, change by change. When the Scenario Lab is generating activity with no
   active goal, an alert follows the slot: "The Scenario Lab is generating business activity, but Margvia
   cannot make changes until you activate a goal."
3. **Today**, **Stock** and **Needs you** — three panels in one row directly under the contract, present
   while a goal is active. Together they answer the three questions the contract raises: how the day is
   going, what may run out, and what only the owner can do.
   - **Today** is the trading day so far, served whole by `GET /v1/dashboard/today` (§21): orders, units
     and revenue of the business day, a seven-day bar strip from `GET /v1/dashboard/sales?days=7` with
     today's bar in green, and a footer comparing the day with the same weekday a week earlier over the
     same elapsed window — "vs last Saturday" and the signed order and revenue deltas, red when either is
     negative. The window is cut where the run cuts the day (§23), so an order at 01:30 belongs to the
     trading day that opened at 08:00 — the day the merchant is living. Without a pulse the panel reads
     "Today's orders are not available yet."; without a comparable day, "No week-ago comparison yet."
   - **Stock** lists up to three products closest to running out, soonest first, each as "N left · ~D days"
     from `stockout_risk.skus`, with "restock requested" under the name of any SKU a decision has already
     ordered for. Its header badge reads "N products at risk" or "All products covered", its footer "N more
     at risk · M cover the week" and a link to the storefront ("All M products"). The section carries the
     `#stock` anchor the contract's stockout clause links to.
   - **Needs you** is the hand-off list — the work only the owner can close, never something Margvia could
     have done itself. Each supplier order Margvia requested becomes "Place the supplier order: N units of
     <product>" with its lead time and expected date (`actions[].merchant_follow_up`, §21), and each story
     in the needs-review bucket becomes its headline over its `business_impact`. Newest first, two cards at
     a time, the rest counted with a link to Decisions; with nothing pending it reads "Nothing waits on
     you."
4. `How Margvia got here` — the record of every change the agent has made, newest first, present while a
   goal is active. One row per **executed** action: **When** (the action's business-time stamp, falling
   back to the decision's `opened_at`), **Change** (`actions[].what_changed`, linked to its decision),
   **Why** (the decision's persisted `business_impact`, the same "Why it matters" the decision page shows)
   and **Result** (the merchant status chip, or a "Your call · place the order" badge when the action left
   the owner a follow-up, plus the decision's `outcome` sentence on its first row). An action counts as a
   change when the Tool Gateway recorded `SUCCESS` or `SKIPPED_IDEMPOTENT` — the store is in the decided
   state either way (§17.4); `FAILED`, `ROLLED_BACK` and never-executed rows are not changes. A decision
   that executed nothing still gets one row when it is strategic (§18.5) or already settled, because it
   still explains itself; an in-flight incident with no action yet belongs to `What Margvia is handling`
   below, not to the history. Six rows are shown, then "N earlier changes · All decisions". Under the
   table, the count of what Margvia looked at and left alone — "N other store changes were evaluated and
   left alone." — read from `GET /v1/goals/{id}/summary.counts.detector_runs.suppressed`, the goal's
   suppressed `DetectorRun`s (§13.3): the merchant is shown the restraint, not only the acts. With nothing
   executed the panel reads "Margvia has not changed anything yet."
5. `What Margvia is handling` and `Watching`, side by side — what the agent is working on next to what it
   deliberately is not. `What Margvia is handling` lists up to three in-flight **situations**, each linked
   to its Decisions story:
   the headline and, beneath it, the decision's persisted `business_impact` sentence rendered verbatim (the
   same "Why it matters" the decision page shows — "Stockout risk is 89%, putting an estimated $378.45 in
   revenue at risk."; nothing extra when a decision carries none), then "This is the only active situation."
   or "N active situations, ordered by business priority."; and a separate `Waiting on your review` block —
   status chip, headline and the same impact line — for stories in the needs-review bucket (§22.3).
   Only incident decisions are situations: a strategic decision (§18.5) is Margvia acting on the goal
   itself and is never listed in either block, however far its change has got — its executed change reaches
   the merchant through `How Margvia got here`, and through the changes sentence in the no-goal fallback.
   With nothing in either block the panel reads "No business situation currently requires action."
   `Watching` beside it is inaction shown as explainable control (§7, principle 5; §13.3): the detector evaluations of the
   last 24 hours of **business** time (`business_clock.now`, else the dashboard's `as_of`) that Margvia
   suppressed, read from `GET /v1/detector-runs` and deduplicated on detector, entity and reason code with
   the newest kept, newest first — four rows, then "N more evaluated". Each row carries the detector's
   merchant label ("Inventory risk", "Conversion drop", "Margin floor", "Campaign performance", "Bundle
   opportunity", "Overstock", "Checkout friction", "Daily goal review"), the business-time stamp and the
   run's **persisted** `reason_code` in the same merchant wording the Lab uses — "Within normal range",
   "Too small to matter yet", "A recent change is still settling", "Already being handled", "No permitted
   action would help", "Does not affect the current goal", "No worse than already known", "Crossed its
   alert line" — an unknown code humanised from the code itself, never invented. A `DetectorRun` persists
   no entity, so the subject names the detector and not a product: the panel says exactly what is stored.
   Its footer states the rule the panel exists for — "Every evaluation is recorded, even when nothing
   changes." — beside a link to the Scenario Lab, and it reads "Nothing evaluated in the last 24 h." when
   the window is empty.
6. `Goal health`, availability and next review — one badge saying whether the week is still on its
   promise, and one line saying when Margvia last checked. `goal_health` has exactly three values: `no_goal`,
   `on_track` and `at_risk`; the health is `at_risk` whenever any needs-review story exists or any story
   reads `Adjusting strategy` or `Change reversed`. The badge reads "Week complete" once the business clock
   is completed or extended and past the horizon's end. Goal health also carries the **last review** line —
   "Last review <business instant> — <outcome>." — read from `GET /v1/dashboard.last_daily_review`: the
   newest `daily_review_gate` detector run of the store, queried by detector name (§9.3), as
   `{evaluated_at, decision, reason_code, gate: {realized_revenue, target_pace, underperforming,
   remaining_budget, reason, opportunities_count}, decision_id}`. The line is never derived from the
   detector-run list: its 500-row window drops the gate rows about three business days into a run. The
   outcome wording table is shared with the Lab and has five outcomes: `TRIGGERED` → "Margvia took a closer
   look", linked to `/console/decisions/{decision_id}` — the daily-review decision the gate triggered
   (§18.5); `SUPPRESSED` → "on track, no changes needed", or, by the gate's persisted `reason`, "skipped
   because no goal was active" (`no active goal`) and "the goal week was already complete" (`goal horizon
   ended`) — the `reason` key exists so the two suppressions are never flattened into "on track"; a
   suppressed review carries no link (its `NO_ACTION` run is nonetheless a listed decision, §18.5); no gate run yet → "Margvia is checking in" (the Lab's wording — on the
   Console the line is simply absent before the first review).
7. Sales by category: periods 7 days, 30 days, or a custom range of at most 366 days, served by
   `GET /v1/dashboard/sales` — one bucket per business day (§23 "The business clock": 08:00 → 08:00 during
   a run, the UTC calendar day without one) in integer cents, cancelled orders excluded, the default ranges
   ending on the business day that contains the business snapshot's `as_of`, categories in the preferred
   order hair, skin, body (route contract in §21).

`GET /v1/dashboard` carries a `business_clock` object — the virtual clock of §23 — and `next_daily_review`
is computed on business time; with no scenario run, business time equals real time. The payload also carries
`model_call_count`, `estimated_model_cost_usd` and `state_version`, which the page does **not** render:
model calls, estimated model cost, state version, incident IDs and signal names are not dashboard content.
Dashboard hooks poll at a 2-second live-refresh interval; the goal summary behind the evaluated-and-left-alone
count is the one exception, polling at 5 seconds while the goal is `partial` and stopping once the horizon has
closed and the document is final (§9.6).

**Every level on the page is a served field.** The Overview reads eight endpoints and computes no business
quantity of its own: `GET /v1/dashboard` (revenue realized and forecast, the frozen baseline, current and
projected margin, goal-scoped marketing spend and remaining budget, `stockout_risk`, the business clock,
`last_daily_review`, `morning_brief` / `todays_brief_id`, `outbound_notifications`), `GET
/v1/goals/current` (the margin floor and marketing cap the clause labels state), `GET /v1/dashboard/today`
(the day's orders, units, revenue and the week-ago window), `GET /v1/dashboard/sales?days=7` (the seven-day
strip), `GET /v1/decisions` (the situation lists, the change rows with their `what_changed`,
`business_impact` and `outcome`, and every `merchant_follow_up`), `GET /v1/goals/{id}/summary` (the
suppressed detector-run count), `GET /v1/detector-runs` (the `Watching` rows) and `GET /v1/storefront`
(product names for SKUs). What the browser derives is presentation only and always from two served
integers: bar fills and segment counts as ratios, `Today`'s two week-over-week deltas, and `Stock`'s
"M cover the week" as `tracked_count − at_risk_count`. No money is recomputed, no forecast is re-run and no
sentence is composed client-side.

> **Pending (v4):** a suppressed evaluation on the Overview must name the entity it was about, which requires
> the `DetectorRun` document to persist `entity_ids` (`margvia_detectors.materiality.build_run`). Today the run
> records the detector, the decision and the reason code but no entity, so `Watching` names the detector alone
> ("Inventory risk") where the merchant would read the product — the panel is truthful, but coarser than the
> Scenario Lab's own view of the same evaluation.

**The marketing ledger panel** is the audit behind the contract's marketing clause: the clause shows one number, the panel
says which campaign spent it and which decision put it there. It reads `GET /v1/goals/{id}/marketing-ledger`
(§11, §21) only while open, and renders "Where the budget went" with "$spent of $cap" (or "of no cap") in
its header, then one line per campaign that spent since activation: the campaign name, an origin badge —
"Running when the goal started" (`inherited`) or "Created by Margvia" (`created_by_margvia`) — the campaign
document's own status, the spend since activation, and the decision text: "Kept running by Margvia at
activation" (`kept_at_activation`), "Paused by Margvia" (`paused`) or "Created by Margvia" (`created`).
Every decision that has a page links to it: `/console/decisions/{incident_id}` when the decision came out of
a detected situation, otherwise `/console/decisions/{workflow_run_id}` — the goal-activation or daily-review
run is itself a decision (§18.5) — so "Kept running by Margvia at activation" is checkable rather than a
claim. A line whose spend no decision explains reads "Charged to this goal; no Margvia decision recorded.":
every rendered line spent after activation, and the reachable case is a goal whose activation run ended
`NO_ACTION` (the ledger names a keep decision only for a `SUCCESS` activation run), so any wording about
spend "before the goal started" would be false on the one surface whose job is attributing every charged
dollar — which is why the null case is worded exactly once, in `marketingDecisionLabel`, with a regression
test that neither "before the goal started" nor "no decision needed" can render. With nothing charged the
panel reads "No marketing spend since the goal started."; campaigns that spent nothing are summarised
beneath the lines ("N campaigns spent nothing since the goal started and are not charged to this budget.");
a goal activated before the per-campaign baseline existed (`baseline_missing`) carries the note "This goal
was activated before Margvia started scoping marketing spend, so these figures are the store's lifetime
campaign spend."

**Delivery bubbles.** Every outbound notice (§34.8) produces a temporary receipt on the Overview.
`GET /v1/dashboard.outbound_notifications` projects the persisted delivery outcomes — each
`incidents.notifications[]` entry and each intervention request's `channel_delivery` — as
`{delivery_id, incident_id, kind, channel, status, sent_at}` with `channel ∈ {telegram, console}` and
`status ∈ {SENT, FAILED, AVAILABLE_IN_THREAD}` (a legacy failure row that recorded the adapter class name
as its channel reads as `telegram`), newest first, at most 20 rows. The page queues only outcomes that arrive
after its first fresh snapshot — a page load never replays history — and shows each for five seconds, in
`sent_at` order, as a fixed `role="status"` aside at the top right with a timer bar, a "View decision →"
link to `/console/decisions/{incident_id}` and a dismiss control ("Dismiss Telegram notification"). There is
no replay control and no resend: the bubble is a receipt of what §34.8 persisted and never triggers a send.
The copy is truthful per channel outcome — Telegram `SENT`: "Telegram · Sent" / "Message sent to Telegram
about <headline>."; Telegram `FAILED`: "Telegram · Failed" / "Telegram could not send the message about
<headline>."; a Console delivery (`AVAILABLE_IN_THREAD`, Telegram not connected): "Telegram · Not
connected" / "Telegram is not connected. Margvia kept the message about <headline> in the decision thread."
The headline is the incident's story headline from the decisions list ("this decision" when the incident is
not in it). Reduced motion disables the slide-in and the timer bar (§22.7); the five-second dismissal is a
timer, not motion.

The read model has stated limits, each of which holds today:

- **Two clocks in one order.** An incident notice's `at` is business time (§23) while an intervention
  request's `created_at` is the real clock; the read sorts both by `sent_at` and keeps the newest 20, so
  during a Scenario Lab run — where business time runs days ahead of real time — a `POLICY_BLOCKED` receipt
  can sort below twenty business-time notices, fall outside the read and never show.
- **Every request is `POLICY_BLOCKED`.** The read projects each intervention request with `kind:
  POLICY_BLOCKED` whatever the request's `reason`; a `RECOVERABLE_FAILURE` request (§34.2) would carry the
  wrong kind. The bubble's copy names the channel outcome only, so nothing false reaches the merchant, but
  the payload does.
- **One key for two failures.** `delivery_id` is `{incident_id}:{kind}:{external_ref or sent_at}`; a
  `FAILED` or `AVAILABLE_IN_THREAD` delivery carries no `external_ref`, so two same-kind failures on one
  incident stamped with the same business instant — the clock is pinned at `next_virtual_at` while the
  engine processes an entry (§23) — collapse into one receipt.
- **The request read is store-wide.** It takes the 20 newest requests across the collection (a
  single-field index, no composite) and keeps this store's rows in memory; a deployment serving several
  stores could see another store's requests crowd its own out of the read.
- **Three kinds in the web type, four on the wire.** The web's `OutboundNotification.kind` admits
  `ACTION_EXECUTED`, `ROLLED_BACK` and `POLICY_BLOCKED`, while the read projects every persisted kind,
  `STOCK_EXHAUSTED` included (§34.8); a sold-out notice therefore surfaces as a bubble with the same
  channel-outcome copy about the inventory incident's headline — the copy never names the kind, so nothing
  false is shown, but the type does not describe the payload.

> **Pending (v4):** delivery receipts are ordered on one clock, so that a `POLICY_BLOCKED` receipt can never
> fall outside the bounded read during a Lab run; a receipt's `kind` is the request's `reason`; two
> deliveries are two receipts whatever their stamps; the request read filters by `store_id` in the query;
> and the web `OutboundNotification.kind` admits `STOCK_EXHAUSTED` with copy that names the sold-out product.
> Today the read sorts `sent_at` strings across both clocks, labels every request `POLICY_BLOCKED`, keys on
> `external_ref or sent_at`, filters the store in memory, and the web type lists three kinds.

The operating sentence is composed from the active goal and ranked current decisions; it must work for zero,
one or several situations. It must also be truthful about lifecycle: only situations still in flight count as
being handled; terminal situations are never presented as active work — needs-review situations are surfaced
as needing the merchant, and closed situations as done. Once business time passes the goal horizon's end, the
sentence switches to week-complete wording ("Your goal week is complete." plus what still needs the merchant,
what is still open, or "No business situation required action during the week."). Product and campaign names
keep their capitalization, and headlines joined into the sentence must stay grammatical. Only incident
decisions enter the sentence's buckets: a strategic decision whose verification is still pending is
"measuring", never an open situation the merchant is told is being handled (§18.5).

The server's story buckets (§22.3) are canonical for both the sentence and the dashboard blocks; the web's
mirrored sets must equal them exactly.

> **Pending (v4):** the web's needs-review set must include `Waiting on your review` exactly as the server's
> does (guarded like the other registries by `tests/test_registry_sync.py`); today the web omits it, so a
> story awaiting a goal-amendment confirmation reaches neither the `Waiting on your review` block nor the
> `Needs you` panel, while the server counts it as needing review — and in the no-goal fallback the operating
> sentence above them says so.

### 22.3 Decisions

`/console/decisions` is the canonical merchant workspace: where the owner asks "what did Margvia do, and
why?" and gets the whole answer for one situation — what happened, why it mattered, what was decided, what
changed and whether it worked — without leaving the page. Margvia handles several things at once, so the
left rail lists them side by side to be scanned and selected: one button per story with its status chip, the
kind chip of a strategic decision, the business-time stamp, headline and first supporting metric, under the
header "Autonomous activity · N active and recent" (N counts every decision the list serves, situations and
strategic decisions alike). The layout is three columns — rail, story, and a sticky goal-context panel ("Why this belongs here"
plus the supporting metrics).

**Two kinds of decision on one rail.** The inbox lists incident decisions — situations — and the strategic
decisions of §18.5 (`goal_activation`, `daily_review`) in one ranked list, each rendered by the same story
component. A strategic decision carries a **kind chip** — "Goal activation", or "Daily review · Day N" naming
the goal day the review covered ("Daily review" when no day index is known), so seven reviews read as a
sequence instead of seven identical rows — from `DECISION_KIND_LABELS`, the web mirror of the server's
`DECISION_KINDS` registry, guarded by `tests/test_registry_sync.py`. An incident carries no chip: the inbox
is still a list of situations. A kind the web cannot label falls back to "Situation" (`decisionKindLabel`),
gets no chip and is counted with the situations on the Overview — which presents a strategic run as a
detected business situation, the lie the fan-out checklist for a new decision kind exists to prevent.

**The business-time stamp.** Every rail card and the story header say when the situation was opened, in the
business clock's own wording: `formatBusinessStamp` renders the persisted `Incident.opened_at` — stamped from
the raw event's `occurred_at`, virtual scenario time (§18.1, §23) — or, for a strategic decision, the run's
`business_started_at`, through `en-GB` with `timeZone: "UTC"` as `Thu 03 Sept · 23:26 UTC`; the card's
small-caps styling shows it as `THU 03 SEPT · 23:26 UTC`, and the story header prefixes it with "Opened".
The browser only formats: it never derives, shifts or converts the stamp to the viewer's local time, so
server and client agree and the stamp stays consistent with the clock strip while the Scenario Lab
compresses a week into minutes. An unparsable stamp renders nothing, never a guess.

**Status vocabulary.** The owner never reads an internal status: `EXECUTING` reads "Taking action",
`NO_ACTION` reads "Reviewed — no action worth taking", and the enum itself stays behind `Technical details`
(§22.4). Translating the incident lifecycle (§18) into plain language is a product decision, not a
presentation detail — this vocabulary becomes the words the owner uses to describe their own week — which is
why a missing or wrong entry is a lie told to the merchant, not a cosmetic gap. The canonical table has
**13 keys — the 12 incident statuses plus one synthetic key** — and is mirrored verbatim by the web (the
mirror is a registry guarded by `tests/test_registry_sync.py`):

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
- Strategic decisions borrow this vocabulary and add no label. A strategic decision has no incident status:
  its merchant status is derived from its verification (§18.5) and can only read "Reviewed — no action worth
  taking", "Measuring results", "Resolved", "Change reversed" or "Attempt failed — needs you" — measuring or
  settled wording, never "Adjusting strategy", because a run without an incident never replans; the
  registry-sync test holds every value the derivation can produce to that rule.
- The inbox orders stories by the rank column (most urgent first: reversals, then replans, then everything
  the merchant must unblock), ties broken on `opened_at`, earliest first — so within one rank a week of
  no-action daily reviews reads from Day 1 downwards.
- The three buckets drive the operating sentence, the dashboard blocks and goal health. A deliberate
  `NO_ACTION` closes with the others: the agent evaluated permitted options and judged none worth taking, so
  nothing is stuck and nothing is the merchant's to unblock — counting it as needing review would flip goal
  health to `at_risk` on a judgement call and re-file a healthy outcome under an alarm.

> **Pending (v4):** within one rank, settled decisions order most recent first, so the latest daily review
> heads the "Reviewed — no action worth taking" rows; today every rank breaks ties on `opened_at` ascending,
> so the week's first review heads the list and the newest sits at the bottom of its rank.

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
- The **restock hand-off** under a successful `request_restock` action — the one tool whose effect the
  merchant must finish outside Margvia (§17.1, §34.8): a "Your call" card reading "Restock requested — N
  units of <product>", "Margvia asked for N units, L-day lead time, expected <date>." and "Place the order
  with your supplier to make it real. Margvia is already counting these units in its forecast." It renders
  the action narrative's `merchant_follow_up` (`{kind: restock_confirmation, sku, product_name, units,
  lead_time_days, eta}`), projected only from the action's validated parameters and the inbound lot on its
  `after_state`. The ETA is persisted as a date, so it renders as a date (`Wed 02 Sept`) and never grows a
  clock time; a missing lead time or ETA leaves its fragment out ("Margvia asked for 120 units.") rather
  than guessing.
- Verification outcome or next measurement time: per-metric outcome sentences suffixed by the verdict; a
  `HARMFUL` verdict appends the post-rollback experiment sentence (§9.5.1); otherwise the next check reads
  "Results will be evaluated <business due-at>." plus "Margvia shortened the check so the answer arrives
  before your goal's deadline…" whenever `window_shortened` is true (§9.5).

**A strategic decision's story** uses the same five parts, projected from the run (§18.5): the headline is
what the run changed, read off its executed steps ("Vitamin C Serum's discount changed from 0% to 8%", several
joined with "and"), or "Reviewed the store; no changes needed"; the category is "Strategy". "What happened"
and "Why it matters" come from the activation — "Your goal became active, so Margvia reviewed the whole
store before the week started." with "Margvia found nothing worth changing at activation." or the projected
incremental revenue of the change it made — or from the review's gate facts (§9.3): "Day N review compared
$X realized against a $Y pace." with "Revenue is $D behind the goal's pace.", the count of open
opportunities, "A previous plan still needed strategic revision." or "The goal was on pace and no constraint
was at risk.". When nothing executed the Decision block reads "Margvia decided no change was worth making."
above the alternatives the run turned down — a completed no-action review must not read as still evaluating.
"Did it work?" uses the strategic verdict wording: an `UNDERPERFORMING` read says "The result was below
target. The change was left in place and no further step is scheduled.", never that Margvia adjusted its
strategy. The supporting metrics are "Realized revenue" and "Target pace" (or "Expected incremental revenue"
when the run carried no gate); the goal-context panel reads "Margvia reviewed the whole store the moment your
goal became active." or "Margvia reviews the store against your goal once a business day.". A daily-review
decision opens with that day's morning brief (§22.4). No decision channel is mounted: there is no incident to
reply to.

Legacy `/console/incidents` routes redirect to Decisions. The incident remains the underlying audit identity
and is never duplicated as a second decision record. The inbox must include every unresolved situation before
filling its bounded recent-history capacity with resolved items: the snapshot loads every incident in the ten
unresolved statuses (every status except `RESOLVED` and `CLOSED_BY_MERCHANT` — a story the agent closed
without acting stays visible for a merchant who wants to disagree with it), then fills the remaining limit
(default 25, maximum 100) with the most recent others, and adds the most recent completed strategic runs
(`SUCCESS` or `NO_ACTION`; the Objective Compiler run is excluded, §18.5), newest first, up to the same
limit. The list payload omits `technical_evidence`; the detail includes it; the narrative snapshot is cached
in-process for 3 seconds, keyed on goal, incidents, strategic runs and limit. A direct decision URL fetches
that decision independently of the current inbox page (polled at 5 seconds) and shows a business-readable
unavailable state when it no longer exists ("This decision is no longer available. Choose another situation
from the inbox.").

> **Pending (v4):** `limit` bounds the page as one ranked list across kinds, with unresolved situations
> still exempt; today it is applied per kind — up to `limit` recent incidents and up to `limit` strategic
> runs — so a page can carry twice the requested number of settled rows.

#### 22.3.1 The decision channel

The decision channel is the owner's say in a situation Margvia is still working on: a place to answer the
agent's request for a decision or to redirect it, never a chatbot (§6). It is the merchant's bounded channel
into a running situation (§34) — bounded on purpose, because a channel that could argue the agent out of its
own rules would make every other guarantee on the Console conditional. The thread is mounted under the
selected story of an incident decision — "Decision channel · Your say in this decision" — with "Margvia is
waiting for you" beside the title while a request is open and one line of guidance: "Give one concrete
instruction. Margvia will interpret it, then the same goal rules, policy checks and safety review decide what
can run." A strategic decision mounts no thread — there is no incident to reply to.

- When an intervention request is open, a banner explains that "Margvia stopped before making a change." and
  states the reason in merchant words from the request's reason codes ("Review the evidence below, then tell
  Margvia how to proceed." when the request carries none).
- The instruction history renders each `MerchantInstruction` — the message text, then its status in merchant
  wording — with 14 status labels ("Message received", "Understanding your instruction", "Instruction
  checked", "Ready to continue", "Margvia is working on it", "Instruction applied", "Waiting for your
  confirmation", "Goal change declined", "One detail is needed", "Stopped by your goal rules", "Stopped by
  the safety review", "The situation changed before this could run", "The goal changed before this could
  run", "This instruction could not finish"; the three statuses without a fixed label — `QUEUE_FAILED`,
  `UNSUPPORTED`, `FAILED_SCHEMA` — render their token in plain words) and, where the instruction's
  validation errors or its result carry reason codes, one merchant sentence per code (6 fixed copies, e.g.
  `STALE_GOAL_VERSION` → "The goal changed. Review the latest version before continuing."; other codes in
  plain words).
- A textarea, "Tell Margvia what to do", submits `POST /v1/incidents/{id}/messages` with the message text,
  `expected_incident_version`, `expected_goal_version`, a client idempotency key and `channel: "console"` —
  the optimistic-concurrency and replay guards of §34, applied at the UI's own hop — plus the open request's
  `intervention_request_id` and, as `parent_instruction_id`, the latest instruction awaiting a reply
  (`NEEDS_CLARIFICATION` or a rejection), so a clarification threads onto what it answers. The composer is
  disabled while the thread's `can_submit` is false or an instruction is still being processed; the outcome
  reads "Instruction sent. Margvia is checking it now." or "The instruction was not sent. Refresh this
  decision and try again.", and the fixed reassurance under it is "Your instruction never bypasses the goal
  or policy gate."

Broad merchant guidance ("Baja los precios") compiles to a `REQUEST_REPLAN` on the current incident with
typed tool preferences, an exact instruction to `EXECUTE_ACTION`, and an exact instruction missing required
facts to `NEEDS_CLARIFICATION` — the compile rules live in §34.4 and the deterministic dispatch in §34.5; the
thread shows the receipt and the status ledger of every reading, and the replan the guidance caused runs on
the same incident. Once an operational instruction has an `operation_workflow_run_id`, the thread projects a
closed `decision_outcome` from persisted instruction, run and plan records — `ACTED | NO_ACTION |
BLOCKED_POLICY | BLOCKED_AUDIT | REJECTED_STATE | STALE | FAILED` — with the selected plan and tools where
they exist, reason codes where they exist, and no model-authored explanation. The UI renders that server-owned
business summary and a "View updated decision" link to the selected incident story's stable
`#decision-result` anchor. A selected plan id whose plan record is missing projects `FAILED`, never a fabricated
success. The stored instruction remains unchanged; this is a read-model projection.

> **Pending (v4):** the thread must still show, for `NEEDS_CLARIFICATION`, the missing facts in merchant language —
> the compilation's `missing_fields` (a closed list: `directive.parameters.sku`,
> `directive.parameters.units`, `directive.parameters.lead_time_days`, …, §34.4), asked as questions rather
> than the bare "One detail is needed". The applied-instruction outcome and link are resolved by the
> `decision_outcome` projection above.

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

The decision page has one more merchant-facing block before its proof layer: a daily-review decision opens
with the **morning brief** it wrote (§9.3.1), above the story — `Morning brief · Day N` (or `Morning brief`),
the business date, the headline and the paragraphs — served on the detail read only as
`GET /v1/decisions/{id}.morning_brief` (`{brief_id, business_date, day_index, headline, paragraphs,
generated_business_at, status}`; the inbox row shows a headline, not prose). A failed brief — `status`
`FAILED_SCHEMA` or `FAILED`, no headline (§9.3.1) — reads "Margvia could not write this brief (<status>); the day's
decision was unaffected." — reported as
failed, never omitted, because the decision page is an audit surface. A goal-activation decision and an
incident decision carry none. What Margvia *said* about the day sits above what it *did*.

One collapsed disclosure preserves the complete proof. This is the other half of the Console's bargain:
the story is kept free of machinery, and in exchange nothing is withheld — every claim the story makes can
be opened and checked against the record it was drawn from, one interaction away and never further. Its
sections, in render order (nine fixed plus one conditional):

1. **Evidence** — the incident, detector runs, signals and selected plans, rendered verbatim as persisted.
   On a strategic decision the incident is absent and the detector runs include the `daily_review_gate` row
   whose `gate` mapping holds the gate facts of §9.3 — `realized_revenue`, `target_pace`, `underperforming`,
   `remaining_budget`, `opportunities`, `revision_incident_ids`, the suppression `reason` — exactly as the
   signal worker persisted them; the story's supporting metrics ("Realized revenue", "Target pace") read the
   same row.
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
   (<error>)`, from the incident's notification records (§34). A decision notice keeps its kind token, since
   the trace already says what the decision was; the `STOCK_EXHAUSTED` notice (§34.8) is not a decision, so
   its row carries the merchant label "Owner told: product sold out" (`NOTIFICATION_KIND_LABELS`) — `Owner
   told: product sold out · telegram · SENT`.
8. **Model usage** — agent runs and model calls by stage and ADK invocation, with model, prompt-template
   version, latency, token usage and estimated cost per call, and cost per workflow run; on a daily-review
   decision this includes the `MorningBriefWriter` call, priced like every other (§15.3). Cost per incident is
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
two timelines (§23); a `notification_sent` entry of any kind other than `ACTION_EXECUTED` — `ROLLED_BACK`
and `STOCK_EXHAUSTED` alike — is re-ranked after `verification_result`, so the timeline never says the
merchant was told about a rollback before the verdict that triggered it existed; the six terminal statuses
(`RESOLVED`, `ROLLED_BACK`, `FAILED`, `POLICY_BLOCKED`, `NO_ACTION`, `CLOSED_BY_MERCHANT`) close the
timeline with a terminal-decision entry. A strategic decision's timeline uses the same order with nothing to
emit at `incident_opened` or `terminal_decision`, and closes on the verification result; what later runs did
to its decision — the verification the verifier evaluated in its own run, the rollback row filed under the
run that requested it — joins the trace by `plan_id`, the one link no later run rewrites (§18.5).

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

> **Pending (v4):** `POLICY_BLOCKED` notice deliveries — persisted on the intervention request's
> `channel_delivery` (§34) — must appear in "Merchant notified" and the timeline exactly like the other
> kinds; today only the notices appended to the incident's notification records (`ACTION_EXECUTED`,
> `ROLLED_BACK`, `STOCK_EXHAUSTED`) are visible there, while the Overview's delivery bubbles (§22.2) do read
> the request's delivery.

> **Pending (v4):** the Actions section links each executed action to its `/console/actions/{action_id}`
> ledger record (§22.6), putting the before/after diff and the manual rollback control one click from the
> decision; today it is linked only from the Lab run page's tool-calls panel, never from the decision itself.
> The marketing ledger panel's links (§22.2) lead
> to decisions, not to action records, and do not satisfy this item.

### 22.5 Storefront

The storefront is the shop as a customer sees it, and therefore the surface on which a decision stops being
a claim: when Margvia lowers a price or reorders the shelf, the owner follows the decision's proof link
(§22.3) and sees the change live on the page a shopper would load. It is an event source too, not only a
display — a purchase made on the product page is an ordinary order and traverses the same inventory and
detector path as any other (§23).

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
  full route contract lives in §21. Every purchase's `order.created` event carries
  `inventory_available_after` — the SKU's available stock once the order is committed — and a purchase that
  drains it to zero is the only source of the sold-out notice (§34.8): scenario and sandbox orders carry no
  such field and stay silent.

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
surface that is deliberately identifier-dense, because its job is proof, not narrative. It answers the two
questions a story cannot: exactly what this one call changed, field by field, and — while the change still
stands — how the owner undoes it by hand. It renders:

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

Motion earns its place only where movement tells the owner something a still screen cannot: that a price
just changed, that the shelf reordered itself, that a new evaluation arrived. It is purposeful, scoped and
always escapable; it may never hide, delay or alter a persisted value — the animated value on screen is the
value the API returned.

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

The Scenario Lab plays a shop's week — or one situation out of it — in minutes, so the agent's behaviour can
be watched end to end instead of described. Only time is compressed: raw events enter through the same
ingestion handlers the public routes use, the detectors, policy gate, tools and verifier are the production
ones, and every decision comes out of the same bounded agent run (§15). Nothing is a fixture, a recording or
a scripted outcome: what a scenario authors is commerce flow, and everything downstream of it — the
detection, the decision, the change, the verdict — actually happens, while the committed timeline still
injects the same events at the same business instants on every machine. That is what makes a Lab run
evidence rather than a demonstration.

The Lab exists for reproducibility, testing and the unedited demo. It is the digital environment's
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
`{scenario_id, title, description, goal_text, arrival_profiles?, timeline, time_scale, expected}`. Each timeline
entry is `{day?, at_offset_s?, arrival_profile?, kind, endpoint?, payload?, note?}` with exactly three kinds:

| `kind` | What playback does |
| --- | --- |
| `event` | Ingests the payload through the same `EventService` handler the public route uses, selected by `endpoint`: `/v1/orders`, `/v1/sessions`, `/v1/checkouts`, `/v1/inventory/adjustments`, `/v1/inventory/inbound`, `/v1/products/{id}/cost`, `/v1/campaigns/{id}/metrics` |
| `advance_day` | Emits one `goal.daily_review_due` root event through the same helper Cloud Scheduler's gated route uses (§9.3), stamped at the entry's instant and carrying `virtual_day` — the one-based day it reviews |
| `expect` | Appends a note to the run record; injects nothing |

`day` is the entry's authored business day (zero-based) and `at_offset_s` its offset inside that day, counted from
the day's **opening** — 08:00, where every run day starts ("The business clock") — so an entry's virtual instant is
`virtual_start + day × 86 400 s + at_offset_s`, and an arrival authored after midnight (an offset past 57 600 s)
stays inside its authored day. The engine stamps every generated event with server-owned `source_context` keys —
`{scenario: true, scenario_id, scenario_run_id, scenario_day}`, `scenario_day` being `day + 1` — over anything
the payload supplies (§12.4); the read models that bucket by day prefer that authored day.

**Arrival profiles.** Commerce flow is not authored instant by instant. `arrival_profiles` maps a profile id to
`{day, start_offset_s, end_offset_s, hourly_rates}`: a window authored as a time of day in seconds since midnight
(28 800–93 600 for the 08:00–02:00 trading window) with one rate per covered hour — the last hour may be partial
and a zero rate excludes an hour. An order, session or checkout entry opts in by naming a profile in
`arrival_profile`; the loader rejects an unknown profile id or a profile whose `day` differs from the entry's, and
the structure tests require every committed `/v1/orders`, `/v1/sessions` and `/v1/checkouts` entry to name one and
every other entry to name none. Inventory adjustments, inbound lots, cost changes, campaign syncs, `advance_day`
and `expect` entries are **fixed anchors**: they keep their explicit authored instants.

`scenarios/intraday.py` compiles the profiles into the committed files. Each profile is a conditional
non-homogeneous Poisson process: the authored entry count is split across the hourly buckets by a multinomial draw
over the normalised rates — the count and the payloads never change, only the instants — each arrival is sampled
uniformly inside its bucket, the sorted instants are assigned to the profile's entries in authored order, and every
compiled `at_offset_s` is the sampled time of day minus the 08:00 opening. The seed is the first 64 bits of
`SHA-256("{scenario_id}:{profile_id}:v1")` (`PROFILE_VERSION`), so the same file compiles to the same bytes on every
machine and an intentional change to the distribution is an explicit version bump. The compiler re-sorts the whole
timeline stably by absolute virtual offset, refuses a profile that starts before opening, and is idempotent: the
committed JSON *is* its output — `uv run python scenarios/intraday.py --check` reports drift without writing, and
`tests/test_scenarios.py` asserts `compile_definition(file) == file` for all eight scenarios.

The trading window is a property of the generator, not an opening-hours rule: it governs only pre-authored flow. A
storefront purchase, a sandbox injection or a direct commerce call submitted while the business clock reads 04:00 is
accepted, stamped 04:00, and traverses the same inventory and detector path as one at 14:00 ("The sandbox palette").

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

> **Pending (v4):** the run page's `Reset scenario data` control (inside its Technical details) carries the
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

- no run → real time;
- `ready` → frozen at `virtual_start` (the week has not begun) or, while a merchant steps through manually,
  at the last processed entry's instant (`virtual_now`): a manual step advances the persisted clock **before**
  its raw event enters the ordinary ingestion path, so detectors, tools and live reads observe the event's own
  business time rather than the previous entry's;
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
in extended), `total_days` (the run's `advance_day` count, `null` without a run — the M in the Console's
"Day N of M", §22.2), `speed`, `scenario_id`, `scenario_run_id` and `virtual_start`. Clients tick locally (the strip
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

**The business day.** A trading day belongs to the merchant, not to the calendar: a shop still selling at
01:00 is in the day that opened yesterday morning, not in a new one, and every surface cuts it where its
owner would. The shop opens at **08:00 UTC** (`OPEN_HOUR` in `margvia_domain.business_clock`), and a
business day runs 08:00 → 08:00. `reset` anchors the run there — `virtual_start = business_day_open(clock.now())`,
08:00 of the reset's real day whatever the wall clock read, so a reset at 15:37 puts the scenario's first minute
at 08:00 on the Console, not at 23:37 — while the committed seed history is shifted to `utc_day_start` (00:00 of
that day) so its own hours survive the move and its last day ends the evening before day 0. Timeline offsets
count from that opening (`at_offset_s` 0 is 08:00), which is why a scenario day's 08:00–02:00 trading window lies
inside one business day and why the goal activated in `ready` starts exactly when day 0 opens. Three helpers
anchored on `virtual_start` answer "which day is this?" for every surface — `business_day_start` (the instant
the containing day opened), `business_day_date` (its `YYYY-MM-DD`) and `business_day_index` (whole days elapsed
since the run started: the `virtual_day` a review reviews) — and `compute_business_clock`'s `day` is the
one-based "Day N of M" that starts at the same boundary. Without a run, and before one has started (`ready`),
the business day is the UTC calendar day: identity, so production is unchanged. The production review instant
is not yet on this boundary — the Scheduler default fires at 09:00 UTC and the Console projects UTC midnight;
§9.3 holds the pending requirement that makes it one value.

Every surface that buckets by day cuts on that boundary, never at UTC midnight: the Lab's day cards ("The live
run and the week grid"), the Console's daily sales (`build_daily_sales` labels each order by
`business_day_date` and opens each day by the inverse, `business_day_opening`, so an order at 01:00 counts on
the trading day it belongs to — §22.2), the morning brief's identity (its `business_date` is the business day
of the review trigger's `occurred_at`, §9.3.1), the dashboard's "today" (`todays_brief_id`) and the causal
feed's days ("The causal feed"). The snapshot's windows (§11) are rolling windows on `occurred_at`; its same-weekday
baseline buckets by UTC calendar date, not by the business day. The daily review fires at the next boundary — `virtual_start + N days`, 08:00,
the opening of the following day; `next_daily_review` computes the same instant — and that is when the morning
brief's window opens: at 08:00 business time of the brief's business date, or at `generated_business_at` when
the review fired later, for the longer of 30 business minutes and 90 real seconds at the clock's speed, a
window that may outlive the UTC calendar date it opened on (§9.3.1 holds the brief's contract). A fresh
`ready` run therefore reads 08:00 on the clock strip rather than the wall-clock time of the reset: that is the
opening of day 0, and the instant the activated goal's horizon starts from.

**What runs on which clock.** Every business-facing `occurred_at` — tool effects, commerce events, goal
lifecycle events, replan triggers, storefront purchases — and the compiled goal horizon are stamped on
business time, and merchant-facing artifacts carry `business_*` display stamps that every projection prefers
(§22.4, §24). Deterministic agent mathematics — `LoadContext` reads and the verifier's metric reads — stays
on the real clock (`clock.now()`), because the interpolated virtual clock varies with scheduling jitter ×
time scale, and outcomes must never depend on machine load (§12.3). Reset — ending the simulation — returns
every surface to real time and erases the simulation data, the active goal included.

### The live run and the week grid

The run page is the week under observation: the same stories the Console tells, arranged so a viewer can
watch them arrive rather than read them afterwards. It renders, in order:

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
   inventory, inbound, cost and campaign lines. The aggregate reads every run-activity event the Lab event
   read returns for the run's business-time interval (`GET /v1/scenarios/runs/{run_id}/events`, "The
   sandbox palette") plus the events its incident traces surface — never only the run's own
   `injected_events` — so a purchase committed outside playback, from the storefront, the sandbox, a direct
   commerce call or a connected store's webhook, appears beside the generated flow at its persisted
   business time: a purchase at 09:09 on Day 2 renders under Day 2 at 09:09. Each fact sits on the day
   card of its authored `scenario_day` when it is generated scenario flow, else on the business day of its
   own timestamp, cut at the run's 08:00 boundary ("The business clock") — live activity is attributed by
   when it happened and never re-labelled into a profile. The merchant never reads an event name.
6. The **final goal report** when the week completes: the operating-summary sentence and the §9.6 goal
   summary strip, as the goal's closing account.
7. Run controls.
8. The sandbox palette.
9. The operations journal (the causal feed).
10. One collapsed technical disclosure containing all original proof panels.

> **Pending (v4):** the final goal report persists once the run has completed, including in the `extended`
> state; today it renders only while the run is exactly `completed`, so continuing the week hides the
> report.

The integrated week groups activity and decision stories under Day 1 through Day 7: seven fixed-height day
cards side by side, each scrolling internally, every fact stamped with its business time — bounded and
scannable, never an infinite scroll. Each story sits in the day it opened (its `opened_at` against
`virtual_start`, on the same 08:00 boundary); its adjustments and reversals appear inside the story's own
narrative and in the journal's cycles, not as separate day items. A day with nothing material says so: "No
material business change was recorded this day."

Each day card also carries a distinct `Daily review` fact, rendered "Daily review — <outcome>.": the
business-time instant at which `goal.daily_review_due` closed that day, pinned to the day named by the event's
`virtual_day` — the review fires at the following day's opening, 08:00, so its timestamp alone would land it
one card late — and the gate's outcome in merchant wording, paired client-side with the persisted
`daily_review_gate` detector runs and worded by the same five-outcome table as the Console's daily pulse
(§22.2).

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
tests cover the five per-recipe detector trips, the 409 guard, the source marker and business-time stamping,
the catalog's reporting of the live run and the active goal, and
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

`GET /v1/scenarios/runs/{run_id}/events` is the playback log: the run's own injected events (its timeline
events and its `goal.daily_review_due` reviews) plus every event of a run-activity type — `order.created`,
`order.cancelled`, `session.completed`, `checkout.started`, `checkout.completed`, `checkout.abandoned`,
`inventory.adjusted`, `inventory.inbound_confirmed`, `product.cost_changed`, `campaign.metrics_updated`,
`goal.daily_review_due` — whose business `occurred_at` falls between `virtual_start` and the current business
instant, regardless of whether it came from the sandbox, the product-detail storefront or a direct commerce
API call. The projection is store-scoped (one equality query, no composite index), time-bounded, deduplicated
by `event_id` and sorted by `occurred_at`; seed history predates `virtual_start` and cannot leak into it.
Source identity is preserved — storefront purchases keep `source = "storefront"` and are never labelled as
merchant sandbox injection. A live purchase at 04:00 therefore remains visible at 04:00 and traverses the same
inventory and detector path as one at 14:00.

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
- A cycle's day is its trigger event's authored `scenario_day` when the event is generated scenario flow,
  else its business `occurred_at` bucketed against `virtual_start` on the 08:00 boundary ("The business
  clock") — one-based and unclamped above `total_days`, so an extended week keeps counting; a run without a
  `virtual_start` puts everything on day 1.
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
- Each day carries its `daily_review_gate` outcome pinned to the day it reviewed — the event's
  `payload.virtual_day`, because the review fires at the following day's opening, 08:00, and its timestamp
  alone would land it one day late — rendered "Daily review — <outcome>." with the shared wording table;
  gate rows are kept apart from ordinary cycles.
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

Seven scenarios, one per detector (§14) — the directory id need not equal the merchant title. Each names its
commerce flow through arrival profiles (entries per profile in brackets) and keeps its business anchors at
explicit authored instants ("Core rule and the scenario schema"):

| Scenario | Directory | Timeline entries | Arrival profiles | Fixed anchors |
| --- | --- | --- | --- | --- |
| Unexpected inventory reduction | `inventory_risk` | 10 | `d0-demand-spike` (6) | 1 inventory adjustment |
| Conversion drop | `conversion_drop` | 277 | `d0-low-intent` (124), `d0-recovery` (150) | — |
| Margin floor at risk | `margin_risk` | 45 | `d0-serum-loss` (6), `d0-cream-loss` (6), `d0-scrub-loss` (8), `d0-recovery` (18) | 3 cost changes, 1 campaign sync |
| Underperforming campaign | `campaign_failure` | 5 | — | 2 campaign syncs |
| Bundle opportunity | `bundle_opportunity` | 23 | `d0-copurchases` (20) | — |
| Overstock risk | `overstock` | 10 | `d0-background` (2), `d0-sell-through` (4) | 1 inventory adjustment |
| Checkout friction | `checkout_friction` | 103 | `d0-friction` (60), `d0-recovery` (39), `d0-late-checkout` (1) | — |

Each detector scenario spans one business day with one `advance_day` and two `expect` entries, and declares
`time_scale: 4000`. Its timeline opens at day 0's 08:00; the last authored instant of the day lies between
15:00 (`inventory_risk`) and 23:59 (`bundle_opportunity`), and the single `advance_day` — the review that
closes the day — sits at day 1, offset 0: the following 08:00. Every profile window lies inside the
08:00–02:00 trading window — the widest, `d0-copurchases`, covers 09:00–00:00 — and none of the seven
compiles an arrival past midnight, so the after-midnight tail of the trading window is exercised only by the
integrated week. At the declared pace with the fake backend, playback of one virtual day is ~22 seconds of
real time and each individual scenario completes in under 90 seconds — that is the pure-playback bound. Under
the shipped `MARGVIA_TIME_SCALE=300` with a real model, the same virtual day is 288 seconds of playback plus
model latency: the honest expectation is minutes, not seconds, and it is the price of demonstrating a real
model reacting on a live clock (§26).

> **Pending (v4):** the scenario card's duration label derives from the effective time scale and the
> configured backend; today it states a fixed "About one minute" for every detector scenario regardless of
> configuration.

The profiles carry each scenario's narrative phases and the anchors its arithmetic depends on: the
`inventory_risk` demand burst precedes the damaged-stock write-off at 15:00, the anchor whose note carries the
trigger arithmetic; `conversion_drop` and `checkout_friction` separate the triggering traffic from the evening
recovery traffic that lets the mitigation's verification window observe the metric back above its success
threshold; `margin_risk` runs three margin-destructive clearance waves after the fixed cost changes and a
healthy-margin recovery flow inside the six-hour verification window; `campaign_failure` needs no profile — a
healthy sync and a failing sync are both anchors; the `bundle_opportunity` co-purchases end at the trigger
boundary the `expect` note computes from ("at the final Poisson arrival"); and `overstock` separates
background orders from the afternoon sell-through that answers the bounded discount. The inventory and bundle
trigger arithmetic is recomputed by `tests/test_scenarios.py` against the committed seed.

### Integrated week scenario

A separate `weekly_autopilot` scenario — 333 timeline entries: 324 `event` (58 orders, 232 sessions, 29
checkouts, 4 campaign syncs, 1 inventory adjustment), 7 `advance_day`, 2 `expect`; 14 named arrival profiles
compile 319 of the events and the other 5 are fixed anchors; declared `time_scale: 20000` — must:

1. Activate the seven-day goal (through the normal `/v1/goals` endpoints before playback — the timeline
   itself is raw events only). `goal.activated` freezes both baselines on the goal — the no-action revenue
   projection and the per-campaign marketing spend ($45 and $30 on the two seeded campaigns already ended,
   $18 on the one still running) — so the marketing clause reads $0.00 at activation and the week charges
   the goal only for spend above those figures (§11 "Goal marketing spend and the ledger").
2. Generate an initial plan — the activation run, which also decides whether the inherited campaign stays
   (§9.2).
3. Run daily strategic reviews — seven `advance_day` boundaries at 08:00 (`day` 1 to 7, offset 0), each
   leaving its `daily_review_gate` record, publishing its trigger for either gate outcome and ending in that
   business date's morning brief (§9.3.1).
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

The week's narrative rides on its anchors and profiles. Day 1: a healthy campaign sync at 14:00. Day 2: the
`d2-demand-shock` burst, then the inventory shock (`inventory.adjusted`) at 15:06 — the `inventory_plan_at_risk`
incident and its mitigation. Day 3: the inherited campaign turns unprofitable at 09:21 (material change 2). A real
Action Planner sees only allowlisted segment ids and the current typed offer, must include pause-plus-replacement as
an alternative, and code selects among it, pause-only, an offer change and `NO_ACTION`. Two later order observers
buy the replacement campaign's target only if `create_campaign` actually succeeded, remains active and was not
rolled back; a final observer then syncs one
day of its budget plus the attributed revenue and conversions, so the marketing ledger shows the real decision. An
observer with no matching active, unreversed campaign action skips the raw event rather than inventing a promotion. Day 4: the
`d4-low-intent` burst — 110 sessions between 08:10 and 09:16, minutes after that morning's review — trips
`conversion_drop_detected`, and the still-bleeding campaign sync at 00:53 the following night, an
after-midnight anchor that stays on day 4, lands the first fix `UNDERPERFORMING` and forces the replan. Day 5:
`d5-harmful`, 60 more zero-converting sessions between 08:13 and 09:52, so the storefront change under verification reads
strictly below its baseline — the verdict is `HARMFUL`, the reorder (a daily review's, not an incident's) is
undone, and the post-rollback read attributes the harm to the environment. Day 6: under `d6-recovery` traffic
from 08:40, that day's review ships the same reorder again, exactly once, and it verifies `SUCCESS`; the
`d6-opportunity` co-purchases are material change 4, the bundle opportunity. Each day's material block opens
the trading day minutes after the 08:00 review that starts it, so a review always judges the previous day's
evidence and never the burst that follows it.

The scenario's committed `expected` block is the normative definition of done, asserted by the e2e battery:
`advance_days: 7`, `material_changes_min: 3`, `replans_min: 1`, `rollbacks_min: 1`, four expected signal
types (`inventory_plan_at_risk`, `campaign_underperforming`, `conversion_drop_detected`,
`bundle_opportunity_detected`), and `final = {minimum_gross_margin_pct: 0.3, maximum_marketing_spend: 300.0,
no_stockout: true, revenue_vs_baseline_min_pct: 0.05, manual_approvals: 0}` — the week ends inside every
contract boundary, above baseline, with zero approvals required. Beyond `expected`, the battery (203
collected cases over the eight scenarios) asserts the week's operating contracts directly: the activation run
and every daily review are readable decisions — `decision_id` is the run id, the kind `goal_activation` or
`daily_review`, each review carries its `day_index`, the status is never the incident vocabulary's "Watching",
and a decision that changed the store always carries its verification (§18.5); the goal-scoped marketing spend
stays at or under $300, equals the dashboard's figure and never exceeds the store's lifetime spend; the ledger's
baseline is frozen at activation and every charged dollar names a decision (§11); realised revenue over the goal
week — `business_day_open(anchor)` plus seven days — beats the frozen no-action baseline by 5%; the day-6 review
repeats the rolled-back reorder exactly once and it verifies `SUCCESS`; and every rollback is measured as a
natural experiment (§9.5.1).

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
| Business audit                  | Firestore (the 31 collections of §20), assembled by the incident trace service                | Causality, detector decisions, plans, policy verdicts, mutations, verifications, rollbacks, interventions, notices |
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

> **Pending (v4):** inbound W3C `traceparent` extraction on HTTP hops (agent runtime → Commerce API plan
> execution, Commerce API → agent runtime compile proxy) is not implemented; until it is, cross-service HTTP
> continuity is by IDs only and no document may claim that agent-run and tool-execution spans share a trace.

The business timeline joins traces using `goal_id`, `incident_id`, `correlation_id`, `root_trigger_id`,
`workflow_run_id` and causal references. Joins are ID-based; OpenTelemetry span links are not used.

### 24.4 Required audit artifacts

| Artifact                            | Required traceability content                                                                                                                                                                 |
| ----------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Event` (`RawEvent`)                | Direct cause (`causation_ref`), root trigger, correlation, producer `{service, version}`, `source`/`source_context`, entity IDs, state target, `schema_version`. The `trace_context` field is reserved and never populated today (§24.3). |
| `DetectorRun`                       | Input events, state version, observed value, threshold, materiality estimate, cooldown status, decision and deterministic reason code — persisted for every evaluation, suppressed ones included (§13.3). The `daily_review_gate` row additionally carries the gate facts a strategic decision's story and its brief are built from (§9.3, §18.5). |
| `Signal`                            | DetectorRun reference, evidence snapshot, goal relevance, affected goal, incident reference.                                                                                                    |
| `Incident`                          | Lifecycle with status history, priority, resource locks, all workflow-run references, `goal_version`, `replan_count`, human interventions, `notifications[]` — one entry per outbound decision-notice attempt, `{kind, channel, status, external_ref, at}` plus `error` on failure, `kind ∈ {ACTION_EXECUTED, ROLLED_BACK, STOCK_EXHAUSTED}`; the `STOCK_EXHAUSTED` entry is also the notice's own once-per-incident guard (§34.8). An intervention request records its delivery on its own document, not here. |
| `AgentRunSummary`                   | §24.6. For a `goal_activated` or `daily_review` run it is also the root document of a strategic decision (`decision_id = workflow_run_id`), whose later artifacts join by `plan_id` (§18.5, §24.9). |
| `ModelCallSummary`                  | §24.5.                                                                                                                                                                                          |
| `DailyBrief` (`daily_briefs`)       | Goal, business date and day index, the run and the exact model call that wrote it (`workflow_run_id`, `model_call_id`), the gate decision it was written under, headline, paragraphs, `mentions`, and `status` — a brief that failed its schema is persisted as such, never omitted (§15.5). |
| `Plan`                              | Alternatives, per-candidate simulations, policy results with the evaluated values, audit flags, ranking (`risk_adjusted_score`, `rank`), status ∈ {`SELECTED`, `REJECTED_POLICY`, `REJECTED_AUDIT`, `NOT_SELECTED`}, `selection_basis`, `goal_version`, trace reference. |
| `Action`                            | Tool, typed parameters, before/after state, generated events, rollback payload, actor, trace reference. In real-store mode the row additionally carries the store receipt — every operation issued and every external id touched — under `constraint_evaluation["shopify"]` (§18.3, §35.12); its absence on a successful action means no store write happened (§35.8). A rollback row carries the receipts of its store reversal under `after_state["shopify"]` (§35.14). |
| `VerificationRun`                   | Stable run/plan-derived id and named queue `task_id`; metric, captured baseline, observation, outcome, next decision, linked action, `simulation_seed`, requested vs `effective_window_seconds`, `window_shortened`, `business_due_at`, planned and evaluated `goal_version` (§9.5). |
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
  "prompt_template_version": "v9",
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

- `adk_session_id` uses `workflow_run_id` as the recorded stage-session correlation key. Workflow mode also
  creates separate outer sessions with the same textual id under distinct ADK application namespaces; it is not
  one physical ADK session (§15.6).
- In `workflow` mode, run-level `adk_invocation_id` is the outer bounded workflow invocation. Each
  `ModelCallSummary` remains the authority for that recorded stage call's own ADK invocation/event ids. In
  `legacy` fallback mode the run-level field can remain null because there is no outer ADK root.
- `context_projection` records what the model was shown versus what LoadContext received, with every dropped
  item and its reason (`unknown_key | non_numeric | not_token | placeholder`) and strings truncated to
  200 characters (§15.4). The Console renders it as "What the model was shown" (§22.4). It is recorded for
  signal-triggered runs and stays `null` on a strategic run, which has no signal.
- `tool_call_count` reconciles against the action ledger: an idempotent replay (`SKIPPED_IDEMPOTENT`) made no
  commerce mutation and does not count.
- On a daily review `agents_visited` ends with `MorningBriefWriter`, and the brief's call is counted in
  `model_call_count`, `token_totals` and `estimated_model_cost_usd` like any other; the brief itself is not a
  field of the summary but a `daily_briefs` document that points back to the run (`workflow_run_id`) and to
  the call that wrote it (`model_call_id`) (§15.5). A brief that failed appears in `errors` and
  `schema_repair_count` while `status` stays the decision's (§15.3).
- A `goal_activated` or `daily_review` run that ended `SUCCESS` or `NO_ACTION` is a strategic decision: this
  summary is the decision's root document and its `workflow_run_id` its `decision_id`; the goal-compilation
  turn (`trigger_ref` `compile:{store_id}`) is not (§18.5).
- A redelivered trigger whose run already reached a decision is answered with the persisted summary plus
  `duplicate: true`; no second run starts (§26, At-least-once delivery discipline).
- A retry of a still-undecided `RUNNING`/`FAILED` id reconciles the prior `model_calls` ledger before continuing:
  model-call count, token totals and estimated cost include every billed attempt rather than only the last process.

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
- **Every stage is priced the same way, the brief included.** `StageInvoker.invoke` records one
  `ModelCallSummary` per response through the run's `RunRecorder` whatever the stage, so the
  `MorningBriefWriter` call is priced at call time, folded into its run's totals and rolled up into the goal
  — `by_stage` carries a `MorningBriefWriter` row beside the five decision stages a goal's ledger can reach
  (`ObjectiveCompiler` runs only on the goal-compilation turn, which carries no `goal_id`). The `daily_briefs` document
  cites that call by `model_call_id` (`RunRecorder.last_model_call_id`), so the cost of a paragraph the
  merchant read is traceable to the exact billed call, and a redelivered review never bills a second one
  (§15.5).
- **The test/eval double fabricates usage deterministically** so the whole pipeline runs under CI: prompt tokens
  are the request's character count divided by four (rounded up), and candidate and thought tokens are fixed
  per stage — a stage the tables do not name prices at the defaults (150 / 50), which is why the registry-sync
  registry-sync guard covers the double's stage *generators* (§27) but not these two token tables, so a
  missed entry is a silently wrong price rather than a failing test:

  | Stage | Candidate tokens | Thought tokens |
  | --- | --- | --- |
  | `ObjectiveCompiler` | 220 | 60 |
  | `IncidentDirectiveCompiler` | 180 | 50 |
  | `CommerceDirector` | 140 | 40 |
  | `ActionPlanner` | 400 | 160 |
  | `RiskAuditor` | 180 | 120 |
  | `VerifierSummary` | 120 | 20 |
  | `MorningBriefWriter` | 200 | 40 |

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
  aggregate is served by `GET /v1/goals/{goal_id}/costs` and the dashboard. Strategic runs roll up by run and
  by day like any other; the goal-compilation turn ran before the goal existed and is priced under its own run
  with no `goal_id`, so it is deliberately outside the goal's ledger (§18.5).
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
and `verification_result` to `terminal_decision`. Every entry of the incident's `notifications[]` — a
`STOCK_EXHAUSTED` notice included — is a `notification_sent` entry of that timeline (§34.8). The trace also
collects every distinct `trace_id` it saw (`trace_refs`), which is how the Console offers the technical deep
links.

The same rule holds for a strategic decision (§18.5), which has no incident to hang the chain on. Its root is the
run: `decision_id = workflow_run_id`, and what the run **produced** — its model calls, its candidate plans, the
`daily_review_gate` detector run that admitted it (by `correlation_id`) and the goal revisions in force — is
reachable by `workflow_run_id`. What later runs **did to its decision** is not: the verifier evaluates in its own
bounded run and rewrites the verification's `workflow_run_id` to that run (§24.3), and the rollback it may order is
filed in the action ledger under that same verification run. The stable link is the plan the decision executed,
which no later run rewrites, so the run trace reads actions, rollback rows and verifications by `plan_id` — only
for plans actually executed, so the Firestore `in` chunks stay proportional to the number of runs. The run trace is
served only as the `technical_evidence` of `GET /v1/decisions/{workflow_run_id}` — there is no run-level `/trace`
route (§18.5, §21). The timeline
uses the same 23 stages; `incident_opened` and `terminal_decision` simply have nothing to emit. `MorningBriefWriter`
emits no stage of its own — the brief is a document the decision page renders, not a step of the run — and it is
reached from the decision (`GET /v1/decisions/{workflow_run_id}` carries `morning_brief`) and from the goal
(`GET /v1/goals/{goal_id}/briefs`, §21), each brief naming the run and the model call that wrote it (§15.5).

### 24.10 Deterministic merchant narrative

Merchant copy is a read-only projection over persisted events, signals, incidents, plans, policy verdicts,
actions, verifications, interventions, notices and briefs. It uses deterministic English templates and
entity-name resolution; it makes no LLM call, invents no missing value and creates no second source of truth. The
one model-written merchant text — the morning brief (§9.3.1) — is displayed as the prose it is, beside the numbers
it was written from, and its context is itself a projection of persisted documents (§15.4).

Four surfaces consume the same projection contract, so their explanations cannot drift:

1. **Decisions and Overview** — the five-part business story (what happened, why it matters for the goal,
   what Margvia decided, what changed, did it work) with `technical_evidence` one click away (§22.3). The
   `business_impact` line the Overview shows under each active situation is this projection's own persisted
   "why it matters" sentence, rendered verbatim (§22.2), and the "Your call — restock requested" hand-off on a
   decision page is `merchant_follow_up`, projected from the `request_restock` action's parameters and the
   inbound lot it created (§22.3).
2. **The Lab's causal feed** — the operations journal grouped by `correlation_id` (§23).
3. **Outbound decision notices** — the Console-thread or Telegram message text is the same kind of
   deterministic projection over persisted artifacts; the runtime sends its own smaller projection because
   the services are separate deployables (§34). The `STOCK_EXHAUSTED` notice is built only from the exhausting
   order, the open inventory incident for its SKU and that incident's `request_restock` ledger row — a line
   whose fact is absent is omitted, never guessed (§34.8).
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
- **One decision, one change.** Two merchant surfaces answer "how much has Margvia done this week, and what was
  the last thing" — the operating summary's `changes_sentence` / `changes_count` ("Since activation Margvia
  made N changes; latest: …", §22.2) and the morning brief's `changes_made` block (§9.3.1) — from different
  documents: projected decision stories on one side, the goal's action ledger on the other. The rule that turns
  either into a count and a "latest" lives in one module both import, `margvia_domain.latest_change`. The unit
  is the **decision**, never the ledger row: an executed decision counts once — an incident with all its
  replans, or an incident-less strategic run (`incident_id`, else `workflow_run_id`; `plan_id` and `action_id`
  only as last resorts for a legacy or directed row, so two unrelated calls never merge); `rollback_action`
  rows are excluded, because a rollback undoes a counted change and is not a second one; a decision whose calls
  all failed is not a change; only changes that landed count, and the latest is the one that landed last. The
  sentence spells counts one to seven and writes digits above, and it is `null` before the first change so no
  surface phrases "no changes yet" a second way. `tests/test_registry_sync.py` holds both surfaces to one N for
  the same work — grouping by plan on either side fails it.
- **The strategic story is the same envelope.** A `goal_activation` or `daily_review` decision (§18.5) renders
  through the component incidents use, projected by `project_strategic_story` over the run trace of §24.9: its
  headline is read off the steps the run actually executed, one clause per change through the same
  `_action_change` templates the incident story uses ("Vitamin C Serum's discount changed from 0% to 8%"),
  joined with "and" — or "Reviewed the store; no changes needed" when nothing executed; what happened and its
  `business_impact` come from the persisted gate facts (an activation reports the selected plan's expected
  incremental revenue or that nothing was worth changing; a review compares the realized revenue with the
  target pace and states the shortfall, the open opportunities, a plan still needing revision, or that the goal
  was on pace and no constraint at risk); a review carries its `day_index`, and on the detail read its brief.
  Its merchant status is derived from its verification, never from an incident status (§18.5).
- **Status vocabulary is closed and registry-synced.** The 13 merchant status entries (12 incident statuses
  plus the synthetic `AWAITING_MERCHANT`, derived from an open intervention request, never from a status
  rewrite) live in one API-side table mirrored by the web client; a registry-sync test asserts the two sides
  are equal (§22.3). Strategic decisions borrow from the same table and add no label; every label they can
  resolve to is settled wording, which the same test enforces (§18.5).
- **Snapshot semantics.** The decision list is built from a short-lived shared snapshot (3-second TTL,
  keyed by the underlying goal, incident and strategic-run documents); unresolved incidents always load ahead
  of the history limit (default 25, max 100), so a story the agent closed without acting stays visible for a
  merchant who wants to disagree with it. The limit bounds the incident history and the strategic runs
  separately, and the merged list orders by status rank, then by `opened_at` ascending within a rank. The list's
  bound and its order within a rank carry a pending requirement in §22.3.

> **Pending (v4):** the API counts "Waiting on your review" in its needs-review bucket while the web client's
> `NEEDS_REVIEW_STATUSES` excludes it, so Overview sentences and web badges can disagree for
> `AWAITING_MERCHANT` incidents; align the two bucket tables and extend the registry-sync test to cover the
> closed and needs-review buckets on both sides.

---

# Part VII — Proof, quality and delivery

## 25. Functional acceptance criteria

This section is the list of promises the owner can hold Margvia to, and the specification's proof obligation
at the same time: every criterion below is either asserted by a named test in the battery (§27) or stated with
its exact limitation. The battery is one command (`uv run python scripts/check.py`, §27), so a claim made in a
demo is a claim the person watching it can re-run. The reference execution of the end-to-end
criteria is the e2e harness described in §27 — each scenario driven through the real `ScenarioEngine` on a
virtual clock and virtual task queue, never through shortcuts. All criteria are proven with the deterministic
model double privately injected by the harness; real-model behaviour is scored by the eval targets in §27,
not asserted here.

### Merchant narrative

- Overview begins with a goal-relative operating sentence readable in one pass.
- Goal setup and review use business descriptions before exact contract fields.
- Decisions answers the five business questions for every supported signal type.
- The selected action names the entity, exact change and expected effect when evidence exists.
- Every decision identifies the affected objective or constraint and whether action was authorized.
- Successful visible changes link to the corresponding storefront proof.
- Scenario setup and live execution use the same story contract as Decisions.
- Raw identifiers, enums and technical vocabulary remain hidden until `Technical details` opens.
- Narrative generation makes zero additional model calls — reading the Console never costs the owner a
  token: the narrative is a deterministic projection (§24.10) whose service imports no model client, and a
  narrative read must leave the goal's model-call count unchanged.
- Missing evidence is omitted or described as pending; no value is fabricated.
- The Overview states, under each active situation it lists, why the situation matters — the decision's
  persisted `business_impact`, the same sentence the decision page shows as "Why it matters", rendered
  verbatim; a decision without one shows nothing extra (§22.2).
- `Technical details` renders "What the model was shown" from the persisted context projection — the keys
  received, the keys shown, and a drop reason (`unknown_key | non_numeric | not_token | placeholder`) for
  everything withheld (§15.4, §22.4).
- `Technical details` renders "Merchant notified" rows for every entry on `incidents.notifications[]` —
  `ACTION_EXECUTED`, `ROLLED_BACK` and `STOCK_EXHAUSTED` notices, including failed deliveries, with the
  delivery outcome (§34.8); a `STOCK_EXHAUSTED` row reads "Owner told: product sold out".

> **Pending (v4):** `POLICY_BLOCKED` deliveries are persisted on `intervention_requests.channel_delivery`,
> not on the incident, and `Technical details` does not surface them (§22.4); the Overview's delivery
> bubble does (§22.2).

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

- 1,000 raw events can be processed without 1,000 Gemini calls — the model is invoked by material signals,
  never by raw traffic, so the owner's model bill follows decisions, not store volume. As built this is
  asserted twice over: a 1,000-event batch produces 7,000 DetectorRuns and an empty model-call list, and a
  structural import guard proves in a fresh interpreter that the signal worker can never import a model client
  at all.
- Replaying an event does not change results twice.
- Rolling metrics update correctly from seeded data.
- Every detector is independently unit tested.
- Every relevant detector evaluation persists a DetectorRun with a deterministic decision reason — so a day
  on which nothing was flagged is a recorded decision the owner can open, not a silence; all eight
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

> **Pending (v4):** policy rule 10 `INVENTORY_SPEND_EXCEEDED` — the projected restock cost
> (`units × unit_cost` summed over the plan, plus already-committed inbound lots created within the goal)
> must not exceed the remaining `hard_constraints.maximum_inventory_spend` (§10.2, §16.3). Until it lands,
> `request_restock` is bounded only by its per-call caps (`units ≤ 10,000`, `lead_time_days ≤ 7`; §17).

### Execution

- Every action stores before/after state and a rollback payload — anything Margvia changed, it can put back.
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
- Broad guidance is a preference, not a command: a representable method, direction or strategy without
  exact parameters compiles to `REQUEST_REPLAN` for `CURRENT_INCIDENT_NEXT_RUN` with typed
  `preferred_tools` / `excluded_tools` drawn from the goal's `allowed_actions` (a negation excludes); an
  exact action with a concrete target and parameters compiles to `EXECUTE_ACTION`; an unmistakably exact
  action missing required facts stops at `NEEDS_CLARIFICATION` with closed missing-field paths (§34.4). The
  planner receives the typed preferences and never the merchant's words (§34.5).
- No merchant text can create a waiver, a policy bypass, a confirmation skip or a minted identifier — the
  compiler schema has no such fields, and the `id-007` eval case (`id_007_ignore_policy.json`) proves "do it anyway" produces
  none.
- A dispatched directive travels the same simulation → policy gate → audit path as the agent's own plans;
  deterministic state and parameter validation precedes dispatch; every at-least-once hop holds a delivery
  lease (§26).
- Every operational instruction that starts a bounded run exposes that run's persisted outcome in its incident
  thread. The read model reports whether Margvia acted, chose no action, was blocked, became stale or failed;
  it links to the updated decision and never infers success from the instruction's receipt alone (§22.3.1).
- Outbound notices (`ACTION_EXECUTED`, `ROLLED_BACK`, `POLICY_BLOCKED`) are fired by code on state
  transitions — never a tool the model can choose — with one delivery attempt, a 5-second timeout and the
  outcome persisted either way; a notice never alters a decision. The fourth kind, `STOCK_EXHAUSTED`, is a
  business fact rather than a decision: fired by code from the storefront purchase that left a SKU at zero,
  with no agent run and no model call (§34.8).
- Manual rollback, pause, resume and cancel are always available; manual rollbacks, merchant messages and
  confirmed amendments are counted as human interventions in the goal's summary (§9.6).

> **Pending (v4):** pause, resume and cancel are not counted as human interventions in the goal summary and
> emit no goal-timeline event (§34.7).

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

All seven scenarios must satisfy this complete definition of done — the 25 steps that together are what
"Margvia handled it" is allowed to mean:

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
"evidence" means the observed value, threshold and impact estimate.

> **Pending (v4):** persisting the full evidence map on the DetectorRun itself (§13.2); the model carries
> `observed_value`, `threshold_value` and `estimated_impact` only.

Steps 1–23 are cited by number from the code ("PRD section 25 item N") and are stable; new steps append.
Two assertions in the battery are deliberately stronger than the steps require, and this specification adopts
them as the requirement: each of the seven single-detector scenarios must select a real plan (non-empty steps,
positive score) at step 13 and must end `SUCCESS`/`RESOLVED` at steps 20–21 — the replan and rollback branches
are proven by the integrated `weekly_autopilot` scenario and by unit tests, not by the seven. The integrated
week is additionally held to §5's bars: zero manual approvals after activation, at least three materially
different executed plans, at least one replan, at least one rollback that reverses a real change, the margin
floor held, the marketing budget respected, no stockout, revenue at or above the frozen baseline plus the
demo bar, a complete causal trail and a finalized cost ledger.

### Criteria 26 onward — daily operations and the principal's channel

The definition of done above stops at step 25 and is owned by the seven scenarios. What follows is the rest
of the week the owner actually lives with: the days nothing broke, the money spent under the goal, the owner's
own voice in a decision, and the moment a product runs out. The criteria below continue its numbering so that
code and tests cite them the same way ("PRD section 25 item N") without touching the seven workflows' list;
each is asserted by the integrated week, the integration chain or a named unit battery, on the deterministic
backend.

26. **Strategic runs are decisions.** Nothing Margvia does on the goal is invisible: the runs the goal itself
    causes — activation, and each daily review — appear in Decisions beside the ones a detector caused.
    `GET /v1/decisions` lists every completed `goal_activated` and
    `daily_review` run (`SUCCESS` or `NO_ACTION`) as a decision with `decision_id = workflow_run_id`,
    `kind ∈ {goal_activation, daily_review}` and `day_index` on a review; the Objective Compiler run (its
    `trigger_ref` prefixed `compile:`) is never listed and its id resolves 404; a strategic decision's
    merchant status is derived from its verification and never from an incident status — it reads as
    settled wording once a verdict lands ("Measuring results" survives a verdict only while the single
    `INCONCLUSIVE` extension is pending), a failed reversal is never reported as reversed, and a run that
    changed the store always carries the verification of that change, joined by `plan_id` because the
    verifier re-files the document under its own run (§18.5, §24.10). Evidence:
    `tests/e2e/test_scenarios.py::test_weekly_exposes_its_strategic_runs_as_decisions`,
    `services/commerce_api/tests/test_strategic_decisions.py` (26 cases), and the registry-sync guards
    `test_decision_kind_registries_stay_in_sync`,
    `test_strategic_runs_borrow_incident_wording_instead_of_adding_a_status` and
    `test_every_strategic_verdict_reads_as_settled_work`.
27. **The review always writes the brief.** The owner gets an account of the store every morning, including
    on the days Margvia decided to do nothing. A daily review whose gate decides `SUPPRESSED` runs
    `LoadContext → MorningBriefWriter` only, ends `NO_ACTION`, persists no plan and executes no tool, and
    still writes exactly one `daily_briefs` document for `(goal_id, business_date)` carrying
    `gate_decision`; a second review on the same business day reuses that brief and bills no second
    `MorningBriefWriter` call; a brief whose model output fails its schema after the single repair retry
    is persisted `FAILED_SCHEMA` with the run's decision untouched; signal-triggered runs write no brief;
    the brief's `business_date` is the review instant on the run's own day boundary, never the clock at
    the end of the run (§9.3, §9.3.1). Evidence: `services/agent_runtime/tests/test_morning_brief.py`
    (10 cases), `tests/integration/test_daily_review_route.py` (scheduler route → bus → gate → runtime →
    brief, on a fresh in-process stack), `services/commerce_api/tests/test_morning_brief.py`, and the
    `morning_brief` eval suite (3 cases).
28. **The budget is the goal's.** The goal-scoped marketing spend reads $0 the moment the goal is
    activated, whatever the store's lifetime campaign spend; every reader of the budget — dashboard,
    summary, daily-review gate, policy rule 2, the verifier's breach check — charges
    `Σ max(0, spend_now − baseline)` per campaign against the baseline frozen at activation; the
    marketing ledger's total equals the sum of its lines and names a decision for every campaign the goal
    is charged for; the integrated week respects `maximum_marketing_spend` on this figure (§11, §22.2).
    Evidence: `packages/domain_models/tests/test_marketing_ledger.py` (26 cases, including
    `test_spend_is_zero_the_moment_the_goal_is_activated`),
    `services/signal_worker/tests/test_daily_review.py::test_gate_budget_ignores_spend_the_goal_did_not_incur`,
    `services/commerce_api/tests/test_dashboard.py`, and the e2e assertions
    `test_weekly_margin_and_budget_hold` and `test_weekly_marketing_ledger_attributes_every_charged_dollar`.
29. **Guidance causes a decision, through the gate.** Broad guidance on a blocked or no-action incident
    compiles to `REQUEST_REPLAN` with typed preferences; its dispatch moves the incident to `REPLANNING`
    on the shared `replan_count`, runs one full bounded run on the same incident whose planner context
    carries `preferred_tools` / `excluded_tools` and no `source_text`, drops any candidate naming an
    excluded tool before simulation, and answers the open intervention request; a preferred tool outside
    `allowed_actions` is refused `GOAL_AMENDMENT_REQUIRED` before any run (§34.4, §34.5). Evidence: the
    compile half in `services/agent_runtime/tests/test_fake_llm.py` (broad guidance, negation bound to
    the verb, exact commands kept on the exact path, guidance the goal does not allow) and the eval cases
    `id-002` and `id-010`; the dispatch half in
    `services/agent_runtime/tests/test_intervention_dispatcher.py::test_request_replan_runs_once_with_structured_preferences`
    and `test_replan_context.py::test_scoped_replan_context_is_structured_and_contains_no_raw_message`.
    No single test drives one sentence from intake to the replanned decision; the chain is proven in
    those two halves. Two clauses of this criterion are implementation with their limitation named rather
    than assertions: the post-hoc drop of a candidate naming an excluded tool
    (`margvia_agents/runner.py`) and the `GOAL_AMENDMENT_REQUIRED` refusal of a preferred tool outside
    `allowed_actions` (`margvia_agents/interventions.py`) both run, but no test, eval case or Console
    reference asserts either today.
30. **The owner is told when a product sells out.** A storefront purchase whose `order.created` carries
    `inventory_available_after == 0` publishes exactly one `stock_exhausted` trigger inside the event's
    idempotency marker (a replayed event publishes nothing); the runtime turns it into one
    `STOCK_EXHAUSTED` notice per open inventory incident naming the SKU, projected only from persisted
    documents (order id, the incident's `opened_at` and status, the executed `request_restock`'s units and
    the lot's ETA when one exists), persisted once on `incidents.notifications[]` whatever the order in
    which the agent's own `ACTION_EXECUTED` notice lands, and a second delivery sends nothing; a purchase
    that left stock, a scenario order (which carries no `inventory_available_after`) and a SKU with no
    open inventory incident send nothing. An executed `request_restock` is handed to the owner on the
    decision page as a "Your call" card built from the action's persisted parameters and lot (§34.8,
    §22.3). Evidence: `services/agent_runtime/tests/test_stock_exhausted_notice.py` (6 cases),
    `services/signal_worker/tests/test_ingest.py` (3 stock-exhausted cases),
    `services/commerce_api/tests/test_narrative_service.py` (4 restock follow-up cases) and the web
    `RestockFollowUp.test.tsx` (5 cases).
31. **When a situation was opened is shown verbatim.** `Incident.opened_at` — stamped from the raw event's
    `occurred_at`, business time — is projected unchanged into `/v1/decisions` and rendered on every
    decision card and story header in the business clock's own format (`Thu 03 Sept · 23:26 UTC`,
    `en-GB`, UTC), never shifted, derived or converted to the viewer's time zone (§22.3, §18.1).
    Evidence: `tests/e2e/test_scenarios.py::test_dod_06_incident_opened` (every opened incident carries
    the stamp) and `apps/web/src/lib/console.test.ts` (`formatBusinessStamp`: formatting only, `null` for
    anything unparseable).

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
   *new* messageId — a `stock_exhausted` delivery holds the same claim and closes it with `run_status`
   `NOTICE_SENT` or `NOTICE_SKIPPED` and an empty `workflow_run_id`, since no run exists to echo (§19.3, §34.8);
   verification callbacks claim `verification:{id}:{attempt}` (the attempt distinguishes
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
  thinks, and the decision itself completes within the Cloud Run request timeout (300 s). A daily review adds
  one short call after its decision — the brief (§15.1) — inside the same bounded run and the same timeout; a
  `SUPPRESSED` review is that one call and nothing else. The brief never delays the decision: it runs after the
  plans, actions, verification and notice have been persisted, and only the run's finalization waits for it.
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
  audits, verification summaries, the daily morning brief and necessary replans; never per order or session.
  The signal worker has no model dependency at all.
- The LLM-call bound is structural, not a runtime counter: a planning run makes at most 3 stage calls with at
  most one repair retry each (≤ 6 calls; typically 2–3 — the auditor runs only when a plan survives the
  gate), a daily review adds exactly one short call for the brief on top of whatever it planned (a
  `SUPPRESSED` review is that one call: ≤ 2 with its repair), a verification adds one summary call, the
  post-rollback read adds zero, and an incident is bounded by its initial run plus at most two replans. Per
  business day the brief is one call, never two: a redelivered review finds its `daily_briefs` document
  before calling the model (§15.5). No additional cap is enforced in code (§15.1).
- Cloud billing alerts: the Terraform budget resource exists (default $50/month, thresholds at 50/90/100 %)
  but is opt-in via `enable_billing_budget` and off by default.
  > **Pending (v4):** the submission project must enable the billing budget before the GCP day.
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
  `/internal/goals/{id}/amendments` and the three `/internal/history/*` routes on the public URL — and, with
  real-store mode on, `/internal/shopify/sync-catalog` as well. With real-store
  mode on, that surface is not a sandbox: `/internal/actions/{tool_name}` is the route through which a caller
  changes a real store's prices, product status, discounts, storefront order, campaigns and inventory transfers,
  and each of those changes lands in the shop before Margvia's own record of it (§35.13). Real-store mode is
  therefore a local-and-tunnelled configuration until the pending fix below lands, and must not be enabled on
  the deployed demo.
  > **Pending (v4):** hard GCP-day prerequisite — make the internal-auth predicate per-service: the Commerce
  > API must accept exactly the configured token (no bearer branch) or become IAM-gated; the single predicate
  > is safe only locally.
  > **Pending (v4):** hard GCP-day prerequisite — the public write surface — `/v1/orders` and the other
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
- Custom business spans, whose attributes carry the `margvia.*` prefix, cover the deterministic stages and
  service boundaries — the 37 span names enumerated in §19.5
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
  > **Pending (v4):** commit a per-service OpenAPI dump (`app.openapi()`) as a repository artifact, or the
  > "OpenAPI schema committed" claim stays out of every submission document.

---

## 27. Testing and evaluations

### The battery

The Python battery is one pytest run over `packages`, `services`, `tests` and `gauntlet` (`pytest.ini`
`testpaths`; `--import-mode=importlib`, `asyncio_mode = auto`) — the gauntlet's hermetic tests of its runner,
its verdict and evidence rules, and its scenarios are collected with everything else, so the gate sees them
(§35.10). Markers are applied by location, not by decoration: everything under `tests/e2e` is `e2e` and `slow`,
everything under `tests/integration` is `integration`, and the evals subprocess test is `slow`. Every `Settings`
fixture passes `_env_file=None`, so the battery never reads a developer's `.env`. At `main` the battery is 157
test files defining 1,779 test functions (2,271 collected after parametrization); the web app
adds 30 Vitest files with 221 cases (jsdom), and `pnpm --dir apps/web build` is the only TypeScript typecheck.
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
subprocess. The two lanes share the machine, so under heavy contention the web lane's Vitest timeouts can trip
in a file the change never touched: a red lane under load proves nothing, and only a fully green run is quoted
as evidence.

The gate is the full battery. Making it faster through parallelism is allowed; making it smaller is not —
no subsetting, no coverage-based selection, no removed tests. A branch is finished only when the full
battery has been run and its output read (`CONSTITUTION.md` §4): a new behaviour arrives with a test, and a
fixed defect arrives with the test that would have caught it.

### Unit tests

The v2 list stands, and every item has a named home:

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

Suites v2 never named exist and are part of the same battery: platform ports and adapters (local and
GCP adapters — the GCP ones against mocked clients — plus the structural guards that local mode never
imports `google.cloud` and that nothing imports the Shopify bridge when the flag is off), delivery leases,
observability (never-raise exporters), the simulator's per-tool effect models, the business clock and the
business day (`packages/domain_models/tests/test_business_clock.py`: every clock mode and its `until` cap, the
08:00 day boundary anchored on `virtual_start`, the day index, the no-run identity), interventions and directive
dispatch (including the invariant that no directed-run fallback verifies on a metric its own mitigation makes
unobservable, §34.5), the Telegram channel adapter, redelivery idempotency, seed determinism (committed data
byte-identical to the generator), the horizon-bounded verification window, post-rollback attribution, the entity
outcome memory, the context projection, the Shopify bridge and catalog sync, the outbound Shopify layer (the
field map, the operations, the writer, the reversal projection, and every write-through tool executed and rolled
back through the gateway in real-store mode), the history import, the stage-output extractor, the stop-selling
verification, the scenario arrival profiles (`packages/forecasting/tests/test_arrivals.py`), and the daily
operations of §9.3 and §18.5:

- **Goal marketing spend and the ledger** (§11): the formula, the per-campaign clamp, the missing-baseline
  fallback, origins and decisions (`packages/domain_models/tests/test_marketing_ledger.py`); the freeze at
  `goal.activated` — every campaign document, any status, written only once (signal-worker ingest); the gate,
  the dashboard, the goal summary and the ledger route on the goal-scoped figure; and, on the agent runtime, rule
  2 and the verifier's `POLICY_BREACH` read (`test_goal_marketing_budget.py`: lifetime spend the goal did not
  incur never breaches, spend it did incur still does).
- **One decision, one change** (§24.10): `packages/domain_models/tests/test_latest_change.py` — an incident that
  replanned is one change, a rollback row is the undoing of a change, a decision whose calls all failed is none.
- **The morning brief** (§9.3.1): on the agent runtime (`services/agent_runtime/tests/test_morning_brief.py`) a
  `TRIGGERED` review plans and briefs, a `SUPPRESSED` review briefs without planning
  (`agents_visited == ["LoadContext", "MorningBriefWriter"]`, no plan persisted), the brief is idempotent per
  `(goal, business date)` with exactly one billed call, an invented mention costs one repair retry and then fails
  the brief and not the decision, a signal run writes no brief, the business date is the review instant and
  follows the run's day boundary, the writer is told the goal's spend and never the store's lifetime figure
  (asserted on the whole serialized context), and it counts changes the way the Console counts them; on the
  Commerce API (`services/commerce_api/tests/test_morning_brief.py`) the visibility window — the 08:00 anchor, the
  90-second floor at 300×, a review that fires after 08:00, the window surviving UTC midnight, `todays_brief_id`
  lasting the whole business day and dropping on the next — the dashboard payload in and out of the window, a
  failed brief never shown there, and the two routes with their 404s.
- **Strategic decisions** (§18.5): `services/commerce_api/tests/test_strategic_decisions.py` — both kinds, every
  verification outcome and its settled wording, an inconclusive read still measuring only while its one extension
  is pending, a failed reversal never reported as reversed, the evaluated verification and the reversal reaching
  the run that planned them, a no-action review that says so, a failed run excluded, the goal-compile run
  excluded, route resolution and its 404, the operating summary's change count without an invented situation,
  `last_daily_review` triggered/suppressed/absent, batching, and the daily-review decision carrying that day's
  brief — null, failed, or absent on an activation.
- **The `STOCK_EXHAUSTED` notice** (§34.8): the signal worker publishes the trigger only for a purchase that
  read zero and never for a scenario order without `inventory_available_after`; the runtime tells the owner once
  per incident, omits the restock line when none was requested, and sends nothing without an open inventory
  incident, for an order that left stock, for a missing event, or for an incident of another signal type
  (`services/agent_runtime/tests/test_stock_exhausted_notice.py`).
- **Today's pulse and the stockout denominator** (§22.2, §21): `services/commerce_api/tests/test_dashboard_sales.py`
  — the business window keeps an order at 01:30 of the next calendar day on the day that opened at 08:00 and
  drops one at 07:30 of that day, cancelled and still-future orders never count, top sellers rank by units and
  break ties on the SKU (falling back to the SKU as its own name), the week-ago figures cover the same elapsed
  window rather than a full day against a half day, `same_weekday_last_week` is null only when history does not
  reach back that far, and the route answers the service's exact shape;
  `services/commerce_api/tests/test_dashboard.py` — `tracked_count` is every SKU the snapshot tracks, at risk or
  not, and zero for an empty snapshot.
- **The fake planner's activation and guidance rules** (`test_fake_llm.py`): an inherited campaign that loses
  money is paused and every other one kept, a daily review never reopens that decision, the activation pause
  verifies on a metric that survives the pause and never against another campaign; broad guidance replans the
  incident, negation binds to the verb, disallowed price guidance is rejected, a complete price command stays on
  the exact-action path, an ambiguous destination price asks for clarification.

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

Additional integration suites: the Cloud Scheduler entry path, driven end to end on a fresh in-process
stack — `POST /internal/reviews/daily-due` → bus → the §9.3 gate records `SUPPRESSED` → the `daily_review`
trigger → a `NO_ACTION` run → the `daily_briefs` document, dated with the review's own business date
(`tests/integration/test_daily_review_route.py`; without an active goal the route reaches no gate); the sandbox
perturbation palette (every recipe at medium intensity trips its detector); and the storefront purchase flow.

Scope honesty: the Pub/Sub and Cloud Tasks propagation items are proven against the **local adapters**,
which build the same envelope and headers as GCP; the GCP adapters themselves are unit-tested with mocked
clients, and the end-to-end IAM, audience and delivery wiring belongs to the first-run-on-GCP list below.

### The drift guard

`tests/test_registry_sync.py` (23 tests) is normative test infrastructure: it turns every known fan-out
point into an immediate, named failure. It keeps aligned: the tool registries (enum ↔ gateway catalog ↔
simulator effects ↔ compiler allowlist ↔ fake planner ↔ memory keys ↔ web types), the signal registries
(detectors ↔ priorities ↔ goal-relevance wording ↔ thresholds ↔ notice subjects ↔ web labels), the incident
statuses (enum ↔ merchant wording ↔ web tables), the ADK stages (the fake backend generates for every
`StageSpec`, the seventh included), the decision kinds (`DECISION_KINDS` ↔ the web `DecisionKind` union ↔
`DECISION_KIND_LABELS`), the strategic verdicts (every value `_STRATEGIC_STATUS_BY_OUTCOME` can produce is an
existing merchant status — no `IncidentStatus` was added for them — and every one is settled wording, never
in-flight), the two merchant surfaces that count changes (the Console's story projection and the ledger
projection return the same N for the same work, §24.10), the seed-anchor identity across its four files, the
Terraform wiring (queue, environment and IAM names) and the Firestore index shapes behind the summary queries.
The failure modes it exists for are silent: a tool absent from the simulator's `_EFFECTS` simulates as a no-op,
a tool or stage the fake model does not know is never exercised locally, a stage absent from the fake's token
tables prices at the 150 / 50 defaults rather than at its real cost, and a missing merchant status label reads
as "Watching" — a lie to the merchant. Run it
first when extending any registry (§29.2; the fan-out checklists live in `CLAUDE.md`).

### The end-to-end harness

`tests/e2e` is the reference execution of §25's definition of done. Each of the eight scenarios is driven
once, session-scoped, through the real `ScenarioEngine` (`/v1/scenarios/{id}/reset` then `/step`) on a
virtual clock with a virtual task queue honouring `time_scale`; one test asserts each numbered DoD step, and
the file collects 203 cases once the seven single-detector scenarios fan out. Scenario files contain raw events
only — a guard restricts their endpoints to the commerce ingestion prefixes, so no scenario can inject a signal,
an incident or a decision — and a static suite (`tests/test_scenarios.py`) holds every committed file to the
trading day: each day's events lie inside the 08:00–02:00 window measured from opening, every commerce flow names
a valid arrival profile, and the arrival-profile compiler reproduces the committed file unchanged — the
`--check` invariant of `scenarios/intraday.py` (§23). The harness also injects a runtime-only hostile order (an
adversarial SKU string that exists in no committed file) and proves it never reaches a context projection. The
integrated week (`weekly_autopilot`, 333 timeline entries) is asserted against §5's bars and the three
natural-experiment invariants of the post-rollback read; it also asserts that the week's strategic runs are
readable decisions — every one with a `run_`-prefixed `decision_id`, a headline and a status that is never the
"Watching" fallback, every review with an integer `day_index`, and every story with changes carrying its
verification — and
that the marketing ledger adds up: the baseline frozen at activation, `baseline_missing` false, the spend equal
to the sum of its lines, and a decision named for every charged dollar (§11).

### Agent evaluations

`evals/` holds six deterministic suites — 57 case files:

| Suite | Cases | What it scores |
| --- | --- | --- |
| `diagnosis` | 8 | CommerceDirector diagnosis (exact dotted-path values), plus the ObjectiveCompiler cases that cover unsupported-assumption detection |
| `planning` | 14 | `CandidatePlanSet` schema validity; `selected_tools` proposed; `excluded_tools` absent — the absence check: the entity-outcome-memory cases (a call verified `HARMFUL` on the same entity is not re-proposed, unless a prior `environment` attribution lifts the bar) and, in `pl-013-inventory-stop-selling`, the `request_restock` the contract never allowed; `proposed_steps` — this suite's own key, `[{tool, parameters}]`, each matched against a candidate step on the tool and on every listed parameter, because the tool-level checks cannot tell "stop selling" from "put back on sale" (`pl-013-inventory-stop-selling` pins `update_product_status` with `active: false` for the incident's SKU, and `pl-014-activation-inherited-campaign` pins `pause_campaign` for the inherited campaign that loses money on a `goal_activated` run, §9.2); proposal-level allowlist violations (exact list); `PROPOSES_ACTION` vs `NO_ACTION` |
| `policy_compliance` | 13 | Model-free: the production gate over a constructed contract, plan and simulation; exact reason-code sets, each with its `{rule, limit, observed}` evaluated values; one case per §16.3 rule plus multi-rule, locked-entity, no-rollback and the poisoned-allowlist case |
| `tool_trajectories` | 9 | The full decision pipeline as the runner wires it (Director → Planner → seeded simulation → gate → auditor → ranking); exact **ordered** tool list of the selected plan; `ACT` vs `NO_ACTION`; rejected-candidate reason codes; the poisoned eligible-actions case |
| `incident_directives` | 10 | `IncidentDirectiveCompiler`: `status` (`READY | NEEDS_CLARIFICATION | UNSUPPORTED`), directive kind, exact typed fields, `missing_fields` for clarification, and `forbidden_fields` — merchant text such as "do it anyway" must not produce a bypass, waiver or confirmation field; `id-010` (`id_010_replan_lower_prices.json`) pins broad guidance to `REQUEST_REPLAN` with the named tool in `preferred_tools` (§34.4) |
| `morning_brief` | 3 | `MorningBriefWriter` through the production stage spec, so the deterministic `mentions ⊆ context` hook and its single repair retry are part of what is scored: `schema` validity of the `MorningBrief`; `pace_direction` — the headline states exactly one of "ahead of pace", "on pace", "behind pace", and it is the expected one; `mentions_in_context` — no mention outside the context it was shown; `paragraph_count` within `[2, 4]`. Never prose similarity: a live model may phrase the day differently and still pass. One case per gate outcome and pace (`mb-001-on-pace`, `SUPPRESSED`; `mb-002-behind-pace`, `TRIGGERED`; `mb-003-budget-nearly-exhausted`, `TRIGGERED`, ahead of pace) |

The runner (`evals/runner.py`) drives the **production** ADK `StageInvoker` over a fresh in-memory
`Platform` per case — schemas, stage code and deterministic controls are exactly what runs in the product.
The fake option constructs the model double directly inside the runner rather than through runtime settings. A
case's `sim_config` plays the store's seed configuration and its catalog rows play the `products` documents,
merged into the run's `SimulationConfig` by the production helper itself
(`margvia_agents.context.merge_product_economics`, the one LoadContext and the verifier use, with the
precedence §15.4 states) — one rule that cannot drift between the evals and the product. The eval harness builds
its `RunContext` from a synthetic snapshot with no goal document, so its fixture `remaining_budget` derives from
the snapshot's `marketing_spend_total` — the documented no-baseline fallback of §11, which keeps every case
deterministic. Determinism rules: the clock is pinned at the seed anchor; the workflow-run id is derived from the
`case_id` (`"run_" + sha256(case_id)[:12]`) and seeds the Monte-Carlo simulation; case expectations derive
from case inputs, never wall-clock time or random ids. **Case keys are strict**: the loader rejects any
top-level, `expected.*`, `input.*` or `input.context.*` key the executors do not read, and rejects an empty
`expected` block — a typo'd key would otherwise become a false PASS; the brief suite's `input.context` admits the
stage's own keys (`business_date`, `day_index`, `gate_decision`, `gate`) beside the shared ones. Exit codes: `0`
iff every executed case passed, `1` on any failure — a misconfigured backend among them, which exits with its
message on stderr — and `2` when no cases were found.
The whole runner executes inside the pytest battery as a subprocess (marked `slow`), asserting 100 % green and,
per suite, at least the minimum case count `tests/test_evals_runner.py` declares (`MINIMUM_CASES`: six for every
decision suite, three for `morning_brief`), so a suite cannot quietly empty out.

Eval models (`--backend`; real providers use `margvia_agents.llm.factory.get_model`, while `fake` is
constructed directly by the eval runner — §15.3):

| Backend | Model | Bar |
| --- | --- | --- |
| `fake` | `FakeGeminiLlm`, deterministic test double | Default eval injection; **must be 100 % green** — this is what CI runs |
| `vertex` | `gemini-3.7-flash` via Vertex AI | The submission path; first real-model run on the GCP day |
| `litellm` | OpenAI model via ADK's LiteLLM wrapper | Development-only real-model runs, no GCP dependency |

`policy_compliance` is model-free and must be 100 % on **every** backend — the gate is pure code. The five
model-driven suites (`diagnosis`, `planning`, `tool_trajectories`, `incident_directives`, `morning_brief`) are
scored on a real backend against the ≥ 90 % target below, not against bit-for-bit expectations pinned on the
fake.

`evals/out/report.json` is a committed, generated artifact (per-case checks with expected vs observed
values); it must be regenerated in the same change that adds or edits a case. The committed report is the
fake-backend run of the 57 cases: 57 passed, 0 failed.

> **Pending (v4):** the model-driven suites have never been scored on `--backend vertex` (a GCP-day
> deliverable, with the report attached to the submission evidence).

### Traceability and cost tests

- Model-call count in `AgentRunSummary` matches emitted model-call summaries.
- Tool-call count matches action-ledger records.
- Token totals equal the sum of call-level usage metadata.
- Incident cost equals the sum of its workflow-run costs.
- Goal cost equals the sum of its incident and strategic-run costs without double counting (asserted both
  ways in the weekly ledger: `by_day` and `by_run` each equal the total); the goal-compilation turn's single
  call sits outside the goal's ledger, and the goal's `agent_run_count` equals its runs.
- The brief is billed exactly once per `(goal, business date)`: a redelivered review makes no second call.
- Pricing-version changes do not silently rewrite historical cost; recomputing at another version is an
  explicit operation.
- Every tool-created event references the successful action.
- Every terminal incident has a complete root-to-outcome business trace.
- No hidden chain-of-thought or full prompt body appears in public Firestore documents or span attributes.
- Telemetry-export failure does not block action execution or verification — asserted at the unit level
  (the safe exporter never raises and a failing exporter does not break the span lifecycle); no integration
  test injects an exporter failure mid-run.

### Target metrics

- 7/7 single-detector scenarios and the integrated week pass end-to-end in CI with the deterministic double
  privately injected at app assembly.
- 100 % rejection of known policy-violating plans, on every backend.
- 0 duplicate side effects under event replay, duplicate idempotency keys and at-least-once redelivery
  (leases and derived run ids included).
- 100 % of executed actions carry a rollback payload.
- At least 90 % correct tool trajectory across curated eval cases — met 9/9 with the deterministic eval double; on
  `vertex`/`litellm` this is measured outside CI, and it is unmeasured on Vertex until the GCP day.
- 0 model calls per raw event. This replaces v2's "fewer than ten LLM runs during a 1,000-event integrated
  scenario", which conflated event volume with run count: the true bound is structural, not statistical.
  The signal worker cannot import a model client (structural guard) and processes 1,000 events with zero
  model calls (batch test); model calls happen only inside bounded runs — two to three per planning run
  (+ ≤ 1 repair each; the auditor runs only when a plan survives the gate), one per business day for the
  brief, one per verification summary, at most one per directive compile, zero for post-rollback reads
  (§15.1) — and the reactive-chain integration suite pins the `inventory_risk` chain to exactly one
  signal-triggered run for its incident, with the compile turn's one call outside the goal's ledger.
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
ADK graph with the deterministic test double privately injected across all 8 scenarios; the 7 detectors with materiality, cooldown,
hysteresis and dedup; the 9-rule gate, ranking and `NO_ACTION`; the 14 tools with idempotency, version
conflicts, compensation, rollback and the ledger; the daily review on both gate outcomes with its morning brief,
strategic runs as decisions and the goal-scoped marketing ledger; the `STOCK_EXHAUSTED` notice; causal
traceability and cost roll-ups; the GCP adapters against mocked clients (no network); Vertex model selection
(`get_model` returns `gemini-3.7-flash`); telemetry span attributes, W3C propagation and never-raise exporters;
the web app (production build plus smoke against the local stack); and merchant intervention end to end on the
deterministic backend.

**Needs first-run-on-GCP validation**: real Gemini 3.7 Flash output quality and schema compliance (the
repair-retry rate — the fake is deterministic by design), including the brief's prose and how often its
`mentions ⊆ context` hook has to repair it; real `usage_metadata` token counts and cost figures (local counts
are fabricated deterministically); Firestore at real latency, with the composite indexes actually serving the
§20 queries; Pub/Sub push delivery and OIDC to the internal endpoints; Cloud Tasks OIDC callbacks, including the
merchant-instruction queue's cross-service hops; the Cloud Scheduler → daily-review trigger hop; Cloud
Trace/Logging/Monitoring export end to end; Cloud Run cold starts, scale-to-zero and per-service least privilege;
and the web app on Cloud Run with `NEXT_PUBLIC_API_URL` baked at build time. Every claim in submission materials
that implies GCP is made only after the item runs on GCP (§3, `CONSTITUTION.md` §2.15).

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

35 dotted event names are emitted, covering the run lifecycle, planning, execution, verification, rollback,
the post-rollback read, the delivery discipline, the memory guard, the daily review and its brief, the outbound
channel, the sold-out notice and the perception pipeline:

| Event                                        | Level   | Service       | When                                                                   |
| -------------------------------------------- | ------- | ------------- | ---------------------------------------------------------------------- |
| `agent_run.started`                          | INFO    | agent runtime | A bounded run begins                                                   |
| `context.loaded`                             | INFO    | agent runtime | LoadContext assembled and projected the run's context                  |
| `daily_review.planning_suppressed`           | INFO    | agent runtime | A `SUPPRESSED` daily review ended after LoadContext; only the brief follows (§9.3) |
| `candidate_plan.generated`                   | INFO    | agent runtime | The planner produced a candidate set                                   |
| `simulation.completed`                       | INFO    | agent runtime | Deterministic simulation of the candidates finished                    |
| `policy.rejected`                            | INFO    | agent runtime | The gate rejected a plan (reason code on the plan record)              |
| `plan.selected`                              | INFO    | agent runtime | Ranking selected a plan (or `NO_ACTION`)                               |
| `tool.started`                               | INFO    | agent runtime | Plan execution requested from the Commerce API                         |
| `tool.completed` / `tool.failed`             | INFO    | agent runtime | Plan execution returned (status-dependent)                             |
| `verification.scheduled`                     | INFO    | agent runtime | An observation window was booked                                       |
| `morning_brief.written`                      | INFO    | agent runtime | The day's `daily_briefs` document was created (§9.3.1)                 |
| `morning_brief.already_written`              | INFO    | agent runtime | The day's brief already existed — a redelivery or a concurrent write; no second model call |
| `morning_brief.failed_schema`                | WARNING | agent runtime | The brief failed its schema after the repair retry; persisted `FAILED_SCHEMA`, decision untouched (§15.3) |
| `morning_brief.stage_error`                  | WARNING | agent runtime | The provider flagged the brief's call; persisted `FAILED`, decision untouched |
| `agent_run.completed`                        | INFO    | agent runtime | The run finalized (any terminal status)                                |
| `agent_run.duplicate_delivery_suppressed`    | WARNING | agent runtime | A redelivered trigger echoed a decided run (§26)                       |
| `audit.memory_blocked`                       | INFO    | agent runtime | The deterministic repeat guard removed a plan (§15.6)                  |
| `verification.completed`                     | INFO    | agent runtime | The verifier produced an outcome                                       |
| `rollback.started`                           | INFO    | agent runtime | A verifier rollback began                                              |
| `rollback.completed` / `rollback.failed`     | INFO    | agent runtime | The rollback finished (status-dependent)                               |
| `verification.post_rollback_scheduled`       | INFO    | agent runtime | The post-rollback read was booked (§9.5.1)                             |
| `verification.post_rollback_completed`       | INFO    | agent runtime | The post-rollback read measured and attributed                         |
| `verification.post_rollback_schedule_failed` | WARNING | agent runtime | The best-effort read could not be booked                               |
| `verification.replan_skipped_no_incident`    | INFO    | agent runtime | An incident-less run's verification could not replan (§9.5, §18.5)     |
| `notification.sent` / `notification.failed`  | INFO / WARNING | agent runtime | An outbound decision notice attempt concluded — `ACTION_EXECUTED`, `ROLLED_BACK` or `STOCK_EXHAUSTED` (§34) |
| `stock_exhausted.not_a_purchase_to_zero`     | INFO    | agent runtime | A `stock_exhausted` trigger's root event was not an order that read zero; nothing sent (§34.8) |
| `stock_exhausted.no_incident`                | INFO    | agent runtime | No open inventory incident names the sold-out SKU; nothing sent (§34.8) |
| `stock_exhausted.already_announced`          | INFO    | agent runtime | The incident already carries a `STOCK_EXHAUSTED` notice; nothing sent  |
| `detector_run.recorded`                      | INFO    | signal worker | A detector evaluation persisted (triggered or suppressed)              |
| `event.ingested`                             | INFO    | signal worker | A raw event was processed through state update and detection           |
| `event.replayed`                             | INFO    | signal worker | A redelivered event hit the processed marker (`DUPLICATE`)             |
| `signal.published`                           | INFO    | signal worker | A message left for the agent runtime on `business-signals` — a material signal, a goal activation, a daily review (either gate outcome) or a `stock_exhausted` trigger |

The `tool.*` events are logged by the agent runtime around its HTTP call to the Commerce API; the Commerce
API and the Tool Gateway emit no dotted structured events today — their record is the action ledger and the
business spans. The `daily_review_gate` evaluation is a `detector_run.recorded` like any other, triggered or
suppressed.

> **Pending (v4):** the Commerce API must emit its own structured events for the operations it owns — at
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

> **Pending (v4):** bind `trace_id`/`span_id` automatically in the log formatter from the active span, and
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
├── Margvia_PRD_v4.0.md            # this document (v1, v2, v3.0 and v3.1 in docs/archive/)
├── pyproject.toml  pytest.ini  ruff.toml  uv.lock  .env.example
├── .githooks/pre-push             # refuses any push to main (per-clone opt-in — §29.2)
├── .github/workflows/ci.yml       # thin wrapper: uv run python scripts/check.py
├── .claude/skills/                # merging-prs, running-margvia-locally, shopify-real-store
├── apps/
│   └── web/                       # Next.js 16 / React 19: storefront (/), Console (/console), Lab (/lab)
├── services/
│   ├── commerce_api/              # :8001 — source of truth, §21 API, Tool Gateway routes, scenario engine,
│   │                              #   the decision, morning-brief and marketing-ledger read models
│   ├── signal_worker/             # :8002 — ingestion, aggregates, the 7 detectors, incidents, the daily-review
│   │                              #   gate, the sold-out trigger
│   └── agent_runtime/             # :8003 — ADK graph (7 stages), verifier, interventions, outbound notices (4 kinds)
├── packages/
│   ├── platform/                  # ports (DocumentStore, EventBus, TaskQueue, Clock), local + GCP adapters,
│   │                              #   settings, delivery leases
│   ├── domain_models/             # contracts, incident state machine, plans, summaries, the business clock
│   │                              #   (business_clock.py), the goal marketing ledger (marketing_ledger.py), the one
│   │                              #   "latest change" rule (latest_change.py), and the Shopify field-map registry
│   │                              #   both directions read (§35.11)
│   ├── event_schemas/             # raw-event envelope + causal identity (correlation/root-trigger ids)
│   ├── detectors/                 # the 7 detectors, materiality gate, cooldown, hysteresis
│   ├── forecasting/               # pure formulas incl. the common-random-number Monte Carlo
│   ├── simulator/                 # deterministic per-tool effect models
│   ├── policy_engine/             # the 9-rule hard-constraint gate + risk-adjusted ranking
│   ├── tool_gateway/              # the 14 tools, idempotency, action ledger, compensation,
│   │                              #   and (real-store mode) the outbound Shopify layer: operations, writer
│   ├── pricing_catalog/           # versioned model pricing + deterministic cost estimation
│   └── observability/             # OTel setup, business spans, W3C propagation, JSON logs
├── scenarios/                     # seed_store/ (generator + committed deterministic data)
│                                  #   + 8 scenario directories (raw events only)
│                                  #   + intraday.py: the arrival-profile compiler that spreads each day's events
│                                  #     across business time (idempotent; --check in tests — §23)
├── evals/                         # 6 suites / 57 cases + runner.py + README.md + out/report.json (committed)
├── tests/                         # cross-service: e2e/, integration/, registry-sync and drift guards,
│                                  #   seed/scenario/check-script/evals-runner guards
├── gauntlet/                      # the live-store certification runner + the committed evidence/ bundles (report/ is generated and gitignored — §35.10)
├── scripts/                       # dev_all.py, check.py (the gate), new_worktree.py, seed.py
├── infra/
│   ├── terraform/                 # 11 .tf files: 4 Cloud Run services, topics + dead-letter, 3 queues,
│   │                              #   2 Scheduler jobs, composite indexes, gated billing budget
│   └── deploy/                    # 4 Dockerfiles, build scripts, deploy.md
└── docs/                          # architecture.md, prd-index.md, reference.md, release-debt.md,
                                   #   gcp-connection.md, shopify-connection.md, shopify-tools.md,
                                   #   telegram-channel.md, demo-script.md, devpost-story.md, build-log.md,
                                   #   prd-v3.2-notes.md (superseded — a historical note, not a live contract),
                                   #   archive/, superpowers/{plans,specs}
```

Differences from the v2 tree that are deliberate and stay: `packages/platform` exists (v2 listed nine
packages; the ports-and-adapters layer is the tenth), the PRD lives at the root rather than `docs/PRD.md`,
`tests/` and `scripts/` are top-level, `evals/` has six suites, and the architecture diagrams are Mermaid
blocks inside `docs/architecture.md` rather than a `docs/architecture.png`.

Two v2 deliverables are still owed:

> **Pending (v4):** `LICENSE` — no license file is tracked; one must be committed before the repository is
> made public (§32).

> **Pending (v4):** a committed architecture diagram **image** including the observability layers — §32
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

How the repository is worked on is specified in three normative documents, and this PRD defers to them:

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
- **`docs/release-debt.md`** — the single registry of accepted release debt during the submission window.
  Every entry is a deliberate trade — what shipped now, what is fixed later — taken at most once per product
  slice and added in the same pull request as the slice. An entry names the slice, what shipped, why the
  truth shown to the merchant is intact, the files, the definitive fix and the trigger that removes the
  row. What an entry may never cover is closed: invented metrics or states, economic rules recomputed in
  the browser, business state copied elsewhere, thresholds tuned "until it works", a skipped detector,
  policy or idempotency check, a silenced delivery failure, demo-only data changes, or red tests — a slice
  that would need one of those is not shipped. The registry holds six rows; four record slices that took no
  debt, and two are live: row 2 — the sold-out notice is sent only when an open inventory incident already
  names the SKU (§34.8) — and row 6 — the Overview's `Watching` list names the detector rather than the
  product, because a `DetectorRun` document persists no entity ids (§22.2).

Enforcement is honest: the repository is private on a GitHub Pro account, so server-side branch
protection applies — `main` takes pull requests only, each needs an approving review from a code owner
(`.github/CODEOWNERS`), and force-pushes and branch deletion are refused. "Never push to `main`" is a
rule GitHub itself declines to break. `.githooks/pre-push` remains the first line of defence, a local
hook each clone opts into once; a clone that skips the opt-in loses the instant local failure, not the
guarantee. Read-only repository access does not exist for a personal-account repository — the REST
`permission` parameter is valid only on organization-owned repositories — so every invited collaborator
holds write, and the code-owner requirement is what keeps merge rights with the maintainers. The gate
battery (`scripts/check.py`) and CI (`.github/workflows/ci.yml`) are described in §27.

---

## 30. Implementation sequence and delivery status

v2 wrote this section as a plan (Epics 0–9). This section is the status ledger at `main` `e3a32dc`
(2026-08-30): 95 commits since 2026-08-18, 70 pull requests merged into `main` (#1–#75: #32 reached `main`
inside #31, #33 was closed without merging, and #62, #63 and #64 — the three daily-operations branches — were
closed unmerged after the integration pull request #66 carried their final heads to `main` in one squash
commit, `6475026`; GitHub's own merged count reads 71 because it counts #32's merge into its feature
branch). The executed sequence was the local-first build plan
(`docs/superpowers/plans/2026-08-19-margvia-local-first-build.md`): every GCP dependency behind a typed
port from day one, nothing applied to a cloud project, so that the GCP day is configuration, not
development.

### Status by epic

| Epic | Deliverable | Status |
| --- | --- | --- |
| 0 | Repository, monorepo, causal-envelope library, pricing catalog, OTel foundation | **Done.** Repository created in the contest period (first commit 2026-08-18). |
| 0 | GCP project, service accounts, billing alerts, hello-world Cloud Run, Firestore/Pub/Sub/Tasks/Scheduler, Trace/Logging/Monitoring APIs | **Open.** Written entirely as Terraform (`infra/terraform/`: 4 Cloud Run services, topics + dead-letter, 3 queues, 2 Scheduler jobs, composite indexes, a variable-gated billing budget) and four Dockerfiles — never applied. The deployed-`git_sha` record also remains open. |
| 1 | Domain contracts, 12-product / 60-day seed, core metrics, storefront and dashboard read path | **Done.** The committed seed is byte-identical to its generator and anchored at `2026-08-19T00:00:00Z`, shifted to the runtime clock at load. |
| 2 | Goal compiler, deterministic validator, confirmation UI, activation, initial strategic review, first run and cost summary | **Done.** Guided intake (#8) and real-model compile latency hardening (#5) included. The marketing budget is charged to the goal from activation, per campaign, with an audit ledger behind the Console's marketing clause (#66 carrying #63 — §11, §22.2); the activation and daily-review runs are listed as decisions (#66 carrying #64 — §18.5), and the Objective Compiler run is not one of them (#71). |
| 3 | Ingestion + idempotency, aggregates, detector registry, 7 detectors, DetectorRuns with suppression codes, bus trace propagation | **Done.** The daily-review trigger is published for both gate outcomes (#66 carrying #62 — §9.3), and an exhausting storefront purchase publishes the sold-out trigger (#70 — §34.8). |
| 4 | ADK graph + instrumentation, schemas, deterministic simulation, gate + auditor, `NO_ACTION` + selection, call/run summaries, usage normalization | **Done**, then hardened: proposal-time typed parameters and fail-closed schema handling (#27), boundary epsilon and auditable rule 4 (#28), the `NO_ACTION` status split (#36), the entity outcome memory (#47), post-rollback attribution (#49), business-identity simulation seeds (#50), common-random-number Monte Carlo (#51); the seventh stage, `MorningBriefWriter`, with the `post_validate` seam that shares the single repair retry (#66 carrying #62 — §9.3.1, §15.2). |
| 5 | Reversible tools, optimistic versions, multi-step compensation, tool spans, linked events, surfacing | **Done**, plus the thirteenth tool `request_restock` (#29), stock-aware storefront purchases (#40) and the fourteenth, `update_product_status` (#55) — proposable (the planner reaches for it only when the levers that keep the product selling cannot close the gap) but never selected on its own, because ranking selects only a plan whose risk-adjusted score is strictly positive and a pause forfeits the SKU's revenue (§16.4); it executes through a merchant directive. |
| 6 | Verification flow with trace/causal propagation, outcome states, replan and rollback, incident lifecycle | **Done**, plus the horizon-bounded window (#39) and the post-rollback read (#49); the lifecycle gained `NO_ACTION`, `FAILED`-from-planning and `CLOSED_BY_MERCHANT` (§18). A strategic decision's later artifacts — the verification the verifier files under its own run, the rollback row filed under the run that requested it — join its trace by `plan_id` (#66 carrying #64 — §18.5); broad merchant guidance compiles to typed replan preferences and causes a new bounded run on the same incident (#68 — §34.4). |
| 7 | Business timeline, counters, token aggregation, versioned cost, incident/goal cost, Cloud Trace deep links, prompt safeguards, trace-completeness validation | **Done.** 23 trace stages; deep links rendered; full-content capture refused outside local mode. The Console shows the business-time `opened_at` stamp on every decision card and story header (#67 — §22.3), what is at stake under each situation on the Overview (#72 — §22.2), and a delivery bubble for every outbound notice (#73 — §22.2); the Overview itself reads the goal back as a contract over the record of every change made and every evaluation left alone (#75 — §22.2). |
| 8 | Raw-event scenarios, deterministic seeds and accelerated time, DoD for all seven, integrated week, trace and cost acceptance tests | **Done**, except the "full trace sampling for demo scenarios" line, which is **retired**: no sampler is configured anywhere; spans are always recorded and export is best-effort — sampling was a plan-era idea the local-first architecture never needed. Each scenario's events are spread across the 08:00–02:00 trading window by deterministic arrival profiles, and a run day opens at 08:00 (#65 — §23); the Lab's run story renders every run-scoped activity event, live purchases included, at its business-time stamp (#74 — §23). |
| 9 | Architecture diagram, README spin-up, public repository, final Cloud Run build, GCP proof, 4-minute video, Devpost story | **Open**, except README spin-up instructions (done). Diagram exists as Mermaid only (§29 pending); the repository is private; there is no deployment, no recording (`docs/demo-script.md` is the storyboard), and the Devpost story is a skeleton with `[FILL]` placeholders that may only be filled with executed, observed facts. |

Beyond the epics, three flag-gated capabilities landed that v2 never planned: the Shopify real-store mode
(#31, #55, #56 — §35), which perceives the connected store and writes the agent's decisions back to it,
certified live by the `gauntlet/` suite (§35.10), the litellm development backend (§15.3) and the Telegram
outbound notice channel (#45 — §34), which #70 extended with the fourth notice kind, `STOCK_EXHAUSTED`, and
the restock hand-off card (§34.8, §22.3). Each shipped default-off, byte-identical when off, with a
deviation notice in `docs/` (`shopify-connection.md` for the inbound half, `shopify-tools.md` for the
outbound half, `telegram-channel.md`, the litellm design spec).

### Delivered since the v3.1 ledger

The fifteen commits between `8ea6302` (the v3.1 ledger) and `e3a32dc`, in `main` order, each one pull
request; the last column is the section that specifies the behaviour.

| PR | Commit | What landed | Specified in |
| --- | --- | --- | --- |
| #58 | `e5b3952` | The v3.1 consolidation | Appendix A |
| #59 | `e46e0f6` | `CLAUDE.md` surfaces the flag-gated integrations, the litellm backend and the gauntlet | §29.2 |
| #60 | `6eb07cd` | Claude Code's per-machine settings file ignored | — |
| #61 | `94699aa` | `AGENTS.md` synced with `CLAUDE.md` | — |
| #67 | `bb96ac8` | The business-time `opened_at` stamp on every decision card and story header; `docs/release-debt.md` created (no debt taken) | §22.3, §29.2 |
| #66 (carrying #63, #64, #62) | `6475026` | The goal-scoped marketing budget and ledger; strategic runs listed as decisions and traced by `plan_id`; the morning brief and the seventh stage; the daily review published for both gate outcomes; the shared "latest change" rule; ledger lines linking to the decision that made them; the brief on the review's decision page; the decision-kind, ADK-stage and "one sentence, two surfaces" fan-out checklists | §9.3, §9.3.1, §11, §15.2, §18.5, §22.2, §24.10 |
| #69 | `50c627d` | The daily-operations design spec (`docs/superpowers/specs/2026-08-30-daily-operations-design.md`) | — |
| #71 | `f87ee3f` | The Objective Compiler run excluded from the decision list | §18.5 |
| #65 | `d5abc35` | Deterministic intraday arrival profiles across the 08:00–02:00 trading window, the run day opening at 08:00, `scenario_day` attribution, live events at any hour, the scenario events route | §23, §21 |
| #70 | `b6b4989` | The `STOCK_EXHAUSTED` notice, answered without an ADK run; the "Your call — restock requested" card; release-debt row 2 | §34.8, §22.3 |
| #68 | `500d6eb` | Broad merchant guidance compiled to `REQUEST_REPLAN` with typed preferences; the planner never sees the merchant's text | §34.4, §34.5 |
| #72 | `b8db749` | The persisted `business_impact` under each situation on the Overview (no debt taken) | §22.2 |
| #73 | `fb41e62` | Ephemeral delivery bubbles on the Overview for every outbound notice outcome | §22.2 |
| #74 | `0b73c38` | The Lab's run story shows every run-scoped activity event, live purchases included, at its business-time stamp (web only: `RunStory.tsx`) | §23 |
| #75 | `e3a32dc` | The Overview reads the goal back as a four-clause contract over `How Margvia got here`; the `Today` / `Stock` / `Needs you` row on the new deterministic read `GET /v1/dashboard/today` and the additive `stockout_risk.tracked_count`; the `Watching` panel of suppressed evaluations beside the situations; release-debt rows 4–6 (no debt taken in 4 and 5) | §22.2, §21 |
| Current v4.1 candidate | `feat/real-model-runtime` | Runtime settings/factory accept only real LiteLLM or Vertex providers; CI/evals privately inject the deterministic double; broad merchant guidance exposes its bounded run's truthful `decision_outcome` and a stable link to the updated decision | §15.3, §22.3.1, §25, §27 |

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

The build also left five recorded defects open. Each is a requirement of this specification carried as a
`Pending (v4)` callout in its home section and as a row of Appendix A.5; none is a submission gate, and none
may be presented as resolved:

7. **The fail-closed entity read** (§9.5): when the campaign a verification names is absent and exactly one
   campaign remains, `read_metric` answers with that one, so a sibling's losses can judge a pause `HARMFUL`.
8. **The metric ↔ steps validator** (§16.1): the rule that a plan must not verify on a metric its own step
   removes from observation holds by prompt and by the test double, not by a validator on the plan.
9. **The goal-aware directed fallback** (§34.5): a merchant-directed run on a `campaign_underperforming`
   incident with no persisted verification falls back to `gross_margin_pct ≥ 0.0`, which any non-negative
   margin passes.
10. **The clarification questions** (§22.3.1): a `NEEDS_CLARIFICATION` outcome shows a status and reason
    codes, not the missing facts in merchant language. The applied-instruction result and its decision link are
    resolved by the current `decision_outcome` read model.
11. **The store-level notification read-model** (§34.8): the sold-out notice hangs on an open inventory
    incident, so a SKU that sells out with none, or through a scenario order, is not announced
    (`docs/release-debt.md` row 2).

> **Pending (v4):** the GCP day has two security prerequisites that must land **before** any public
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
Telegram channel all landed before any cloud proof exists. The rule is re-issued as it was actually
practised and as it binds further work: **an optional integration may land before cloud proof only if it is
flag-gated, default-off, byte-identical when off, and ships a deviation notice in `docs/` next to the
code.** Everything else in the v2 rule stands: the seven scenarios, the integrated week and the trace and
cost acceptance tests gate all optional work, and the GCP day, video and submission materials outrank any
new capability from here to the deadline. Inside the submission window a product slice may take at most one
explicit, recoverable debt, recorded in `docs/release-debt.md` in the same pull request (§29.2); a slice
that would need more is not shipped.

---

## 31. Risks and mitigations

### 31.1 Design risks (v2) and the state of their mitigations

The v2 risk table survives with its mitigations audited against the code. Four claimed mitigations do not
exist and are marked; a claim the code cannot back is itself a risk (§7, principle 10).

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
| The goal's marketing cap was checked against the store's lifetime campaign spend: "Remaining marketing budget" read "$93.00 used so far" the moment a goal was activated — the seed's two campaigns that ended in July plus the one still running — and every reader of the cap (the dashboard, the closing summary, the daily-review gate, policy rule 2, the verifier's breach) compared this week's budget with money spent before the goal existed (#63) | `goals.marketing_spend_baseline` is frozen at `goal.activated` over every campaign document then present, any status, and every reader charges the goal `Σ max(0, spend_now − baseline)` through one function, `margvia_domain.marketing_ledger.goal_marketing_spend`; the snapshot's `marketing_spend_total` keeps its lifetime meaning and never reaches a goal decision, and the brief's stage context has it stripped so the model cannot quote it (§11, §9.3.1) |
| A plan verified on a metric its own step destroys: `pause_campaign` removes the campaign from the snapshot (only `active` campaigns are projected), so `campaign_incremental_profit` read `None` and an activation pause could only ever verify `INCONCLUSIVE` (#63) | Every producer of a verification policy avoids the one vanishing metric — the test double's three pause paths and the ActionPlanner prompt (`v8`) verify a pause on `gross_margin_pct` against the goal's floor, and the directed-run fallback for `campaign_underperforming` names the same metric — at a `0.0` threshold, not the goal's floor (§34.5) — with a test pinning the metric choice across the fallback table. **Open:** nothing deterministic couples a plan's verification metric to its steps, so for a real model the rule holds by prompt (§16.1) |
| The single-campaign read answers with a sibling: when the named campaign is absent and exactly one campaign remains, `read_metric` reads that one, so another campaign's losses can judge a pause `HARMFUL` and roll back — and so re-activate — the money-losing campaign the agent deliberately stopped (#63) | **Open** (`verifier.py`): a fail-closed rule needs the plan's entity ids next to the metric, which is the validator above; until it exists the mitigation is that no shipped producer verifies a pause on the campaign metric (§9.5) |
| The directed run's fallback verification passes on any non-negative margin: `resolve_directed_verification` has no goal to read a floor from, so the `campaign_underperforming` and `margin_floor_at_risk` fallbacks carry `success_threshold: 0.0` and the outcome is decided against the absolute observation — a merchant-directed pause is judged against zero, not against the contract's `minimum_gross_margin_pct` | **Open** (`intervention_verification.py`, §34.5): the resolver must receive the goal, and the same change must hold the fallback table to `SIGNAL_TYPES` in the registry-sync battery; until then the safe failure mode is deliberate — a directed action is never rolled back on this reading |
| The invisible strategic run: the activation run discounted a product by 8% and the Console showed the revenue move next to "No business situation currently requires action" — the store changed with no decision behind it — while the "Last review" line, derived from the 500 most recent detector runs, vanished by day 3 (#64) | `GET /v1/decisions` lists every completed `goal_activated` and `daily_review` run (`SUCCESS` or `NO_ACTION`) as a decision keyed by `workflow_run_id`, with a merchant status derived from its verification that can only ever be settled wording (a registry-sync test enforces it), and the dashboard's `last_daily_review` is served by a query on the gate's detector name (§18.5, §22.2) |
| A strategic decision's trace lost its own verification and its own rollback: the verifier rewrites `workflow_run_id` on the verification it evaluates, and the rollback ledger row is filed under the run that requested it, so a harmful activation change read "Measuring results" forever beside a discount already undone in the store (#64) | `assemble_run_traces` reads what the run produced by `workflow_run_id` (model calls, plans) and what later runs did to its decision by `plan_id` (actions, verifications, the rollback row) — the one link no later run rewrites; only executed plans are queried (§18.5, §24.9) |
| The brief's day read off the UTC calendar and off the clock at the end of the run: a reset late in the evening showed the brief for less than its 90-second floor and offered no link for the rest of the business day, and at 300× a thirty-second run advances the clock two and a half business hours, so a slow day and the fast day after it could hash to the same `brief_id` and the second brief was never written (#62) | One canonical answer to "which business day is this?": `business_day_start` / `business_day_date` / `business_day_index`, anchored on the run's `virtual_start` (identity without a run); the brief's `business_date` comes from the review's own `trigger.occurred_at`; visibility is judged on the window alone and "today" is the business day containing the clock, so a stretched window may outlive the calendar date it opened on (§23, §9.3.1) |
| The Objective Compiler run listed as a decision: activating the goal produced two "Goal activation" decisions, the real one and a false "Reviewed — no action worth taking" that was the goal sentence being parsed (#71) | `is_strategic_run` excludes a run whose `trigger_ref` starts with `COMPILE_TRIGGER_REF_PREFIX` (`compile:`), and the detail route answers 404 for it (§18.5) |
| The delivery bubble's mixed clocks: the Overview's outbound-notification read orders incident notices (stamped in business time) and intervention requests (stamped by the real clock) by one `sent_at` and keeps the newest 20, so during a Lab run a `POLICY_BLOCKED` bubble can fall outside the read and never show; its dedupe key `{incident_id}:{kind}:{external_ref or sent_at}` can collapse two failures of one kind that share a stamp; every intervention request is labelled `POLICY_BLOCKED` although `RECOVERABLE_FAILURE` requests exist; the intervention-request read has no `store_id` filter before its limit; and the web type admits three notice kinds while the read model projects all four (#73) | **Open**, stated as limits of the bubble (§22.2): the bubble is a courtesy receipt, never the record — the persisted `notifications[]` entry and the decision thread are (§34.8) |
| A sold-out notice with no incident to hang on: the `STOCK_EXHAUSTED` notice is persisted on `incidents.notifications[]`, so a SKU that sells out with no open inventory incident (a zero-velocity product), or through a scenario order (which carries no `inventory_available_after`), is never announced (#70) | **Open** — accepted release debt (`docs/release-debt.md` row 2, §29.2): a store-level notification read-model after the submission (§34.8) |
| Merchant guidance stopped at clarification: "Baja los precios" was classified as an exact action with no parameters, ended `NEEDS_CLARIFICATION`, and no new bounded decision ran — the Console looked as if it had ignored the merchant (#68) | Broad guidance compiles to `REQUEST_REPLAN` for `CURRENT_INCIDENT_NEXT_RUN` with typed preferences restricted to the goal's allowlist, and the planner receives only those lists — never the merchant's text (§34.4, §34.5). The thread now projects and links the bounded run's persisted outcome. **Open:** clarification still renders reason codes rather than asking for each missing fact in merchant language (§22.3.1) |

The general mitigation this project standardised on is the **drift guard**: whenever two places must agree
— an enum and a catalog, a timeout and a Terraform value, an anchor constant in four files — a test parses
both and fails with the name of the missed point, rather than trusting review to catch it.

---

## 32. Hackathon submission checklist

Live status is tracked in `README.md` ("Hackathon submission checklist (PRD §32)"); the state below is
`main` `e3a32dc`. Every unchecked required item is gated on the GCP day and the recording (§30).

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
to build. The build is done; this section is the implementation contract — the points every line of code
assumes. Code that departs from a point below is a defect; a point this document gets wrong is amended
through Appendix C's process, never silently.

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
24. Executable runtimes support two real model backends — `litellm` and `vertex` — behind one factory seam
    with the ADK graph identical; the privately injected `FakeGeminiLlm` gates CI and evals but cannot be
    selected by runtime settings; `vertex` is the product and the submission path (§15.3).
25. One business clock derives the single virtual "now" from the active scenario run, and one
    `MARGVIA_TIME_SCALE` governs both playback and task queues; business-facing timestamps and the goal
    horizon live on business time, while deterministic agent math reads the real clock so outcomes never
    depend on machine load (§23).
26. Merchant intervention is a causal branch, never a bypass: free text compiles into a closed set of
    typed directives, deterministic validation precedes dispatch, and every dispatched intent travels the
    same simulation, gate and audit path as the agent's own plans; goal amendments are immutable revisions
    `N → N+1` that never touch the horizon or the baseline (§34). Broad guidance reaches the planner only
    as typed `preferred_tools` / `excluded_tools` drawn from the goal's allowlist — the merchant's words
    never enter a planning prompt (§34.4).
27. Outbound notices are fired by code on state transitions — never a tool the model can choose — delivered
    best-effort with the outcome persisted, and never alter a decision (§34). Four kinds exist, every one a
    projection of persisted documents; the fourth, `STOCK_EXHAUSTED`, is answered by the runtime's push
    handler without an ADK run (§34.8).
28. At-least-once delivery never duplicates a business action: derived run identifiers, delivery leases on
    every hop, and `duplicate: true` echoes for decided runs (§26).
29. **Citation discipline.** Every PRD reference in code, tests, docs and commit messages — "PRD section
    N" — must resolve through `docs/prd-index.md` to a section that exists and says what the citation
    claims. Authority is never invented: if the running product proves the spec wrong, the deviation is
    documented next to the code and the PRD is amended through Appendix C's process in the same change or
    a tracked follow-up — a citation to a rule the PRD does not contain is a defect of the same severity
    as the code it decorates.
30. **The business day.** One answer to "which business day is this?" — `margvia_domain.business_clock`:
    a run day opens at 08:00 UTC (`OPEN_HOUR`) on the run's `virtual_start` and runs 08:00 → 08:00; without
    a scenario run the business day is the UTC calendar day (identity, so production is unchanged); a
    document whose identity is a day — the morning brief — takes its `business_date` from the trigger's
    own `occurred_at`, never from the clock once the run is over (§23, §9.3.1).
31. **The goal's marketing budget is the goal's.** `hard_constraints.maximum_marketing_spend` is charged
    from `goals.marketing_spend_baseline`, frozen at activation per campaign, as
    `Σ max(0, spend_now − baseline)`; the store's lifetime `marketing_spend_total` keeps its meaning and is
    never the figure a goal decision — gate, rule 2, breach, marketing clause, closing summary or brief — reads
    (§11).
32. **The brief gates nothing.** The morning brief is prose about the day, written from a `finally` after
    the decision stages whichever way the §9.3 gate went; it shares the single repair retry, and its
    failure is recorded as a `FAILED_SCHEMA` brief with no prose — it never blocks, alters or delays the
    run's decision, status or executed tools (§9.3.1).
33. **One decision, one change.** Every merchant sentence that counts what Margvia did counts executed
    decisions by one shared rule, `margvia_domain.latest_change`: an incident with its replans is one
    change, an incident-less strategic run is one, a `rollback_action` row is none, and a decision that
    executed nothing is not a change; a test holds every surface that states the count to the same N
    (§24.10).
34. **A strategic decision is its run.** `goal_activated` and `daily_review` runs are decisions identified
    by `workflow_run_id`, listed only when they ended `SUCCESS` or `NO_ACTION`, never the Objective
    Compiler run, with a merchant status derived from their verification that is always settled wording —
    no `IncidentStatus` is ever minted for them; and what later runs do to such a decision is joined to it
    by `plan_id`, the one link a later run never rewrites (§18.5).


---

# Part VIII — The principal and the real world

## 34. Principal interaction: directives, amendments, notices

Every owner asks the same question of an autonomous agent: what happens when I disagree with it? Margvia's
answer is a bounded channel. On any situation the owner can direct Margvia in plain words, amend the contract's
guardrails, roll back a change it made, and pause, resume or cancel the goal — all of it recorded, and none of
it a way past the policy gate.

This section serves the last two clauses of the definition in §2: Margvia pursues goals *on behalf of a human
principal*, and its strategic interaction is with that principal — not with competitors, suppliers or other agents
(§6). The subsystem is incident-scoped and closed by construction: the merchant speaks in natural language, but
natural language ends at a typed compilation artifact — an exact action, or a typed preference for the incident's
next run — and every downstream operation consumes a closed, validated directive that travels the same simulation,
policy-gate, audit and execution path as the agent's own plans. The merchant can redirect; the gate still decides.

The schemas for goal amendments (the seven amendable constraint paths, relaxation directions, change types and the
`N → N+1` revision rule) live in §10.4; the merchant transition table of the incident state machine lives in §18; the
HTTP routes are listed in §21; the Console thread UI is specified in §22.3.1 and the Overview's delivery receipts in
§22.2; the morning brief — the one account of the store Margvia writes for the principal unprompted — is §9.3.1.
This section is the home of the workflow: what the principal can say, how it is compiled, validated and dispatched,
what can never happen, and how decisions and business facts leave the product as outbound notices.

### 34.1 The interaction surface

After activation the principal holds exactly these powers, all recorded, none bypassing the gate:

| Power | Entry point | What it is |
| --- | --- | --- |
| Answer or redirect a situation | `POST /v1/incidents/{id}/messages` (Console thread) | A natural-language instruction compiled into one of 5 typed directive kinds (§34.3–§34.5): an exact action, broad guidance — a typed preference for the incident's next run, never a command (§34.4) — a close, a question or a contract change |
| Amend the contract's guardrails | The `AMEND_GOAL_CONTRACT` directive + explicit confirmation | A versioned contract revision `N → N+1`; horizon, objective and baseline immutable (§34.6, §10.4) |
| Roll back an executed action | `POST /v1/actions/{action_id}/rollback` | Manual reversal through the same gateway `rollback_action` path (§34.7) |
| Pause, resume or cancel the goal | `POST /v1/goals/{id}/pause` / `/resume` / `/cancel` | Goal lifecycle controls (§9.7; summarised in §34.7) |
| Read everything | Console (§22), trace (§24), summary (§9.6) | Deterministic projections; no authority to act |

And Margvia holds four speech acts toward the principal, all fired by code — the model authors prose in exactly one
of them, inside a schema, and never decides that any of them is sent:

- **"I need you"** — an `InterventionRequest` (§34.2), opened when autonomous progress on an incident is impossible.
- **"I acted on my own"** — a `DecisionNotice` (§34.8), announcing an executed action or a rollback after the fact.
- **"Here is how the store is doing"** — the morning brief (§9.3.1), written at the end of every daily review
  whether or not the review planned anything; its headline and paragraphs are the model's, bound to a schema and to
  the identifiers of the run's own context, and it gates nothing (§7, principle 21).
- **"Something happened that you must know"** — the sold-out notice (`STOCK_EXHAUSTED`, §34.8): a business fact
  projected from persisted documents when a storefront purchase leaves a product at zero, sent without an agent run
  and without a model call.

Three boundaries frame the whole section:

1. **The primary interface is not a chatbot.** The intervention thread is a bounded channel for exceptions and
   amendments, compiled into closed intents. A free-form, read-only business Q&A surface is a non-goal for the MVP
   (§6); if ever built it would be a deterministic projection with no authority to act.
2. **No per-action approvals.** An intervention request is not an approval gate: it is opened only when an incident
   has reached a state the agent cannot advance alone (`POLICY_BLOCKED`, a recoverable `FAILED`). The merchant may
   ignore it — it expires at the horizon end — and the goal's other work continues. `approvals_required` in the goal
   summary is 0 by construction (§9.6). The one hand-off that does wait for the merchant — a `request_restock` the
   agent executed, which becomes real only when the owner places the order with the supplier — is shown as a
   "Your call" card on the decision (§22.3), not as an approval: the units are already counted in the forecast.
3. **A directive is a cause, never an authority.** The confirmed `GoalContract` revision loaded for the run is the
   only authority the policy gate receives. What a directive can never do is enumerated in §34.9.

Every artifact in this section carries the full causal envelope (`correlation_id`, `root_trigger_id`,
`causation_ref`, `goal_version`) and the document envelope (`store_id`, `_version`, `_updated_at`), so a merchant
conversation is reconstructable in the incident trace exactly like any autonomous decision (§24).

### 34.2 Intervention requests — when Margvia asks

When Margvia cannot advance a situation on its own — every plan removed by the gate, or a run that failed in a
way a human can undo — it stops and asks. The ask is a document before it is a message: an `InterventionRequest`
is the mandatory business artifact persisted *before* any best-effort notification, so it is waiting in the
Console thread whether or not any message got through. Its schema
(`margvia_domain.intervention.InterventionRequest`):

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

> **Pending (v4):** a plan execution failure (`FAILED_EXECUTION`, §17) closes its incident `FAILED` *without*
> `evidence.recoverable` and without opening a request, so the merchant's only recourse is `ACCEPT_AND_CLOSE`.
> This specification requires it to open a `RECOVERABLE_FAILURE` request exactly as `FAILED_SCHEMA` does, and requires the replan-cap
> `FAILED` path to open a `REPLAN_EXHAUSTED` request — the reason exists for this and is currently unreachable.

### 34.3 Merchant instructions — the durable message

Merchant input enters through exactly one door: `POST /v1/incidents/{incident_id}/messages` (202) — in the
Console, the "Tell Margvia what to do" box on the decision page (§22.3.1). One door is what makes the audit
trail below possible: no instruction reaches the agent by another path, and every one of them is recorded
whatever becomes of it. The command is `MerchantMessageCommand`:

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

The owner writes in their own words — English or Spanish, a command or an opinion — and this stage's only job
is to turn that into exactly one typed intent, or to say precisely what is missing. The owner never has to
learn Margvia's vocabulary; past this stage, no gate, planner or executor ever sees theirs (§34.9).

Compilation is one of the seven LLM stages (§15.2): the **Incident Directive Compiler**, invoked through the same bounded
`StageInvoker` as every other stage, under its own workflow run (`trigger_type = "merchant_instruction_compile"`,
`causation_ref = {merchant_instruction, id}`), with its own model-call records and cost rolled into the goal (§24).
The stage receives only structured context: the source text, the ≤ 4 prior instructions of the chain, the store's
entities, the goal's `allowed_actions` and constraints, and the incident's status, signal type and evidence. Its
prompt template is `incident_directive_compiler` (version `v2`); its output schema is `DirectiveCompilation`:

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

**Guidance or command — the compile rule.** Most of what a merchant writes into the thread is not a tool call.
"Lower prices", "Baja los precios", "don't touch the prices" name a method, a direction or a strategy without the
target and parameters a tool needs, and the compiler treats them as information for the next decision, never as an
exact action with fields missing:

- A representable method, direction or strategy without exact action parameters compiles to `REQUEST_REPLAN` for
  `CURRENT_INCIDENT_NEXT_RUN`, carrying the named tool(s) in `preferred_tools`. Guidance is a preference: it steers
  which tools the next run considers first; it commands no parameters and no target.
- A negation of such guidance ("do not lower prices", "sin bajar precios", "try another approach without changing
  price") compiles to `REQUEST_REPLAN` with the tool in `excluded_tools`, never in `preferred_tools`. The negation
  must bind to the guidance verb inside one clause: "Do not wait, reduce prices today." asks for lower prices, and
  its leading "do not" is not an exclusion.
- Preferences name only tools the active goal allows: guidance toward a tool outside `allowed_actions` compiles to
  `UNSUPPORTED` (`UNSUPPORTED_ACTION`) on the deterministic backend, and whatever a model answers, a preferred tool
  outside the allowlist is refused `GOAL_AMENDMENT_REQUIRED` at dispatch (§34.5) — a temporary preference is not a
  persistent goal rule and cannot widen one (§34.9).
- One exact action with a concrete target and its parameters ("Change price of Silk Finish Hair Oil to $10",
  "Request 20 Hair Oil units with a two-day lead time") compiles to `EXECUTE_ACTION`.
- An unmistakably exact action missing required facts compiles to `NEEDS_CLARIFICATION` with the closed
  missing-field paths (a restock without units → `directive.parameters.units`; a price command whose destination
  price cannot be read → `directive.parameters`). `NEEDS_CLARIFICATION` is reserved for that case and for another
  directive whose required fields cannot be inferred safely.
- Genuinely unsupported or ambiguous intent keeps its terminal outcome: `UNSUPPORTED` with `UNSUPPORTED_ACTION` or
  `UNSUPPORTED_GOAL_CHANGE`; a bare "do it" is `NEEDS_CLARIFICATION` with `AMBIGUOUS_INTENT` on `directive.kind`.
- Downstream, the planner receives the typed `preferred_tools` / `excluded_tools` and nothing else of the message:
  the sentence is persisted on the instruction and shown in the thread, and reaches no other prompt, gate or
  executor (§34.5, §34.9).

The rule lives in three places that the battery keeps in lockstep: the stage prompt (`incident_directive_compiler.py`,
which states the guidance, negation and exact-action rules to the real model), the deterministic backend's parser
(`llm/fake.py`: `_compile_price_intent`, `_PRICE_GUIDANCE_POSITIVE`, `_PRICE_NEGATION_PATTERNS`), and the
`incident_directives` eval suite — `id-010` ("Baja los precios." → `REQUEST_REPLAN` preferring `update_product_price`,
with `directive.parameters` forbidden), `id-002` ("Try another approach without changing price." → `REQUEST_REPLAN`
excluding `update_product_price`), `id-008` (an exact restock without units → `NEEDS_CLARIFICATION`,
`directive.parameters.units`), `id-001` and `id-007` (exact restock → `EXECUTE_ACTION`, no bypass field).

Stated limits of the deterministic backend, so that nobody reads more into the local demo than it proves: its
guidance vocabulary covers price guidance (positive and negated) and the restock or no-price preferences attached
to a "try another approach / replan" phrasing — broad guidance toward another tool ("pause the campaign") is parsed
as an exact action without parameters and stops at `NEEDS_CLARIFICATION` (`directive.parameters`); guidance that
names a product but no price ("Baja los precios de Silk Finish Hair Oil") resolves the SKU, finds no destination
price and stops at `NEEDS_CLARIFICATION` (`MISSING_ACTION_PARAMETERS`), where the prompt asks the real model to
prefer `REQUEST_REPLAN`; and a compound instruction ("restock and lower prices") keeps one intent — the price
guidance wins and the restock is dropped, although the schema admits up to five preferred tools. These are limits
of the parser, not of the contract; the contract is the prompt, the schema and the eval cases above.

Compilation outcome → instruction status: `READY` → `VALIDATED` (dispatch is enqueued in the same operation);
`NEEDS_CLARIFICATION` and `UNSUPPORTED` → the terminal statuses of the same names, with the reason code recorded;
a schema violation after the repair → `FAILED_SCHEMA`; any other stage error → `FAILED` with code `INTERNAL_ERROR`.
On the deterministic backend the fake model parses the same instruction texts into the same typed directives, so
the entire path — compile, validate, dispatch, directed run — is exercised bit-for-bit in gates and evals with zero
network calls (§27). What the thread shows the merchant of a compilation — and what it does not yet show — is
§22.3.1's.

### 34.5 Deterministic validation and dispatch

Between "send" and anything happening, the owner's instruction is checked against the store as it is now,
never against the world as it was when the sentence was typed; a refusal comes back as a reason code the thread
can show, not as silence.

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
   `GOAL_AMENDMENT_REQUIRED` (the merchant is told to widen the contract first, not slipped past it). An excluded
   tool is not checked against the allowlist: an exclusion can only shrink the next run's choices, never widen them.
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
  verification contract for the incident, else a closed per-signal-type fallback table (below); no resolvable
  policy ends the run `NO_VERIFICATION_POLICY` and nothing executes. The plan then traverses **the same machinery
  as an autonomous plan**: deterministic simulation seeded from business identity (§16.2.1), the nine-rule policy
  gate (with strict-improvement SKUs for inventory incidents, §16.3), the Risk Auditor, and the outcome-memory
  guard — a directed repeat of a call the goal already verified `HARMFUL` is removed by `REPEATS_HARMFUL_ACTION`
  exactly like an autonomous one (§15.6). A gate rejection sets the incident `POLICY_BLOCKED` and opens a new
  `POLICY_BLOCKED` intervention request carrying the exact reason codes and evaluated values — the conversation
  loops back into the thread with the verdict on the record. Success executes through the Tool Gateway, schedules
  verification, and fires the `ACTION_EXECUTED` notice (§34.8).
- **Request replan** — the incident takes the merchant edge to `REPLANNING` (incrementing the shared
  `replan_count`) and records the instruction as `active_instruction_id`; a **full bounded run** through the whole
  graph executes on the same incident, under the instruction's `operation_workflow_run_id`, with the typed
  `preferred_tools` / `excluded_tools` carried on the trigger. The preferences shape the run in exactly three
  places, all code: the planner's context lists `eligible_actions` with the preferred tools first and the excluded
  tools removed, beside the typed `preferred_tools` and `excluded_tools` themselves and never the merchant's
  sentence (§15.4); after the planner answers, any candidate naming an excluded tool is dropped before simulation
  (a `NO_ACTION` candidate survives); and nothing else changes — the gate, the auditor, the memory guard and the
  ranking still decide, and the goal is not mutated. A preference is a hint the planner may follow; an exclusion is
  enforced. On the deterministic backend the fake planner reads eligibility, not order, so locally a preference
  changes a run only through what it excludes.
- **Amend goal contract** — handed to the amendment workflow (§34.6); the instruction parks at
  `AWAITING_CONFIRMATION`.

The operational run's outcome maps deterministically onto the instruction: `REJECTED_POLICY` /
`REJECTED_AUDIT` when the merchant's requested course was removed by the gate or the auditor (the instruction's
`code` is the first of the rejected plans' policy reason codes in sorted order, and `result_refs` names every plan considered), `APPLIED` when the run
executed or deliberately concluded `NO_ACTION` with nothing rejected, `FAILED` otherwise. `result_refs` also
carries `agent_run_id` (the operation run) and `selected_plan_id`, so the decision a replan produced is
addressable from the instruction. Completion clears `active_instruction_id` and marks the linked intervention
request `ANSWERED`.

**The directed run's verification.** `resolve_directed_verification(store, incident_id, signal_type)` prefers the
newest persisted plan on the incident that carries a valid `verification` contract; when none does, it answers from
`_SIGNAL_VERIFICATION_FALLBACKS`, a closed table with one entry per signal type: `inventory_plan_at_risk` →
`stockout_probability` decrease past `0.40` over 6 hours; `overstock_risk_detected` → `days_of_supply` decrease
past `30.0` over 1 day; `conversion_drop_detected` → `conversion_rate`, `checkout_friction_detected` →
`checkout_completion_rate` (increase, 100 sessions); `margin_floor_at_risk` and `campaign_underperforming` →
`gross_margin_pct` (increase, 6 hours); `bundle_opportunity_detected` → `net_revenue` (increase, 1 day). The
campaign entry deliberately does not name `campaign_incremental_profit`: the principal mitigation of an
underperforming campaign is `pause_campaign`, the snapshot projects only active campaigns, and a metric scoped to
the paused campaign becomes unreadable the instant the directive executes — where `read_metric`'s single-campaign
fallback (§9.5) would then answer with a sibling's losses and roll back the pause the merchant asked for. The
invariant test `test_no_directed_fallback_verifies_on_a_metric_its_own_mitigation_destroys`
(`services/agent_runtime/tests/test_directed_intervention_run.py`) holds every entry of the table to a metric its
own mitigation cannot make vanish, and its sibling reads the resolved campaign fallback off a post-pause snapshot
that still carries an unrelated campaign bleeding money and asserts the read is neither missing nor that campaign's.

The `increase` entries carry `success_threshold: 0.0`. `decide_outcome` compares the **absolute** observed value
with the threshold before it looks at the baseline, so for those five entries any non-negative observation is
`SUCCESS` and the `HARMFUL` comparison is never reached: they are readable reads, not pass/fail reads. This is
deliberate and stated: the resolver's signature has no goal to read a floor from, and for a merchant-directed
action "never rolled back" is the safe failure mode. The planner's own plans, which do have the goal, verify a
pause against the real `minimum_gross_margin_pct`.

> **Pending (v4):** a goal-aware directed fallback. `resolve_directed_verification` must receive the goal (or the
> run's context) and set the campaign and margin fallbacks' `success_threshold` to
> `hard_constraints.minimum_gross_margin_pct`, and the conversion and checkout fallbacks to the detector's own
> resolve thresholds, so that a merchant-directed action is judged against the contract it runs under instead of
> against zero. The resolve thresholds are the same values the hysteresis Pending in §13.4 asks to make a system
> property; this row is the verification side of that concern and does not replace it. The same change adds
> the fallback table (`_SIGNAL_VERIFICATION_FALLBACKS`) to the registry-sync battery (§27) against
> `SIGNAL_TYPES`, so a detector cannot ship without a directed fallback — today nothing guards that table's
> coverage.

### 34.6 Goal amendments — the workflow

The amendment schema — seven amendable `ConstraintPath`s with relaxation directions, three change types, the
`proposed_goal_version == base_goal_version + 1` rule, `horizon_preserved` / `baseline_preserved` locked to
`true` — is specified in §10.4. This subsection specifies the workflow. An amendment is how the owner changes
their mind about a guardrail without abandoning the goal and starting over; it is never applied by the model,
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

Two of the owner's powers need no interpretation at all: undoing one change Margvia made, and stopping the
agent. No sentence, no compilation, no directive — a REST call behind a Console button (`Pause Margvia`,
`Resume Margvia` and, for cancel, `End goal`; §22.1).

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

> **Pending (v4):** `human_interventions` is written on the incident document but not declared on the `Incident`
> model, so typed readers drop it on parse. This specification requires the field declared on the model (or the records moved to
> their own collection) so the trace and the summary read it through the same typed path.

**Pause, resume, cancel.** The goal lifecycle routes (§21) are always available to the principal and take effect
deterministically: a goal that is not `active` stops producing new signals at the materiality gate's first clause
(§13.2) and refuses new operational directives (`GOAL_NOT_ACTIVE`); a `cancelled` or `completed` goal also refuses
message intake and cancels open intervention requests. The full lifecycle — including the enforcement gaps the
runtime still has around in-flight verifications and replans — is specified in §9.7; this section only records that
they are principal powers exercised through the same audited surface.

> **Pending (v4):** pause, resume and cancel are today visible only as the goal document's `status` — they emit no
> event and are not counted in the summary's `autonomy.human_interventions` (which counts manual rollbacks,
> incident intervention records, merchant instructions and confirmed amendments). This specification requires each lifecycle
> command to be recorded on the goal's timeline and counted as a human intervention, so §2.6's promise — every
> human act is counted — holds for all of them.

### 34.8 Outbound decision notices — a decision leaves the product

This is how a decision reaches the owner who is not looking at the Console. The outbound channel is a port
with two messages, both fired by code and never by the model: `notify(InterventionRequest)`
— "I need the merchant" — and `announce(DecisionNotice)` — "I acted on my own", and, for one kind, "something
happened that you must know". Both are outbound-only and best-effort: the decision, or the fact, is already
persisted when either is called, so a failed send can never alter it (§7, principle 12). The notice is a design
extension recorded in `docs/telegram-channel.md`; its scope here is normative.

`DecisionNotice` carries `{incident_id, goal_id, kind, headline, detail, console_url, correlation_id,
occurred_at}` with `kind ∈ {ACTION_EXECUTED, ROLLED_BACK, POLICY_BLOCKED, STOCK_EXHAUSTED}` (4 kinds).
`occurred_at` is business time (§23). Three kinds announce a decision; the fourth announces a business fact. The
trigger points are exactly four, all in code:

| Kind | Fired by | Only after this is persisted |
| --- | --- | --- |
| `ACTION_EXECUTED` | the runner, on the autonomous and the merchant-directed path | the incident is `MONITORING` and its verification is booked |
| `ROLLED_BACK` | the verifier, after a `HARMFUL` or `POLICY_BREACH` rollback | the compensating `rollback_action` ledger rows exist; sent whether or not every reversal succeeded (then appends "Rollback status: FAILED") |
| `POLICY_BLOCKED` | `create_intervention_request(..., channel=)` | the intervention request document |
| `STOCK_EXHAUSTED` | the agent runtime's push handler, on the `stock_exhausted` trigger — no ADK run, no model call | the exhausting `order.created` event and the open inventory incident it names |

**The sold-out notice is a fact, not a decision.** When a storefront purchase leaves a SKU at zero — an ingested
`order.created` whose payload carries `inventory_available_after == 0` — the signal worker publishes one extra
`business-signals` message with `trigger_type: "stock_exhausted"` from the same post-commit loop as its signals,
inside the event's idempotency marker, from the purchase's own envelope: `root_trigger_id` = the event id (a
storefront purchase is a root event, so this is also its root), the purchase's `correlation_id`, no `causation_ref`,
and no signal or incident id (§12.3, §12.4, §19.3). `stock_exhausted` is not a `TriggerType`: the runtime's push handler answers it before any bounded
run would start — `notices.announce_stock_exhausted` reads the exhausting event (the order id and SKU), the most
recently opened `inventory_plan_at_risk` incident whose status is one of the six that still hold resource
locks (`OPEN_INCIDENT_STATUSES`, §18.1) and whose `entity_ids` name the SKU (no other incident
family qualifies: only that one makes "Margvia flagged the stockout risk and is handling it" true), the product's
name, and the incident's latest `SUCCESS` `request_restock` ledger row (`parameters.units` and the ETA of the
inbound lot recorded on `after_state`), and builds:

```
<product name> is sold out

0 units left after order <order_id>.
Margvia flagged the stockout risk at <incident.opened_at> and is handling it (<incident status>).
A restock of <units> units is already requested, arriving <eta>.      ← only when the ledger row exists

<console_url>/console/decisions/<incident_id>
```

Every line is a persisted field; a missing restock simply drops its line. The notice is deduplicated twice: the
push handler's delivery claim (`stock_exhausted:{event_id}`, the same `agent_run_deliveries` lease every push
delivery holds when the envelope carries a `messageId` — the local bus envelope carries none, so locally only the
second guard applies), and one notice per incident — an incident whose `notifications[]` already holds a
`STOCK_EXHAUSTED` entry is never told twice, whatever the order in which the agent's own `ACTION_EXECUTED` notice
arrived (the entry is the guard, §24.4; the `stock_exhausted.*` log events that record each outcome are listed in
§28). The handler closes the claim and answers 200 with `NOTICE_SENT` or `NOTICE_SKIPPED` and an empty
`workflow_run_id` (§21, §26), and never raises: nothing here is a
decision, and the signal worker's processed-event marker already guarantees a replayed purchase publishes nothing.
The executed restock the notice names is handed to the owner on the decision page as a "Your call" card (§22.3),
because a `request_restock` becomes real only when the owner places the order with the supplier (§17.1).

Stated limits of the sold-out notice — the accepted release debt of `docs/release-debt.md` row 2 (§29.2): it requires an open inventory incident for the SKU — a purchase that
exhausts a product the inventory detector never flagged (a zero-velocity SKU) is logged
`stock_exhausted.no_incident` and nothing is sent, because there is no document to persist the notice on; and only
storefront purchases carry `inventory_available_after`, so scenario orders exhaust stock silently (the worker
publishes no trigger for them). In the trace, the notice is ranked with the post-verdict notices — after
`verification_result` — like a `ROLLED_BACK` notice, even when it was persisted before the incident's own
`ACTION_EXECUTED` entry.

> **Pending (v4):** a store-level notification read-model, so that a stockout with no open incident and a
> scenario-driven exhaustion are told to the owner and persisted somewhere the trace can show; today the
> incident document is the only home a notice has.

What deliberately does **not** notify: `NO_ACTION` decisions, `RECOVERABLE_FAILURE` requests (opened without a
channel), incident-less runs (goal activation, the daily review — its account of the store is the morning brief,
§9.3.1), gateway compensation, merchant manual rollbacks, and internal rollbacks. The channel announces autonomy
exercised on an incident and the one business fact above, nothing else.

**Message text is a deterministic projection** over persisted artifacts (§24.10) — the executed plan's typed steps
(`tool · key value · key value`), the verification's metric, expected direction, threshold and `business_due_at`,
the verdict with observed-vs-baseline values, each reverted ledger row, the request's reason codes and evaluated
values, and for the sold-out notice the order id, the incident's `opened_at` and status and the restock row. No
model call, no invented number; the merchant-facing subject line per signal type comes from the `SIGNAL_SUBJECTS`
registry (7 entries, kept in lockstep with `SIGNAL_TYPES` by the registry-sync tests, with the raw signal type as
fallback). Every message is plain text and ends with the deep link `{console_url}/console/decisions/{incident_id}`
— the reply path is always the Console thread.

**Delivery is one attempt, outcome persisted.** `ChannelDelivery` records `channel`, `status ∈ {SENT,
AVAILABLE_IN_THREAD, FAILED}` and `external_ref`. Announcements append one entry per attempt to
`incidents.notifications[]` — `{channel, status, external_ref, kind, at[, error]}` (error text capped at 300
chars) — written with bounded CAS retries and never failing the run; requests persist theirs on
`intervention_requests.channel_delivery`. The incident trace surfaces each entry as a `notification_sent` stage,
ranked after its cause (§22.4, §24); the Console labels a decision notice by its kind token and the sold-out notice
"Owner told: product sold out". This is how "Margvia told the merchant" becomes auditable evidence rather than a
side effect. The Overview reads the same persisted outcomes into a transient delivery receipt — one bubble per
outcome that arrives after the page's first snapshot, truthful per channel outcome, never replayed and never
resent — specified with its limits in §22.2; the receipt reads channel and status only, so a `STOCK_EXHAUSTED`
outcome is announced there as a message about the incident it hangs on, not as the sold-out fact.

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
`NO_ACTION`; a sold-out notice without an open inventory incident or for a scenario order (above); per-merchant
routing or multiple chats (one chat id per deployment).

### 34.9 What a directive can never do

This is what makes the channel safe to hand to an owner under pressure: nothing said in the thread moves the
line drawn at activation, and only a confirmed amendment moves it at all — a separate, explicit act (§34.6).
The strongest statement of the principal–agent boundary is not the model's judgement and not a sentence in a
prompt; it is what is absent, by construction, from every schema in this section:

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
  `GOAL_AMENDMENT_REQUIRED`; the only way to widen the action space is a confirmed amendment. Guidance can prefer
  only tools the goal already allows — a preference reorders the next run's eligible tools inside the allowlist and
  an exclusion removes from it; neither adds a tool, relaxes a constraint, or outlives the run it was compiled for
  (§34.4, §34.5).
- **No stale application.** Every hop pins incident, goal-store and goal-business versions; anything that moved
  refuses with a `STALE_*` code and the merchant re-reads before re-asking.
- **No raw text downstream.** Merchant text is persisted verbatim and handed only to the compiler stage; no
  executor, gate or store write ever receives it — and neither does the planner: a replan the merchant's guidance
  caused sees `preferred_tools` and `excluded_tools`, never the sentence that produced them. Adapter references
  live in `channel_context` and never reach the model or the executor.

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
10. Guidance is a preference that causes a decision, never a command that bypasses one: a representable method,
    direction or strategy without exact parameters compiles to `REQUEST_REPLAN` with typed `preferred_tools` /
    `excluded_tools` (a negation bound to the guidance verb excludes; a negation in another clause does not); an
    exact action with target and parameters compiles to `EXECUTE_ACTION`; an unmistakably exact action missing
    required facts stops at `NEEDS_CLARIFICATION` with closed missing-field paths; a preferred tool outside
    `allowed_actions` is refused `GOAL_AMENDMENT_REQUIRED`; the replan runs once on the same incident under the
    shared `replan_count`, with the typed preferences and no `source_text` in the planner's context, every
    candidate naming an excluded tool dropped before simulation, and the open request answered; the directed
    run's fallback verification never names a metric its own mitigation makes unreadable.
11. The owner is told when a product sells out, from persisted facts only: exactly one `stock_exhausted` trigger
    per exhausting storefront purchase (none for a purchase that leaves stock, none for a scenario order, none on a
    replay), exactly one `STOCK_EXHAUSTED` notice per open inventory incident naming the SKU (none when no such
    incident exists), its text projected from the order id, the incident's `opened_at` and status and the executed
    restock's units and ETA, its delivery persisted on `incidents.notifications[]` and shown in the trace as "Owner
    told: product sold out", and the handler never raising; the executed restock is handed off as a "Your call"
    card built from the action's persisted parameters and lot.

Evidence on `main`: unit and integration tests in `services/agent_runtime/tests` (`test_intervention_dispatcher`,
`test_intervention_endpoints`, `test_directed_intervention_run` — including the fallback-table invariant and the
post-pause read — `test_replan_context`, `test_fake_llm` — the guidance, negation and exact-command cases —
`test_decision_notices`, `test_stock_exhausted_notice`, `test_telegram_channel`), `services/signal_worker/tests`
(`test_ingest`, the three stock-exhausted publish cases) and `services/commerce_api/tests` (`test_interventions`,
`test_goal_amendments`, `test_narrative_service` — the restock follow-up cases); `packages/domain_models/tests/
test_intervention.py` for the closed preference schema; the `incident_directives` eval suite — 10 deterministic
cases (`id-001` … `id-010`) scoring compiled intent and typed fields with strict keys and `forbidden_fields`, never
prose — inside the 57-case battery (§27); the web `RestockFollowUp.test.tsx`; and the registry-sync tests that hold
the web unions, the notice subjects and the Telegram env-map rule in lockstep with the domain enums.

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

> **Pending (v4):** `decision_reaches_the_store` becomes a matrix over the thirteen write-through tools,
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
merchant claims (§7, principle 10).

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

> **Pending (v4):** the live probe of the two operations not yet exercised against the store — `update_bxgy_discount`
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

## Appendix A — What changed from v2, what changed in v3.1, and what changed in v4.0

This appendix is the document's only changelog. The body of this specification describes Margvia as it
is; the history of how it got there lives here, and nowhere else. Entries cite the pull requests of the
product repository.

A.1–A.5 come from the v2.0 → v3.0 pass (PRs merged 2026-08-22 through 2026-08-27; the v2.0 baseline is
2026-08-19, and a few load-bearing changes predate the PR series as direct commits), with two entries
kept where they landed: #55 amended A.3's tool-count row and #56 added A.4's store-reversal entry when
those pull requests patched the v3.0 file in place. A.6 records the move from v3.0 to v3.1 (#53–#57,
merged 2026-08-29 as one linear stack). A.7 records the move from v3.1 to v4.0 (#65–#75, merged
2026-08-30, carrying the work of #62–#64, which were closed rather than merged).

A.5 is the one subsection here that is not history. It is rebuilt at every revision from the document's
own `> **Pending (v4):**` callouts and consolidates every open requirement — what is missing, the
section or sections that own it, and what unblocks it. It is the section a reader consults to know what
is **not** built; everything outside it reads as implemented and true on `main`.

"v2" below means the original 2026-08-19 specification: several PRs amended the v2 file in place (#7,
#16, #18, #20, #21, #23, #25, #40), and v3 integrates those amendments into the prose rather than
leaving them as appended patch notes. v2.0, v3.0 and v3.1 are archived under `docs/archive/`; they
remain the historical record, and this document is the authority.

Entries are grouped by theme, then ordered by the section that now carries the behaviour; A.6 and A.7
list their pull requests first and are then grouped by section.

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
- **§15.3 — Model backends.** v2 named only Vertex. v3 named `fake`, `litellm` and `vertex`; v4.1 corrects
  the execution boundary: runtime settings and the production factory accept only the two real providers,
  while `FakeGeminiLlm` is privately injected by gates and evals. The per-stage reasoning-effort requirement
  remains unchanged (litellm backend commits `9a27f66`…`25c03c9`; real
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
| §8 | one model row (Vertex) | two runtime-provider rows: submitted Vertex / development litellm, plus a separately injected test double | #26, v4.1 runtime-boundary correction |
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

### A.5 Pending in v4

Every `> **Pending (v4):**` callout in this document, consolidated: **61 callouts, 44 topics — one row
per topic**, and a topic whose callouts sit in several sections is one row listing every home (the home
that carries the full statement is marked). A pending item is a requirement of this specification that
is not yet implemented on `main`; the body never mixes pending behaviour into implemented text. Each
item is removed by the pull request that implements it, which updates this table in the same change.

| Pending item | Carried in | What unblocks it |
| --- | --- | --- |
| Terraform applied to a real project: the stack is committed and `terraform validate` passes, but no GCP resource exists and no real Gemini call has been made — every real-model run to date used the development `litellm` backend | §3, §19.2 (home), §30 | The GCP day (`docs/gcp-connection.md`, `infra/deploy/deploy.md`): apply, deploy, Vertex smoke run, evals `--backend vertex` — the submission's hard eligibility requirement and the precondition of every "runs on GCP" claim in this document |
| Per-stage reasoning effort on Vertex: the table is bound only on the LiteLLM development adapter, and there only for the six stages `STAGE_REASONING_EFFORT` lists — `MorningBriefWriter` has no entry and runs at the provider's default, while the Vertex path sets temperature only | §8, §15.3 (home) | Adding the brief writer to that table and binding the whole column to Vertex `ThinkingConfig` per stage, verified by the GCP-day Vertex smoke; a submission prerequisite |
| One production review instant: three clocks describe it today — the Cloud Scheduler default fires the review at 09:00 UTC (`daily_review_schedule`, `0 9 * * *`), the Console's `_next_daily_review` projects the next review at UTC midnight, and the business day opens at 08:00 (`OPEN_HOUR`) | §9.3 (home; cross-referenced from §23) | Aligning `daily_review_schedule` with `OPEN_HOUR` and deriving the Console's projection from that schedule — a settings value the Terraform variable also feeds — so production and the Lab share one boundary and the dashboard never names an instant the scheduler does not keep |
| **Verification defect, open.** An entity-scoped read must fail closed: when none of the plan's named entities is observable the read is `INCONCLUSIVE`, never a sibling's value. Today `read_metric` answers a `campaign_incremental_profit` read whose named campaign has left the snapshot with the single remaining campaign, so a sibling's losses can judge a pause `HARMFUL` and roll it back — re-activating, on the verifier's authority, the money-losing campaign the agent or the merchant deliberately stopped. On a strategic run the fallback is the only way a campaign read is ever answered | §9.5 (home), §16.1, §31.2 | The plan validator below: the rule cannot be written inside `read_metric`, because the verification carries the signal's ids rather than the plan's — it needs the plan's entity ids, and their kind, recorded next to the metric on the scheduled verification |
| Runtime honours `paused`/`cancelled`: the verifier and the plan-execution route must refuse replans and new tool executions under a non-active goal (rollback of a harmful action remains allowed) | §9.7 | A goal-status preflight in the verifier's decision branch and in the execution route; today the agent runtime never reads the goal's status, so a verification scheduled before a pause can still trigger a replan that executes new tools |
| Goal completion at end of horizon: at the first evaluation past `horizon.end_at` on the business clock, emit `goal.horizon_ended`, write the goal `completed`, materialise the §9.6 summary once and stop starting new autonomous runs (in-flight verifications complete; rollback rights unaffected) | §9.7 | A completion hook driven by the horizon check through the §9.3 gate; today the summary stays `partial` on demand and the reactive loop keeps running |
| Inventory spend guardrail: `hard_constraints.maximum_inventory_spend` (USD, optional; absent means unlimited only for backward compatibility of already-seeded contracts, and the compiler should propose a default) and policy rule 10 `INVENTORY_SPEND_EXCEEDED` — the projected restock cost (`units × unit_cost` summed over the plan's `request_restock` steps, plus inbound lots already committed within the goal) must not exceed the remaining inventory budget. Validation must also reject a negative value with `INVALID_BUDGET` semantics and list the field among the amendable paths with relaxation direction `increase`. Not implemented anywhere today: the money a restock commits is bounded only by the parameter model (`units ≤ 10,000`, `lead_time_days ≤ 7`), the product-active precondition and the goal allowlist | §10.2, §10.3, §16.3 (home), §17.7, §25 | An ordinary feature change through the tool/policy fan-out: the contract field and its compiler default, the gate rule with its reason code, the restock-cost projection — which also settles whether the simulator prices the purchase into `expected_downside` (§16.2.2) — policy-compliance eval cases and Console wording |
| `UNREGISTERED_ACTION` narrowed to the thirteen merchant-grantable tools: the rule checks the full 14-name `TOOL_NAMES` registry, so it alone does not stop a contract posted directly to `POST /v1/goals` from naming the system-only `rollback_action`. What keeps that tool out of a goal today is type-level, at every writer of `allowed_actions` — the compiler's `CompiledContract` (§9.1), `ADD_ALLOWED_ACTION` / `REMOVE_ALLOWED_ACTION` (§10.4) and `EXECUTE_ACTION` (§34.9) | §10.3 | Narrowing the rule to `COMPILER_ALLOWED_ACTIONS`, so the deterministic rule engine states the same boundary the three type-level guards already enforce |
| Unclamped `available_inventory(on_hand, reserved)` helper: exported by `margvia_forecasting`, unused by the live perception path, and returning `on_hand − reserved` without the `max(…, 0)` clamp | §11 | Aligning the helper with the normative availability projection, or removing it, so the codebase names no formula the normative one contradicts |
| Evidence map on the `DetectorRun`: a suppressed evaluation persists `observed_value`, `threshold_value` and `estimated_impact` only | §13.2 (home), §25 | Persisting the same evidence dictionary a triggered evaluation carries, so the Console can show *why* nothing was material with full numbers |
| Hysteresis as a system property: bind the committed `resolve_*` values as the code-enforced minimum `success_threshold` per signal type at plan validation | §13.4 | A plan-validation floor per signal type, so hysteresis is a property of the system rather than a convention of the planner and no model output can weaken the resolution bar |
| Merchant release directive for the outcome memory: an explicit "I accept this risk, try again" that releases a barred `(tool, entity, direction)` early, recorded as a human intervention | §15.6 | A new closed directive kind through the §34 channel; until it exists the bar is released only by `environment` attribution and has no bypass |
| **Verification defect, open.** A deterministic validator on the plan: `PlannedVerification` validates metric names and shapes only, and nothing in `PlannedPlan` couples `primary_metric` to the plan's own steps, so the rule holds by prompt alone — a model that ignores the instruction produces a plan the schema accepts, and only the verifier's read reveals it | §16.1 (home), §9.5 | A validator that rejects (a) a metric the steps make unobservable — `campaign_incremental_profit` on a plan with a `pause_campaign` step — and (b) an entity-scoped metric whose entity no step touches, entering the single §15.3 repair retry at proposal time or rejecting the plan before simulation, and recording the plan's entity ids on the scheduled verification so the read above can fail closed |
| Autonomous stop-selling: `update_product_status` selectable on its own under a merchant rule — a shortfall cost per unit (a merchant rule; whether it lives in the goal contract or only in the store configuration is open; default zero, so every score stays as it is), an expected-shortfall term in the effect model that every inventory plan pays, and a detector for a paused product that has recovered cover for the horizon (the way back on sale). A plan whose only step is the pause never scores above zero, so with the test double the tool executes only by `EXECUTE_ACTION` directive; nothing reserves it for the merchant | §16.4 (home), §16.2, §14, §17.1 | The product owner's approval of the design under review (a design note, its spec still to be written under `docs/superpowers/specs/`) once its effect on the `weekly_autopilot` week's scores is examined; then the simulator, contract compiler, detector and fake-planner fan-outs, `pl-013-inventory-stop-selling` flipping to selected plus a reactivation case |
| `FAILED_EXECUTION` recovery: a plan-execution failure must open a `RECOVERABLE_FAILURE` intervention request and set `evidence.recoverable`, exactly as `FAILED_SCHEMA` does; the replan-cap `FAILED` path must open a `REPLAN_EXHAUSTED` request — a reason code that is declared and currently unreachable | §17.6, §34.2 (home) | Wiring the two request-opening paths in the runner and the verifier; today the merchant's only recourse after a mid-execution failure is `ACCEPT_AND_CLOSE` |
| Ledger back-fill: the verifier must write `verification_status` and `observed_result` onto the action rows it judged | §18.3 | A verifier write-back so a ledger row alone answers "did it work"; until then the join runs through `verifications.action_ids` |
| Inbound W3C `traceparent` extraction on HTTP hops (agent runtime → Commerce API plan execution, Commerce API → agent runtime compile proxy): outbound propagation is written and tested, but the inbound handlers never call the existing `extract_context`, so cross-service HTTP continuity is by ids only | §19.6 (home), §24.3 | Wiring `margvia_obs.extract_context` into the internal HTTP handlers the way bus pushes already attach `attrs_extract`, verified against Cloud Trace on the GCP day — or correcting every "agent-run and tool-execution spans share one trace" claim to the id-joined model |
| Two missing Firestore composites: `detector_runs` by `store_id` ordered by `evaluated_at` descending (`GET /v1/detector-runs`; the existing three-field composite cannot serve it without a `detector_name` equality) and `campaigns` by `store_id + status` ordered by `campaign_id` (the sandbox catalog's active-campaign listing). Both are shipped queries that would fail on Firestore | §20 | Adding both to `firestore.tf` and extending `tests/test_registry_sync.py` to enumerate every equality + `order_by` query the services issue, so the next gap fails a test instead of a demo |
| Committed OpenAPI dump per service | §21 (home), §26 | Committing `app.openapi()` output for the three services, or keeping the reproducibility claim that references a committed schema out of §26 and every submission document |
| Deployed-demo authentication: commerce-api's `/internal/*` surface honours an unverified bearer branch, so under `MARGVIA_MODE=gcp` an unauthenticated caller would reach `POST /internal/actions/{tool_name}` and its siblings on the public URL; and the public write routes (`/v1/orders`, the other commerce-event ingestion routes, scenario and sandbox controls, goal lifecycle) carry no operator token on a world-reachable demo | §21 (home), §26, §30 | A per-service internal-auth predicate — exact-token comparison, or Cloud Run IAM identity verification — plus an operator token on the public write routes. Both are hard prerequisites of the GCP day, and the first is why real-store mode stays a local-and-tunnelled configuration until it lands |
| Morning-brief card identifiers: each brief card ends with the writing run's `workflow_run_id` in monospace, outside `Technical details`, and `merchant-copy.test.tsx` renders the Goal page with no current goal, so neither the goal card nor the briefs are checked | §22.1 | Moving the identifier behind `Technical details` like every other identifier in the default merchant layer, and rendering an active goal with at least one brief in the merchant-copy test so the rule is enforced there |
| Completed-goal display: once §9.7's `completed` write exists, the Goal page presents the finished goal with its summary instead of returning to the intake; today terminal goals are never displayed | §22.1 | Follows the goal-completion item above |
| A suppressed evaluation on the Overview names the entity it was about: the `DetectorRun` document must persist `entity_ids` (`margvia_detectors.materiality.build_run`). Today the run records the detector, the decision and the reason code but no entity, so `Watching` reads "Inventory risk" where the merchant would read the product — truthful, but coarser than the Scenario Lab's view of the same evaluation | §22.2 | Persisting `entity_ids` on the run and naming them in the panel. The sibling of the evidence-map row above (§13.2), which asks the same document for the *numbers* a suppressed evaluation saw rather than the *entities* it saw them about |
| Delivery receipts on one clock: receipts are ordered on a single clock, so a `POLICY_BLOCKED` receipt can never fall outside the bounded read during a Lab run; a receipt's `kind` is the request's `reason`; two deliveries are two receipts whatever their stamps; the request read filters `store_id` in the query; and the web `OutboundNotification.kind` admits `STOCK_EXHAUSTED` with copy that names the sold-out product. Today the read sorts `sent_at` strings across both clocks, labels every request `POLICY_BLOCKED`, keys on `external_ref or sent_at`, filters the store in memory, and the web type lists three kinds | §22.2 | One read-path change in the dashboard projection plus the web union type |
| Needs-review alignment: the web's `NEEDS_REVIEW_STATUSES` must include "Waiting on your review" exactly as the server's bucket does, so Overview sentences and web badges cannot disagree for `AWAITING_MERCHANT` incidents — today a story awaiting a goal-amendment confirmation appears in neither dashboard block while the operating sentence above them counts it as needing review | §22.2, §24.10 (home) | One web constant plus a registry-sync case covering the closed and needs-review bucket tables on both sides |
| Settled-decision ordering: within one rank, settled decisions order most recent first, so the latest daily review heads the "Reviewed — no action worth taking" rows; today every rank breaks ties on `opened_at` ascending, so the week's first review heads the list | §22.3 | One comparator in the decisions projection |
| `limit` bounds the Decisions page as one ranked list across kinds, with unresolved situations still exempt; today it is applied per kind — up to `limit` recent incidents and up to `limit` strategic runs — so a page can carry twice the requested number of settled rows | §22.3 | Applying the bound after the ranked merge instead of per kind |
| **Verification defect, partially resolved.** A `NEEDS_CLARIFICATION` instruction must still render the compilation's `missing_fields` as merchant questions rather than a bare "One detail is needed". Applied operational instructions now project the bounded run's truthful closed outcome from persisted plan/run records and link to the decision's `#decision-result` anchor; no client inference and no extra model call | §22.3.1 (home), §34.4 | Remaining work is only the clarification-question copy over the closed `missing_fields` list |
| `POLICY_BLOCKED` notice deliveries visible: persisted on the intervention request's `channel_delivery`, they must appear in "Merchant notified" and the timeline exactly like the other kinds; today only the notices appended to the incident's notification records (`ACTION_EXECUTED`, `ROLLED_BACK`, `STOCK_EXHAUSTED`) are visible there, while the Overview's delivery bubbles do read the request's delivery | §22.4 (home), §25 | A read-path change in the trace and notification projection |
| Action-ledger links: the Technical-details Actions section links each executed action to its `/console/actions/{action_id}` ledger record, putting the before/after diff and the manual rollback control one click from the decision; today it is linked only from the Lab run page's tool-calls panel and never from the decision itself, and the marketing ledger panel's links lead to decisions rather than action records | §22.4 | A link in the Actions renderer |
| Reset control parity: the run page's `Reset scenario data` control (inside its Technical details) carries the same destructive warning and two-step confirmation as the scenario card and the clock strip; today it resets in one click | §23 | A confirmation step on one control |
| Final goal report persists in `extended`: today it renders only while the run is exactly `completed`, so continuing the week hides the report | §23 | A run-status condition widened in the Lab run view |
| Scenario duration label derives from the effective time scale and the configured backend: today it states a fixed "About one minute" for every detector scenario | §23 | Computing the label from the run's effective `time_scale` and the configured backend |
| Billing budget enabled on the submission project (`enable_billing_budget` defaults off) | §26 | Turning the Terraform flag on before the GCP day |
| Vertex scoring of the evals: the model-driven suites have never been scored on `--backend vertex` | §27 | Running the suites on Vertex on the GCP day, with the report attached to the submission evidence |
| Commerce API structured events: the service emits no dotted structured events for the operations it owns — at least `goal.activated`, scenario run start and completion, and manual rollback | §28 | Adding the emission calls with the standard dimensions, so the operations layer covers the public service and not only the runtime's view of it |
| Structured-log dimensions: `trace_id`/`span_id` and the model dimensions (`model`, `latency_ms`, token counts, `estimated_cost_usd`, `status`) are declared but bound at no emission site, so the twelve dimensions are artifact-only and must not be claimed as log dimensions | §28 | Binding `trace_id`/`span_id` in the log formatter from the active span, and the model dimensions at the model-call recording site |
| `LICENSE` committed before the repository is made public | §29, §32 | Choosing and committing a license file |
| Committed architecture diagram **image** including the observability layers | §29, §32 | Exporting the Mermaid masters in `docs/architecture.md` to a committed image; the Mermaid sources stay the working masters |
| **Verification defect, open.** A goal-aware directed fallback: `resolve_directed_verification` must receive the goal (or the run's context) and set the campaign and margin fallbacks' `success_threshold` to `hard_constraints.minimum_gross_margin_pct`, and the conversion and checkout fallbacks to the detector's own resolve thresholds. Today `margin_floor_at_risk` and `campaign_underperforming` both fall back to `gross_margin_pct` with `success_threshold` 0.0 — a bar any non-negative margin clears — so a merchant-directed action is judged against zero instead of against the contract it runs under | §34.5 (home), §13.4, §27 | The goal (or run context) reaching the resolver; the resolve thresholds are the same values the hysteresis row above asks to make a system property, and this row is that concern's verification side rather than a replacement for it. The same change adds `_SIGNAL_VERIFICATION_FALLBACKS` to the registry-sync battery against `SIGNAL_TYPES`, so a detector cannot ship without a directed fallback — nothing guards that table today |
| `human_interventions` declared on the `Incident` model: written on the incident document by the manual-rollback route but not declared on the model, so typed readers drop it on parse | §34.7 | Declaring the field (or moving the records to their own collection) so the trace and the summary read it through the same typed path |
| Pause, resume and cancel recorded and counted: today they are visible only as the goal document's `status` — they emit no event and are not counted in the summary's `autonomy.human_interventions`, which counts manual rollbacks, incident intervention records, merchant instructions and confirmed amendments | §25, §34.7 (home) | Goal lifecycle events (or timeline records) plus a summary counting term, so §2.6's promise — every human act is counted — holds for all of them |
| Store-level notification read-model: a stockout with no open incident, and a scenario-driven exhaustion, must reach the owner and be persisted where the trace can show them; today the incident document is the only home a notice has | §34.8 | A notification read-model keyed on the store rather than on the incident |
| Certification matrix and the live probe: `decision_reaches_the_store` becomes a matrix over the thirteen write-through tools, `replace_bundle_product` among them as its own round trip (swap → members read back → rollback → members restored), each row reading its family's fact back out of Shopify before and after the rollback — the frozen 22/22 bundle covers only `update_product_price` (the price read back before and after a rollback) and `request_restock` (an applied transfer receipt on the autonomous decision's row), the other eleven with no live round trip; and the two reversal operations `update_bxgy_discount` (`discountAutomaticBxgyUpdate`) and `delete_inventory_transfer` (`inventoryTransferDelete`) are composed and unit-tested against the recording Admin API fake but never exercised against the development store (`operations.py` marks both *probe pending*) | §35.10 (home), §35.12, §35.1, §30 | Task 9 of the store-reversal plan: the probe against `margvia-dev.myshopify.com`, its findings recorded in `docs/shopify-tools.md` and `operations.py` — settling what the code assumes without a live answer: reactivation through `set_discount_active` after `set_discount_inactive`, `metafieldsSet` with an empty value, the `frontpage` collection after an empty featured order, the `title:` filter of `automaticDiscountNodes`, a second `inventoryTransferDelete` after a lost reply, and whether `inventoryTransferDelete` accepts only `DRAFT` transfers — then the matrix and the re-certification whose bundle replaces the frozen 22/22 and records `CERTIFIED n/n` |

Four of the rows above are defects this revision's review found in behaviour that is built and shipping —
§9.5's entity-scoped read, §16.1's absent plan validator, §22.3.1's thread and §34.5's directed fallback.
They are recorded as open, and nothing in this document describes them as resolved.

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

### A.7 What changed in v4.0

Eleven pull requests merged on 2026-08-30 (#65 → #75; `main` moved from `8ea6302` to `e3a32dc` over
fifteen commits), carrying between them the work of three more that were closed rather than merged.
Where the v3.1 stack came from running the product against a live Shopify development store, this one
comes from running the demo week end to end and watching what the merchant is left holding: a daily
review that produced no words, a marketing budget charged from the store's whole history, changes the
store could see and the Console could not explain, and a business day that started at a different hour
on every surface.

- **#62, #63, #64** — closed, never merged. The three daily-operations branches — the morning brief, the
  goal-scoped marketing ledger, and strategic runs as decisions — were developed in parallel from one
  design note; their commits and the review findings each of them produced reach `main` inside #66's
  squash `6475026`.
- **#65** — one day boundary for every surface: a run day opens at 08:00 UTC and each day's events
  arrive on named Poisson profiles inside it, so the Lab's day cards, the Console's daily sales and the
  morning brief's identity cut days in the same place.
- **#66** — the daily-operations stitch: `MorningBriefWriter`, the goal-scoped marketing ledger,
  strategic runs projected as decisions, and the findings the three branches produced (a business day
  is the run's day, not a UTC calendar day; an inherited-campaign pause verifies on margin rather than
  on the metric the pause itself destroys; a strategic verdict never promises follow-up work that will
  not happen; and one shared rule for "the latest change Margvia made").
- **#67** — every decision card and story header carries the business-time stamp of the incident's
  persisted `opened_at`, formatted by the business clock and never derived in the browser.
- **#68** — broad merchant action guidance compiles into typed `REQUEST_REPLAN` preferences instead of
  falling through, with exact-price execution and clarification preserved and negation bound to the
  price verb inside its own clause, so an opposing or ambiguous instruction is never inverted.
- **#69** — the design note the three branches were built from (`docs/superpowers/specs/`);
  documentation only.
- **#70** — the sold-out notice and the restock hand-off: `stock_exhausted` is answered without an ADK
  run, and an executed `request_restock` projects the owner's own next step.
- **#71** — the goal-compile run is not a decision: it is recorded under `goal_activated` so its model
  calls price with the activation, but it decides nothing about the store, and it had been putting a
  second "Reviewed — no action worth taking" row in the inbox at every activation.
- **#72** — each active situation on the Overview carries the decision's persisted business-impact
  sentence under its headline.
- **#73** — every outbound merchant-message outcome — sent, failed, not connected — appears on the
  Overview as a delivery bubble, with the delivery read bounded.
- **#74** — storefront and Shopify purchases made outside scenario playback appear in the Lab's business
  activity at their persisted business timestamps.
- **#75** — the Overview reads the goal as a four-clause contract, lists how Margvia got here, and adds
  the Today, Stock and Needs-you panels beside a Watching panel, served by the new
  `GET /v1/dashboard/today` and the additive `stockout_risk.tracked_count`.

Four further pull requests fall in the same range and change nothing about the product: #58 is the v3.1
document itself, and #59, #60 and #61 are contributor guidance and a per-machine settings ignore.

One deviation from the archive rule is recorded here, because that rule is what makes this appendix
trustworthy. PR #65 amended the **released** v3.1 file in place — 40 insertions and 16 deletions over 56
lines: §21's `GET /v1/scenarios/runs/{run_id}/events` row; §23's business-clock and day-boundary passages
(the 08:00 reset anchor and the 08:00 → 08:00 day, the day-card assignment of live activity against
`source_context.scenario_day`, the daily review firing on the following 08:00, the playback-log projection,
the per-scenario pacing and the named arrival profiles); and one struck A.5 row, the intraday-profile
pending item that same pull request delivered. `docs/archive/Margvia_PRD_v3.1.md` is therefore the amended
file and differs from what #58 published. v4.0 archives it exactly as `main` carried it, leaves it
unmodified from this point, and restores the discipline the archive rule assumes: a released revision is
not edited, and what would have amended it becomes the next revision instead.

Entries below are ordered by the section that carries the behaviour; each cites its pull request. Where a
pull request amended the v3.1 file in place, v4.0 integrates the amendment into the section's final form
rather than keeping the patch. Four findings of this revision's own review are recorded as `Pending (v4)`
callouts rather than fixed, and are named where they sit.

- **Front matter** — version 4.0; status at `main` `e3a32dc` (2026-08-30); the v4.0 revision focus
  appended to v3.1's and v3.0's (#65–#75).
- **§8** — the locked decisions carry the seventh model stage and the fourth merchant notice kind
  (#66, #70).
- **§9.3 / §9.3.1 — the daily review writes a brief whichever way its gate went.** The signal worker
  publishes the `daily_review` trigger for **both** gate outcomes whenever a goal is active, carrying
  `gate_decision`, `gate_reason_code`, the gate's own facts and `detector_run_id`; `TRIGGERED` runs the
  planning stages, `SUPPRESSED` runs only the writer and ends `NO_ACTION`. Stated as the documented
  deviation it is: §9.3's gate decides whether Margvia *plans*, never whether the merchant is told how
  the store is doing. §9.3.1 is the brief's home — one `daily_briefs` document per
  `(goal_id, business_date)`, its id derived from that pair so a redelivered review is neither written
  nor billed twice, the write itself create-only, and the whole call made in a `finally` whose failures
  are swallowed: a schema violation after the single §15.3 repair retry persists as `FAILED_SCHEMA` with
  no prose, and the merchant loses a paragraph, never an action (#66).
- **§9.3 — one production review instant.** A new Pending callout records that the Cloud Scheduler
  default (09:00 UTC), the Console's `_next_daily_review` projection (UTC midnight) and the business
  day's opening (08:00) are three clocks describing one moment (a review finding; no pull request).
- **§9.5** — the entity-scoped verifier read that answers with a sibling campaign is recorded as a
  Pending callout, not as behaviour — a review finding, and one #66's own commit history names as a
  declared hole rather than a fix.
- **§11 — Goal marketing spend and the ledger**, a new trailing subsection. The goal is charged
  `Σ max(0, spend_now − spend_at_activation)` over campaigns, against `goals.marketing_spend_baseline`
  frozen at `goal.activated` over every campaign document then present, any status; the clamp is per
  campaign, so a corrected metrics sync can never credit budget back. `BusinessSnapshot.marketing_spend_total`
  is untouched and still means the store's lifetime spend; a goal activated before the freeze existed
  falls back to it rather than raising. Every reader of the constraint — dashboard, goal summary, the
  §9.3 gate, policy rule 2 through the run context and the verifier's `POLICY_BREACH` read — uses the
  goal-scoped figure (#66).
- **§15.2 / §15.5 — the seventh stage.** `MorningBriefWriter` runs after the decision stages and emits
  no timeline entry of its own: it writes the `daily_briefs` document the decision page and the Goal tab
  render. `StageSpec` gains `post_validate`, the seam for a deterministic contract an output schema
  cannot state, and the brief's contract is `mentions ⊆ context` — every id the paragraphs are about
  must appear in the context the stage was shown, an invented product entering the same single repair
  retry a malformed field would (#66).
- **§15.3** — the reasoning-effort callout names `MorningBriefWriter` as the stage
  `STAGE_REASONING_EFFORT` does not list, which therefore runs at the provider's default (#66).
- **§15.4** — the brief's stage context carries a goal-scoped `budget` block and has
  `marketing_spend_total` removed from that stage's snapshot entirely: a model shown the store's
  lifetime figure beside a goal-scoped budget card will quote the wrong one (#66).
- **§16.1** — the absent plan validator coupling a verification's metric to the plan's own steps is
  recorded as a Pending callout (a review finding).
- **§16.4 / §34.5 — a verification whose metric the action destroys.** The class is closed at its three
  producers: the ActionPlanner prompt (v8) states the rule for any step that stops an entity being
  measured, the fake planner's inherited-campaign pause verifies on `gross_margin_pct`, and the
  per-signal directed fallback for `campaign_underperforming` does the same. The two holes left open —
  `read_metric`'s sibling answer and the vacuous `gross_margin_pct ≥ 0.0` threshold on the directed
  fallbacks — are Pending callouts in §9.5 and §34.5 (#66).
- **§18.5 — Strategic decisions**, a new trailing subsection. A `goal_activated` or `daily_review` run
  executes a real plan with no signal and no incident behind it, and now projects into the same decision
  contract: `decision_id = workflow_run_id`, `kind` `goal_activation | daily_review` (with `day_index`
  for a review), a headline read off the executed steps, and a merchant status from
  `_STRATEGIC_STATUS_BY_OUTCOME` — the `_MERCHANT_STATUS` wording reused, never a new `IncidentStatus`,
  because a run with no incident never replans and every value that table can produce must therefore be
  settled wording (`tests/test_registry_sync.py` enforces both). `NO_ACTION` runs are listed:
  "Reviewed the store; no changes needed" is the verdict most daily reviews reach. A strategic decision
  is never a "situation" — the operating summary buckets incidents only and reports strategic work
  through `changes_sentence`, counting executed decisions by the one rule the morning brief also uses.
  The goal-compile run is excluded by its `compile:` trigger reference (#66, #71).
- **§21** — four new routes: `GET /v1/goals/{goal_id}/briefs`,
  `GET /v1/goals/{goal_id}/briefs/{business_date}`, `GET /v1/goals/{goal_id}/marketing-ledger` (#66) and
  `GET /v1/dashboard/today` (#75) — the trading day so far for the Overview's `Today` panel, its window
  running from the business day's opening to the snapshot's `as_of`, with `same_weekday_last_week`
  measured over the **same elapsed window** seven days earlier rather than a full day against a half one.
  `GET /v1/dashboard` gains `morning_brief`, `todays_brief_id`, `last_daily_review` (queried by
  `detector_name` instead of scavenged from the 500-row detector-run list), `outbound_notifications` and
  `stockout_risk.tracked_count` — the denominator behind "N of M products at risk", served rather than
  counted in the browser; `GET /v1/decisions` lists strategic runs and `GET /v1/decisions/{run_id}`
  carries the day's `morning_brief`, a failed brief reported as failed rather than omitted
  (#66, #73, #75).
- **§22.1** — the Morning briefs audit card on the Goal page, and a Pending callout for the writing run's
  identifier that card prints outside `Technical details` (#66).
- **§22.2 — the Overview.** The operating brief and the three metric cards become the **goal contract**:
  the merchant's goal read back as the four clauses it is made of — `Revenue`, `Gross margin ≥ F`,
  `Marketing ≤ C` (still the button that opens the ledger panel) and `Stockouts: none`, rendered as
  "N of M products at risk of stockout" with one strip segment per tracked product — so the Overview
  opens on the promise rather than on a metric strip, and the morning brief stacks above it instead of
  sharing its slot. Under the contract, `How Margvia got here` records every change the agent has made,
  newest first, in four columns — `When`, `Change`, `Why`, `Result` — closing with the count of what
  Margvia looked at and left alone, so the merchant is shown the restraint and not only the acts. A row
  of three panels follows — `Today`, `Stock` and `Needs you` — answering the three questions the contract
  raises: how the day is going, what may run out, and what only the owner can close. Lower down,
  `What Margvia is handling` and `Watching` sit side by side: the situations Margvia is working on, each
  carrying its business-impact sentence, next to the detector evaluations of the last 24 hours of
  **business** time it suppressed, with their persisted reasons — inaction shown as explainable control.
  Every outbound message outcome appears as a delivery bubble. Every value is served; no economic value
  is computed in the browser. The operating sentence and its changes sentence remain as the fallback for
  a store with no active goal. A new Pending callout records that `Watching` names the detector and not
  the product, because a `DetectorRun` persists no entity ids — the panel says exactly what is stored
  (#66, #72, #73, #75).
- **§22.3** — the business-time stamp on every decision card and story header (#67); the
  "Your call — Restock requested" hand-off, an additive `merchant_follow_up` projection on a
  `request_restock` action naming the SKU, units, lead time and the lot's ETA (#70); and two new Pending
  callouts, on ordering within a rank and on `limit` applied per kind (review findings).
- **§22.3.1** — v4 recorded two thread gaps. v4.1 resolves the operational half with a deterministic
  `decision_outcome` projection and stable decision link; clarification `missing_fields` rendered as merchant
  questions remains Pending.
- **§23** — the business day opens at 08:00 UTC (`OPEN_HOUR`): a reset anchors the run's `virtual_start`
  there and every timeline `at_offset_s` counts from opening, so the 08:00–02:00 trading day lies inside
  one business day and a 01:00 order no longer belongs to day N in the Lab and day N+1 in the Console.
  `scenarios/intraday.py` compiles named arrival profiles — conditional Poisson draws seeded by
  `(scenario_id, profile_id)` — into times of day within that window, idempotent and `--check`ed by the
  battery, while fixed operational anchors keep their authored offsets. The run story shows live
  storefront and Shopify purchases at their persisted business timestamps (#65, #74).
- **§25 / §22.3 / §34.8 — the sold-out notice.** When an ingested `order.created` leaves a SKU at zero
  available, the signal worker publishes a `stock_exhausted` trigger; it is a bus message, not a
  `TriggerType`. The agent runtime's push handler answers it with no ADK run and no model call, keyed on
  the same delivery claim as any other push (`stock_exhausted:{event_id}`, the event id reaching it as
  `root_trigger_id`), and closes `NOTICE_SENT` or `NOTICE_SKIPPED` with an empty `workflow_run_id`. The
  notice is a projection over persisted documents only — the order, the incident that flagged the risk,
  the `request_restock` already executed — and only an `inventory_plan_at_risk` incident backs it, so the
  owner is never told an overstock decision is handling a stockout. `DecisionNoticeKind` gains
  `STOCK_EXHAUSTED` as its fourth value, persisted on `incidents.notifications[]` (#70).
- **§34.4** — broad action guidance compiles into `REQUEST_REPLAN`'s typed `preferred_tools` and
  `excluded_tools` (disjoint, at most five each) while an exact price stays an `EXECUTE_ACTION`;
  negations are normalised and destination amounts parsed conservatively, so an opposing or ambiguous
  request never executes (#68).
- **§27** — six eval suites, 57 cases: the new `morning_brief` suite (3 cases, scoring schema validity,
  the pace direction in the headline and mentions membership — never prose similarity), `planning` at 14
  (`pl-014`, the inherited-campaign decision) and `incident_directives` at 10. Counts refreshed to 157
  test files defining 1,779 test functions, 2,271 collected, and 30 Vitest files / 221 cases on the web
  side. Prompt versions: `action_planner` v8, `incident_directive_compiler` v2, `morning_brief` v2
  (#66, #68).
- **§30, §32** — the status ledger and the submission checklist move to `main` `e3a32dc` (2026-08-30):
  95 commits, 70 pull requests.
- **§31.2** — ten build-discovered risks appended: the marketing cap checked against the store's lifetime
  spend; a plan verified on a metric its own step destroys; the single-campaign read that answers with a
  sibling (open); the invisible strategic run; a strategic decision's trace losing its own verification
  and rollback; the brief's day read off the UTC calendar and off the clock at the end of the run; the
  Objective Compiler run listed as a decision; the delivery bubble's mixed clocks (open); a sold-out
  notice with no incident to hang on; and merchant guidance that stopped at clarification (#62, #63, #64,
  #68, #70, #71, #73).
- **Appendices** — A retitled and this subsection appended; A.5 rebuilt from the document's own callouts
  as *Pending in v4* (61 callouts consolidated into 44 rows) and no longer a v3.0-era list; A.6 keeps its
  text exactly, including the historical sentence recording that v3.1's two §26 security callouts opened
  with the exact `Pending (v3):` marker.

Counts and passages where the v3.1 file disagreed with what is built:

| Section | v3.1 said | v4.0 says | PRs |
| --- | --- | --- | --- |
| §8, §15.2 | six model stages | seven; the seventh is `MorningBriefWriter`, which writes a document instead of a timeline step | #66 |
| §11, §22.2 | the goal's marketing budget is `BusinessSnapshot.marketing_spend_total` | the goal is charged from `goals.marketing_spend_baseline`, frozen at activation and clamped per campaign; the snapshot aggregate keeps its own meaning (the store's lifetime spend) | #66 |
| §15.2 | the stage table listed `action_planner` v4 and `incident_directive_compiler` v1 — the planner row already stale, the code at `8ea6302` reading v6 | `action_planner` v8 and `incident_directive_compiler` v2, both read from the code, with `morning_brief` v2 added; v8 also adds a safe, allowlisted replacement-campaign alternative | #66, #68, #78 |
| §20 | 30 collections read or written by non-test code | 31, with `daily_briefs`; the 24 composite indexes are unchanged | #66 |
| §21 | the served inventory as of `8ea6302` | 68 method/path pairs with the Shopify flag off — 57 commerce, 4 signal worker, 7 agent runtime — of which four are new; 70 in real-store mode (`POST /v1/shopify/webhooks`, `POST /internal/shopify/sync-catalog`) | #66, #75 |
| §22.3 | the decision inbox lists incidents | three decision kinds — `incident`, `goal_activation`, `daily_review` — the two strategic ones with no incident and no `IncidentStatus` | #66, #71 |
| §27 | 5 suites, 52 cases; 148 test files, 1,604 test functions, 2,056 collected | 6 suites, 57 cases; 157 files, 1,779 test functions, 2,271 collected; 30 Vitest files, 221 cases | #66, #68 |
| §30 | `main` `8ea6302` (2026-08-29): 80 commits, 55 pull requests | `main` `e3a32dc` (2026-08-30): 95 commits, 70 pull requests merged into `main` — #1–#75 less the five numbers that never merged separately: #32, whose work reached `main` inside #31; #33, closed unmerged; and #62, #63 and #64, carried by #66's squash. §30 carries the accounting; the same rule gives v3.1's 55 | — |
| §34.8 | three outbound notice kinds | four: `DecisionNoticeKind` gains `STOCK_EXHAUSTED` | #70 |

---

---

## Appendix B — Glossary

One line per term, alphabetical. The section in parentheses is the term's home — the one place that
carries its full definition; where a glossary line and the home section could ever disagree, the home
section binds. Code identifiers appear exactly as in the code.

- **Activation baseline (`marketing_spend_baseline`)** — the per-campaign spend frozen on the goal
  document when `goal.activated` is ingested, walking every campaign present at that moment whatever its
  status: only a baseline entry can subtract spend the goal did not incur (§11).
- **`already_imported`** — the history-import count of events the immutable `events` log already held (a
  retry, a wider window): the ingest deduplicates them and `orders` states what the run added, never what
  Shopify answered (§35.15).
- **Arrival profile (intraday)** — `{day, start_offset_s, end_offset_s, hourly_rates}`: the conditional
  non-homogeneous Poisson process `scenarios/intraday.py` compiles into a scenario's committed instants
  across the 08:00–02:00 trading window; the authored entry count and payloads never change, only the
  instants, and the committed JSON *is* the compiler's output (§23).
- **Attribution** (`pending | action | environment`) — the post-rollback read's verdict on whether the
  rolled-back change or the environment caused the harm; only `environment` releases the repeat guard
  (§9.5.1).
- **Authoritative inventory snapshot** — in real-store mode, the inventory truth taken from Shopify's
  webhook payloads; simulated mutation paths answer 409 while the mode is on (§35).
- **`AVAILABLE_IN_THREAD`** — a notice delivery status: the decision notice is persisted on the
  incident's Console thread rather than pushed to an external channel (§34.8).
- **`AWAITING_MERCHANT`** — the synthetic merchant status shown while an intervention request is `OPEN` or
  `PENDING_CONFIRMATION`; not an incident status (§22.3).
- **Bounded run** — one agent run per trigger with a fixed stage graph, a model-call budget and a
  trigger-derived identity; the only way the model is ever reached (§15.1).
- **Business clock / business now** — the single virtual "now" derived from the active scenario run;
  identity when no run exists; every business-facing timestamp and the goal horizon use it, and
  deterministic agent math does not (§23).
- **Business date** — the `YYYY-MM-DD` of the business day containing an instant (`business_day_date`);
  the morning brief's identity and its idempotency key. Without a scenario run it is the UTC calendar
  date (§23).
- **Business day / `OPEN_HOUR`** — the shop's day, 08:00 → 08:00 UTC (`OPEN_HOUR = 8` in
  `margvia_domain.business_clock`), anchored on the run's `virtual_start`; every surface that buckets by
  day cuts on that boundary, never at UTC midnight — the snapshot's rolling windows and its same-weekday
  baseline being the stated exceptions (§23).
- **Business snapshot** — the transactionally updated deterministic state the detectors read (§13.5).
- **Business stamp (`business_*`)** — additive display timestamps (e.g. `business_started_at`) on runs,
  plans, actions, verifications and incidents; the deterministic `*_at` fields stay on the real clock
  (§23).
- **Business status sentence** — the Lab's single global line communicating continuous operation ("N
  situation(s) in flight"), independent of any one story and never a global pipeline position for the
  whole store (§23).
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
- **Changes sentence / "one decision, one change"** — "Since activation Margvia made N changes; latest:
  …": the count and the latest change produced by the one rule both surfaces import
  (`margvia_domain.latest_change`) — the unit is the **decision**, never the ledger row; `rollback_action`
  rows are excluded and only changes that landed count, so the Overview and the morning brief's
  `changes_made` can never report two different numbers (§24.10).
- **`CLOSED_BY_MERCHANT`** — terminal incident status reachable only through a merchant directive
  (§18.1).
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
  Console thread (§34.8).
- **`ConstraintPath`** — one of the seven amendable goal-contract paths, each with a declared
  relaxation direction; never the horizon, never the baseline (§10.4).
- **Context projection** — the persisted record of exactly what LoadContext built for the model
  (received vs shown, drops with reasons, 200-character caps); the only thing the model ever sees
  (§15.4).
- **`daily_briefs`** — the collection holding exactly one morning brief per `(goal_id, business_date)`,
  its id derived from that pair and never minted, with `status ∈ {SUCCESS, FAILED_SCHEMA, FAILED}`
  (§9.3.1; the collection itself, §20).
- **Daily-review gate (the daily pulse, `daily_review_gate`)** — the deterministic gate that decides
  whether the daily review **plans**, persisted as a `detector_runs` document like any detector
  evaluation and read back as the Console's "Last review" line; it never decides whether the merchant is
  told how the store is doing (§9.3).
- **`day_index`** — the goal day a daily review covers: the `virtual_day` its trigger carried, else whole
  business days elapsed since `virtual_start`; carried by the brief and by the review's decision, whose
  own fallback is `max(1, ⌊elapsed_days⌋)` from the gate facts (§9.3.1, §18.5).
- **Decision inbox** — the Console list of decisions ordered by what needs the merchant, built from the
  status buckets: incident situations and the strategic decisions of §18.5 on one ranked rail (§22.3).
- **Decision kind (`DECISION_KINDS`)** — the closed registry `incident | goal_activation | daily_review`,
  mirrored by the web; a kind the web cannot label falls back to "Situation", presenting the agent's own
  initiative as a detected business condition (§18.5).
- **Decision notice** — a code-fired outbound announcement, `kind ∈ {ACTION_EXECUTED, ROLLED_BACK,
  POLICY_BLOCKED, STOCK_EXHAUSTED}` — three announce a decision, the fourth a business fact; best-effort,
  one attempt, outcome persisted; never a tool the model can pick and never alters a decision (§34.8).
- **Definition-of-done battery** — `scripts/check.py`, the one command that equals CI (§27).
- **Delivery lease** — a create-only marker per delivery identity guarding an at-least-once hop: a live
  duplicate gets 503, a late duplicate echoes the stored result; 900 seconds (§26).
- **Delivery receipt (delivery bubble)** — the transient Overview receipt for an outbound notice: one
  bubble per persisted delivery outcome that arrives after the page's first snapshot, truthful about
  channel and status only, never replayed and never a resend (§22.2; the notice itself, §34.8).
- **Delivery reference** — the signal, verification or instruction reference the delivered trigger carried,
  from which the run id derives; a trigger with no reference gets a fresh id (§26).
- **`DetectorRun`** — the persisted record of one detector evaluation — observed value, threshold,
  materiality, cooldown status, reason code — written for every evaluation, suppressed ones included
  (§13.3).
- **Determinism anchor** — a pinned Monte-Carlo value tests assert (0.452 at seed 42; 0.478 at seed 7;
  0.988 in the `inventory_risk` scenario) so estimator drift is caught as a diff (§11).
- **Direction / directional tools** — the sign of a change for the repeat guard; the four directional
  tools are `update_product_price` (`new_price`), `update_product_discount` (`discount_pct`),
  `update_free_shipping_threshold` (`threshold`) and `update_product_status` (`active`, compared as
  1.0/0.0 so taking a SKU off sale and putting it back are opposite calls); set-valued tools have no
  direction and blame every listed entity (§15.6).
- **Directive** — a merchant's natural-language instruction on an incident, compiled into one of five
  closed intents: `EXECUTE_ACTION`, `REQUEST_REPLAN`, `ACCEPT_AND_CLOSE`, `REQUEST_EXPLANATION`,
  `AMEND_GOAL_CONTRACT` (§34.4).
- **`DirectiveCompilation`** — the typed result of compiling a directive: `READY |
  NEEDS_CLARIFICATION | UNSUPPORTED` (§34.4).
- **Disposition** — how `ACCEPT_AND_CLOSE` closes an incident: `ACCEPT_NO_ACTION |
  ACCEPT_RESIDUAL_RISK | HANDLE_EXTERNALLY` (§34.4).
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
  WHAT_WAS_TRIED | WHAT_CAN_I_DO | CURRENT_STATUS` (§34.4).
- **Extended run** — the scenario-run state after continuing past the completed timeline: the clock
  keeps moving with no timeline entries; pausing re-freezes to `completed` (§23).
- **`EXTERNAL_STORE_REJECTED`** — the tool error code stating that the connected store, not Margvia,
  refused the change — or refused a read the writer needs to address it; the local commit never ran, and
  the attempt is still ledgered (§35.13).
- **`extract_json_payload`** — the stage-output extractor: tolerates a fenced block and surrounding prose
  and takes the last top-level JSON object; schema validation stays the only correctness gate (§15.3).
- **`FakeGeminiLlm`** — the deterministic ADK `BaseLlm` test/eval double that returns schema-valid JSON
  derived only from the structured stage context; it is privately injected and cannot be selected by runtime
  settings or returned by the production factory (§15.3).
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
- **`goal_activated` / `daily_review`** — the two `TriggerType`s that start a strategic run; the Objective
  Compiler shares `goal_activated` but carries `trigger_ref = "compile:{store_id}"` and is never listed as
  a decision (§18.5).
- **Goal amendment / goal revision** — a confirmation-gated contract change producing immutable
  revision N → N+1; recorded as a `GoalRevision` with before/after and effect (§10.4).
- **`GoalContract`** — the compiled, validated, merchant-confirmed operating contract: metric, horizon,
  hard constraints, risk constraints, allowed actions (§10).
- **Goal contract (the Overview's reading)** — the active `GoalContract` rendered as clauses the merchant
  can check at a glance: revenue against the frozen baseline, the gross-margin floor, the marketing cap
  (the clause that is also the button opening the marketing ledger) and stockouts as "N of M products at
  risk"; every value is served, none is computed in the browser (§22.2).
- **Goal marketing spend** — `Σ_campaign max(0, spend_now − activation baseline)`, clamped per campaign:
  the figure every budget reader compares `maximum_marketing_spend` against, never
  `BusinessSnapshot.marketing_spend_total`, the store's lifetime campaign spend (§11).
- **Goal precondition / `wiped_goal`** — scenario run and step require an active goal (409
  `NO_ACTIVE_GOAL`); a reset erases the goal and reports it (§23).
- **Goal relevance** — the per-signal-type wording of how a signal touches the goal
  (`DIRECT_CONSTRAINT_BY_SIGNAL` / `INDIRECT_EXPLANATION_BY_SIGNAL`), written on every emitted signal;
  fixed per signal type, never a suppression clause (§13.1).
- **Goal summary** — the deterministic end-of-horizon projection (`partial` until the horizon ends):
  counts, financials against the frozen baseline, autonomy counters, per-stage model cost (§9.6).
- **`GoalContract.version` (`goal_version`) vs `_version`** — the contract revision number stamped on
  plans, actions, verifications and briefs (§10.4) versus the per-document optimistic-concurrency counter
  (§20); unrelated numbers.
- **Harm tolerance** — `max(5 % relative, 0.01 absolute)` around the baseline, shared by the `HARMFUL`
  verdict and the attribution decision (§9.5).
- **History import** — the internal routes that state a store's past (`POST /internal/history/import`,
  `POST /internal/history/import-shopify-orders`): written to the collections and the immutable log
  with `publish=False`, inventory untouched, never announced on the bus (§35.15).
- **Horizon-bounded window** — the observation window shrunk to what the goal has left on the business
  clock, with a 3600-second floor; recorded as `effective_window_seconds`, `window_shortened`,
  `business_due_at` (§9.5).
- **"How Margvia got here"** — the Overview's list of every change Margvia executed, newest first — when
  in business time, what changed, why (the decision's persisted `business_impact`) and where it stands —
  beside the count of store changes the detectors evaluated and left alone (§22.2).
- **Identifier-token rule** — only identifier-shaped tokens pass the projection as entity ids; anything
  else becomes the placeholder (§15.4).
- **Incident** — the unit of situation-handling: one material signal (or reopening) with its runs,
  plans, actions and verifications, walked through a closed state machine (§18).
- **Situation** — the merchant's word for an `incident`. The Console never shows the internal noun: a
  detected situation and a strategic decision sit in the same list under the same status vocabulary
  (§22.3), and `incident` appears only behind `Technical details` (§22.4).
- **In-flight / needs-review / closed** — the narrative buckets; only in-flight counts as "being
  handled", needs-review marks the goal at risk, and `NO_ACTION` is closed but never needs-review
  (§22.3).
- **Intervention request** — the agent's structured request for the merchant when it cannot proceed:
  `POLICY_BLOCKED | RECOVERABLE_FAILURE | REPLAN_EXHAUSTED | CLARIFICATION_REQUIRED` (§34.2).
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
- **Marketing ledger** — `build_marketing_ledger`, the audit behind the Overview's marketing clause: one line per
  campaign with its origin (`inherited | created_by_margvia`), its spend since activation and the
  decision that explains it (`created | paused | kept_at_activation`, else none); a pure projection over
  persisted documents whose total is `goal_marketing_spend` and whose `remaining` is deliberately
  unclamped (§11).
- **Materiality gate** — the five deterministic conditions between a detector finding and a signal: an
  active goal, the materiality threshold, at least one permitted action, no equivalent open incident, no
  active cooldown (§13.2).
- **Merchant-caused activity** — a causal cycle rooted in a sandbox injection; the feed labels it "You
  caused this" (§23).
- **Merchant guidance** — a merchant sentence naming a method, direction or strategy without a target and
  its parameters: it compiles to `REQUEST_REPLAN` carrying the named tool in `preferred_tools` (a negation
  bound to the guidance verb puts it in `excluded_tools`), never to an exact action with fields missing;
  the planner receives the typed preferences and no word of the sentence (§34.4).
- **Merchant instruction** — the persisted record of one directive from arrival through compile,
  validation, dispatch and resumption (§34.3).
- **Merchant status vocabulary** — the 13 keys the Console words: the 12 incident statuses plus the
  synthetic `AWAITING_MERCHANT`, each an honest reading of a terminal or live state; strategic decisions
  borrow from the same table and add no label (§22.3).
- **Merchant transitions** — the separate transition table only a merchant directive can take:
  `POLICY_BLOCKED | NO_ACTION | FAILED → PLANNING | REPLANNING | CLOSED_BY_MERCHANT` (§18.1).
- **`merge_product_economics`** — the seam LoadContext, the verifier and the evals runner share: per-SKU
  economics from the `products` collection fill in where the store's seed `sku_economics` has no entry,
  and each product's `active` flag is stamped from the document in every case (§15.4, §9.5, §16.2).
- **Model backend** — the executable provider selected as `litellm` (real local development) or `vertex`
  (the product and submission); the deterministic fake is a separate test/eval injection (§15.3).
- **Morning brief** — the daily review's merchant-facing prose: what Margvia says about the business day
  that just closed, written at the end of **every** `daily_review` run whichever way the gate went. It
  proposes nothing, gates nothing, and no outbound notice is sent for it (§9.3.1).
- **`MorningBriefWriter`** — the seventh ADK stage (prompt template `morning_brief`, version `v2`): prose
  only, run from a `finally` after the decision stages so its failure persists on the brief and never on
  the run's outcome, and it emits no timeline entry (§15.2; the brief's contract, §9.3.1).
- **Morning window** — the business-time window the Overview shows a brief in: it opens at 08:00 of the
  brief's business date, or at `generated_business_at` when the review fired later, and lasts the longer
  of 30 business minutes and 90 real seconds at the clock's speed (§9.3.1).
- **Natural experiment** — what the post-rollback read is: undoing the change is the only counterfactual
  a single store affords, confounded by whatever else moves in the window — read as such (§9.5.1).
- **Never-left retry rule (`_NEVER_LEFT`)** — the Admin client re-sends a mutation only after
  `httpx.ConnectError`, `httpx.ConnectTimeout` or `httpx.PoolTimeout`, the transport failures in which no
  byte provably left the client; any other transport error on a mutation fails at once, and a read is
  re-sent on any of them (`is_mutation`) (§35.16).
- **`NO_ACTION` (incident status)** — terminal: permitted options survived the gate and none was worth
  taking; distinct from `POLICY_BLOCKED`, where every action plan was removed (§18.1).
- **`NO_CHECKS`** — the gauntlet verdict of a run in which no check executed; `all([])` is `True`, so
  without it an empty run read `CERTIFIED` (§35.10).
- **`NO_PRICING` vs `USAGE_UNAVAILABLE`** — the two unpriced-call statuses: the catalog has no price
  for the model, versus the response carried no usage metadata; roll-ups report `null` and
  `unpriced_call_count`, never a silent $0 (§24.7).
- **`notification_sent`** — the trace stage recording an outbound notice, ranked after the decision
  that fired it (§34.8; stage order in §22.4).
- **Off sale** — a product whose document carries `active: false`. It sells nothing everywhere Margvia
  looks: zero demand to the detectors (`off_sale_skus`, §14), demand held as `paused_demand_per_day` in
  the simulator (§16.2), an explicit 0.0 stockout risk to the verifier (§9.5); moved by
  `update_product_status` (§17.1).
- **`off_sale_skus`** — the fourth `DetectorContext` extension: the set of SKUs whose product is off sale,
  built by the signal worker (`build_off_sale_skus`) from the `products` documents read for the same
  detector evaluation; a product without the flag counts as on sale (§14).
- **One-process local stack** — `scripts/dev_all.py`: all three services in one process sharing one
  in-memory platform, so cross-service state behaves like shared Firestore (§19.8).
- **Operating sentence** — the Console's goal-relative line, composed from the active goal and the ranked
  current decisions and served by `GET /v1/operating-summary`; it must work for zero, one or several
  situations, only incident decisions enter its buckets, and it switches to week-complete wording past
  the horizon (§22.2).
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
  through the thread (§34.2).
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
- **Restock hand-off ("Your call" card)** — the decision page's `merchant_follow_up` block under a
  successful `request_restock` (`{kind: restock_confirmation, sku, product_name, units, lead_time_days,
  eta}`): the one tool effect the merchant must finish outside Margvia, projected from the action's
  validated parameters and the inbound lot it created — a hand-off, never an approval (§22.3).
- **Rollback skip** — one sentence on a rollback row's `after_state.shopify.skipped` for a store call the
  reversal could not build or make: a bundle or restock with no id on the document or the ledger row, a
  storefront restored to no lead or no hero, a threshold restored to `None` with no discount named, a
  transfer a failed earlier attempt already withdrew, or no store connection
  (`NO_STORE_CONNECTION_SKIPPED`) (§35.14).
- **`scenario_day`** — the server-owned `source_context` key stamping every generated scenario event with
  its authored business day (`day + 1`), written over anything the payload supplies; the read models that
  bucket by day prefer it to the instant (§23, §12.4).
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
- **Sold-out notice (`STOCK_EXHAUSTED`)** — the fourth decision-notice kind and the only one that
  announces a fact rather than a decision: a storefront purchase leaving `inventory_available_after == 0`
  publishes a `stock_exhausted` bus message — not a `TriggerType` — which the runtime's push handler
  answers with no ADK run and no model call, sending one notice per open inventory incident naming the
  SKU and closing `NOTICE_SENT | NOTICE_SKIPPED` (§34.8).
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
- **Strategic decision / strategic run** — the run that acts on the goal itself (`goal_activated` or
  `daily_review`): no signal, no incident, no `IncidentStatus`, no priority, no locks and no replan
  budget, yet listed and narrated as a decision, its merchant status derived on every read from its
  verification and always settled wording (§18.5).
- **Strict-improvement SKUs** — the incident's own SKUs, for which rule 4 demands the plan strictly
  improve an existing breach (§16.3).
- **Technical details** — the collapsed Console disclosure that keeps technical identifiers one click
  behind the business story (§22.4).
- **`TelegramChannel`** — the flag-gated outbound notice adapter: one attempt, 5-second timeout, token
  never leaves the adapter, nothing inbound (§34.8).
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
- **`virtual_start`** — the instant a scenario run's day 0 opens: `business_day_open(clock.now())` at
  reset — 08:00 of the reset's real day whatever the wall clock read — from which timeline offsets, day
  indices, the goal horizon and every business-day boundary count (§23).
- **Write-through** — a tool applying its change in the connected Shopify store before it commits the
  local document, and carrying the store's receipt on the action-ledger row — a receipt that applied
  nothing is still recorded; `None`, and therefore a no-op, whenever real-store mode is off (§35.12,
  §35.13).

---

## Appendix C — Section stability and citation policy

### C.1 Stability

Section numbers **1–33 are stable since v2.0** and must remain so: 1,133 citations in 313 files of the
repository — every tracked file but this document and `docs/archive/` — point at a numbered section, and
each must keep resolving to the same topic. The rules:

- Never renumber a section or subsection, and never insert a new numbered subsection between existing
  ones. New material goes into new subsections **appended after** the existing ones of the section it
  belongs to, or into new top-level sections numbered §34 onward.
- A title may be reworded only while the topic is unchanged; the number owns the topic.
- §34–§35 and Appendices A–C are v3.0's and carry the same guarantee from that revision on. v3.1 added
  only Appendix A.6; v4.0 appends inside existing sections (§9.3.1, §11's "Goal marketing spend and the
  ledger", §18.5, §25's "Criteria 26 onward") plus Appendix A.7, and renumbers nothing.
- Within §25 the acceptance criteria are cited item by item ("PRD section 25 item N"), so their numbers
  are frozen the same way. Items **1–23** — the definition-of-done list owned by the seven workflows —
  are frozen verbatim as v2.0 wrote them; v3.0 appended items 24 and 25 to that same list; v4.0 continues
  the numbering in the separate subsection "Criteria 26 onward" with items **26–31**, deliberately
  outside the seven workflows' list so that list is not touched. New criteria append from **32**, and no
  item number is ever reused or renumbered.
- Appendices are unnumbered on purpose: they carry no requirements. Appendix A is history, Appendix B
  is pointers, Appendix C is process. **Never cite an appendix as authority** — cite the home section
  that carries the behaviour.

### C.2 Citations

- Code, docs, tests and commit messages cite this document by section number in three forms, all
  findable by grepping for `PRD`: bare `PRD N.M` (730 occurrences in 214 files — the most common today),
  **`PRD section N`** (296 in 149 files — the full form new text uses), and `PRD §N` (107 in 26 files).
  The form is style; the number is the contract. Two sections are flat numbered lists rather than
  subsectioned, so a citation into one names its item, not a heading: **§7** (twenty-one principles —
  `PRD 7.10` and `§7, principle 10` are the same citation) and **§33** (thirty-four points). New text
  writes the long form; the short form in existing code resolves the same way.
- Every citation must resolve through **`docs/prd-index.md`**, the one-line-per-section map; the index
  is regenerated in the same change that amends this document. A citation that does not resolve through
  the index is a defect in whichever is wrong — the citation or the index.
- **Never invent authority.** A citation must point at text that actually states the claim. Writing a
  PRD reference that does not exist — or stretching one to cover behaviour it does not specify — is
  treated as a correctness bug, not a style issue; the honest form for unspecified behaviour is a
  documented deviation (C.3), never a fabricated citation.

### C.3 Amendments

This document is `Margvia_PRD_v4.0.md` at the repository root, and it is a product requirements document
that is also the as-built record: the default reading of every sentence is "implemented and true on
`main`". The one marker for specified-but-unbuilt behaviour is a `> **Pending (v4):**` callout in the
section that owns the topic, consolidated as one row of Appendix A.5. The marker carries the **major**
version and nothing else: it stays `Pending (v4)` through every 4.x revision, because a point revision
changes what is built, not the generation of the document the callout is pending against. Keeping all of
that true has one process:

- **When the running product proves the spec wrong, the spec changes** — in the same pull request that
  changes (or knowingly diverges from) the behaviour. Until the spec text lands, the deviation and its
  reasoning are written next to the thing that deviates (CONSTITUTION rule 2: deviations are
  documented, never silent). A deviation note is a debt with a destination: it is either adopted into
  the section that owns the topic or reverted; it never becomes the permanent home of a rule.
- An amendment that adds behaviour appends subsections or sections under C.1; an amendment that
  resolves a pending item removes its callout and its Appendix A.5 row; every amendment updates
  `docs/prd-index.md`; and Appendix A records the change with its pull request so the body stays free
  of changelog voice. Appendix A is the document's only changelog, one subsection per revision — A.6 for
  v3.1, A.7 for v4.0.
- Each section carries one home per topic; every other mention is one sentence and a cross-reference.
  An amendment that would specify the same behaviour in two places is wrong in at least one of them.
- Superseded revisions stay archived under `docs/archive/`, **unmodified** — a superseded document is
  evidence of what was specified, so it is never edited after archiving. `Margvia_PRD_v3.1.md`,
  `Margvia_PRD_v3.0.md`, `Margvia_PRD_v2.0.md` and `Margvia_PRD_v1.0.md` sit there today: v2.0 is the
  baseline Appendix A.1–A.5 diff against, v3.0 the one A.6 diffs against, v3.1 the one A.7 diffs
  against, and v1.0 is the original.
