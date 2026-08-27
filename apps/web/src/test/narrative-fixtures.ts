import type { BusinessStory, OperatingSummary } from "@/lib/types";

export const inventoryStory: BusinessStory = {
  story_id: "inc_inventory",
  decision_id: "inc_inventory",
  headline: "Silk Finish Hair Oil may sell out before the goal ends",
  status: "Measuring results",
  category: "Inventory",
  opened_at: "2026-08-25T10:03:00+00:00",
  goal_relevance: {
    relationship: "direct",
    objective_or_constraint: "risk_constraints.maximum_stockout_probability_after_action",
    explanation: "Your goal requires keeping best sellers available.",
    estimated_goal_impact: 320,
    impact_calculation: { estimated_revenue_at_risk: 320 },
    action_authorized: true,
  },
  what_happened:
    "Customers purchased 26 units in 12 minutes and 8 units were removed after damage.",
  business_impact:
    "Stockout risk is 97%, putting an estimated $320.00 in revenue at risk.",
  decision: {
    selected_action:
      "Increase Silk Finish Hair Oil's price by 5%, from $32.00 to $33.60.",
    affected_entity: "Silk Finish Hair Oil",
    before_value: 32,
    after_value: 33.6,
    duration: "four days",
    expected_effect: "Reduce stockout risk below 40% and keep gross margin above 30%.",
    why_selected: "This option protects more revenue than featuring a substitute.",
    goal_constraints_protected: ["Avoid stockouts on best sellers"],
    alternatives_considered: [
      {
        summary: "Feature a well-stocked substitute.",
        selected: false,
        reason_not_selected: "It produced lower expected revenue.",
      },
    ],
    fallback: "Feature a well-stocked substitute if demand remains high.",
  },
  actions: [
    {
      status: "SUCCESS",
      what_changed:
        "Silk Finish Hair Oil's price changed from $32.00 to $33.60.",
      started_at: "2026-08-25T10:06:00+00:00",
      storefront_url: "/product/prod_hair_oil",
    },
  ],
  outcome: null,
  next_check: "Results will be evaluated Aug 26 at 10:00 AM.",
  supporting_metrics: [
    { label: "Stockout risk", value: "97%" },
    { label: "Revenue at risk", value: "$320.00" },
  ],
  technical_evidence: {
    incident_id: "inc_inventory",
    correlation_id: "corr_inventory",
    root_trigger_id: "evt_inventory",
    goal_id: "goal_1",
    status: "MONITORING",
    timeline: [],
    artifacts: {
      incident: {
        incident_id: "inc_inventory",
        store_id: "demo_store",
        goal_id: "goal_1",
        goal_version: 1,
        signal_id: "sig_inventory",
        signal_type: "inventory_plan_at_risk",
        severity: "high",
        status: "MONITORING",
        priority: 2,
        deduplication_key: "inventory_plan_at_risk:HAIR-OIL-100",
        entity_ids: ["HAIR-OIL-100"],
        locked_entity_ids: [],
        replan_count: 0,
        workflow_run_ids: [],
        correlation_id: "corr_inventory",
        root_trigger_id: "evt_inventory",
        causation_ref: null,
        evidence: {},
        opened_at: "2026-08-25T10:03:00+00:00",
        resolved_at: null,
        merchant_disposition: null,
        schema_version: 1,
      },
      events: [],
      detector_runs: [],
      signals: [{ type: "inventory_plan_at_risk" }],
      agent_runs: [],
      model_calls: [],
      plans: [],
      actions: [],
      generated_events: [],
      verifications: [],
      intervention_requests: [],
      merchant_instructions: [],
      goal_amendments: [],
      goal_revisions: [],
    },
    trace_refs: [],
  },
};

export const operatingSummary: OperatingSummary = {
  goal_health: "on_track",
  goal_clause: "Your revenue goal is on track.",
  active_work_clause:
    "Margvia is handling one situation: Silk Finish Hair Oil may sell out before the goal ends.",
  sentence:
    "Your revenue goal is on track; Margvia is handling one situation: Silk Finish Hair Oil may sell out before the goal ends.",
  primary_story_id: "inc_inventory",
  primary_headline: "Silk Finish Hair Oil may sell out before the goal ends",
  active_story_count: 1,
  generated_at: "2026-08-25T12:00:00+00:00",
  evidence_refs: ["inc_inventory"],
};
