# Margvia — Product Requirements Document (PRD)

**Version:** 1.0
**Status:** Ready for implementation
**Product:** Margvia — The Autonomous Commerce OS
**Track:** Taskmaster — All Things Agentic Hackathon
**Primary model:** Gemini 3.7 Flash through Vertex AI
**Agent framework:** Google ADK
**Target deployment:** Google Cloud Run + Firestore + Pub/Sub + Cloud Tasks + Cloud Scheduler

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

Margvia is not a recommendation dashboard and its primary interface is not a chatbot. The human defines the destination and the boundaries; Margvia manages the operational path.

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

| Criterion                             | Weight | Margvia proof                                                                                                                                       |
| ------------------------------------- | -----: | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| Innovation & Operational Utility      |    40% | Goal ownership, 24/7 background operation, real actions, daily adaptation, seven end-to-end signals and a complete closed loop                      |
| Architectural Discipline & Tech Stack |    30% | Deterministic monitoring, isolated tools, persistent state, idempotency, policy enforcement, rollback, failure handling and ADK workflow separation |
| Demo & Production Readiness           |    30% | Public Cloud Run deployment, reproducible repository, architecture diagram, Scenario Lab, action ledger and unedited execution in the demo          |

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

The demo vertical is illustrative. Margvia itself remains positioned as a commerce operating layer rather than a personal-care product.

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
- Show a complete event → signal → plan → action → verification audit trail.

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
- Kubernetes, BigQuery, vector databases or Memory Bank.
- Autonomous actions outside a strict allowlist.
- Production-grade identity, billing or role-based access control.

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

---

## 8. Locked MVP decisions

| Decision                     | MVP choice                                                                                   |
| ---------------------------- | -------------------------------------------------------------------------------------------- |
| Product name                 | Margvia — The Autonomous Commerce OS                                                        |
| Track                        | Taskmaster                                                                                   |
| Core objective               | Maximize net revenue over a seven-day horizon                                                |
| Number of active goals       | One per store                                                                                |
| Autonomy mode                | Autonomous within confirmed constraints                                                      |
| Primary model                | Gemini 3.7 Flash via Vertex AI                                                               |
| Agent framework              | Google ADK                                                                                   |
| Store integration            | Custom sandbox storefront                                                                    |
| Historical data              | 60 days, synthetic and seeded                                                                |
| Store size                   | 12 products, three categories                                                                |
| Currency                     | USD                                                                                          |
| Interface language           | English                                                                                      |
| Verification                 | Cloud Tasks, accelerated in Scenario Lab                                                     |
| Proactive cadence            | Initial plan plus one daily strategic review                                                 |
| Reactive signals             | Seven material business signals                                                              |
| Maximum plan size            | Three sequential atomic actions                                                              |
| Maximum replans per incident | Two                                                                                          |
| External customer messaging  | Simulated campaign activation in the sandbox; optional test email only after core completion |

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

1. Load historical baseline and current state.
2. Project seven-day revenue with no additional action.
3. Identify current opportunities and risks.
4. Generate two to four candidate plans.
5. Simulate and validate them.
6. Execute the highest-value feasible plan, or explicitly log `NO_ACTION`.
7. Schedule verification and the next daily review.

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

The daily loop may execute at most one proactive plan to avoid thrashing.

### 9.4 Reactive loop

Raw commerce events continuously update state. They do not directly invoke Gemini.

A business signal invokes the agent only when all are true:

1. The signal affects the active goal or a hard constraint.
2. The impact is material.
3. At least one permitted action is available.
4. The signal is not a duplicate of an open incident.
5. The entity is not inside a cooldown unless severity increased.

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
available_inventory = on_hand − reserved
```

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

```json
{
  "event_id": "evt_001",
  "event_type": "order.created",
  "store_id": "demo_store",
  "entity_ids": ["order_001", "sku_A"],
  "occurred_at": "2026-08-25T14:32:00Z",
  "source": "storefront",
  "correlation_id": "session_122",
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

### 12.3 Event processing guarantees

- Every event has a unique `event_id`.
- Event handlers must be idempotent.
- Replaying the same event must not duplicate state transitions or actions.
- Events are appended to an immutable event log collection.
- The signal engine may update aggregate state transactionally.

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
  "schema_version": 1
}
```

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

### 13.3 Deduplication, cooldown and hysteresis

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
| UI summary         | Low            | Concise              |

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
- `idempotency_key`
- expected resource version
- typed parameters

Every response returns:

- execution status
- before-state
- after-state
- resource version
- emitted raw event IDs
- rollback payload
- error code when applicable

### Multi-step execution

- Steps run sequentially.
- Failure stops later steps.
- Successful prior steps are compensated in reverse order when safe.
- The plan remains `FAILED_PARTIAL` if compensation fails.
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

Higher-priority incidents can lock products or campaigns and suppress conflicting lower-priority plans.

### Action ledger

Every atomic action produces an immutable record containing:

- Action and plan IDs.
- Actor and model version.
- Tool name and validated parameters.
- Before-state and after-state.
- Expected commercial effect.
- Constraint evaluation.
- Idempotency key.
- Execution timestamps.
- Rollback payload.
- Verification status and observed result.

---

## 19. Technical architecture

### 19.1 Deployables

| Service           | Technology                  | Responsibility                                                      |
| ----------------- | --------------------------- | ------------------------------------------------------------------- |
| `margvia-web`   | Next.js + TypeScript        | Storefront, Merchant Console and Scenario Lab in one app            |
| `commerce-api`  | Python + FastAPI + Pydantic | Source-of-truth API, domain validation and tool execution           |
| `signal-worker` | Python                      | Event consumption, metric updates, forecasting and seven detectors  |
| `agent-runtime` | Python + Google ADK         | Objective compilation, diagnosis, planning, auditing and replanning |

### 19.2 Google Cloud services

| Service         | Use                                                                           |
| --------------- | ----------------------------------------------------------------------------- |
| Cloud Run       | Deploy all four containers                                                    |
| Vertex AI       | Gemini 3.7 Flash inference                                                    |
| Firestore       | Operational state, goals, events, incidents, plans, actions and verifications |
| Pub/Sub         | Decouple raw commerce events and business signals                             |
| Cloud Tasks     | Schedule verification callbacks and controlled retries                        |
| Cloud Scheduler | Initial/daily reviews and horizon completion                                  |
| Cloud Logging   | Technical logs and proof of execution                                         |
| Secret Manager  | Any non-service-account secrets                                               |

### 19.3 Pub/Sub topics

- `commerce-events`
- `business-signals`
- `agent-run-events`

### 19.4 Cloud Tasks queues

- `verification-tasks`
- `retry-tasks`

### 19.5 Key architectural rule

```text
Gemini decides what should happen.
The Commerce API decides what is allowed to happen.
The Tool Gateway performs and records what actually happened.
The Verifier determines whether it worked.
```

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
signals/{signal_id}
incidents/{incident_id}
plans/{plan_id}
actions/{action_id}
verifications/{verification_id}
scenario_runs/{run_id}
```

### Required indexes

- Open incidents by `store_id + status + priority`.
- Signals by `store_id + type + detected_at`.
- Actions by `incident_id + created_at`.
- Events by `store_id + event_type + occurred_at`.
- Sessions/orders by `occurred_at` for rolling windows.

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
GET    /v1/dashboard
GET    /v1/incidents
GET    /v1/incidents/{incident_id}
GET    /v1/actions/{action_id}
POST   /v1/actions/{action_id}/rollback
```

### Commerce events

```text
POST   /v1/orders
POST   /v1/inventory/adjustments
POST   /v1/inventory/inbound
POST   /v1/products/{product_id}/cost
POST   /v1/sessions
POST   /v1/checkouts
POST   /v1/campaigns/{campaign_id}/metrics
```

### Scenario Lab

```text
GET    /v1/scenarios
POST   /v1/scenarios/{scenario_id}/reset
POST   /v1/scenarios/{scenario_id}/run
POST   /v1/scenarios/{scenario_id}/step
POST   /v1/scenarios/{scenario_id}/pause
GET    /v1/scenarios/runs/{run_id}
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

### 22.1 Goal page

Must show:

- Natural-language objective.
- Parsed objective and horizon.
- Hard and risk constraints.
- Allowed actions.
- Draft/active/paused/completed status.
- Explicit confirmation before activation.

### 22.2 Dashboard

Must show:

- Revenue realized.
- No-action baseline forecast.
- Current forecast.
- Revenue lift versus baseline.
- Current/projected gross margin.
- Marketing spend and remaining budget.
- Stockout risk summary.
- Autonomy status.
- Next daily review.
- Active incidents.

### 22.3 Incident timeline

Must show:

```text
Raw event detected
→ Business state updated
→ Signal emitted
→ Incident opened
→ Candidate plans generated
→ Plans simulated
→ Constraints evaluated
→ Plan selected
→ Tools executed
→ Verification scheduled
→ Result observed
→ Maintained / replanned / rolled back
```

### 22.4 Plan detail

Must show:

- Evidence.
- Concise diagnosis.
- Candidate plans.
- Simulation results.
- Rejected plans and deterministic reasons.
- Selected plan.
- Before/after state.
- Verification metric and outcome.
- Rollback control.

The UI displays concise decision rationales, not hidden chain-of-thought.

### 22.5 Storefront

Must visibly reflect real state changes made by tools:

- Prices.
- Discounts.
- Bundles.
- Featured products.
- Product order.
- Shipping threshold and checkout message.

---

## 23. Scenario Lab

The Scenario Lab exists for reproducibility, testing and the unedited demo.

### Core rule

Scenario buttons must inject **raw operational events**, never final business signals.

```text
Raw events
→ State update
→ Signal detection
→ Agentic decision
→ Constraint validation
→ Real action
→ Verification
```

### Controls

- Reset scenario.
- Run automatically.
- Step through events.
- Pause.
- View raw event payloads.
- View current state and emitted signals.
- Open the resulting incident and action trace.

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
7. End with a goal summary.

This is the primary product story for the four-minute video. The seven individual scenarios prove breadth; the integrated week proves that Margvia owns an outcome over time rather than executing isolated tasks.

---

## 24. Functional acceptance criteria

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

### Agentic planning

- Each signal produces two to four candidates or an explicit `NO_ACTION`.
- At least one candidate plan in the test suite contains multiple sequential tools.
- All outputs validate against schemas.
- Invalid LLM output never reaches a tool.

### Constraints

- Every policy-violating test plan is rejected.
- Rejected plans are visible with machine-generated reason codes.
- The auditor cannot override a hard constraint failure.
- Actions outside `allowed_actions` cannot execute.

### Execution

- Every action stores before/after state and rollback payload.
- Duplicate execution with the same idempotency key has no second effect.
- Partial plan failure triggers compensation.
- Storefront changes reflect persisted state.

### Verification

- Every successful execution creates a verification record and Cloud Task.
- Verification produces one of the defined outcomes.
- Harmful outcomes trigger rollback.
- Underperforming outcomes can replan at most twice.
- Incident reaches a terminal state.

### Seven workflows

All seven scenarios must satisfy this complete definition of done:

1. Begin with raw events or scheduled raw review.
2. Update deterministic business state.
3. Emit the correct material signal exactly once.
4. Open or update one incident.
5. Invoke the ADK workflow.
6. Generate multiple alternatives.
7. Simulate alternatives.
8. Reject invalid alternatives.
9. Execute at least one real sandbox action.
10. Record an immutable action ledger entry.
11. Schedule and run verification.
12. Maintain, replan or roll back based on observed results.

---

## 25. Non-functional requirements

### Reliability

- All event and task handlers are idempotent.
- Cloud Tasks and Pub/Sub retries cannot duplicate business actions.
- Maximum agent schema repair retry: one.
- Maximum incident replans: two.
- Every run has a correlation ID.

### Performance

- Non-agent API endpoints: p95 under 500 ms in the demo environment.
- Signal evaluation after event receipt: under five seconds.
- Agent decision target: under 30 seconds.
- Scenario completion: under 90 seconds.

### Cost

- Cloud Run minimum instances set to zero.
- Gemini calls occur only for goal compilation, daily/reaction decisions, audits and necessary replans.
- Scenario runs have hard limits on LLM calls.
- Cloud billing alerts must be configured.

### Security

- No real PII.
- Tools use allowlists and typed schemas.
- Agent Runtime has no direct write access to commerce collections.
- Service accounts use least privilege.
- Secrets are not committed.
- Public demo controls are limited to synthetic scenarios.

### Explainability

Every decision must expose:

- Evidence used.
- Goal impact.
- Candidate alternatives.
- Deterministic constraint results.
- Selected action and expected effect.
- Observed outcome.

### Reproducibility

- Scenario seeds are versioned.
- Local and Cloud Run setup are documented.
- Repository includes a single-command local demo path where practical.
- Architecture diagram and OpenAPI schema are committed.

---

## 26. Testing and evaluations

### Unit tests

- Goal contract validation.
- Revenue/margin formulas.
- Forecast calculations.
- Monte Carlo stockout probability with fixed seed.
- Seven detectors.
- Materiality gate.
- Policy rules.
- Action idempotency.
- Rollback and compensation.

### Integration tests

- Raw event → Firestore state.
- Raw event → signal.
- Signal → incident.
- Incident → ADK plan.
- Plan → simulation → policy.
- Plan → tool execution → action ledger.
- Action → Cloud Task → verification.

### Agent evaluations

Maintain an `evals/` suite for:

- Correct signal diagnosis.
- Valid candidate-plan schema.
- Tool allowlist compliance.
- Unsupported-assumption detection.
- Correct no-action decisions.
- Correct tool trajectory.
- Constraint compliance.

### Target metrics

- 7/7 end-to-end scenarios passing.
- 100% rejection of known policy-violating plans.
- 0 duplicate side effects in event replay tests.
- 100% executed actions with rollback payload.
- At least 90% correct tool trajectory across curated eval cases.
- Fewer than ten LLM runs during a 1,000-event integrated scenario.

---

## 27. Observability

Every agent run logs structured events:

```text
agent_run.started
context.loaded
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
- model name and configuration
- latency
- token usage
- status/error code

The demo must visibly show either Cloud Logging, Vertex AI logs or Cloud Run execution alongside the live application.

---

## 28. Repository structure

```text
margvia/
├── apps/
│   └── web/                       # Storefront + Console + Scenario Lab
├── services/
│   ├── commerce_api/
│   ├── signal_worker/
│   └── agent_runtime/
├── packages/
│   ├── domain_models/
│   ├── event_schemas/
│   ├── detectors/
│   ├── forecasting/
│   ├── simulator/
│   ├── policy_engine/
│   ├── tool_gateway/
│   └── observability/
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

## 29. Implementation sequence

### Epic 0 — Repository and cloud skeleton

- Create new repository during the contest period.
- Establish monorepo structure.
- Create GCP project, service accounts and billing alerts.
- Deploy hello-world versions of all Cloud Run services.
- Create Firestore, Pub/Sub topics, Cloud Tasks queues and Scheduler job.
- Add build log from the first commit.

### Epic 1 — Domain contracts and seeded store

- Implement Pydantic models and JSON schemas.
- Seed 12 products, inventory and 60 days of history.
- Implement core metrics and baseline forecast.
- Build basic storefront and dashboard read path.

### Epic 2 — Goal activation

- Implement Goal Compiler agent.
- Implement deterministic contract validator.
- Build goal confirmation UI.
- Persist and activate one goal.
- Trigger initial strategic review.

### Epic 3 — Event pipeline and Signal Engine

- Implement raw event ingestion and idempotency.
- Implement aggregate state updates.
- Implement detector registry.
- Complete inventory, margin and conversion detectors first.
- Add remaining four detectors.

### Epic 4 — Agent workflow and simulator

- Implement ADK graph.
- Implement diagnosis and candidate schemas.
- Implement deterministic simulation.
- Implement policy gate and risk auditor.
- Add no-action and plan selection.

### Epic 5 — Tool Gateway and action ledger

- Implement reversible tools.
- Add optimistic resource versions.
- Implement multi-step execution and compensation.
- Surface actions in storefront and console.

### Epic 6 — Verification and rollback

- Create Cloud Tasks verification flow.
- Implement outcome states.
- Implement replan and rollback.
- Complete incident lifecycle.

### Epic 7 — Scenario Lab and seven workflows

- Build raw-event scenarios one by one.
- Add deterministic seeds and accelerated time.
- Validate the complete definition of done for all seven.
- Build integrated weekly scenario.

### Epic 8 — Submission readiness

- Add architecture diagram.
- Complete README and spin-up instructions.
- Make repository public unless there is a compelling reason not to.
- Deploy final Cloud Run build.
- Record proof of Google Cloud.
- Record four-minute English demo.
- Complete Devpost story using only implemented facts.

### Build priority rule

Do not begin optional bonus integrations until:

- All seven scenarios pass.
- The integrated weekly scenario passes.
- Cloud deployment and logging proof are captured.
- README and architecture diagram are complete.

---

## 30. Risks and mitigations

| Risk                                      | Mitigation                                                                            |
| ----------------------------------------- | ------------------------------------------------------------------------------------- |
| Seven scenarios create excessive scope    | Shared signal contract, one agent graph, one simulator and one action catalog         |
| Agent is invoked too often                | Deterministic state layer, materiality gate, cooldown, deduplication and daily limits |
| LLM invents numbers                       | All financial metrics, forecasts and policy checks are deterministic                  |
| Agent performs unsafe changes             | Allowlisted tools, typed schemas, risk constraints and policy gate                    |
| Duplicate Pub/Sub or Cloud Tasks delivery | Event IDs, idempotency keys and transactional checks                                  |
| Conflicting incidents modify same SKU     | Resource locks and explicit priority rules                                            |
| Demo appears scripted                     | Scenario Lab injects raw events and shows every intermediate state                    |
| Verification overclaims causality         | Label results as observed/simulated and compare against a defined baseline            |
| Cloud cost grows                          | Scale-to-zero, call budgets, seeded scenarios and billing alerts                      |
| Project story becomes inaccurate          | Maintain`build-log.md` and update claims only after end-to-end implementation       |
| Hackathon submission fails Stage One      | Submission checklist embedded in repository and tested before deadline                |

---

## 31. Hackathon submission checklist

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
- [ ] Architecture diagram committed.
- [ ] Data sources and synthetic data generation documented.
- [ ] Four-minute maximum public YouTube/Vimeo video.
- [ ] Video shows problem, value proposition, live execution and Google Cloud proof.
- [ ] Devpost description reflects actual implemented behavior.
- [ ] Submission remains unchanged during judging.

### To stand out, do after core completion

- [ ] Public build article or video with required hackathon statement.
- [ ] LinkedIn/X post with `#AllThingsAgenticHackathon`.
- [ ] Additional Google AI model integration that has a real product purpose.

---

## 32. Definition of Ready for coding

Coding may begin when the following are accepted as the implementation contract:

1. The MVP supports one objective: maximize net revenue over seven days.
2. The demo store and its 12-product seed are the single source of scenario data.
3. The five explicit risk constraints in `GoalContract` are implemented, not just described.
4. The seven signal definitions and default demo thresholds are accepted.
5. The 12-tool action catalog is the complete autonomous action surface.
6. Every plan is limited to three sequential steps.
7. No raw event invokes Gemini directly.
8. Initial planning, daily review, reactive signals and verification are all required loops.
9. All seven scenarios and the integrated weekly scenario must run end-to-end.
10. No production commerce integration or cold-start mode is included.

With these decisions, the PRD is sufficiently specific to begin with Epic 0 and Epic 1 without further product clarification.
