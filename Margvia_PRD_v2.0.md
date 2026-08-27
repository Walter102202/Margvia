# Margvia — Product Requirements Document (PRD)

**Version:** 2.0
**Status:** Ready for implementation
**Updated:** 2026-08-19
**Revision focus:** Merge of v1.0 (full product and hackathon specification) with v1.1 (end-to-end causal traceability, ADK/OpenTelemetry observability and model cost accounting). Nothing from v1.0 is dropped; traceability requirements are integrated into every affected module.
**Product:** Margvia — The Autonomous Commerce OS
**Track:** Taskmaster — All Things Agentic Hackathon
**Primary model:** Gemini 3.7 Flash through Vertex AI
**Agent framework:** Google ADK
**Target deployment:** Google Cloud Run + Firestore + Pub/Sub + Cloud Tasks + Cloud Scheduler + Cloud Trace/Logging/Monitoring

---

## 1. Executive summary

Margvia is a 24/7 agentic commerce operator for small and medium online stores that are already operating and have enough recent activity to establish a baseline.

The merchant defines a commercial objective and its boundaries, for example:

> “Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts.”

After the merchant confirms and activates that operating contract, Margvia autonomously:

1. Establishes a baseline and initial plan.
2. Monitors orders, inventory, margin, conversion, campaigns and checkout behavior.
3. Reviews progress toward the objective every day.
4. Detects material risks and opportunities from raw operational events.
5. Generates multiple action plans.
6. Simulates their expected commercial impact.
7. Rejects plans that violate human-defined constraints.
8. Executes the best feasible multi-step plan through bounded tools.
9. Measures the result after an appropriate observation window.
10. Maintains, revises or rolls back the plan.
11. Records a complete causal and execution history from the original trigger through verification, including model calls, tools, token usage and estimated model cost.

Margvia is not a recommendation dashboard and its primary interface is not a chatbot. The human defines the destination and the boundaries; Margvia manages the operational path.

For every material decision, Margvia must be able to answer:

- What triggered the process?
- Why did the Signal Engine activate or suppress the workflow?
- What business evidence was used?
- Which alternatives were generated and rejected?
- How many model calls were made and by which agent stage?
- Which tools were invoked and what did they change?
- How many tokens were consumed and what was the estimated model cost?
- What happened during verification, replanning or rollback?

The system records evidence and structured decisions, but it does not expose or persist hidden chain-of-thought.

---

## 2. Product thesis

Running an online store is a continuous coordination problem rather than a single task. Merchants repeatedly inspect fragmented signals, decide what to change across pricing, inventory, merchandising, promotions and checkout, execute those changes, and return later to determine whether they worked.

Margvia converts that recurring work into a closed autonomous control loop:

```text
Goal
→ Establish baseline
→ Plan
→ Monitor
→ Detect
→ Diagnose
→ Generate alternatives
→ Simulate
→ Validate constraints
→ Execute
→ Measure
→ Maintain, replan or rollback
```

### Core promise

**The merchant defines the outcome, permitted actions and risk boundaries once. Margvia operates continuously within that decision space so the merchant can focus on customers, relationships and growth.**

### Name meaning

**Margvia = Margin via autonomy.**

The name expresses the core operating principle: move the business toward its goal through autonomy without crossing the margin and operating boundaries set by the human.

---

## 3. Hackathon fit and mandatory constraints

Margvia is submitted to the **Taskmaster** track because it intercepts and completes a multi-step background workflow, executes real actions, persists state across asynchronous runs and does not require the merchant to direct each step.

The implementation must satisfy these non-negotiable contest constraints:

- Use Gemini 3.5 or newer. Margvia will use Gemini 3.7 Flash.
- Use at least one Google agent framework. Margvia will use Google ADK.
- Use at least one Google Cloud infrastructure service. Margvia will use Cloud Run, Firestore, Pub/Sub, Cloud Tasks and Cloud Scheduler.
- The project code must be newly created during the submission period. No code from previous projects will be copied into the repository.
- The application and submission materials must support English.
- The repository must include reproducible spin-up instructions and an architecture diagram.
- The video must be no longer than four minutes and must show unedited proof of action and visible proof that the backend runs on Google Cloud.

### Judging strategy

The MVP is explicitly optimized for the three weighted judging dimensions:

| Criterion                             | Weight | Margvia proof                                                                                                                                                                   |
| ------------------------------------- | -----: | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Innovation & Operational Utility      |    40% | Goal ownership, 24/7 background operation, real actions, daily adaptation, seven end-to-end signals and a complete closed loop                                                  |
| Architectural Discipline & Tech Stack |    30% | Deterministic monitoring, isolated tools, persistent state, idempotency, policy enforcement, rollback, failure handling, ADK workflow separation and full causal traceability   |
| Demo & Production Readiness           |    30% | Public Cloud Run deployment, reproducible repository, architecture diagram, Scenario Lab, action ledger, visible Cloud Trace/cost evidence and unedited execution in the demo   |

---

## 4. Target user and product scope

### Primary user

A small or medium online merchant who:

- Already has an active product catalog.
- Has at least 30–60 days of order, inventory and traffic history.
- Manages pricing, promotions, merchandising, inventory and customer campaigns manually.
- Does not have a dedicated revenue operations or data science team.
- Wants to delegate daily commercial operations while retaining control of goals and boundaries.

### Demo business

The MVP uses one fictional English-language direct-to-consumer personal-care store with:

- 12 products across three categories.
- Product costs, prices, stock, safety stock and price elasticity parameters.
- 60 days of seeded historical orders and web sessions.
- Three predefined customer segments.
- Historical campaigns, bundles and storefront configurations.
- Synthetic data only; no real customer PII or third-party brand assets.

All data is synthetic and generated with deterministic seeds. The demo vertical is illustrative and can later be replaced without changing the control architecture. Margvia itself remains positioned as a commerce operating layer rather than a personal-care product.

### Cold start

New stores without historical activity are out of scope for the MVP. A future cold-start mode may use category priors and controlled exploration, but the hackathon implementation assumes an operating business with a historical baseline.

---

## 5. MVP goals

### Product goals

1. Let a merchant express and activate a seven-day revenue objective with hard operating constraints.
2. Create an initial autonomous plan when the goal is activated.
3. Perform one daily strategic review while the goal remains active.
4. Detect seven material business signals from raw events without invoking Gemini for every event.
5. Execute safe, reversible, multi-step actions through constrained tools.
6. Verify every executed plan and maintain, replan or roll it back.
7. Make every important system decision inspectable in the Merchant Console.
8. Provide deterministic, reproducible scenarios that judges can run end-to-end.
9. Record a complete causal and execution history — including model calls, tools, token usage and estimated model cost — for every material decision.

### Demo success goals

In the seeded integrated-week scenario, Margvia must:

- Complete the seven-day compressed run without manual approvals after goal activation.
- Execute at least three materially different action plans.
- Replan at least once because conditions changed.
- Roll back or replace at least one underperforming action.
- Finish with gross margin at or above 30%.
- Stay within the $300 marketing budget.
- Avoid a stockout.
- Produce final revenue at least 5% above the no-action baseline for the seeded scenario.
- Show a complete event → detector → signal → plan → action → verification audit trail, including cost summaries.
- Ensure every tool-created event references the action that caused it.
- Ensure every bounded agent or verification run has a technical trace reference.

These targets apply only to the reproducible synthetic demo scenario and are not claims about real-world performance.

---

## 6. Non-goals for the MVP

The following are explicitly out of scope:

- Shopify, WooCommerce, Meta Ads or Google Ads production integrations.
- Real payment processing.
- Multiple merchants or multitenancy.
- Multiple currencies in the same store.
- Procurement and supplier negotiation.
- Customer support automation.
- Fully general natural-language objectives.
- Guaranteed global optimization.
- Causal attribution claims from real-world observational data.
- Kubernetes, BigQuery, BigQuery Agent Analytics, vector databases or Memory Bank.
- External observability vendors.
- Autonomous actions outside a strict allowlist.
- Production-grade identity, billing or role-based access control.
- Full prompt/response archival in the public deployment.
- Hidden chain-of-thought capture or display.
- Exact allocation of all Google Cloud infrastructure charges to an individual incident.
- A single week-long distributed trace.

---

## 7. Product principles

1. **Outcome, not tasks.** The merchant provides a goal and boundaries, not a list of operational steps.
2. **Continuous does not mean always-running.** Margvia uses persistent state, events, scheduled reviews and short agent executions.
3. **No LLM per raw event.** Raw events update state deterministically; Gemini is invoked only when economic judgment is required.
4. **The LLM proposes; code controls.** Forecasts, policy checks, tool execution, idempotency and rollback are deterministic.
5. **No action is a valid action.** Margvia should do nothing when no candidate creates positive risk-adjusted value.
6. **Every action is bounded and inspectable.** Tools are allowlisted, typed and scoped.
7. **Every action must be verified.** Execution is not completion; the loop closes only after outcome measurement.
8. **Every material change is reversible.** Reversible state must be captured before execution.
9. **Human control remains explicit.** The merchant can pause the goal, stop autonomy or manually roll back an action.
10. **Claims must match implementation.** Devpost, README and video may only describe behavior that runs end-to-end.
11. **Every decision is causally traceable.** Each material decision can be reconstructed from its root trigger to its terminal outcome through persisted artifacts and stable identifiers, without relying on hidden model reasoning.
12. **Observability never changes business behavior.** A telemetry-export failure cannot alter, delay or block a business decision; the business audit trail in Firestore is always written.

---

## 8. Locked MVP decisions

| Decision                        | MVP choice                                                                                   |
| ------------------------------- | -------------------------------------------------------------------------------------------- |
| Product name                    | Margvia — The Autonomous Commerce OS                                                        |
| Track                           | Taskmaster                                                                                   |
| Core objective                  | Maximize net revenue over a seven-day horizon                                                |
| Number of active goals          | One per store                                                                                |
| Autonomy mode                   | Autonomous within confirmed constraints                                                      |
| Primary model                   | Gemini 3.7 Flash via Vertex AI                                                               |
| Agent framework                 | Google ADK                                                                                   |
| Store integration               | Custom sandbox storefront                                                                    |
| Historical data                 | 60 days, synthetic and seeded                                                                |
| Store size                      | 12 products, three categories                                                                |
| Currency                        | USD                                                                                          |
| Interface language              | English                                                                                      |
| Verification                    | Cloud Tasks, accelerated in Scenario Lab                                                     |
| Proactive cadence               | Initial plan plus one daily strategic review                                                 |
| Reactive signals                | Seven material business signals                                                              |
| Maximum plan size               | Three sequential atomic actions                                                              |
| Maximum replans per incident    | Two                                                                                          |
| External customer messaging     | Simulated campaign activation in the sandbox; optional test email only after core completion |
| Business audit source of truth  | Firestore                                                                                    |
| Technical execution trace       | Google ADK OpenTelemetry instrumentation + custom spans, exported to Cloud Trace             |
| Trace granularity               | Bounded per-run traces linked by causal IDs; never a single week-long trace                  |
| Model cost accounting           | Response usage metadata + versioned pricing catalog; no additional LLM calls for cost        |
| Prompt/response persistence     | Full bodies not persisted in the public deployment by default                                |

---

## 9. Core user experience

### 9.1 Goal creation and activation

The merchant opens **Set Goal** and enters:

> “Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts.”

The Objective Compiler returns a structured `GoalContract`. The UI displays the parsed contract as editable fields. The merchant must confirm it before autonomy begins.

The user can:

- Edit the natural-language objective.
- Edit supported constraints through form fields.
- Select permitted action families.
- Review the seven-day horizon.
- Activate, pause, resume or cancel the goal.

Once activated, actions within the contract do not require additional human approval.

### 9.2 Initial planning

Goal activation immediately triggers a strategic review:

1. The Commerce API emits `goal.activated` as a raw business event.
2. Margvia assigns the event a `correlation_id` and `root_trigger_id`.
3. Load historical baseline and current state.
4. Project seven-day revenue with no additional action.
5. Identify current opportunities and risks.
6. Create a bounded `workflow_run_id` for the initial strategy run.
7. Generate two to four candidate plans.
8. Simulate and validate them.
9. Execute the highest-value feasible plan, or explicitly log `NO_ACTION`.
10. Schedule verification and the next daily review.
11. Persist a compact run summary with model calls, tools, token usage, estimated model cost and the technical trace reference.

### 9.3 Daily strategic loop

Cloud Scheduler emits `goal.daily_review_due` once per simulated or real day.

The deterministic layer calculates:

- Revenue realized.
- Current no-new-action forecast.
- Baseline forecast.
- Remaining horizon.
- Remaining campaign budget.
- Current and projected gross margin.
- Active incidents and actions under observation.
- Eligible proactive opportunities.

The agent is invoked only when:

- The goal is projected to underperform the baseline or current target trajectory.
- A feasible opportunity is available.
- A previous plan requires strategic revision.

The daily review can:

- Maintain the current plan.
- Execute one new proactive plan.
- Replace an existing strategy.
- Roll back a harmful action.
- Record `NO_ACTION`.

The daily loop may execute at most one proactive plan to avoid thrashing.

Every daily review has its own `workflow_run_id` and technical trace. It remains connected to the seven-day goal through `goal_id`, `correlation_id`, `root_trigger_id` and explicit causal references.

### 9.4 Reactive loop

Raw commerce events continuously update state. They do not directly invoke Gemini.

For each relevant state change, the Signal Engine persists a `DetectorRun` that records the evaluated state version, observed value, threshold, materiality, cooldown status and decision reason (see §13.3).

A business signal invokes the agent only when all are true:

1. The signal affects the active goal or a hard constraint.
2. The impact is material.
3. At least one permitted action is available.
4. The signal is not a duplicate of an open incident.
5. The entity is not inside a cooldown unless severity increased.

A suppressed or non-triggering evaluation is still explainable through a deterministic reason code.

### 9.5 Verification loop

Every executed plan defines:

- The primary metric to observe.
- A pre-action baseline.
- Expected direction and minimum acceptable effect.
- Observation window or sample size.
- Constraint checks.
- Rollback conditions.

Cloud Tasks calls the Verifier when the observation window is complete.

Possible outcomes:

- `SUCCESS`: keep the plan and resolve the incident.
- `UNDERPERFORMING`: replan once if a feasible alternative exists.
- `HARMFUL`: roll back immediately and replan.
- `INCONCLUSIVE`: extend the window once.
- `POLICY_BREACH`: roll back immediately and mark critical.

Execution is not considered completion until verification occurs.

A delayed verification starts a new bounded technical trace rather than keeping a trace open for hours or days. It is linked to the originating action and incident using `goal_id`, `incident_id`, `action_id`, `verification_run_id`, `correlation_id`, `root_trigger_id` and an OpenTelemetry span link when available.

### 9.6 Goal completion

At the end of the horizon, Margvia produces a summary with:

- Revenue versus baseline.
- Gross margin.
- Marketing spend.
- Stockouts and inventory coverage.
- Number of detected signals.
- Plans executed, maintained, revised and rolled back.
- Human interventions.
- LLM invocations versus raw event count.
- Model calls by agent stage, token usage by category and estimated model cost, by day and for the full goal.

---

## 10. GoalContract

### 10.1 Supported scope

The Objective Compiler is constrained rather than fully general.

For the MVP it supports:

- Objective metric: `net_revenue`.
- Direction: `maximize`.
- Horizon: 3–14 days; demo default is seven days.
- One active goal.
- Supported hard, risk and action constraints listed below.

Unsupported objectives must return `UNSUPPORTED_GOAL` with a clear explanation rather than silently inventing behavior.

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
    "start_at": "2026-08-24T00:00:00-04:00",
    "end_at": "2026-08-30T23:59:59-04:00",
    "timezone": "America/Santiago"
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
    "minimum_plan_confidence": 0.70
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
    "update_checkout_message"
  ],
  "autonomy_mode": "autonomous_within_policy",
  "status": "draft",
  "version": 1
}
```

### 10.3 Validation rules

The deterministic validator must reject contracts when:

- The horizon is invalid or outside 3–14 days.
- Gross margin is not between 0 and 1.
- Budget is negative.
- A risk constraint is outside supported bounds.
- An allowed action is not registered.
- Two constraints are contradictory.
- The objective metric or direction is unsupported.

The merchant must confirm the validated contract before `status` changes to `active`.

---

## 11. Business definitions and formulas

All formulas must exist in deterministic Python code and be covered by unit tests.

### Revenue and margin

```text
net_revenue = Σ(unit_price × quantity − item_discount)
COGS = Σ(unit_cost × quantity)
gross_margin_pct = (net_revenue − COGS) / net_revenue
```

Marketing spend is a separate constraint and is not subtracted when calculating gross margin.

### Available inventory

```text
simulated_effective_on_hand = on_hand + Σ(inbound.quantity where inbound.eta ≤ business_date)
simulated_available_inventory = max(simulated_effective_on_hand − reserved, 0)
shopify_available_inventory = max(on_hand − reserved, 0)
```

The shared inventory projection uses the Scenario Lab business date. In simulated-store mode,
confirmed inbound whose ETA has arrived becomes sellable without being silently moved into
`on_hand`; Shopify mode treats synchronized `on_hand` as authoritative and does not credit local
inbound. Consumption reduces unreserved stored `on_hand` first, then matured inbound lots, and
never changes future lots, `reserved`, or `safety_stock`. Safety stock remains sellable inventory;
crossing it is an internal planning signal rather than hidden shopper unavailability.

### Demand forecast

Default daily forecast per SKU:

```text
forecast_daily_demand =
    0.70 × recent_sales_velocity
  + 0.30 × historical_same_weekday_baseline
```

Then apply known factors:

```text
adjusted_forecast = forecast_daily_demand
                    × active_promotion_factor
                    × price_effect_factor
                    × placement_factor
                    × seasonality_factor
```

The coefficients are configurable and stored in the scenario seed.

### Projected stockout date

```text
projected_stockout_date = first future date where
cumulative_forecast_demand > available_inventory + confirmed_inbound − safety_stock
```

Here `confirmed_inbound` means future lots only; lots already matured are present exactly once in
the business-time availability projection.

### Stockout probability

Use a seeded Monte Carlo simulation with 500 draws. Daily demand is sampled from a Poisson distribution with the adjusted forecast as lambda. `stockout_probability` is the proportion of simulations that exhaust available inventory before the goal horizon ends.

### Conversion

```text
conversion_rate = completed_orders / eligible_sessions
```

### Checkout completion

```text
checkout_completion_rate = completed_checkouts / checkout_started
```

### Bundle affinity

```text
support(A,B) = orders_with_A_and_B / total_orders
confidence(A→B) = orders_with_A_and_B / orders_with_A
lift(A→B) = confidence(A→B) / orders_with_B_share
```

### Days of supply

```text
days_of_supply = available_inventory / max(adjusted_forecast_daily_demand, 0.1)
```

### Campaign incremental profit

```text
campaign_incremental_profit = attributable_revenue × blended_gross_margin_pct − campaign_spend
```

The MVP must label measured effects as observed or simulated, not proven causal effects.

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
  "trace_context": {
    "trace_id": "otel_trace_id",
    "span_id": "otel_span_id"
  },
  "producer": {
    "service": "commerce-api",
    "version": "git_sha"
  },
  "schema_version": 1,
  "payload": {}
}
```

### 12.2 Raw event types

- `goal.activated`
- `goal.daily_review_due`
- `goal.horizon_ended`
- `order.created`
- `order.cancelled`
- `inventory.adjusted`
- `inventory.inbound_confirmed`
- `product.cost_changed`
- `product.price_changed`
- `storefront.layout_changed`
- `session.completed`
- `product.viewed`
- `cart.updated`
- `checkout.started`
- `checkout.completed`
- `checkout.abandoned`
- `campaign.started`
- `campaign.metrics_updated`
- `campaign.paused`
- `action.executed`
- `action.verification_due`

### 12.3 Causal identity model

The following identifiers have distinct meanings and must not be conflated:

| Field                   | Meaning                                                                                       |
| ----------------------- | --------------------------------------------------------------------------------------------- |
| `correlation_id`        | Stable business-chain identifier shared by artifacts that belong to the same decision path.   |
| `root_trigger_id`       | Raw event or scheduled event that caused the current decision path to begin.                  |
| `causation_ref`         | Direct parent artifact, expressed as `{artifact_type, artifact_id}`.                          |
| `workflow_run_id`       | One bounded invocation of the agent workflow. Replanning creates a new run.                   |
| `trace_id` / `span_id`  | Technical OpenTelemetry identifiers for a bounded execution.                                  |
| `goal_id`               | Active seven-day operating contract.                                                          |
| `incident_id`           | Material business issue or opportunity being handled.                                         |
| `producer.version`      | Deployed code revision that created the artifact.                                             |

A detector may aggregate multiple events. In that case it records all relevant `input_event_ids`, while `root_trigger_id` identifies the event that caused the threshold crossing or scheduled evaluation.

### 12.4 Event processing guarantees

- Every event has a unique `event_id`.
- Event handlers must be idempotent.
- Replaying the same event must not duplicate state transitions or actions.
- Events are appended to an immutable event log collection.
- The signal engine may update aggregate state transactionally.
- Every event is connected to its direct cause when one exists (`causation_ref`).
- Every event is connected to its root business trigger (`root_trigger_id`).
- Every event is traceable to the service and code version that produced it (`producer`).
- A storefront purchase commits its order, inventory consumption and root `order.created` event
  atomically before publication.
- The browser's UUID purchase key deterministically derives canonical `ord_`/`evt_` IDs. An exact
  replay returns the original result; changed reuse conflicts. If the committed event has no
  Signal Worker marker, replay may republish it; the worker's marker prevents duplicate effects.
- Purchase publication runs after the HTTP response is prepared. Delivery failure never rolls
  back the commerce fact. This is bounded retry recovery, not a durable outbox.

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

This prevents the system from losing the causal relationship between an agent decision and the new operational events it creates.

---

## 13. Signal engine

### 13.1 BusinessSignal schema

```json
{
  "signal_id": "sig_123",
  "store_id": "demo_store",
  "goal_id": "goal_001",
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
    "reorder_storefront"
  ],
  "materiality_score": 0.86,
  "deduplication_key": "inventory_plan_at_risk:sku_shampoo_500",
  "cooldown_until": "2026-08-25T20:33:00Z",
  "verification_policy": {
    "window_type": "hours",
    "window_value": 6
  },
  "schema_version": 2
}
```

A signal must reference:

- The `detector_run_id` that produced it.
- The evidence snapshot or state version used.
- The direct causal parent.
- The root trigger.
- The correlation ID.
- The generated or updated incident.
- Persisted `goal_relevance` naming the exact objective or constraint affected,
  the impact evidence and whether the active contract authorizes action.

`goal_relevance.relationship` is `direct` when the signal threatens an accepted
goal constraint, `indirect` when its quantified impact affects the primary
objective and `none` when no material relationship exists. The Signal Engine
must not emit an actionable signal with `relationship = none`.

BusinessSignal schema version 2 makes `goal_relevance` mandatory. Persisted
version 1 signals created before this field existed are read through a deterministic
compatibility backfill; malformed version 2 signals are rejected.

### 13.2 Materiality gate

A detector emits a business signal only when:

```text
affects_active_goal = true
AND estimated_impact >= max($100, 2% of projected weekly revenue)
AND eligible_actions_count > 0
AND no_equivalent_open_incident
AND cooldown_not_active_or_severity_increased
```

Default materiality parameters are demo configuration, not universal business rules.
An evaluation suppressed with `GOAL_NOT_AFFECTED` records the detector evidence
but never authorizes an autonomous action.

### 13.3 DetectorRun

The Signal Engine persists the deterministic evaluation that produced or suppressed a signal:

```json
{
  "detector_run_id": "detector_044",
  "detector_name": "inventory_plan_at_risk",
  "store_id": "demo_store",
  "goal_id": "goal_001",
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

Supported decisions:

- `TRIGGERED`
- `UPDATED_EXISTING_INCIDENT`
- `SUPPRESSED`
- `NO_MATERIAL_CHANGE`

Minimum deterministic reason codes:

- `THRESHOLD_EXCEEDED`
- `BELOW_THRESHOLD`
- `BELOW_MATERIALITY`
- `COOLDOWN_ACTIVE`
- `DUPLICATE_INCIDENT`
- `NO_ELIGIBLE_ACTION`
- `GOAL_NOT_AFFECTED`
- `SEVERITY_NOT_INCREASED`

For the MVP, every detector evaluation produced by Scenario Lab inputs, scheduled reviews and events relevant to the active goal is persisted. This permits the Console to explain both activation and non-activation.

### 13.4 Deduplication, cooldown and hysteresis

- One open incident per `deduplication_key`.
- Default cooldown: six hours for reactive signals; 24 hours for opportunity signals.
- New raw events update evidence on the existing incident.
- Severity increases may bypass cooldown.
- Resolution uses a lower threshold than activation to prevent oscillation.

Example:

```text
Inventory risk activates above 65% probability.
It is considered resolved only below 40%.
```

---

## 14. Seven end-to-end signal workflows

Overview:

| Signal                        | Trigger                                                                                       | Principal actions                                                       | Verification                                        |
| ----------------------------- | --------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ | ---------------------------------------------------- |
| `inventory_plan_at_risk`      | Stockout probability before goal end exceeds 65%                                              | Pause/replace bundle, adjust price, reduce exposure, promote substitute | Risk falls below 40%; margin remains valid          |
| `conversion_drop_detected`    | ≥100 sessions and conversion ≥25% below baseline                                              | Reorder storefront, restore layout, replace featured item               | Conversion improves ≥10% in next 100 sessions       |
| `margin_floor_at_risk`        | Projected margin below minimum plus 1-point buffer                                            | Raise price, reduce discount, pause bundle/campaign                     | Margin returns above minimum                        |
| `campaign_underperforming`    | Minimum sample reached and incremental profit negative or conversion ≥30% below baseline      | Pause campaign, change segment, product or offer                        | Spend stops or incremental profit becomes positive  |
| `bundle_opportunity_detected` | Support ≥5%, confidence ≥20%, lift ≥1.5, sufficient inventory and margin                      | Create bundle, cross-sell, feature bundle                               | Attach rate or AOV improves                         |
| `overstock_risk_detected`     | More than 45 days of supply and at least 30 days of inventory age                             | Feature product, bundle, bounded discount, campaign                     | Sell-through improves without margin breach         |
| `checkout_friction_detected`  | ≥50 checkouts, completion ≥15 points below baseline, ≥40% share a common supported reason     | Change shipping threshold, message or recommendation                    | Completion improves while economics remain valid    |

### 14.1 `inventory_plan_at_risk`

**Purpose:** Prevent an active plan from exhausting stock before the goal horizon ends.

**Raw inputs:** orders, inventory adjustments, confirmed inbound, active bundle or promotion changes.

**Default trigger:**

- `stockout_probability_before_goal_end > 0.65`, and
- `estimated_revenue_at_risk` passes materiality.

**Eligible actions:**

- Pause a bundle.
- Replace a bundle product.
- Increase price within the allowed limit to slow demand.
- Reduce storefront exposure.
- Promote a substitute with sufficient stock.

**Verification:**

- Stockout probability falls below 0.40.
- Projected gross margin remains at or above the goal constraint.
- No new inventory constraint is created for the substitute.

### 14.2 `conversion_drop_detected`

**Purpose:** Detect a material deterioration in storefront conversion.

**Raw inputs:** session completion, product views, cart activity and completed orders.

**Default trigger:**

- At least 100 eligible sessions in the current window.
- Current conversion is at least 25% below the comparable historical baseline.
- The expected revenue impact passes materiality.

**Eligible actions:**

- Reorder storefront products.
- Restore the previous storefront layout.
- Replace the featured product.
- Remove an underperforming featured offer.

**Verification:**

- Observe the next 100 sessions.
- Conversion improves by at least 10% relative to the degraded window.
- Margin and inventory constraints remain satisfied.

### 14.3 `margin_floor_at_risk`

**Purpose:** Prevent current actions or cost changes from violating the minimum gross margin.

**Raw inputs:** product cost changes, orders, price changes, discounts, bundles and promotions.

**Default trigger:**

- Projected horizon gross margin is below `minimum_gross_margin_pct + 0.01`.

**Eligible actions:**

- Increase price within the allowed limit.
- Reduce or remove a discount.
- Pause a bundle.
- Pause a campaign tied to a margin-destructive offer.

**Verification:**

- Projected and observed gross margin are at or above the configured minimum.
- The selected plan preserves the highest feasible revenue among valid alternatives.

### 14.4 `campaign_underperforming`

**Purpose:** Stop or modify campaign spend that is not creating sufficient commercial value.

**Raw inputs:** campaign started, sends, opens, clicks, conversions, revenue and spend.

**Default trigger:**

- At least four simulated hours have elapsed, and
- at least 100 recipients or $20 spend have accumulated, and
- incremental profit is negative or conversion is at least 30% below its baseline.

**Eligible actions:**

- Pause campaign.
- Change to an allowlisted segment.
- Change the promoted product or bundle.
- Reduce the offer while preserving margin.

**Verification:**

- If paused, no additional spend occurs.
- If modified, incremental profit becomes positive within the next observation window.
- Total campaign spend remains within the goal budget.

### 14.5 `bundle_opportunity_detected`

**Purpose:** Proactively create a commercially sound cross-sell opportunity.

**Raw inputs:** daily review, historical orders, product affinity, margins and inventory coverage.

**Default trigger:**

- `support >= 0.05`.
- `confidence >= 0.20`.
- `lift >= 1.50`.
- Both products have enough inventory for the horizon.
- A feasible discount preserves minimum margin.

**Eligible actions:**

- Create bundle.
- Add cross-sell recommendation.
- Feature the bundle on the storefront.

**Verification:**

- Bundle attach rate or average order value improves after the defined sample.
- Gross margin remains above the minimum.
- Stockout probability remains below the configured maximum.

### 14.6 `overstock_risk_detected`

**Purpose:** Improve sell-through of products carrying excessive inventory.

**Raw inputs:** daily review, inventory, sales velocity and inbound stock.

**Default trigger:**

- Days of supply exceed 45 days.
- Product has at least 30 days of inventory age.
- The item is not already part of an active mitigation.

**Eligible actions:**

- Feature product.
- Create bundle.
- Apply a bounded discount.
- Create a campaign to an allowlisted segment.

**Verification:**

- Sell-through rate improves or days of supply decreases.
- Gross margin remains compliant.
- Campaign budget remains compliant.

### 14.7 `checkout_friction_detected`

**Purpose:** Reduce material abandonment at checkout.

**Raw inputs:** checkout started, completed and abandoned events, stage and reason codes.

**Default trigger:**

- At least 50 checkout starts.
- Completion rate is at least 15 percentage points below baseline.
- At least 40% of abandonments share the same supported reason, such as shipping cost.

**Eligible actions:**

- Update free-shipping threshold within policy.
- Update checkout messaging.
- Add a relevant product recommendation that helps reach the threshold.

**Verification:**

- Completion rate improves in the next 50 checkout starts.
- Gross margin and shipping economics remain within constraints.

---

## 15. Agentic decision workflow

### 15.1 ADK graph

```text
LoadContext
    ↓
CommerceDirector
    ↓
ActionPlanner
    ↓
DeterministicSimulation (parallel per candidate)
    ↓
PolicyGate
    ↓
RiskAuditor
    ↓
PlanSelector
    ↓
ActionExecutor
    ↓
ScheduleVerification
    ↓
End
```

Each bounded execution receives a unique `workflow_run_id`, maps it to the native ADK `session_id` and `invocation_id`, and runs inside an OpenTelemetry trace. Google ADK instrumentation records agent, model and tool activity. Margvia adds custom spans for deterministic business stages that ADK cannot infer, including context loading, simulation, policy evaluation, resource locking, Commerce API execution and verification scheduling.

### 15.2 Agent responsibilities

#### Objective Compiler

- Converts supported natural language into a `GoalContractDraft`.
- Does not activate the goal.
- Returns unsupported or ambiguous fields explicitly.

#### Commerce Director

- Interprets a signal or daily review relative to the active goal.
- Produces a concise diagnosis, urgency and decision context.
- Does not call commerce tools.

#### Action Planner

- Produces two to four candidate plans.
- Each plan contains zero to three sequential, typed action steps.
- Each plan defines expected effect and verification policy.
- `NO_ACTION` must be included when acting is not clearly beneficial.

#### Risk Auditor

- Reviews only plans that passed deterministic policy checks.
- Looks for unsupported assumptions, conflicting effects, redundant actions and operational side effects.
- Cannot override a failed hard constraint.

#### Verifier

- The metric calculation is deterministic.
- Gemini may summarize the result and generate revised strategies only when a replan is required.

### 15.3 Model configuration

| Node               | Thinking level | Temperature intent   |
| ------------------ | -------------- | -------------------- |
| Objective Compiler | Medium         | Low variance         |
| Commerce Director  | Medium         | Low variance         |
| Action Planner     | High           | Controlled diversity |
| Risk Auditor       | High           | Conservative         |
| Merchant narrative | No model call  | Deterministic templates over persisted evidence |

All agent outputs must use strict structured schemas. On invalid output, the runtime performs one repair retry. A second failure marks the run `FAILED_SCHEMA` and does not execute tools.

### 15.4 Context policy

Agents receive structured summaries, not the complete raw event history:

- Active `GoalContract`.
- Current business snapshot.
- Relevant historical baseline.
- Signal evidence.
- Active incidents and locked entities.
- Eligible actions and tool schemas.
- Remaining budget and horizon.
- Previous action outcomes related to the same entity.

### 15.5 Agent execution records

For each structured model interaction, Margvia persists a compact `ModelCallSummary` generated from ADK event hooks and the model response usage metadata (see §24.5). The summary contains identifiers, model and prompt versions, latency, status, token usage and estimated cost. It does not duplicate full prompts, full responses or hidden model reasoning.

The structured outputs that affect business decisions are persisted as first-class artifacts:

- Diagnosis.
- Candidate plans.
- Risk audit.
- Selected plan.
- `NO_ACTION` rationale.
- Schema validation or repair failure.

A workflow run cannot be marked complete until its `AgentRunSummary` (§24.6) is finalized.

---

## 16. Candidate plan and simulation

### 16.1 CandidatePlan schema

```json
{
  "plan_id": "plan_001",
  "incident_id": "inc_001",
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

### 16.2 Simulation output

```json
{
  "plan_id": "plan_001",
  "expected_incremental_revenue": 310.0,
  "expected_gross_margin_pct": 0.334,
  "expected_marketing_spend": 0.0,
  "stockout_probability": 0.08,
  "expected_downside": 70.0,
  "confidence": 0.82,
  "constraint_results": {},
  "risk_adjusted_score": 183.2
}
```

### 16.3 Policy gate

A plan is rejected when any of the following is true:

- Expected gross margin is below the minimum.
- Total projected marketing spend exceeds the remaining budget.
- A price or discount change exceeds its limit.
- Post-action stockout probability exceeds the maximum.
- Expected downside exceeds the merchant’s limit.
- Confidence is below the minimum.
- A requested tool is not allowed.
- A product or campaign is locked by another higher-priority incident.
- A step lacks a valid rollback strategy when rollback is required.

Every rejected plan persists a deterministic reason code and the values evaluated by the rule.

### 16.4 Plan ranking

After filtering infeasible plans:

```text
risk_adjusted_score =
    expected_incremental_revenue × confidence
  − 0.50 × expected_downside
  − operational_action_cost
```

The coefficients are configurable. If the highest score is less than or equal to zero, Margvia selects `NO_ACTION`.

---

## 17. Tool gateway and action catalog

Gemini never writes directly to Firestore or the storefront. All changes go through typed internal Commerce API tools.

| Tool                               | Purpose                       | Key preconditions                     | Reversible |
| ---------------------------------- | ----------------------------- | ------------------------------------- | ---------- |
| `update_product_price`           | Change SKU price              | Within price-change and margin limits | Yes        |
| `update_product_discount`        | Add/change/remove discount    | Within discount and margin limits     | Yes        |
| `create_bundle`                  | Create a bundle               | Valid products, stock and margin      | Yes        |
| `pause_bundle`                   | Stop selling a bundle         | Bundle active                         | Yes        |
| `replace_bundle_product`         | Replace one bundle item       | Substitute valid and stocked          | Yes        |
| `reorder_storefront`             | Change product ordering       | Product IDs valid                     | Yes        |
| `set_featured_product`           | Change hero/featured item     | Product active                        | Yes        |
| `create_campaign`                | Activate sandbox campaign     | Segment allowlisted, spend available  | Yes        |
| `pause_campaign`                 | Stop sandbox campaign         | Campaign active                       | Yes        |
| `update_free_shipping_threshold` | Change threshold              | Within configured range               | Yes        |
| `update_checkout_message`        | Change checkout copy          | Approved template family              | Yes        |
| `rollback_action`                | Restore captured before-state | Valid rollback payload                | N/A        |

### Tool call requirements

Every call requires:

- `action_id`
- `plan_id`
- `goal_id`
- `incident_id`
- `signal_id` (when the plan responds to a signal)
- `workflow_run_id`
- `tool_call_id`
- `correlation_id`
- `root_trigger_id`
- `idempotency_key`
- expected resource version
- typed parameters
- OpenTelemetry trace context

Every response returns:

- execution status
- `tool_call_id`
- before-state
- after-state
- resource version
- emitted raw event IDs
- rollback payload
- execution latency
- error code when applicable
- trace ID and span ID

Every tool invocation produces both:

1. A technical span that shows timing, status and service boundaries.
2. A durable Firestore action-ledger record that shows the business mutation and rollback state.

Generated events reference the successful action through `causation_ref` (§12.5).

### Multi-step execution

- Steps run sequentially.
- Failure stops later steps.
- Successful prior steps are compensated in reverse order when safe.
- Each compensation has its own tool-call record and span.
- The plan remains `FAILED_PARTIAL` if compensation fails; compensation failure is recorded explicitly.
- A failed or partially compensated plan cannot be silently marked successful.

---

## 18. Incident and action lifecycle

### Incident state machine

```text
OPEN
→ PLANNING
→ POLICY_BLOCKED | EXECUTING
→ MONITORING
→ RESOLVED
   | REPLANNING
   | ROLLING_BACK
   | FAILED

REPLANNING → EXECUTING | POLICY_BLOCKED | FAILED
ROLLING_BACK → ROLLED_BACK | FAILED
```

### Priority

1. Active hard-constraint breach.
2. Imminent stockout or harmful active action.
3. Margin risk.
4. Checkout or conversion degradation.
5. Campaign underperformance.
6. Goal off-track daily review.
7. Proactive opportunity.

Higher-priority incidents can lock products or campaigns and suppress conflicting lower-priority plans. Lower-priority plans cannot modify locked resources.

### Action ledger

Every atomic action produces an immutable record containing:

- Action and plan IDs.
- Goal, incident and workflow-run IDs.
- Correlation ID and root trigger ID.
- Actor and model version.
- Tool name and validated parameters.
- Before-state and after-state.
- Expected commercial effect.
- Constraint evaluation.
- Idempotency key.
- Execution timestamps.
- Rollback payload.
- Generated event IDs.
- Verification status and observed result.
- Technical trace reference when available.

---

## 19. Technical architecture

### 19.1 Deployables

| Service           | Technology                  | Responsibility                                                                          |
| ----------------- | --------------------------- | ---------------------------------------------------------------------------------------- |
| `margvia-web`   | Next.js + TypeScript        | Storefront, Merchant Console, Scenario Lab and trace visualization in one app            |
| `commerce-api`  | Python + FastAPI + Pydantic | Source-of-truth API, domain validation, event creation, tool execution and business ledger |
| `signal-worker` | Python                      | Event consumption, metric updates, forecasting, DetectorRuns and seven detectors         |
| `agent-runtime` | Python + Google ADK         | Objective compilation, diagnosis, planning, auditing, replanning and agent run summaries |

### 19.2 Google Cloud services

| Service              | Use                                                                                               |
| -------------------- | -------------------------------------------------------------------------------------------------- |
| Cloud Run            | Deploy all four containers                                                                        |
| Vertex AI            | Gemini 3.7 Flash inference                                                                        |
| Firestore            | Operational state, goals, events, detector runs, signals, incidents, plans, actions, verifications and run summaries |
| Pub/Sub              | Decouple raw commerce events and business signals, with trace-context propagation                 |
| Cloud Tasks          | Schedule verification callbacks and controlled retries, with causal links                         |
| Cloud Scheduler      | Initial/daily reviews and horizon completion                                                      |
| Cloud Trace          | Technical distributed traces across services, agents, model calls and tools                       |
| Cloud Logging        | Technical logs, structured errors and proof of execution                                          |
| Cloud Monitoring     | Latency, error-rate, model-call and token-usage metrics and alerts                                |
| Telemetry (OTLP) API | OpenTelemetry export path to Google Cloud                                                         |
| Secret Manager       | Any non-service-account secrets                                                                   |

BigQuery is not required for the MVP. BigQuery Agent Analytics can be added later for offline analysis without changing the business audit model.

### 19.3 Pub/Sub topics

- `commerce-events`
- `business-signals`
- `agent-run-events`

### 19.4 Cloud Tasks queues

- `verification-tasks`
- `retry-tasks`

### 19.5 Observability flow

```text
ADK built-in OpenTelemetry
        +
Margvia custom spans
        ↓
Telemetry (OTLP) API
        ↓
Cloud Trace + Cloud Logging + Cloud Monitoring

Business artifacts and compact run summaries
        ↓
Firestore audit ledger
        ↓
Merchant Console / Scenario Lab
```

### 19.6 Trace propagation

- HTTP requests propagate W3C `traceparent` and `tracestate` headers.
- Pub/Sub messages propagate trace context and business IDs as message attributes.
- Cloud Tasks propagate trace context and business IDs as HTTP headers and payload fields.
- Each service records `correlation_id`, `root_trigger_id`, `workflow_run_id`, `trace_id` and `span_id` where applicable.
- A deferred verification or next-day review begins a new trace and links to the preceding trace rather than creating a week-long trace.
- For deterministic demo scenarios, tracing uses full sampling so every bounded run is inspectable.

### 19.7 Key architectural rule

```text
Gemini decides what should happen.
The Commerce API decides what is allowed to happen.
The Tool Gateway performs and records what actually happened.
The Verifier determines whether it worked.
The Firestore audit ledger explains why and what changed.
Cloud Trace explains how the execution moved through services, agents, model calls and tools.
```

Cloud Trace is not the source of truth for business audit because technical telemetry can have independent retention and sampling policies. Firestore persists the complete business decision chain for every MVP scenario.

---

## 20. Firestore data model

All collections are scoped by `store_id`, even though the MVP has one store.

```text
stores/{store_id}
products/{product_id}
inventory/{sku}
orders/{order_id}
sessions/{session_id}
checkouts/{checkout_id}
campaigns/{campaign_id}
bundles/{bundle_id}
goals/{goal_id}
business_snapshots/{snapshot_id}
events/{event_id}
detector_runs/{detector_run_id}
signals/{signal_id}
incidents/{incident_id}
plans/{plan_id}
actions/{action_id}
verifications/{verification_id}
agent_runs/{workflow_run_id}
model_calls/{model_call_id}
pricing_catalog/{pricing_version_id}
scenario_runs/{run_id}
```

### Required indexes

- Open incidents by `store_id + status + priority`.
- Signals by `store_id + type + detected_at`.
- Actions by `incident_id + created_at`.
- Events by `store_id + event_type + occurred_at`.
- Sessions/orders by `occurred_at` for rolling windows.
- Detector runs by `store_id + detector_name + evaluated_at`.
- Model calls by `workflow_run_id + started_at`.
- Agent runs by `goal_id + started_at`.

### Concurrency

- Aggregate updates use Firestore transactions.
- Entity writes use optimistic version checks.
- Incident locks prevent conflicting actions on the same resource.

---

## 21. API surface

### Merchant-facing

```text
POST   /v1/goals/compile
POST   /v1/goals
POST   /v1/goals/{goal_id}/activate
POST   /v1/goals/{goal_id}/pause
POST   /v1/goals/{goal_id}/resume
POST   /v1/goals/{goal_id}/cancel
GET    /v1/goals/current
GET    /v1/goals/{goal_id}/costs
GET    /v1/dashboard
GET    /v1/operating-summary
GET    /v1/decisions
GET    /v1/decisions/{decision_id}
GET    /v1/incidents
GET    /v1/incidents/{incident_id}
GET    /v1/incidents/{incident_id}/trace
GET    /v1/actions/{action_id}
POST   /v1/actions/{action_id}/rollback
```

The `operating-summary` and `decisions` endpoints are deterministic merchant
presentation projections over the same persisted artifacts returned by the
incident APIs. For the MVP, `decision_id` is the underlying `incident_id`.
`GET /v1/incidents/{incident_id}/trace` remains the technical source of truth;
the projection never creates a second decision record or invokes a model. The
decision list is a bounded, lightweight narrative projection; the selected
decision detail adds the complete technical evidence on demand. Overview and
Decisions share a short-lived, store-scoped projection snapshot, with artifact
reads batched by collection and the entity catalog loaded once per snapshot.

### Commerce events

```text
POST   /v1/orders
POST   /v1/inventory/adjustments
POST   /v1/inventory/inbound
POST   /v1/products/{product_id}/cost
POST   /v1/sessions
POST   /v1/checkouts
POST   /v1/campaigns/{campaign_id}/metrics
GET    /v1/storefront
POST   /v1/storefront/purchases
```

`GET /v1/storefront` returns products, bundles, layout, business-time `as_of`, exact
`inventory_by_sku` availability and `purchases_enabled`. `POST /v1/storefront/purchases` accepts
only `{purchase_id: UUID, product_id, quantity}` with quantity 1–5. The server resolves active
product, price, cost and stock; creation answers 201, exact replay 200, and product, stock,
idempotency or capability failures use stable 404/409 codes. The response confirms the order and
remaining stock only; it never claims that a detector, incident or agent run occurred.

### Scenario Lab

```text
GET    /v1/scenarios
POST   /v1/scenarios/{scenario_id}/reset
POST   /v1/scenarios/{scenario_id}/run
POST   /v1/scenarios/{scenario_id}/step
POST   /v1/scenarios/{scenario_id}/pause
POST   /v1/scenarios/{scenario_id}/continue
GET    /v1/scenarios/runs/{run_id}
GET    /v1/scenarios/runs/{run_id}/events
GET    /v1/scenarios/runs/{run_id}/causal-feed
GET    /v1/sandbox/perturbations
POST   /v1/sandbox/perturbations/{recipe_id}
```

### Internal

```text
POST   /internal/signals/process
POST   /internal/agent-runs
POST   /internal/actions/{tool_name}
POST   /internal/verifications/{verification_id}/run
```

Internal endpoints require Cloud Run service-to-service identity or a demo-only signed token in local mode.

---

## 22. Merchant Console requirements

The Console is a merchant operating surface, not an internal pipeline viewer.
Every default view answers the business questions in this order:

```text
What happened?
→ Why does it matter for this goal?
→ What did Margvia decide?
→ What changed in the business?
→ Did it work?
```

Internal identifiers, detector names, signal enums, tool names, raw field names,
model telemetry and PRD references must not appear in the default merchant layer.
They remain available in a collapsed `Technical details` disclosure.

### 22.1 Goal page

Must show:

- `Describe the outcome you want` as the primary intake.
- A guided clarification conversation for objective, horizon and guardrails.
- `What Margvia understood` as a business-readable outcome.
- `Boundaries Margvia must respect` in money, percentage and risk language.
- `What Margvia may change` using merchant verbs rather than tool identifiers.
- `Review goal` before persistence and `Activate Margvia` as an explicit confirmation.
- Active, paused and terminal goal status with pause, resume and end controls.
- Exact contract fields, action identifiers and model usage only inside `Technical details`.

The API sequence remains compile → guided clarification → create draft → explicit
activation. Presentation changes must never bypass validation or activate implicitly.

### 22.2 Dashboard

The first heading is the dynamic operating sentence returned by
`GET /v1/operating-summary`. The page then renders, in order:

1. Active goal and one-sentence operating brief.
2. Revenue versus no-action baseline, projected gross margin and remaining marketing budget.
3. `What Margvia is handling`, linked to the corresponding Decisions story.
4. Goal health, availability and next review.
5. Sales by category.

Goal health also carries the daily pulse: a compact line with the most recent
daily review's business-time instant and its outcome in merchant wording —
on track when the §9.3 gate suppressed, or that Margvia took a closer look
when it passed — read client-side from the persisted `daily_review_gate`
detector runs (`GET /v1/detector-runs`); before the first review the line is
simply absent.

The `GET /v1/dashboard` response also carries a `business_clock` object — the
virtual clock of §23 — and `next_daily_review` is computed on business time; with
no scenario run, business time equals real time.

The sentence is composed from the active goal and ranked current decisions; it must
work for zero, one or several situations. It must also be truthful about lifecycle:
only situations still in flight count as being handled; terminal situations are
never presented as active work — blocked or failed situations are surfaced as
needing the merchant's review, and closed situations as done. Once business time
passes the goal horizon's end, the sentence switches to week-complete wording:
what closed and what still needs the merchant. Product and campaign names keep
their capitalization, and headlines joined into the sentence must stay
grammatical. Model calls, estimated model cost, state
version, incident IDs and signal names are not dashboard content.

### 22.3 Decisions

`/console/decisions` is the canonical merchant workspace. Its left rail allows
several simultaneous decisions to be scanned and selected. The selected story shows:

- Merchant status and business headline. The status vocabulary translates the
  incident lifecycle (§18) into plain language: OPEN and PLANNING read
  `Evaluating options`; EXECUTING `Taking action`; MONITORING `Measuring
  results`; REPLANNING `Adjusting strategy`; ROLLING_BACK and ROLLED_BACK
  `Change reversed`; RESOLVED `Resolved`; POLICY_BLOCKED `Blocked — needs your
  review`; FAILED `Attempt failed — needs you`. Terminal states are labeled
  honestly — a blocked or failed situation must never present as still being
  watched or handled.
- Goal relationship and supporting metrics.
- What happened.
- Why it matters.
- The exact selected change, including entity, before/after value and duration when known.
- Why it was selected, alternatives considered and fallback.
- What changed and a storefront proof link after successful execution.
- Verification outcome or next measurement time.

Legacy `/console/incidents` routes redirect to Decisions. The incident remains the
underlying audit identity and is never duplicated as a second decision record.
The inbox must include every unresolved situation before filling its bounded
recent-history capacity with resolved items. A direct decision URL fetches that
decision independently of the current inbox page and shows a business-readable
unavailable state when it no longer exists.

### 22.4 Technical details

One collapsed disclosure preserves the complete proof in these sections:

- Evidence.
- Alternatives.
- Policy checks.
- Actions.
- Verification.
- Model usage.
- Raw events.
- Cloud Trace.

The technical evidence follows the full causal timeline:

```text
Raw event detected
→ Business state updated
→ DetectorRun persisted (activation or suppression reason)
→ Signal emitted
→ Incident opened
→ Candidate plans generated
→ Plans simulated
→ Constraints evaluated
→ Plan selected
→ Tools executed
→ Business state mutated and events generated
→ Verification scheduled
→ Result observed
→ Maintained / replanned / rolled back
```

Technical details must include:

- Root trigger and raw input events.
- State version evaluated.
- Evidence.
- Concise diagnosis.
- Candidate plans.
- Simulation results.
- Rejected plans and deterministic reasons.
- Selected plan.
- Model calls by agent stage and ADK invocation, with model, prompt-template version, latency and token usage per call.
- Estimated model cost per call, workflow run and incident.
- Before/after state.
- Generated events and their direct causal parent.
- Verification metric and outcome.
- Rollback control.
- Link to the corresponding Cloud Trace for technical inspection.

The UI displays concise decision rationales, not hidden chain-of-thought. Opening
technical details must require one explicit interaction and must not change the story.

### 22.5 Storefront

Must visibly reflect real state changes made by tools:

- Prices.
- Discounts.
- Bundles.
- Featured products.
- Product order.
- Shipping threshold and checkout message.
- Exact available stock for every product on the shelf and detail page, and for the featured
  product in the hero. Stock follows business time and updates through the existing live poll.
- A product-detail purchase simulation for 1–5 units when `purchases_enabled` is true, with
  pending, success, stock-conflict and out-of-stock states. The form sends no client-owned price,
  cost, source, event or causal fields.

A successful decision links to `/product/{product_id}` when the changed entity has a
product route and to `/` for storefront-wide, checkout, campaign or bundle changes.
Failed actions do not display a storefront proof link. The shopper-facing storefront
must not expose decision, detector, signal, model or trace copy.

With `MARGVIA_SHOPIFY_ENABLED=true`, synchronized Shopify stock remains visible but the purchase
form is absent. The purchase endpoint returns `PURCHASES_DISABLED`; public simulated orders,
inventory adjustments/inbound, Scenario Lab reset/run/step/continue and sandbox injection return
`SHOPIFY_AUTHORITATIVE_MODE`. Verified Shopify webhooks still call the domain service directly.
This boundary does not implement Shopify Admin writes or make `request_restock` a remote action.

---

## 23. Scenario Lab

The Scenario Lab exists for reproducibility, testing and the unedited demo. Its
default layer tells the same merchant story as Decisions; technical artifacts prove
that story without becoming the primary navigation.

### Core rule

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

### Controls

- Prepare scenario (reset → compile goal → create goal → activate goal → refresh goal).
- Run automatically.
- Step through events.
- Pause.
- Continue past the completed week (run state `extended`).
- Reset demo data inside `Technical details` with an explicit destructive warning.
- View raw event payloads.
- View current state and emitted signals.
- Inspect DetectorRuns.
- Open the resulting incident and action trace.
- Open the business trace.
- Open the technical Cloud Trace.
- Inspect model calls, tokens and estimated cost.
- Inspect tool calls and state mutations.

Every surface follows one **business clock**: a single virtual now derived from the
active scenario run and shared by every service, so charts, event stamps, the goal
horizon and the next review never mix two timelines. Run and step advance virtual
time at the scenario's time scale; pause freezes it. Once the timeline completes,
continue resumes the clock without replaying any timeline entry — the run enters the
`extended` state and ad-hoc activity (manual orders, injected events) keeps flowing
on simulation time; pausing an extension freezes the run back to `completed`. Reset —
ending the simulation — returns every surface to real time and erases the simulation
data, the active goal included. The run document carries the clock bookkeeping
(`virtual_now`, `next_virtual_at`, `virtual_end_at`, `clock_anchor_at`,
`total_virtual_days`); with no scenario run the business clock is the real clock and
the production path is unchanged.

Runtime and API failures follow the same layering: the default surface explains
what the merchant can do next, while status codes, internal reasons and raw error
details remain inside `Technical details`.

Every scenario card shows `Situation`, `Why it matters`, `What to watch`, `Success
looks like` and an expected duration. Its raw description, scenario ID, time scale,
timeline count, goal sentence and expected JSON remain technical details.

The live run renders, in order:

1. Business status sentence and active goal. While the scenario runs, the sentence
   communicates continuous operation — how many situations are in flight (terminal
   stories never count) and how far the selected story has progressed — never a
   single global pipeline position for the whole store.
2. Per-story five-stage rail: Activity detected → Situation found → Decision made →
   Change live → Result measured. Incidents open concurrently, each with its own
   causal chain, so the rail is scoped to the selected story's chain and labeled
   with that story's headline; no rail may aggregate unrelated incidents into one
   global maximum, and a story with no successful action yet sits at the stage its
   own chain reached.
3. The shared Decisions `BusinessStory` payload.
4. Aggregated business activity (for example, many order events become units purchased over time).
5. Run controls.
6. One collapsed technical disclosure containing all original proof panels.

The integrated week groups activity and decision stories under Day 1 through Day 7,
including adjustments and reversals in the day they occurred, and finishes with the
operating-summary sentence as the final goal report.

Each day card also carries a distinct `Daily review` fact: the business-time
instant at which `goal.daily_review_due` closed that day (the day named by the
event's `virtual_day`, since the review fires on the next midnight boundary)
and the gate's outcome in merchant wording — on track when the §9.3 gate
suppressed, that Margvia took a closer look when it passed — paired
client-side with the persisted `daily_review_gate` detector runs.

### Reset semantics and the goal precondition

Reset restores the deterministic starting point: it clears the entire store
state — any active or paused goal included — and reloads the versioned seed.
The reset response reports the goal it removed (`wiped_goal`), so surfaces can
tell the merchant that autonomy stopped and the goal must be activated again.

Because no scenario can meet its definition of done without an active goal,
`run` and `step` refuse to start while no goal is active. The default response
explains in business language that the scenario must be prepared first; internal
reason codes remain technical evidence. An explicit `allow_without_goal` override exists solely
to demonstrate suppression itself. The canonical operator order is therefore:
reset, activate the scenario's goal (compile from its goal sentence through the
normal `/v1/goals` endpoints — `goal.activated` is itself a raw event), then
run or step.

### The sandbox palette (interactive perturbations)

While the business clock is moving — run status `running`, or `extended` after the
completed week — the merchant can perturb the store from a curated palette and watch
Margvia notice, decide and act on its own. Recipes are composed **server-side**: each
one synthesizes 1..N ordinary raw commerce events and feeds them through the same
ingestion handlers as the public commerce endpoints and the scenario engine, so the
core rule above holds unchanged — no palette button ever injects a signal, and no raw
event ever invokes the model. Injected events are business-clock stamped root events
marked with `source = "sandbox"` and `source_context.sandbox = true` so surfaces can
badge merchant-caused activity.

Routes (public, section 21 style):

- `GET /v1/sandbox/perturbations` — the catalog: each recipe with merchant-facing
  copy (what happens, what Margvia should do), its valid targets composed server-side
  (products with current stock and price, active campaigns), and the intensity
  options; plus the live-run status and whether a goal is active (injection never
  requires a goal — detectors still evaluate and persist their runs — but Margvia
  only acts while a goal is active, so the catalog carries the hint).
- `POST /v1/sandbox/perturbations/{recipe_id}` — body `{target_id?, intensity}`
  (`small` | `medium` | `large`); answers 409 with a merchant-readable reason unless
  the latest scenario run is `running` or `extended`, validates the target, caps the
  events injected per call, and reports what was injected (event ids, count, the
  business-time stamp and a confirmation sentence).

The palette has five recipes; magnitudes are calibrated against the seeded store and
the section 14 trigger tables so that `medium` reliably crosses the target detector's
activation threshold (each proven by an integration test):

1. `demand_spike` (product) — a burst of ≤5-unit orders buying a fraction of the
   available stock → `inventory_plan_at_risk`.
2. `inventory_shock` (product) — one negative adjustment ("warehouse recount") sized
   against the product's trailing 7-day sales → `inventory_plan_at_risk`.
3. `checkout_errors` — a checkout wave dominated by `payment_failed` abandonments →
   `checkout_friction_detected`.
4. `low_intent_traffic` — a wave of non-converting sessions →
   `conversion_drop_detected`.
5. `campaign_burn` (campaign) — one metrics sync raising spend on top of the
   campaign's current numbers while revenue stays nearly flat →
   `campaign_underperforming`.

`small` is a deliberate nudge that Margvia may reasonably ignore (below threshold or
below materiality); `large` is unmistakable. The run page renders the palette beside
the run controls and disables it outside a live run with the same explanation the
API's 409 carries.

`GET /v1/scenarios/runs/{run_id}/events` merges timeline events with sandbox activity and
product-detail purchases committed inside the run's business-time interval. Storefront purchases
keep `source = "storefront"` and are never labeled as merchant sandbox injection.

### The causal feed (deterministic operations journal)

The run view tells the week as one chronological journal, and the server owns the
read model behind it: `GET /v1/scenarios/runs/{run_id}/causal-feed` groups every
persisted DetectorRun into causal cycles by `correlation_id` — the raw business
event, what Margvia saw (observed value against threshold), the incident it opened,
the change applied and the measured result — assembled entirely from the audit
collections with no model call anywhere. Cycles where at least one detector decided
`TRIGGERED` or `UPDATED_EXISTING_INCIDENT` appear in full; everything else collapses
into one per-day quiet aggregate ("N events — Margvia evaluated all of them; nothing
needed action") — evidence of continuous vigilance, never silence. Sandbox-injected
cycles are labeled merchant-caused from the events' `source = "sandbox"` marker, and
each day carries its `daily_review_gate` outcome pinned to the day it reviewed (the
event's `virtual_day`, since the review fires on the next midnight boundary). The
endpoint is a pure read on business time — it never writes anything, the scenario-run
document included — and days bucket against the run's `virtual_start`.

### Individual scenarios

1. Unexpected inventory reduction.
2. Conversion drop.
3. Margin floor at risk.
4. Underperforming campaign.
5. Bundle opportunity.
6. Overstock risk.
7. Checkout friction.

Each individual scenario must complete in under 90 seconds in accelerated mode.

### Integrated week scenario

A separate `weekly_autopilot` scenario must:

1. Activate the seven-day goal.
2. Generate an initial plan.
3. Run daily strategic reviews.
4. Introduce at least three material changes.
5. Force one replan.
6. Force one verification-based rollback or replacement.
7. End with a goal summary and final operating report.
8. Produce a complete causal trace across all bounded workflow and verification runs.
9. Report total model calls, tools used, token usage and estimated model cost by day and for the full goal.

This is the primary product story for the four-minute video. The seven individual scenarios prove breadth; the integrated week proves that Margvia owns an outcome over time rather than executing isolated tasks.

---

## 24. End-to-end traceability and model cost observability

### 24.1 Objective

Traceability must reconstruct the complete path from a business trigger to a terminal outcome without relying on hidden model reasoning.

The system must answer:

```text
What happened?
Why does it matter for the active goal?
What did Margvia decide and which alternatives were rejected?
What changed in the business state?
Did it work, require adjustment or get reversed?
```

The technical disclosure additionally answers why a detector activated or did not,
which evidence and state version were used, what each agent stage produced, which
tools ran, how much model usage and estimated cost were recorded, and how every
bounded Cloud Trace joins the causal chain.

### 24.2 Three-layer observability architecture

| Layer                            | Technology                                | Source of truth for                                                                    |
| -------------------------------- | ----------------------------------------- | --------------------------------------------------------------------------------------- |
| Business audit                   | Firestore                                 | Causality, detector decisions, plans, policies, mutations, rollback and verification   |
| Agent and distributed execution  | Google ADK + OpenTelemetry + Cloud Trace  | Agent stages, model calls, tool calls, service path, latency and errors                |
| Operations                       | Cloud Logging + Cloud Monitoring          | Structured errors, aggregate latency, call counts, token usage and alerts              |

The layers are linked by stable IDs, but they do not duplicate full payloads indiscriminately.

### 24.3 Bounded traces

Margvia does not create one technical trace that remains open for the entire seven-day goal.

A separate trace is created for each bounded operation:

- Goal activation.
- Daily strategic review.
- Reactive incident planning.
- Replanning attempt.
- Tool-execution request when separated by a service boundary.
- Deferred verification.
- Rollback.

The business timeline joins those traces using `goal_id`, `incident_id`, `correlation_id`, `root_trigger_id`, `workflow_run_id`, causal references and optional OpenTelemetry span links.

### 24.4 Required audit artifacts

| Artifact            | Required traceability content                                                                                    |
| ------------------- | ----------------------------------------------------------------------------------------------------------------- |
| `Event`             | Direct cause, root trigger, producer, state target and trace context                                             |
| `DetectorRun`       | Input events, state version, observed value, threshold, materiality, cooldown and reason code                    |
| `Signal`            | DetectorRun reference, evidence snapshot and affected goal                                                        |
| `Incident`          | Lifecycle, priority, resource locks and all workflow-run references                                               |
| `AgentRunSummary`   | Status, agents visited, model-call count, tool-call count, tokens, latency, estimated cost and trace reference   |
| `ModelCallSummary`  | ADK invocation/event IDs, agent stage, model, prompt version, usage metadata, latency, status and span reference |
| `Plan`              | Alternatives, simulations, policy results, ranking and selection                                                  |
| `Action`            | Tool, typed parameters, before/after state, generated events, rollback and span reference                        |
| `VerificationRun`   | Metric, baseline, observation, outcome, next decision and linked prior action                                     |

### 24.5 ModelCallSummary

Each model response creates a compact record:

```text
{
  "model_call_id": "llm_002",
  "workflow_run_id": "run_007",
  "goal_id": "goal_001",
  "incident_id": "inc_003",
  "agent_stage": "ActionPlanner",
  "adk_session_id": "<adk_session_id>",
  "adk_invocation_id": "<adk_invocation_id>",
  "adk_event_id": "<adk_event_id>",
  "model": "gemini-3.7-flash",
  "model_version": "<resolved_provider_version>",
  "prompt_template_id": "action_planner",
  "prompt_template_version": "v3",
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
  "pricing_catalog_version": "<internal_version_id>",
  "estimated_cost_usd": "<calculated_decimal>",
  "trace_id": "<otel_trace_id>",
  "span_id": "<otel_span_id>"
}
```

The block defines required fields and data provenance; it does not prescribe token counts, latency or model price.

### 24.6 AgentRunSummary

At the end of each bounded workflow run, `agent-runtime` persists:

- Trigger type and trigger reference.
- ADK session ID and invocation ID.
- Started and completed timestamps.
- Final status.
- Agents and deterministic stages visited.
- Model-call count.
- Schema-repair count.
- Tool-call count.
- Token totals by category.
- Estimated model cost.
- Errors and retry counts.
- Selected plan or `NO_ACTION`.
- Cloud Trace reference.

This record is the fast source for the Console. Cloud Trace remains the detailed technical source.

### 24.7 Model cost ledger

The MVP calculates model-inference cost at four levels:

```text
model call → workflow run → incident → active goal
```

Requirements:

- Use the response `usage_metadata` after execution rather than a preflight token estimate.
- Preserve the model name and resolved model version.
- Store a versioned pricing catalog with effective dates.
- Calculate cost deterministically from billable usage categories and the pricing version active at call time.
- Keep `estimated_model_cost_usd` separate from observed commercial impact.
- Recompute historical costs only when explicitly requested; otherwise preserve the price version used at execution time.
- Make no additional Gemini call to calculate cost.

The result is an operational estimate. Exact Google Cloud invoice reconciliation remains project-level and is not attributed to an individual incident in the MVP.

### 24.8 Prompt and reasoning-content policy

By default, the public MVP does not persist full prompt or response bodies in Firestore or attach them to trace span attributes.

It persists:

- Prompt template identifier, version and hash.
- Structured business inputs or references to their state version.
- Validated structured model outputs.
- Evidence used by the decision.
- Token counts, including thought-token counts when reported.
- Errors, retries and schema-repair outcomes.

It does not persist or display hidden chain-of-thought.

Optional full-content capture may be enabled only in local development for synthetic scenarios, with restricted access and short retention. It is disabled in the public deployment.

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
agent workflow run and model calls
↕
candidate plans, simulation and policy decisions
↕
tool calls and business-state changes
↕
generated events
↕
verification, replan or rollback
```

No action, verification or model-call summary may be orphaned from its goal, incident and causal chain.

### 24.10 Deterministic merchant narrative

Merchant copy is a read-only projection over persisted events, signals, incidents,
plans, policy verdicts, actions and verifications. It uses deterministic English
templates and entity-name resolution; it does not make another LLM call, invent
missing values or create a second source of truth. Overview, Decisions and Scenario
Lab consume the same projection contracts so their explanations cannot drift.

---

## 25. Functional acceptance criteria

### Merchant narrative

- Overview begins with a goal-relative operating sentence readable in one pass.
- Goal setup and review use business descriptions before exact contract fields.
- Decisions answers the five business questions for every supported signal type.
- The selected action names the entity, exact change and expected effect when evidence exists.
- Every decision identifies the affected objective or constraint and whether action was authorized.
- Successful visible changes link to the corresponding storefront proof.
- Scenario setup and live execution use the same story contract as Decisions.
- Raw identifiers, enums and technical vocabulary remain hidden until `Technical details` opens.
- Narrative generation makes zero additional model calls.
- Missing evidence is omitted or described as pending; no value is fabricated.

### Goal management

- A supported English goal compiles into a valid contract.
- Unsupported objectives return a clear error.
- The merchant can edit parsed constraints before activation.
- No autonomous action occurs before confirmation.
- Only one goal may be active.
- Pausing the goal prevents new plans but does not corrupt active verification records.

### Monitoring

- 1,000 raw events can be processed without 1,000 Gemini calls.
- Replaying an event does not change results twice.
- Rolling metrics update correctly from seeded data.
- Every detector is independently unit tested.
- Every relevant detector evaluation persists a DetectorRun with a deterministic decision reason.

### Agentic planning

- Each signal produces two to four candidates or an explicit `NO_ACTION`.
- At least one candidate plan in the test suite contains multiple sequential tools.
- All outputs validate against schemas.
- Invalid LLM output never reaches a tool.

### Constraints

- Every policy-violating test plan is rejected.
- Rejected plans are visible with machine-generated reason codes and the values evaluated by each rule.
- The auditor cannot override a hard constraint failure.
- Actions outside `allowed_actions` cannot execute.

### Execution

- Every action stores before/after state and rollback payload.
- Duplicate execution with the same idempotency key has no second effect.
- Partial plan failure triggers compensation.
- Storefront changes reflect persisted state.
- Tool-generated events reference the action that caused them.

### Verification

- Every successful execution creates a verification record and Cloud Task.
- Verification produces one of the defined outcomes.
- Harmful outcomes trigger rollback.
- Underperforming outcomes can replan at most twice.
- Incident reaches a terminal state.
- Deferred verification runs start a new bounded trace linked to the originating action.

### Traceability and cost

- Every bounded agent run finalizes an `AgentRunSummary` before the run is marked complete.
- Every model call with a response records usage metadata and an estimated cost with pricing version.
- Every terminal incident has a complete root-to-outcome business trace.
- No orphan action, verification or model-call record exists.
- No hidden chain-of-thought or full prompt body appears in public Firestore documents or span attributes.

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

A button that directly creates `inventory_plan_at_risk` does not satisfy this definition.

---

## 26. Non-functional requirements

### Reliability

- All event and task handlers are idempotent.
- Cloud Tasks and Pub/Sub retries cannot duplicate business actions or state transitions.
- Maximum agent schema repair retry: one.
- Maximum incident replans: two.
- Every run has a correlation ID; causal identifiers span the complete workflow.
- Firestore transactions protect aggregate state; optimistic resource versions protect actions.
- Tool-generated events always reference the causal action.
- An observability-export failure cannot change or block the business decision.
- Failed telemetry exports are surfaced through structured error logs and retry metrics.

### Performance

- Non-agent API endpoints: p95 under 500 ms in the demo environment.
- Signal evaluation after event receipt: under five seconds.
- Agent decision target: under 30 seconds.
- Scenario completion: under 90 seconds.
- Telemetry export must be asynchronous or batched and must not materially extend tool execution latency.
- Console trace summaries must load from Firestore without requiring a synchronous Cloud Trace query.

### Cost

- Cloud Run minimum instances set to zero.
- Gemini calls occur only for goal compilation, daily/reaction decisions, audits and necessary replans; never per order or session.
- Scenario runs have hard limits on LLM calls.
- Cloud billing alerts must be configured.
- Model cost is calculated from response usage metadata without additional model calls.
- Full prompt and response payloads are not duplicated across Firestore, Logging and Trace.
- BigQuery is not required for MVP observability.

### Security

- No real PII; synthetic data only.
- Tools use allowlists and typed schemas.
- Agent Runtime has no direct write access to commerce collections.
- Service accounts use least privilege.
- Secrets are not committed.
- Public demo controls are limited to synthetic scenarios.
- Full prompt/response capture is disabled in the public deployment.
- Trace attributes contain IDs and summaries, not secrets or unrestricted payloads.

### Observability

- ADK OpenTelemetry instrumentation enabled for all agent runs.
- Custom spans cover deterministic business stages and service boundaries.
- Trace context propagates through HTTP, Pub/Sub and Cloud Tasks.
- Full trace sampling is enabled for deterministic hackathon scenarios.
- Every bounded run writes an `AgentRunSummary` even if technical telemetry export fails.
- Every model call with a response writes token usage and an estimated cost.
- Every action ledger entry includes a technical trace reference when available.

### Explainability

Every decision must expose:

- Root trigger.
- Detector decision.
- Evidence used.
- Goal impact.
- Candidate alternatives.
- Deterministic constraint results.
- Selected action and expected effect.
- Tools used.
- Token and estimated-cost summary.
- Observed outcome.
- Rollback status.

### Reproducibility

- Scenario seeds are versioned.
- Local and Cloud Run setup are documented.
- Repository includes a single-command local demo path where practical.
- Architecture diagram and OpenAPI schema are committed.

---

## 27. Testing and evaluations

### Unit tests

- Goal contract validation.
- Revenue/margin formulas.
- Forecast calculations.
- Monte Carlo stockout probability with fixed seed.
- Seven detectors.
- Materiality gate.
- Detector reason codes.
- Causal-envelope validation.
- Policy rules.
- Action idempotency.
- Rollback and compensation.
- Usage-metadata normalization.
- Versioned model-cost calculation.

### Integration tests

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
- Pub/Sub trace propagation.
- Cloud Tasks trace propagation.
- Deferred verification → linked new trace.
- ADK model call → ModelCallSummary.
- ModelCallSummary → AgentRunSummary.

### Agent evaluations

Maintain an `evals/` suite for:

- Correct signal diagnosis.
- Valid candidate-plan schema.
- Tool allowlist compliance.
- Unsupported-assumption detection.
- Correct no-action decisions.
- Correct tool trajectory.
- Constraint compliance.
- Stable structured outputs under replay.

### Traceability and cost tests

- Model-call count in `AgentRunSummary` matches emitted model-call summaries.
- Tool-call count matches action-ledger records.
- Token totals equal the sum of call-level usage metadata.
- Incident cost equals the sum of its workflow-run costs.
- Goal cost equals the sum of its incident and strategic-run costs without double counting.
- Pricing-version changes do not silently rewrite historical cost.
- Every tool-created event references the successful action.
- Every terminal incident has a complete root-to-outcome business trace.
- No hidden chain-of-thought or full prompt body appears in public Firestore documents or span attributes.
- Telemetry-export failure does not block action execution or verification.

### Target metrics

- 7/7 end-to-end scenarios passing.
- 100% rejection of known policy-violating plans.
- 0 duplicate side effects in event replay tests.
- 100% executed actions with rollback payload.
- At least 90% correct tool trajectory across curated eval cases.
- Fewer than ten LLM runs during a 1,000-event integrated scenario.
- 100% of bounded agent runs have an `AgentRunSummary`.
- 100% of model responses expose usage metadata or an explicit `USAGE_UNAVAILABLE` status.
- 100% of model calls with usage metadata have an estimated cost and pricing version.
- 100% of terminal incidents have a complete business trace.
- 100% of deterministic demo runs have a technical trace reference.
- Zero orphan action, verification or model-call records.

---

## 28. Structured logging and run telemetry

This section complements §24: structured logs and metrics are the operations layer; §24 defines the business audit and technical trace layers.

Every agent run logs structured events:

```text
agent_run.started
context.loaded
detector_run.recorded
candidate_plan.generated
simulation.completed
policy.rejected
plan.selected
tool.started
tool.completed
tool.failed
verification.scheduled
verification.completed
rollback.started
rollback.completed
agent_run.completed
```

Required dimensions:

- `store_id`
- `goal_id`
- `signal_id`
- `incident_id`
- `plan_id`
- `action_id`
- `correlation_id`
- `root_trigger_id`
- `workflow_run_id`
- `trace_id` / `span_id`
- model name and configuration
- latency
- token usage
- estimated model cost
- status/error code

The demo must visibly show Cloud Logging, Cloud Trace, Vertex AI logs or Cloud Run execution alongside the live application.

---

## 29. Repository structure

```text
margvia/
├── apps/
│   └── web/                       # Storefront + Console + Scenario Lab + trace visualization
├── services/
│   ├── commerce_api/
│   ├── signal_worker/
│   └── agent_runtime/
├── packages/
│   ├── domain_models/
│   ├── event_schemas/             # Includes the causal-envelope library
│   ├── detectors/
│   ├── forecasting/
│   ├── simulator/
│   ├── policy_engine/
│   ├── tool_gateway/
│   ├── pricing_catalog/           # Versioned model pricing catalog
│   └── observability/             # OTel setup, custom spans, trace-context propagation helpers
├── scenarios/
│   ├── inventory_risk/
│   ├── conversion_drop/
│   ├── margin_risk/
│   ├── campaign_failure/
│   ├── bundle_opportunity/
│   ├── overstock/
│   ├── checkout_friction/
│   └── weekly_autopilot/
├── evals/
│   ├── diagnosis/
│   ├── planning/
│   ├── policy_compliance/
│   └── tool_trajectories/
├── docs/
│   ├── PRD.md
│   ├── architecture.md
│   ├── architecture.png
│   ├── devpost-story.md
│   ├── demo-script.md
│   └── build-log.md
├── infra/
│   ├── terraform/
│   └── deploy/
├── README.md
└── LICENSE
```

---

## 30. Implementation sequence

Instrumentation hooks are implemented with each epic. Epic 7 completes the aggregation and user-facing trace experience; it does not postpone foundational tracing until the end.

### Epic 0 — Repository, cloud skeleton and telemetry foundation

- Create new repository during the contest period.
- Establish monorepo structure.
- Create GCP project, service accounts and billing alerts.
- Deploy hello-world versions of all Cloud Run services.
- Create Firestore, Pub/Sub topics, Cloud Tasks queues and Scheduler job.
- Enable Cloud Trace, Logging, Monitoring and Telemetry (OTLP) APIs.
- Configure OpenTelemetry service names and exporters.
- Implement the common causal-envelope library and trace-context propagation helpers.
- Create the versioned pricing catalog.
- Add build log from the first commit; record the deployed `git_sha`.

### Epic 1 — Domain contracts and seeded store

- Implement Pydantic models and JSON schemas, including Event, DetectorRun and causal-reference schemas.
- Seed 12 products, inventory and 60 days of history.
- Implement core metrics and baseline forecast.
- Build basic storefront and dashboard read path.

### Epic 2 — Goal activation

- Implement Goal Compiler agent.
- Implement deterministic contract validator.
- Build goal confirmation UI.
- Persist and activate one goal; emit `goal.activated`.
- Trigger initial strategic review.
- Persist the first workflow-run and cost summary.

### Epic 3 — Event pipeline and Signal Engine

- Implement raw event ingestion and idempotency.
- Implement aggregate state updates.
- Implement detector registry.
- Complete inventory, margin and conversion detectors first.
- Add remaining four detectors.
- Persist DetectorRuns with suppression reason codes.
- Implement Pub/Sub trace-context propagation.

### Epic 4 — Agent workflow and simulator

- Implement ADK graph with ADK OpenTelemetry instrumentation.
- Implement diagnosis and candidate schemas.
- Implement deterministic simulation.
- Implement policy gate and risk auditor.
- Add no-action and plan selection.
- Implement ModelCallSummary and AgentRunSummary.
- Implement usage-metadata normalization.

### Epic 5 — Tool Gateway and action ledger

- Implement reversible tools.
- Add optimistic resource versions.
- Implement multi-step execution and compensation.
- Add custom tool-execution spans.
- Emit causally linked generated events.
- Surface actions in storefront and console.

### Epic 6 — Verification and rollback

- Create Cloud Tasks verification flow with trace-context and causal-link propagation.
- Implement outcome states and VerificationRun records.
- Implement replan and rollback.
- Complete incident lifecycle.

### Epic 7 — Traceability and cost UX

- Complete root-to-outcome business timeline in the Console.
- Model-call and tool-call counters.
- Token aggregation.
- Versioned cost calculation.
- Incident and goal cost summaries.
- Cloud Trace deep links.
- Public prompt-content safeguards.
- Trace-completeness validation.

### Epic 8 — Scenario Lab and seven workflows

- Build raw-event scenarios one by one.
- Add deterministic seeds and accelerated time.
- Enable full trace sampling for demo scenarios.
- Validate the complete definition of done for all seven.
- Build integrated weekly scenario.
- Run trace and cost acceptance tests.

### Epic 9 — Submission readiness

- Add architecture diagram including observability layers.
- Complete README and spin-up instructions.
- Make repository public unless there is a compelling reason not to.
- Deploy final Cloud Run build.
- Record proof of Google Cloud, including visible Cloud Trace, action ledger and cost summary evidence.
- Record four-minute English demo.
- Complete Devpost story using only implemented facts.

### Build priority rule

Do not begin optional bonus integrations until:

- All seven scenarios pass.
- The integrated weekly scenario passes.
- Trace and cost acceptance tests pass.
- Cloud deployment and logging proof are captured.
- README and architecture diagram are complete.

---

## 31. Risks and mitigations

| Risk                                        | Mitigation                                                                                        |
| -------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Seven scenarios create excessive scope       | Shared signal contract, one agent graph, one simulator and one action catalog                     |
| Agent is invoked too often                   | Deterministic state layer, materiality gate, cooldown, deduplication and daily limits             |
| LLM invents numbers                          | All financial metrics, forecasts and policy checks are deterministic                              |
| Agent performs unsafe changes                | Allowlisted tools, typed schemas, risk constraints and policy gate                                |
| Duplicate Pub/Sub or Cloud Tasks delivery    | Event IDs, idempotency keys and transactional checks                                              |
| Conflicting incidents modify same SKU        | Resource locks and explicit priority rules                                                        |
| Demo appears scripted                        | Scenario Lab injects raw events and shows every intermediate state                                |
| Verification overclaims causality            | Label results as observed/simulated and compare against a defined baseline                        |
| Cloud cost grows                             | Scale-to-zero, call budgets, seeded scenarios and billing alerts                                  |
| Project story becomes inaccurate             | Maintain `build-log.md` and update claims only after end-to-end implementation                    |
| Hackathon submission fails Stage One         | Submission checklist embedded in repository and tested before deadline                            |
| Telemetry adds latency or cost               | Asynchronous/batched export; full sampling only for deterministic demo scenarios                  |
| Telemetry failure blocks business decisions  | Firestore audit write is mandatory; trace export is best-effort with logged retry metrics         |
| Model cost figures are wrong or drift        | Versioned pricing catalog, usage-metadata provenance and dedicated cost reconciliation tests      |
| Prompts or reasoning leak into public data   | Prompt/reasoning-content policy; full capture disabled in public deployment; trace-attribute rules |

---

## 32. Hackathon submission checklist

### Required

- [ ] New repository created during the submission period.
- [ ] Gemini 3.7 Flash used through Vertex AI.
- [ ] Google ADK used in the agent runtime.
- [ ] Cloud Run deployment works.
- [ ] Firestore/Pub/Sub/Cloud Tasks/Scheduler are demonstrated.
- [ ] App supports English.
- [ ] Hosted URL provided.
- [ ] Public repository provided, or required judge accounts granted access.
- [ ] README contains local and cloud spin-up instructions.
- [ ] Architecture diagram committed, including observability layers.
- [ ] Data sources and synthetic data generation documented.
- [ ] Four-minute maximum public YouTube/Vimeo video.
- [ ] Video shows problem, value proposition, live execution and Google Cloud proof.
- [ ] Video or demo shows Cloud Trace, action ledger and cost summary evidence.
- [ ] Devpost description reflects actual implemented behavior.
- [ ] Submission remains unchanged during judging.

### To stand out, do after core completion

- [ ] Public build article or video with required hackathon statement.
- [ ] LinkedIn/X post with `#AllThingsAgenticHackathon`.
- [ ] Additional Google AI model integration that has a real product purpose.

---

## 33. Definition of Ready for coding

Coding may begin when the following are accepted as the implementation contract:

1. The MVP supports one objective: maximize net revenue over seven days (the contract validator accepts 3–14 day horizons; the demo default is seven).
2. The demo store and its 12-product seed with 60 days of synthetic history are the single source of scenario data.
3. The five explicit risk constraints in `GoalContract` are implemented, not just described.
4. The seven signal definitions and default demo thresholds are accepted.
5. The 12-tool action catalog is the complete autonomous action surface.
6. Every plan is limited to three sequential steps.
7. No raw event invokes Gemini directly.
8. Initial planning, daily review, reactive signals and verification are all required loops.
9. All seven scenarios and the integrated weekly scenario must run end-to-end.
10. No production commerce integration or cold-start mode is included.
11. All public UI and submission materials are in English.
12. Firestore is the source of truth for the complete business audit chain.
13. Google ADK plus OpenTelemetry and Cloud Trace provide the detailed technical execution trace.
14. Every bounded agent, replan, rollback and verification run has its own run identifier and trace reference; agent runs also preserve native ADK session and invocation IDs.
15. Long-running business continuity is represented by causal IDs and linked traces, not a single week-long span.
16. Every relevant detector evaluation is persisted with deterministic evidence and a reason code.
17. Every model response records usage metadata when available and an explicit status when unavailable.
18. Every model cost is an estimate calculated from a versioned pricing catalog without an additional LLM call.
19. Full prompt and response bodies are not persisted in the public MVP by default.
20. Hidden chain-of-thought is neither persisted nor displayed.
21. BigQuery is not required for implementation or judging.

With these decisions, the PRD is sufficiently specific to begin with Epic 0 and Epic 1 without further product clarification.
