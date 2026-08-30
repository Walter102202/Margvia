/**
 * Wire DTOs for the Margvia commerce API (PRD section 21).
 *
 * These mirror the real response shapes produced by
 * `services/commerce_api/margvia_commerce` (routes + domain services) and the
 * document shapes documented in `packages/tool_gateway/margvia_tools/tools/common.py`.
 * Documents managed by the platform store also carry `_version` (optimistic
 * concurrency) and `_updated_at` (ISO-8601 UTC).
 */

// --------------------------------------------------------------------------
// Shared primitives
// --------------------------------------------------------------------------

export interface VersionedDoc {
  _version?: number;
  _updated_at?: string;
}

export type ToolName =
  | "update_product_price"
  | "update_product_discount"
  | "create_bundle"
  | "pause_bundle"
  | "replace_bundle_product"
  | "reorder_storefront"
  | "set_featured_product"
  | "create_campaign"
  | "pause_campaign"
  | "update_free_shipping_threshold"
  | "update_checkout_message"
  | "request_restock"
  | "update_product_status"
  | "rollback_action";

export type SignalType =
  | "inventory_plan_at_risk"
  | "conversion_drop_detected"
  | "margin_floor_at_risk"
  | "campaign_underperforming"
  | "bundle_opportunity_detected"
  | "overstock_risk_detected"
  | "checkout_friction_detected";

export type Severity = "low" | "medium" | "high" | "critical";

export type IncidentStatus =
  | "OPEN"
  | "PLANNING"
  /** Every proposed action plan was removed by the policy gate or the risk auditor. */
  | "POLICY_BLOCKED"
  /** Permitted options survived and ranking judged none worth taking (PRD 16.4). */
  | "NO_ACTION"
  | "EXECUTING"
  | "MONITORING"
  | "RESOLVED"
  | "REPLANNING"
  | "ROLLING_BACK"
  | "ROLLED_BACK"
  | "FAILED"
  | "CLOSED_BY_MERCHANT";

export type GoalStatus = "draft" | "active" | "paused" | "completed" | "cancelled";

// --------------------------------------------------------------------------
// Commerce documents (tool_gateway common.py shapes)
// --------------------------------------------------------------------------

export interface Product extends VersionedDoc {
  product_id: string;
  store_id: string;
  sku: string;
  name: string;
  category: string;
  unit_cost: number;
  price: number;
  /** Fraction in [0, 1): 0.15 means 15% off. */
  discount_pct: number;
  elasticity: number;
  active: boolean;
  schema_version: number;
}

export interface Bundle extends VersionedDoc {
  bundle_id: string;
  store_id: string;
  name: string;
  product_skus: string[];
  bundle_price: number;
  status: "active" | "paused";
  created_at: string | null;
  schema_version: number;
}

/** `stores/{store_id}.storefront` — the layout tools mutate exactly these fields. */
export interface StorefrontConfig {
  /** Promoted products, shown first. */
  featured_ids: string[];
  /** Full display order of product ids. */
  product_order: string[];
  /** Hero product. */
  featured_product_id: string | null;
  free_shipping_threshold: number | null;
  checkout_message: string;
  checkout_message_template_id: string | null;
}

export interface CustomerSegment {
  segment_id: string;
  name: string;
  allowlisted: boolean;
  size: number;
}

export interface StockLevelView {
  available: number;
  status: "in_stock" | "out_of_stock";
}

/**
 * Aggregate storefront read used by the shop UI.
 *
 * NOTE: served by `GET /v1/storefront` on the commerce API — a read companion
 * to the PRD 22.5 requirement that the storefront reflects persisted state
 * (products + bundles + `stores/{store_id}.storefront`). See lib/api.ts.
 */
export interface StorefrontView {
  store_id: string;
  storefront: StorefrontConfig;
  products: Product[];
  bundles: Bundle[];
  inventory_by_sku: Record<string, StockLevelView>;
  purchases_enabled: boolean;
  as_of: string;
}

export interface StorefrontPurchaseIn {
  purchase_id: string;
  product_id: string;
  quantity: number;
}

export interface StorefrontPurchaseResult extends StorefrontPurchaseIn {
  order_id: string;
  event_id: string;
  sku: string;
  unit_price: number;
  total: number;
  available_after: number;
  deduplicated: boolean;
}

// --------------------------------------------------------------------------
// Goals (PRD section 10.2)
// --------------------------------------------------------------------------

export interface Objective {
  metric: string;
  direction: string;
  target_value: number | null;
  comparison_baseline: string;
}

export interface Horizon {
  start_at: string;
  end_at: string;
  timezone: string;
}

export interface HardConstraints {
  minimum_gross_margin_pct: number;
  maximum_marketing_spend: number;
}

export interface RiskConstraints {
  maximum_price_change_pct_per_action: number;
  maximum_discount_pct: number;
  maximum_stockout_probability_after_action: number;
  maximum_expected_downside: number;
  minimum_plan_confidence: number;
}

export interface GoalContract extends VersionedDoc {
  goal_id: string;
  store_id: string;
  source_text: string;
  objective: Objective;
  horizon: Horizon;
  hard_constraints: HardConstraints;
  risk_constraints: RiskConstraints;
  allowed_actions: ToolName[];
  autonomy_mode: string;
  status: GoalStatus;
  version: number;
  activated_at?: string;
  /** Present on the activate response only. */
  activation_event_id?: string;
}

/** Draft payload accepted by POST /v1/goals (ids/status are server-managed). */
export type GoalContractDraft = Omit<
  GoalContract,
  "goal_id" | "store_id" | "status" | "_version" | "_updated_at"
> &
  Partial<Pick<GoalContract, "goal_id" | "store_id" | "status">>;

export interface GoalValidationError {
  code: string;
  field: string | null;
  message: string;
  details: Record<string, unknown>;
}

export interface CompileError {
  error: string;
  explanation: string;
}

export type GoalIntakeStatus = "clarifying" | "ready" | "unsupported";
export type GoalIntakeField = "objective" | "horizon" | "guardrails";

export interface GoalIntakeMessage {
  role: "user" | "assistant";
  content: string;
}

export interface GoalIntakeOption {
  label: string;
  value: string;
  recommended: boolean;
}

export interface GoalIntakeQuestion {
  field: GoalIntakeField;
  prompt: string;
  options: GoalIntakeOption[];
}

export interface GuidedGoalCompileRequest {
  source_text: string;
  guided: true;
  messages: GoalIntakeMessage[];
  draft?: GoalContractDraft;
  edited_fields?: string[];
}

export interface GuidedGoalCompileResponse {
  status: GoalIntakeStatus;
  assistant_message: string;
  confirmed_fields: GoalIntakeField[];
  question: GoalIntakeQuestion | null;
  draft: GoalContract | null;
}

/** POST /v1/goals/compile returns a draft contract or a structured error. */
export type CompileGoalResponse = (Partial<GoalContract> & Record<string, unknown>) | CompileError;

export function isCompileError(res: unknown): res is CompileError {
  return (
    res !== null &&
    typeof res === "object" &&
    "error" in res &&
    typeof (res as CompileError).error === "string"
  );
}

// --------------------------------------------------------------------------
// Cost roll-ups (PRD section 24.7; dashboard_service.aggregate_goal_costs)
// --------------------------------------------------------------------------

export type UsageCategory =
  | "prompt_tokens"
  | "candidate_tokens"
  | "cached_content_tokens"
  | "tool_use_prompt_tokens"
  | "thought_tokens"
  | "total_tokens";

export interface CostBucket {
  model_call_count: number;
  /** Calls with no computable cost (unknown model or missing usage metadata). */
  unpriced_call_count: number;
  /** Decimal serialized as string, USD; null when no call in the bucket could be priced. */
  estimated_cost_usd: string | null;
  tokens: Record<UsageCategory, number>;
}

export interface GoalCosts {
  goal_id: string;
  total: CostBucket & { agent_run_count: number };
  by_day: Array<CostBucket & { date: string }>;
  by_run: Array<
    CostBucket & {
      workflow_run_id: string;
      incident_id: string | null;
      status: string | null;
      trigger_type: string | null;
    }
  >;
  by_incident: Array<CostBucket & { incident_id: string | null }>;
  /** PRD 9.6 "model calls by agent stage": the fourth partition of the same call set. */
  by_stage: Array<CostBucket & { agent_stage: string }>;
}

// --------------------------------------------------------------------------
// Goal summary (PRD section 9.6; goal_summary_service.build_goal_summary)
// --------------------------------------------------------------------------

export interface GoalSummaryStockout {
  stocked_out_skus: string[];
  stocked_out_count: number;
  at_risk_count: number;
  at_risk_skus: StockoutRiskSku[];
}

export interface GoalSummaryFinancials {
  closing_snapshot_id: string | null;
  closing_as_of: string | null;
  revenue_realized: number | null;
  baseline_forecast: number | null;
  current_forecast: number | null;
  revenue_lift: number | null;
  /** (realized - baseline) / baseline as a fraction; null without a baseline. */
  revenue_vs_baseline_pct: number | null;
  gross_margin_pct: number | null;
  minimum_gross_margin_pct: number | null;
  marketing_spend: number | null;
  maximum_marketing_spend: number | null;
  remaining_budget: number | null;
  stockout: GoalSummaryStockout | null;
  inventory_coverage_days_min: number | null;
}

export interface GoalSummaryCounts {
  events: { total: number; raw: number; tool_generated: number };
  detector_runs: {
    total: number;
    material: number;
    suppressed: number;
    by_decision: Record<string, number>;
  };
  signals: number;
  incidents: { total: number; replans: number; by_status: Record<string, number> };
  plans: {
    proposed: number;
    executed: number;
    /** PRD 9.6 "maintained": SUCCESS verifications, the verifier's keep decision. */
    maintained: number;
    by_status: Record<string, number>;
  };
  verifications: { total: number; pending: number; by_outcome: Record<string, number> };
  rollbacks: { total: number; by_actor: Record<string, number> };
}

export interface GoalSummaryAutonomy {
  /** 0 by construction: once active, Margvia never waits for approval to execute (PRD 9.1). */
  approvals_required: 0;
  /** Intervention requests opened for the merchant: a real count, not an approval. */
  review_requests_opened: { total: number; by_status: Record<string, number> };
  /** Every merchant act on the goal, each counted once (a rollback's action and incident record are one click). */
  human_interventions: {
    total: number;
    manual_actions: number;
    incident_records: number;
    merchant_instructions: { total: number; by_status: Record<string, number> };
    goal_amendments_confirmed: number;
  };
  actions_by_actor: Record<string, number>;
}

export interface GoalSummaryModelUsage {
  agent_run_count: number;
  model_call_count: number;
  event_count: number;
  /** PRD 27 target metric; null when no event fell inside the horizon. */
  llm_runs_per_1000_events: number | null;
  cost: {
    total: CostBucket & { agent_run_count: number };
    by_stage: GoalCosts["by_stage"];
    by_day: GoalCosts["by_day"];
  };
}

/** `GET /v1/goals/{id}/summary` (the persisted `goal_summaries/{goal_id}` projection). */
export interface GoalSummary {
  schema_version: number;
  goal_id: string;
  store_id: string;
  goal_version: number;
  goal_status: GoalStatus | null;
  /** Business-clock instant of the computation (never the real clock mid-simulation). */
  computed_at: string;
  horizon: { start_at: string; end_at: string; days: number };
  /** True while business time has not reached horizon.end_at. */
  partial: boolean;
  day_index: number;
  total_days: number;
  counts: GoalSummaryCounts;
  financials: GoalSummaryFinancials;
  autonomy: GoalSummaryAutonomy;
  model_usage: GoalSummaryModelUsage;
  causation_ref: { artifact_type: "goal"; artifact_id: string };
}

// --------------------------------------------------------------------------
// Marketing ledger (`GET /v1/goals/{id}/marketing-ledger`)
// --------------------------------------------------------------------------

/** What Margvia decided about one campaign, and where the proof lives. */
export type MarketingLedgerDecisionKind = "kept_at_activation" | "paused" | "created";

/** Was the campaign already running when the goal started, or opened by Margvia? */
export type MarketingLedgerOrigin = "inherited" | "created_by_margvia";

export interface MarketingLedgerDecision {
  kind: MarketingLedgerDecisionKind;
  action_id: string | null;
  workflow_run_id: string | null;
  incident_id: string | null;
}

export interface MarketingLedgerLine {
  campaign_id: string;
  name: string;
  origin: MarketingLedgerOrigin;
  /** The campaign document's own status: active / paused / ended / draft. */
  status: string;
  spend_at_activation: number;
  spend_now: number;
  spend_since_activation: number;
  channel: string | null;
  simulated: boolean;
  target_id: string | null;
  target_name: string | null;
  segment_id: string | null;
  segment_name: string | null;
  offer_pct: number | null;
  decision: MarketingLedgerDecision | null;
}

export interface MarketingLedger {
  goal_id: string;
  goal_version: number;
  /** True for a goal activated before the per-campaign freeze existed: the
   *  figures are the store's lifetime spend, not the goal's. */
  baseline_missing: boolean;
  maximum_marketing_spend: number | null;
  spent: number;
  remaining: number | null;
  /** Ordered by spend since activation (desc), then campaign id. */
  lines: MarketingLedgerLine[];
}

// --------------------------------------------------------------------------
// Dashboard (PRD section 22.2; dashboard_service.build_dashboard)
// --------------------------------------------------------------------------

export interface StockoutRiskSku {
  sku: string;
  available: number;
  safety_stock: number;
  days_of_supply: number;
}

export interface IncidentSummary {
  incident_id: string;
  signal_type: SignalType;
  severity: Severity;
  status: IncidentStatus;
  priority: number;
  opened_at: string;
}

export interface OutboundNotification {
  delivery_id: string;
  incident_id: string;
  kind: "ACTION_EXECUTED" | "ROLLED_BACK" | "POLICY_BLOCKED";
  channel: "telegram" | "console";
  status: "SENT" | "FAILED" | "AVAILABLE_IN_THREAD";
  sent_at: string;
}

/**
 * The single virtual "now" shared by every service (margvia_domain.business_clock).
 * During a Scenario Lab run time is compressed by `speed`; without a run the
 * clock degrades to real time (`mode: "real"`). `extended` is the post-week
 * play state: the timeline is done but business time keeps flowing.
 */
export type BusinessClockMode =
  | "real"
  | "ready"
  | "running"
  | "paused"
  | "completed"
  | "extended";

export interface BusinessClock {
  mode: BusinessClockMode;
  now: string;
  /**
   * Interpolation cap: while `running`, the ISO instant the client must not
   * extrapolate past (the server clock is pinned there while the engine
   * processes a timeline entry); null in every other mode.
   */
  until: string | null;
  day: number | null;
  total_days: number | null;
  speed: number;
  scenario_id: string | null;
  scenario_run_id: string | null;
  virtual_start: string | null;
}

// A type alias, not an interface: `dailyReviewOutcome` takes the shared
// `DailyReviewGateView` (an indexed type), and only aliases get the implicit
// index signature that makes this assignable to it.
export type LastDailyReview = {
  evaluated_at: string;
  decision: string;
  reason_code: string;
  gate: {
    realized_revenue: number | null;
    target_pace: number | null;
    underperforming: boolean | null;
    remaining_budget: number | null;
    /** Suppression cause ("no active goal" / "goal horizon ended"); else null. */
    reason: string | null;
    opportunities_count: number;
  };
  decision_id: string | null;
};
/** `GET /v1/dashboard.morning_brief` — the slot payload, not the whole document. */
export interface MorningBriefSlot {
  brief_id: string;
  day_index: number | null;
  business_date: string;
  headline: string;
  paragraphs: string[];
  /** Business-clock instant at which the slot returns to the deterministic brief. */
  visible_until: string;
}

/** One persisted `daily_briefs` document (`GET /v1/goals/{id}/briefs`). */
export interface MorningBrief {
  brief_id: string;
  store_id: string;
  goal_id: string;
  goal_version: number;
  business_date: string;
  day_index: number | null;
  generated_business_at: string;
  generated_at: string;
  workflow_run_id: string;
  gate_decision: string | null;
  headline: string;
  paragraphs: string[];
  mentions: string[];
  model_call_id: string | null;
  status: string;
  schema_version: number;
}

export interface MorningBriefList {
  briefs: MorningBrief[];
  count: number;
}

/**
 * The brief as it appears on the `daily_review` decision that wrote it
 * (`GET /v1/decisions/{run_id}.morning_brief`). `status` is carried so a brief
 * that failed its schema is reported as failed rather than silently absent —
 * the decision page is an audit surface, not the dashboard slot.
 */
export interface DecisionMorningBrief {
  brief_id: string;
  business_date: string;
  day_index: number | null;
  headline: string;
  paragraphs: string[];
  generated_business_at: string;
  status: string;
}

export interface Dashboard {
  store_id: string;
  as_of: string;
  business_clock: BusinessClock;
  state_version: number;
  revenue_realized: number;
  baseline_forecast: number;
  current_forecast: number;
  revenue_lift: number;
  gross_margin_current: number | null;
  gross_margin_projected: number | null;
  marketing_spend: number;
  remaining_budget: number | null;
  /** `tracked_count` = every SKU the snapshot tracks: the "N of M" denominator. */
  stockout_risk: { at_risk_count: number; tracked_count?: number; skus: StockoutRiskSku[] };
  autonomy: { mode: string; goal_status: GoalStatus } | null;
  next_daily_review: string | null;
  /**
   * The most recent PRD 9.3 daily-review decision, served by the API instead of
   * being scavenged from the 500-row `/v1/detector-runs` list (where the gate
   * rows fell out of the window about three business days into a run).
   * `decision_id` is the strategic run the gate triggered; null when suppressed.
   */
  last_daily_review: LastDailyReview | null;
  /**
   * The daily review's model-written brief while its morning window is open
   * (design extension over PRD 9.3: the gate suppresses planning, never the
   * brief). Null outside the window and when no brief exists yet.
   */
  morning_brief: MorningBriefSlot | null;
  /** Today's brief id whether or not its window is open (the "read it" link). */
  todays_brief_id: string | null;
  active_incidents: IncidentSummary[];
  active_incident_count: number;
  outbound_notifications?: OutboundNotification[];
  goal: {
    goal_id: string;
    source_text: string;
    status: GoalStatus;
    horizon: Horizon;
  } | null;
  model_call_count: number;
  /** Null when model calls exist but none could be priced (never a silent "$0"). */
  estimated_model_cost_usd: string | null;
  /** Live Scenario Lab run mirrored into the console (null when nothing is running). */
  lab: {
    scenario_run_id: string;
    scenario_id: string;
    status: ScenarioRunStatus;
    current_index: number;
    total_entries: number;
    virtual_day: number;
  } | null;
}

// --------------------------------------------------------------------------
// Merchant narrative (business-first projection over incident artifacts)
// --------------------------------------------------------------------------

export type MerchantDecisionStatus =
  | "Watching"
  | "Evaluating options"
  | "Taking action"
  | "Measuring results"
  | "Adjusting strategy"
  | "Change reversed"
  | "Blocked — needs your review"
  | "Reviewed — no action worth taking"
  | "Closed by you"
  | "Waiting on your review"
  | "Attempt failed — needs you"
  | "Resolved";

/**
 * What produced a decision. `incident` is a detected business situation;
 * `goal_activation` and `daily_review` are STRATEGIC runs — the agent acting on
 * the goal itself, with no signal and no incident behind it (PRD 9.2 point 5,
 * 9.3). Strategic runs have no incident state machine: they borrow the
 * `MerchantDecisionStatus` vocabulary from their verification.
 */
export type DecisionKind = "incident" | "goal_activation" | "daily_review";

export interface GoalRelevance {
  relationship: "direct" | "indirect" | "none";
  objective_or_constraint: string;
  explanation: string;
  estimated_goal_impact: number | null;
  impact_calculation: Record<string, unknown>;
  action_authorized: boolean;
}

export interface DecisionAlternative {
  summary: string;
  selected: boolean;
  reason_not_selected: string;
}

export interface DecisionNarrative {
  selected_action: string | null;
  affected_entity: string | null;
  before_value: unknown;
  after_value: unknown;
  duration: string | null;
  expected_effect: string | null;
  why_selected: string | null;
  goal_constraints_protected: string[];
  alternatives_considered: DecisionAlternative[];
  fallback: string | null;
}

/** A decision the owner must close outside Margvia (e.g. place the restock order). */
export interface MerchantFollowUp {
  kind: "restock_confirmation";
  sku: string;
  product_name: string;
  units: number;
  lead_time_days: number | null;
  /** Business-time ISO stamp of the confirmed inbound lot, when persisted. */
  eta: string | null;
}

export interface BusinessActionNarrative {
  tool?: string | null;
  status: string | null;
  what_changed: string;
  started_at: string | null;
  storefront_url: string | null;
  /** Present only when the executed action needs the owner's final call. */
  merchant_follow_up?: MerchantFollowUp | null;
}

export interface SupportingMetric {
  label: string;
  value: string;
}

export interface BusinessStory {
  story_id: string;
  /** Incident id, or the `workflow_run_id` of an incident-less strategic run. */
  decision_id: string;
  kind: DecisionKind;
  /** Goal day a `daily_review` decision covered; null for every other kind. */
  day_index: number | null;
  headline: string;
  status: MerchantDecisionStatus;
  category: string;
  opened_at: string;
  goal_relevance: GoalRelevance;
  what_happened: string;
  business_impact: string;
  decision: DecisionNarrative;
  actions: BusinessActionNarrative[];
  outcome: string | null;
  next_check: string | null;
  supporting_metrics: SupportingMetric[];
  /**
   * The morning brief this daily review wrote, on detail reads only: the inbox
   * row shows a headline, not prose. Null for every other kind and for a
   * review whose brief has not been written.
   */
  morning_brief?: DecisionMorningBrief | null;
  /** Present on decision detail responses; omitted from the lightweight inbox list. */
  technical_evidence?: IncidentTrace;
}

export interface DecisionList {
  decisions: BusinessStory[];
  count: number;
}

export interface OperatingSummary {
  goal_health: "no_goal" | "on_track" | "at_risk";
  goal_clause: string;
  active_work_clause: string;
  sentence: string;
  /**
   * "Since activation Margvia made N changes; latest: …" — every executed plan,
   * incident and strategic alike. Null until the first change is made.
   */
  changes_sentence: string | null;
  changes_count: number;
  primary_story_id: string | null;
  primary_headline: string | null;
  active_story_count: number;
  generated_at: string;
  evidence_refs: string[];
}

export interface DailySalesDay {
  date: string;
  total_cents: number;
  by_category_cents: Record<string, number>;
}

/** `GET /v1/dashboard/today` — today's orders, cut at the business day the run defines. */
export interface TodayPulse {
  business_date: string;
  window_start: string;
  as_of: string;
  orders: number;
  units: number;
  revenue_cents: number;
  top_sellers: Array<{ sku: string; name: string; units: number }>;
  /** Same weekday one week earlier over the same elapsed window; null without history. */
  same_weekday_last_week: {
    business_date: string;
    orders: number;
    units: number;
    revenue_cents: number;
  } | null;
}

export interface DailySales {
  currency: "USD";
  start_date: string;
  end_date: string;
  categories: string[];
  days: DailySalesDay[];
}

export type DailySalesQuery =
  | { days: 7 | 30 }
  | { startDate: string; endDate: string };

// --------------------------------------------------------------------------
// Incidents + business trace (PRD sections 18, 22.3)
// --------------------------------------------------------------------------

export interface Incident extends VersionedDoc {
  incident_id: string;
  store_id: string;
  goal_id: string | null;
  goal_version: number;
  signal_id: string | null;
  signal_type: SignalType;
  severity: Severity;
  status: IncidentStatus;
  priority: number;
  deduplication_key: string;
  entity_ids: string[];
  locked_entity_ids: string[];
  replan_count: number;
  workflow_run_ids: string[];
  correlation_id: string;
  root_trigger_id: string;
  causation_ref: { artifact_type: string; artifact_id: string } | null;
  evidence: Record<string, unknown>;
  opened_at: string;
  resolved_at: string | null;
  merchant_disposition: string | null;
  /** Outbound decision notices (Telegram / console thread), one per attempt. */
  notifications?: DecisionNotification[];
  schema_version: number;
}

export interface DecisionNotification {
  channel: string | null;
  status: string;
  external_ref: string | null;
  kind: "ACTION_EXECUTED" | "ROLLED_BACK" | "POLICY_BLOCKED" | "STOCK_EXHAUSTED";
  at: string;
  error?: string;
}

export interface IncidentList {
  incidents: Incident[];
  count: number;
}

export type DirectiveKind =
  | "EXECUTE_ACTION"
  | "REQUEST_REPLAN"
  | "ACCEPT_AND_CLOSE"
  | "REQUEST_EXPLANATION"
  | "AMEND_GOAL_CONTRACT";

export type MerchantInstructionStatus =
  | "RECEIVED"
  | "QUEUE_FAILED"
  | "COMPILING"
  | "NEEDS_CLARIFICATION"
  | "UNSUPPORTED"
  | "FAILED_SCHEMA"
  | "VALIDATED"
  | "AWAITING_CONFIRMATION"
  | "DECLINED"
  | "QUEUED"
  | "PROCESSING"
  | "APPLIED"
  | "REJECTED_POLICY"
  | "REJECTED_AUDIT"
  | "REJECTED_STATE"
  | "STALE_VERSION"
  | "FAILED";

export type GoalAmendmentStatus =
  | "AWAITING_CONFIRMATION"
  | "CONFIRMED_PENDING_REEVALUATION"
  | "CONFIRMED"
  | "DECLINED"
  | "STALE"
  | "INVALID";

export interface InterventionRequest extends VersionedDoc {
  intervention_request_id: string;
  reason: string;
  reason_codes: string[];
  evaluated_values: Record<string, unknown>;
  allowed_directives: DirectiveKind[];
  status: "OPEN" | "PENDING_CONFIRMATION" | "ANSWERED" | "EXPIRED" | "CANCELLED";
  created_at: string;
}

export interface DecisionOutcome {
  status:
    | "ACTED"
    | "NO_ACTION"
    | "BLOCKED_POLICY"
    | "BLOCKED_AUDIT"
    | "REJECTED_STATE"
    | "STALE"
    | "FAILED";
  summary: string;
  workflow_run_id: string | null;
  selected_plan_id: string | null;
  selected_tools: ToolName[];
  reason_codes: string[];
  decision_id: string;
}

export interface MerchantInstruction extends VersionedDoc {
  merchant_instruction_id: string;
  source_text: string;
  status: MerchantInstructionStatus;
  directive: Record<string, unknown> | null;
  result_refs: Record<string, unknown>;
  decision_outcome?: DecisionOutcome;
  validation_errors: Array<{
    code: string;
    message: string;
    details: Record<string, unknown>;
  }>;
  created_at: string;
  compiled_at: string | null;
}

export interface GoalAmendment extends VersionedDoc {
  goal_amendment_id: string;
  goal_id: string;
  base_goal_version: number;
  proposed_goal_version: number;
  change: Record<string, unknown> & { type: string };
  before_value: unknown;
  after_value: unknown;
  effect: "RELAXATION" | "TIGHTENING" | "PERMISSION_ADDED" | "PERMISSION_REMOVED";
  expected_goal_store_version: number;
  horizon_preserved: boolean;
  baseline_preserved: boolean;
  status: GoalAmendmentStatus;
}

export interface GoalRevision extends VersionedDoc {
  goal_revision_id: string;
  goal_id: string;
  version: number;
  contract_hash: string;
  amendment_id: string | null;
  baseline_weekly_revenue: number | null;
}

export interface GoalComparison {
  from_version: number;
  to_version: number;
  change: Record<string, unknown> & { type: string; before: unknown; after: unknown };
  effect: GoalAmendment["effect"];
  before_policy?: Record<string, unknown>;
  after_policy?: Record<string, unknown>;
}

export interface IncidentThread {
  incident_id: string;
  requests: InterventionRequest[];
  instructions: MerchantInstruction[];
  amendments: GoalAmendment[];
  goal_revisions: GoalRevision[];
  turns: Array<Record<string, unknown> & { role: "assistant" | "merchant" | "margvia" }>;
  goal_comparisons: GoalComparison[];
  active_instruction_id: string | null;
  can_submit: boolean;
  allowed_directives: DirectiveKind[];
}

export interface SubmitIncidentMessage {
  source_text: string;
  expected_incident_version: number;
  expected_goal_version: number;
  idempotency_key: string;
  intervention_request_id?: string;
  parent_instruction_id?: string;
  channel: "console";
}

/** PRD 22.3 stage sequence as assembled by trace_service.STAGE_ORDER. */
export type TraceStage =
  | "raw_event"
  | "state_updated"
  | "detector_run"
  | "signal"
  | "incident_opened"
  | "intervention_requested"
  | "merchant_instruction"
  | "directive_compiled"
  | "goal_amendment_proposed"
  | "goal_amendment_confirmed"
  | "goal_reevaluated"
  | "agent_run"
  | "plans_generated"
  | "plan_simulated"
  | "policy_evaluated"
  | "plan_selected"
  | "tool_executed"
  | "event_generated"
  | "verification_scheduled"
  | "notification_sent"
  | "verification_result"
  | "merchant_terminal_decision"
  | "terminal_decision";

export interface TraceEntry {
  stage: TraceStage;
  occurred_at: string;
  artifact_type: string;
  artifact_id: string | null;
  data: Record<string, unknown>;
  trace_id: string | null;
  span_id: string | null;
}

export interface TraceRef {
  trace_id: string;
  artifact_id: string;
}

/** Why the LoadContext projection refused one item before any LLM stage saw it. */
export type ContextDropReason = "unknown_key" | "non_numeric" | "not_token" | "placeholder";

export interface DroppedContextItem {
  key: string;
  reason: ContextDropReason;
}

/**
 * What the signal projection received vs what the LLM stages were shown, as
 * persisted on the agent run (margvia_domain.ContextProjection). Absent on runs
 * without a signal and on documents that predate the field.
 */
export interface ContextProjection {
  evidence_in: Record<string, unknown>;
  evidence_out: Record<string, unknown>;
  entity_ids_in: string[];
  entity_ids_out: string[];
  dropped: DroppedContextItem[];
  truncated: boolean;
}

/**
 * Verification document kind (PRD 9.5). An ``outcome`` verification carries the
 * PRD 9.5 verdict; a ``post_rollback`` read is the natural experiment scheduled
 * after a HARMFUL rollback and carries an attribution instead of an outcome.
 * Documents written before the field existed have no ``kind`` (= outcome).
 */
export type VerificationKind = "outcome" | "post_rollback";

/**
 * Post-rollback attribution: ``action`` — the metric recovered once the change
 * was undone (the change was the cause); ``environment`` — it did not (the
 * decline came from elsewhere; the entity is no longer barred); ``pending`` —
 * the read has not landed or could not observe the metric.
 */
export type RollbackAttribution = "pending" | "action" | "environment";

export interface IncidentTrace {
  /** Empty string on a strategic run's trace: there is no incident behind it. */
  incident_id: string;
  /** Set only on a strategic run's trace (the run the timeline belongs to). */
  workflow_run_id?: string;
  /** Set only on a strategic run's trace: `goal_activated` / `daily_review`. */
  trigger_type?: string;
  correlation_id: string;
  root_trigger_id: string | null;
  goal_id: string | null;
  /** Null on a strategic run's trace: no incident, so no incident status. */
  status: IncidentStatus | null;
  timeline: TraceEntry[];
  artifacts: {
    incident: Incident;
    events: Array<Record<string, unknown>>;
    detector_runs: Array<Record<string, unknown>>;
    signals: Array<Record<string, unknown>>;
    agent_runs: Array<Record<string, unknown>>;
    model_calls: Array<Record<string, unknown>>;
    plans: Array<Record<string, unknown>>;
    actions: ActionRecord[];
    generated_events: Array<Record<string, unknown>>;
    verifications: Array<Record<string, unknown>>;
    intervention_requests: InterventionRequest[];
    merchant_instructions: MerchantInstruction[];
    goal_amendments: GoalAmendment[];
    goal_revisions: GoalRevision[];
  };
  trace_refs: TraceRef[];
}

// --------------------------------------------------------------------------
// Actions (PRD sections 17, 18)
// --------------------------------------------------------------------------

/** Immutable action-ledger record; loosely typed beyond the stable core fields. */
export interface ActionRecord extends VersionedDoc {
  action_id: string;
  tool: ToolName;
  status: string;
  incident_id?: string | null;
  plan_id?: string | null;
  goal_id?: string | null;
  goal_version?: number;
  signal_id?: string | null;
  workflow_run_id?: string | null;
  tool_call_id?: string;
  correlation_id?: string;
  root_trigger_id?: string;
  idempotency_key?: string;
  parameters?: Record<string, unknown>;
  before_state?: Record<string, unknown>;
  after_state?: Record<string, unknown>;
  rollback_payload?: Record<string, unknown>;
  generated_event_ids?: string[];
  started_at?: string;
  latency_ms?: number;
  error_code?: string | null;
  trace_id?: string | null;
  span_id?: string | null;
  [key: string]: unknown;
}

/** Wire shape of margvia_tools ToolCallResult (PRD section 17 response fields). */
export interface ToolCallResult {
  status: "SUCCESS" | "FAILED" | "SKIPPED_IDEMPOTENT";
  tool_call_id: string;
  before_state: Record<string, unknown>;
  after_state: Record<string, unknown>;
  resource_version: number;
  emitted_event_ids: string[];
  rollback_payload: Record<string, unknown>;
  latency_ms: number;
  error_code: string | null;
  trace_id: string | null;
  span_id: string | null;
}

/** Wire shape of margvia_tools ToolCallRequest for POST /internal/actions/{tool}. */
export interface ToolCallRequest {
  tool: ToolName;
  parameters: Record<string, unknown>;
  action_id: string;
  plan_id: string;
  goal_id: string;
  incident_id: string;
  signal_id: string | null;
  workflow_run_id: string;
  tool_call_id: string;
  correlation_id: string;
  root_trigger_id: string;
  idempotency_key: string;
  expected_resource_version: number | null;
}

// --------------------------------------------------------------------------
// Commerce event ingestion (PRD section 21 "Commerce events")
// --------------------------------------------------------------------------

/** Optional causal-envelope fields any commerce event POST may carry (PRD 12.4). */
export interface EventEnvelopeIn {
  event_id?: string;
  occurred_at?: string;
  correlation_id?: string;
  root_trigger_id?: string;
  causation_ref?: { artifact_type: string; artifact_id: string };
}

export interface OrderItemIn {
  sku: string;
  quantity: number;
  unit_price?: number;
  unit_cost?: number;
  item_discount?: number;
}

export interface OrderIn extends EventEnvelopeIn {
  order_id?: string;
  session_id?: string;
  campaign_id?: string;
  status?: "created" | "cancelled";
  items?: OrderItemIn[];
}

export interface InventoryAdjustmentIn extends EventEnvelopeIn {
  sku: string;
  delta: number;
  reason?: string;
}

export interface InventoryInboundIn extends EventEnvelopeIn {
  sku: string;
  quantity: number;
  eta?: string;
}

export interface CostChangeIn extends EventEnvelopeIn {
  new_unit_cost: number;
}

export interface SessionIn extends EventEnvelopeIn {
  session_id?: string;
  started_at?: string;
  completed_at?: string;
  viewed_product_ids?: string[];
  cart_updates?: number;
  converted?: boolean;
  order_id?: string;
  segment_id?: string;
}

export interface CheckoutIn extends EventEnvelopeIn {
  checkout_id?: string;
  session_id?: string;
  status?: "started" | "completed" | "abandoned";
  cart_value?: number;
  abandon_reason?: string;
  order_id?: string;
}

export interface CampaignMetricsIn extends EventEnvelopeIn {
  spend?: number;
  attributable_revenue?: number;
  recipients?: number;
  conversions?: number;
}

/** Every ingestion endpoint answers with the persisted event id + dedup flag. */
export interface IngestResult {
  event_id: string | null;
  deduplicated: boolean;
  [key: string]: unknown;
}

// --------------------------------------------------------------------------
// Scenario Lab (PRD section 23; scenario_engine)
// --------------------------------------------------------------------------

export interface ScenarioSummary {
  scenario_id: string;
  title: string;
  description: string;
  goal_text: string;
  time_scale: number;
  timeline_entries: number;
  expected: Record<string, unknown>;
}

export interface ScenarioList {
  scenarios: ScenarioSummary[];
  count: number;
}

export interface ShopifyActivityEvaluation {
  detector_name: string;
  decision: string;
  reason_code: string;
  observed_value: number | null;
  threshold_value: number | null;
  estimated_impact: number | null;
}

export interface ShopifyActivityItem {
  event_id: string;
  event_type: string;
  occurred_at: string;
  entity_ids: string[];
  topic: string;
  provenance: "SHOPIFY_REAL";
  payload: Record<string, unknown>;
  detector_evaluations: ShopifyActivityEvaluation[];
}

export interface ShopifyActivity {
  enabled: boolean;
  shop_domain: string | null;
  items: ShopifyActivityItem[];
  count: number;
}

export type ScenarioRunStatus =
  | "ready"
  | "running"
  | "paused"
  | "completed"
  | "failed"
  | "extended";

export interface ScenarioRun extends VersionedDoc {
  scenario_run_id: string;
  scenario_id: string;
  store_id: string;
  status: ScenarioRunStatus;
  current_index: number;
  total_entries: number;
  injected_events: string[];
  notes: Array<{ index: number; note: string; expect?: boolean }>;
  errors: Array<{ index: number; error: string }>;
  virtual_day: number;
  virtual_start: string;
  started_at: string | null;
  completed_at: string | null;
  time_scale: number;
  seed_counts: Record<string, number>;
  /** Response-only: the business clock computed from this run (never persisted). */
  business_clock?: BusinessClock;
  /** Reset responses only: the active/paused goal the reset deleted (never persisted). */
  wiped_goal?: { goal_id: string; status: GoalStatus; source_text: string } | null;
}

// --------------------------------------------------------------------------
// Cross-service internal wire shapes (PRD 21 "Internal"; WF3 addendum)
// --------------------------------------------------------------------------

/** Pub/Sub-push-compatible envelope used by the local bus (build plan). */
export interface PubSubPushEnvelope {
  message: { data: string; attributes: Record<string, string> };
  subscription: string;
}

/** business-signals payload consumed by agent_runtime (WF3 addendum item 1). */
export interface AgentRunTrigger {
  trigger_type: "signal" | "daily_review" | "goal_activated";
  store_id: string;
  goal_id: string | null;
  signal_id: string | null;
  incident_id: string | null;
  correlation_id: string;
  root_trigger_id: string;
  occurred_at: string;
}

// --------------------------------------------------------------------------
// Health
// --------------------------------------------------------------------------

export interface Health {
  status: string;
  service: string;
  mode: string;
}

// --------------------------------------------------------------------------
// Sandbox palette (PRD 23): merchant perturbations on a live scenario run
// --------------------------------------------------------------------------

export type PerturbationIntensity = "small" | "medium" | "large";

/** Server-composed target for a recipe that needs one (product or campaign). */
export interface PerturbationTarget {
  target_id: string;
  label: string;
  /** Merchant-facing context line, e.g. "58 in stock - $32.00". */
  detail: string;
}

export interface PerturbationIntensityOption {
  intensity: PerturbationIntensity;
  label: string;
}

export interface PerturbationRecipe {
  recipe_id: string;
  title: string;
  /** One line: what happens to the business. */
  description: string;
  /** One line: what Margvia should be expected to do about it. */
  reaction: string;
  target_kind: "product" | "campaign" | null;
  /** Technical: the signal type this recipe is calibrated to trip. */
  expected_signal: string;
  targets: PerturbationTarget[];
  intensities: PerturbationIntensityOption[];
}

/** `GET /v1/sandbox/perturbations` response. */
export interface PerturbationCatalog {
  recipes: PerturbationRecipe[];
  run_status: string | null;
  /** True while the latest scenario run is `running` or `extended`. */
  can_inject: boolean;
  goal_active: boolean;
  goal_required_for_action: boolean;
  goal_hint: string;
}

/** `POST /v1/sandbox/perturbations/{recipe_id}` response. */
export interface PerturbationInjection {
  recipe_id: string;
  intensity: PerturbationIntensity;
  target_id: string | null;
  injected_events: number;
  event_ids: string[];
  /** Business-clock instant of the first injected event (ISO-8601). */
  business_time: string | null;
  summary: string;
}
