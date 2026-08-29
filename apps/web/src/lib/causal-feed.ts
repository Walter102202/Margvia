/**
 * Causal feed ("Operations journal") types + view-model helpers (PRD 23).
 *
 * The types mirror `GET /v1/scenarios/runs/{run_id}/causal-feed` field-for-field
 * — the frozen contract shared with the commerce API. The helpers translate the
 * wire payload into merchant language: what happened, what Margvia saw against
 * which threshold, what it decided, what changed and what was measured. Every
 * helper is pure and deterministic; nothing here invents data — a value the
 * payload does not carry is simply not claimed.
 */

import { dailyReviewOutcome } from "./daily-review";
import { formatInt, formatUsd } from "./console";
import { businessName, formatNumber, reasonPhrase } from "./lab";
import type { BusinessClock, BusinessStory, MerchantDecisionStatus } from "./types";

// --------------------------------------------------------------------------
// Wire types (frozen contract, exact field names and nullability)
// --------------------------------------------------------------------------

export interface CausalFeedTotals {
  events: number;
  detector_runs: number;
  cycles: number;
  material_cycles: number;
  merchant_caused_events: number;
}

export interface CausalFeedTrigger {
  event_id: string;
  event_type: string;
  entity_ids: string[];
  payload: Record<string, unknown>;
}

export interface CausalFeedDetectionRow {
  detector_name: string;
  decision: string;
  reason_code: string;
  observed_value: number | null;
  threshold_value: number | null;
  estimated_impact: number | null;
  goal_relevance: Record<string, unknown> | null;
}

export interface CausalFeedDetection {
  /** Detector runs in this cycle (excluding the daily review gate). */
  evaluated_count: number;
  triggered: CausalFeedDetectionRow[];
  /** reason_code -> count for the cycle's non-emitting runs. */
  suppressed_reasons: Record<string, number>;
}

export interface CausalFeedIncident {
  incident_id: string;
  status: string;
  severity: string;
  signal_type: string;
}

export interface CausalFeedAction {
  tool_name: string;
  status: string;
  business_at: string | null;
}

export interface CausalFeedVerification {
  metric: string | null;
  baseline_value: number | null;
  observed_value: number | null;
  outcome: string | null;
  business_at: string | null;
}

export interface CausalFeedSandbox {
  recipe_id: string;
  intensity: string;
}

export interface CausalFeedCycle {
  correlation_id: string;
  root_trigger_id: string;
  business_at: string;
  merchant_caused: boolean;
  sandbox: CausalFeedSandbox | null;
  trigger: CausalFeedTrigger;
  detection: CausalFeedDetection;
  incident: CausalFeedIncident | null;
  decision_id: string | null;
  actions: CausalFeedAction[];
  verification: CausalFeedVerification | null;
  resolved_at: string | null;
}

export interface CausalFeedQuiet {
  cycles: number;
  events: number;
  detector_runs: number;
  merchant_caused_events: number;
  suppressed_reasons: Record<string, number>;
}

export interface CausalFeedDailyReview {
  decision: string;
  reason_code: string;
  /** The gate run's raw gate mapping (carries e.g. the suppression reason). */
  gate: Record<string, unknown>;
}

export interface CausalFeedDay {
  /** 1-based virtual day. */
  day: number;
  date: string | null;
  /** Material cycles only, ascending business_at. */
  cycles: CausalFeedCycle[];
  /** Aggregate of the day's non-material cycles; null when there are none. */
  quiet: CausalFeedQuiet | null;
  daily_review: CausalFeedDailyReview | null;
}

export interface CausalFeed {
  run_id: string;
  scenario_id: string;
  status: string;
  virtual_start: string | null;
  total_days: number | null;
  business_clock: BusinessClock;
  totals: CausalFeedTotals;
  /** Ascending by day; only days that have any activity. */
  days: CausalFeedDay[];
}

// --------------------------------------------------------------------------
// Formatting primitives (all UTC — the whole app treats business time as UTC)
// --------------------------------------------------------------------------

const TIME_OF_DAY = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "UTC",
});

/** "14:32" in UTC, or null for an unparsable stamp. */
export function timeOfDayUtc(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return TIME_OF_DAY.format(date);
}

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = [
  "Jan", "Feb", "Mar", "Apr", "May", "Jun",
  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
];

/** "Tue 26 Aug" in UTC, or null for an unparsable stamp. */
export function dayDateLabel(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return `${WEEKDAYS[date.getUTCDay()]} ${date.getUTCDate()} ${MONTHS[date.getUTCMonth()]}`;
}

/** "Day 3 — Tue 26 Aug"; just "Day 3" when the feed carries no date. */
export function dayHeader(day: CausalFeedDay): string {
  const date = dayDateLabel(day.date);
  return date ? `Day ${day.day} — ${date}` : `Day ${day.day}`;
}

function words(token: string): string {
  return token.replaceAll(/[._]+/g, " ").trim();
}

/** Fraction -> "35.0%" with trailing-zero trimming for whole percents kept. */
function pct(fraction: number): string {
  return `${formatNumber(fraction * 100)}%`;
}

// --------------------------------------------------------------------------
// Section + day summary lines
// --------------------------------------------------------------------------

/** "328 events · 2,296 evaluations · 6 situations raised · 3 injected by you". */
export function journalTotalsLine(totals: CausalFeedTotals): string {
  const parts = [
    `${formatInt(totals.events)} ${totals.events === 1 ? "event" : "events"}`,
    `${formatInt(totals.detector_runs)} ${
      totals.detector_runs === 1 ? "evaluation" : "evaluations"
    }`,
    `${formatInt(totals.material_cycles)} ${
      totals.material_cycles === 1 ? "situation raised" : "situations raised"
    }`,
  ];
  if (totals.merchant_caused_events > 0) {
    parts.push(`${formatInt(totals.merchant_caused_events)} injected by you`);
  }
  return parts.join(" · ");
}

/** Per-day counter for the day header; null when the day has nothing to count. */
export function dayCountsLine(day: CausalFeedDay): string | null {
  const parts: string[] = [];
  if (day.cycles.length > 0) {
    parts.push(`${day.cycles.length} ${day.cycles.length === 1 ? "situation" : "situations"}`);
  }
  const quietEvents = day.quiet?.events ?? 0;
  if (quietEvents > 0) {
    parts.push(`${formatInt(quietEvents)} quiet ${quietEvents === 1 ? "event" : "events"}`);
  }
  return parts.length > 0 ? parts.join(" · ") : null;
}

// --------------------------------------------------------------------------
// Trigger wording — the raw business event in merchant words
// --------------------------------------------------------------------------

export function triggerWording(
  trigger: CausalFeedTrigger,
  productNamesBySku: Record<string, string> = {},
): string {
  const payload = trigger.payload;
  switch (trigger.event_type) {
    case "order.created": {
      const items = Array.isArray(payload.items) ? payload.items : [];
      let units = 0;
      const skus = new Set<string>();
      for (const rawItem of items) {
        if (rawItem === null || typeof rawItem !== "object") continue;
        const item = rawItem as Record<string, unknown>;
        const quantity = Number(item.quantity ?? 0);
        if (Number.isFinite(quantity) && quantity > 0) units += quantity;
        if (typeof item.sku === "string" && item.sku) skus.add(item.sku);
      }
      if (units <= 0) return "A customer placed an order.";
      if (skus.size === 1) {
        const product = businessName([...skus][0], productNamesBySku);
        return `Customers ordered ${units} ${units === 1 ? "unit" : "units"} of ${product}.`;
      }
      return `Customers ordered ${units} units across ${skus.size} products.`;
    }
    case "order.cancelled":
      return "An order was cancelled.";
    case "inventory.adjusted": {
      const delta = Number(payload.delta ?? Number.NaN);
      const product = businessName(payload.sku, productNamesBySku);
      if (!Number.isFinite(delta) || delta === 0) {
        return `Inventory for ${product} was adjusted.`;
      }
      const units = Math.abs(delta);
      return delta < 0
        ? `${units} ${units === 1 ? "unit" : "units"} of ${product} ${
            units === 1 ? "was" : "were"
          } removed from inventory ${reasonPhrase(payload.reason)}.`
        : `${units} ${units === 1 ? "unit" : "units"} of ${product} ${
            units === 1 ? "was" : "were"
          } added to inventory.`;
    }
    case "inventory.inbound_confirmed": {
      const quantity = Number(payload.quantity ?? 0);
      const product = businessName(payload.sku, productNamesBySku);
      return `${quantity} units of ${product} were confirmed as incoming inventory.`;
    }
    case "product.cost_changed": {
      const product = businessName(payload.sku ?? trigger.entity_ids.at(-1), productNamesBySku);
      const before = payload.old_unit_cost ?? payload.unit_cost_before;
      const after = payload.new_unit_cost ?? payload.unit_cost_after;
      if (typeof before === "number" && typeof after === "number") {
        return `The supplier cost of ${product} changed from ${formatUsd(before)} to ${formatUsd(after)}.`;
      }
      return `The supplier cost of ${product} changed.`;
    }
    case "session.completed":
      return payload.converted === true
        ? "A shopping session ended in a purchase."
        : "A shopping session ended without a purchase.";
    case "checkout.started":
      return "A customer started checkout.";
    case "checkout.completed":
      return "A customer completed checkout.";
    case "checkout.abandoned": {
      const reason = typeof payload.abandon_reason === "string" ? payload.abandon_reason : null;
      return reason
        ? `A customer abandoned checkout because of ${words(reason)}.`
        : "A customer abandoned checkout.";
    }
    case "campaign.metrics_updated": {
      const spend = Number(payload.spend);
      const revenue = Number(payload.attributable_revenue);
      if (Number.isFinite(spend) && Number.isFinite(revenue)) {
        return `The campaign reported ${formatUsd(spend)} spent and ${formatUsd(revenue)} earned back.`;
      }
      return "The campaign reported new performance results.";
    }
    case "goal.daily_review_due":
      return "The daily goal review came due.";
    case "goal.activated":
      return "A goal was activated for Margvia to operate against.";
    default:
      return `A business event was recorded: ${words(trigger.event_type)}.`;
  }
}

// --------------------------------------------------------------------------
// Detection wording — observed vs threshold in human phrasing, per detector
// --------------------------------------------------------------------------

// Keyed on the PERSISTED detector_name, which is the detector's signal_type
// (detector.name ≠ signal_type — materiality persists detector_name =
// detector.signal_type): the SignalType union in types.ts plus the hand-built
// daily_review_gate rows.
const DETECTOR_LABELS: Record<string, string> = {
  inventory_plan_at_risk: "Inventory risk",
  conversion_drop_detected: "Conversion drop",
  margin_floor_at_risk: "Margin floor",
  campaign_underperforming: "Campaign performance",
  bundle_opportunity_detected: "Bundle opportunity",
  overstock_risk_detected: "Overstock",
  checkout_friction_detected: "Checkout friction",
  daily_review_gate: "Daily goal review",
};

function detectorLabel(detectorName: string): string {
  const known = DETECTOR_LABELS[detectorName];
  if (known) return known;
  const text = words(detectorName);
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function detectionWording(row: CausalFeedDetectionRow): string {
  const observed = row.observed_value;
  const threshold = row.threshold_value;
  if (observed === null || threshold === null) {
    return `${detectorLabel(row.detector_name)} crossed its alert line`;
  }
  switch (row.detector_name) {
    case "inventory_plan_at_risk":
      return `Stockout probability ${pct(observed)} against the ${pct(threshold)} limit`;
    case "conversion_drop_detected":
      return `Conversion fell ${pct(observed)} against the ${pct(threshold)} alert level`;
    case "margin_floor_at_risk":
      return `Gross margin ${pct(observed)} against the ${pct(threshold)} floor`;
    case "campaign_underperforming":
      // The detector's primary branch persists incremental profit vs break-even;
      // the secondary branch persists the conversion drop vs its alert level.
      return threshold === 0
        ? `Campaign profit ${formatUsd(observed)} against a break-even mark`
        : `Campaign conversion fell ${pct(observed)} against the ${pct(threshold)} alert level`;
    case "bundle_opportunity_detected":
      return `Products bought together ${formatNumber(observed)}× as often as chance against the ${formatNumber(threshold)}× threshold`;
    case "overstock_risk_detected":
      return `${formatNumber(observed)} days of stock on hand against the ${formatNumber(threshold)}-day limit`;
    case "checkout_friction_detected":
      return `Checkout completion ${formatNumber(observed * 100)} points below normal against the ${formatNumber(threshold * 100)}-point alert level`;
    case "daily_review_gate":
      // The gate persists realized revenue vs the goal's target pace, in USD.
      return `Revenue ${formatUsd(observed)} against the ${formatUsd(threshold)} target pace`;
    default:
      return `${detectorLabel(row.detector_name)} at ${formatNumber(observed)} against the ${formatNumber(threshold)} threshold`;
  }
}

/** The persisted goal-relevance explanation, when the backend recorded one. */
export function goalRelevanceText(row: CausalFeedDetectionRow): string | null {
  const relevance = row.goal_relevance;
  if (relevance === null || typeof relevance !== "object") return null;
  const explanation = relevance.explanation;
  return typeof explanation === "string" && explanation.length > 0 ? explanation : null;
}

// --------------------------------------------------------------------------
// Decision labeling — join to the console story, honest fallback otherwise
// --------------------------------------------------------------------------

/** Mirror of the commerce API's incident-status -> merchant-status table. */
const MERCHANT_STATUS_BY_INCIDENT: Record<string, MerchantDecisionStatus> = {
  OPEN: "Evaluating options",
  PLANNING: "Evaluating options",
  EXECUTING: "Taking action",
  MONITORING: "Measuring results",
  REPLANNING: "Adjusting strategy",
  ROLLING_BACK: "Change reversed",
  ROLLED_BACK: "Change reversed",
  RESOLVED: "Resolved",
  POLICY_BLOCKED: "Blocked — needs your review",
  NO_ACTION: "Reviewed — no action worth taking",
  FAILED: "Attempt failed — needs you",
  CLOSED_BY_MERCHANT: "Closed by you",
  AWAITING_MERCHANT: "Waiting on your review",
};

/** Generic versions of the console's per-signal story headlines. */
const HEADLINE_BY_SIGNAL: Record<string, string> = {
  inventory_plan_at_risk: "A product may sell out before the goal ends",
  conversion_drop_detected: "Fewer visitors are completing a purchase",
  margin_floor_at_risk: "Projected margin is below the goal minimum",
  campaign_underperforming: "A campaign is losing money",
  bundle_opportunity_detected: "Customers frequently buy two products together",
  overstock_risk_detected: "A product may remain unsold for too long",
  checkout_friction_detected: "More customers are abandoning checkout",
};

export interface CycleStatusView {
  headline: string;
  status: MerchantDecisionStatus;
  decisionId: string | null;
  /** True when the console story supplied headline + status (vs derived). */
  fromStory: boolean;
}

/**
 * Headline + merchant status for one material cycle. Prefers the console story
 * (joined by decision_id); otherwise derives wording from the cycle's incident
 * or triggered detector — never inventing status text outside the merchant
 * vocabulary.
 */
export function cycleStatus(
  cycle: CausalFeedCycle,
  stories: readonly BusinessStory[],
): CycleStatusView {
  const story = cycle.decision_id
    ? stories.find((candidate) => candidate.decision_id === cycle.decision_id)
    : undefined;
  if (story) {
    return {
      headline: story.headline,
      status: story.status,
      decisionId: cycle.decision_id,
      fromStory: true,
    };
  }
  const status: MerchantDecisionStatus = cycle.incident
    ? (MERCHANT_STATUS_BY_INCIDENT[cycle.incident.status] ?? "Watching")
    : "Watching";
  if (cycle.trigger.event_type === "goal.daily_review_due") {
    // Per the feed contract this cycle only exists when the review gate fired
    // — which it also does for opportunities or plan revisions, so the wording
    // must not claim the goal is off track (nothing in the cycle asserts it).
    return {
      headline: "The daily review found something worth acting on",
      status,
      decisionId: cycle.decision_id,
      fromStory: false,
    };
  }
  // The persisted detector_name IS the signal type (detector.name ≠
  // signal_type; materiality persists the latter), so it indexes the
  // headline table directly.
  const signalType =
    cycle.incident?.signal_type ?? cycle.detection.triggered[0]?.detector_name;
  return {
    headline:
      (signalType ? HEADLINE_BY_SIGNAL[signalType] : undefined) ??
      "Margvia flagged a situation for a decision",
    status,
    decisionId: cycle.decision_id,
    fromStory: false,
  };
}

// --------------------------------------------------------------------------
// Actions + measured results
// --------------------------------------------------------------------------

/** Merchant noun phrases for every gateway tool (PRD section 17 plus extensions). */
const TOOL_LABELS: Record<string, string> = {
  update_product_price: "Price adjustment",
  update_product_discount: "Discount adjustment",
  create_bundle: "New product bundle",
  pause_bundle: "Bundle pause",
  replace_bundle_product: "Bundle product swap",
  reorder_storefront: "Storefront reorder",
  set_featured_product: "New featured product",
  create_campaign: "New marketing campaign",
  pause_campaign: "Campaign pause",
  update_free_shipping_threshold: "Free-shipping threshold change",
  update_checkout_message: "Checkout message update",
  request_restock: "Inventory restock request",
  update_product_status: "Product taken off sale, or put back",
  rollback_action: "Reversal of an earlier change",
};

export function toolLabel(toolName: string): string {
  const known = TOOL_LABELS[toolName];
  if (known) return known;
  const text = words(toolName);
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** "Price adjustment — live at 14:32" / "… — the attempt failed". */
export function actionLine(action: CausalFeedAction): string {
  const label = toolLabel(action.tool_name);
  const time = timeOfDayUtc(action.business_at);
  const at = time ? ` at ${time}` : "";
  if (action.status === "SUCCESS") return `${label} — live${at}`;
  if (action.status === "SKIPPED_IDEMPOTENT") return `${label} — already in place`;
  if (action.status.startsWith("FAILED")) return `${label} — the attempt failed${at}`;
  return `${label} — ${words(action.status).toLowerCase()}${at}`;
}

const VERIFICATION_OUTCOMES: Record<string, string> = {
  SUCCESS: "The change worked",
  UNDERPERFORMING: "The change is underperforming",
  HARMFUL: "The change hurt the metric it was meant to improve",
  INCONCLUSIVE: "Not enough evidence yet to judge the change",
  POLICY_BREACH: "The measured result crossed a goal boundary",
};

/** Measured-result sentence; null when the cycle carries no verification. */
export function verificationLine(
  verification: CausalFeedVerification | null,
): string | null {
  if (verification === null) return null;
  const outcome = verification.outcome
    ? (VERIFICATION_OUTCOMES[verification.outcome] ??
      `The measured result was ${words(verification.outcome).toLowerCase()}`)
    : "The result is scheduled to be measured";
  const movement =
    verification.metric !== null &&
    verification.baseline_value !== null &&
    verification.observed_value !== null
      ? ` — ${words(verification.metric)} moved from ${formatNumber(
          verification.baseline_value,
        )} to ${formatNumber(verification.observed_value)}`
      : "";
  const time = timeOfDayUtc(verification.business_at);
  const at = movement && time ? `, measured at ${time}` : "";
  return `${outcome}${movement}${at}.`;
}

// --------------------------------------------------------------------------
// Sandbox ("Poke the business") attribution
// --------------------------------------------------------------------------

/** Titles of the sandbox recipes, mirroring the commerce API catalog. */
const RECIPE_LABELS: Record<string, string> = {
  demand_spike: "Rush of orders",
  inventory_shock: "Stock miscount",
  checkout_errors: "Checkout trouble",
  low_intent_traffic: "Window-shopper wave",
  campaign_burn: "Campaign burning budget",
};

export function recipeLabel(recipeId: string): string {
  const known = RECIPE_LABELS[recipeId];
  if (known) return known;
  const text = words(recipeId);
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Chip text for a merchant-caused cycle; null for organic ones. */
export function sandboxChipLabel(cycle: CausalFeedCycle): string | null {
  if (!cycle.merchant_caused) return null;
  return cycle.sandbox
    ? `You caused this — ${recipeLabel(cycle.sandbox.recipe_id)}`
    : "You caused this";
}

// --------------------------------------------------------------------------
// Quiet days — the evidence of continuous vigilance
// --------------------------------------------------------------------------

/** One line per quiet stretch: seen, evaluated, nothing needed action. */
export function quietLine(quiet: CausalFeedQuiet): string {
  const injected =
    quiet.merchant_caused_events > 0
      ? `, including ${quiet.merchant_caused_events} you injected`
      : "";
  if (quiet.events > 0) {
    return `${formatInt(quiet.events)} ${
      quiet.events === 1 ? "event" : "events"
    } — Margvia evaluated ${quiet.events === 1 ? "it" : "all of them"}${injected}; nothing needed action.`;
  }
  return "Margvia kept checking; nothing needed action.";
}

/** Merchant wording for the deterministic detector suppression reasons. */
const SUPPRESSED_REASON_LABELS: Record<string, string> = {
  BELOW_THRESHOLD: "Within normal range",
  BELOW_MATERIALITY: "Too small to matter yet",
  COOLDOWN_ACTIVE: "A recent change is still settling",
  DUPLICATE_INCIDENT: "Already being handled",
  NO_ELIGIBLE_ACTION: "No permitted action would help",
  GOAL_NOT_AFFECTED: "Does not affect the current goal",
  SEVERITY_NOT_INCREASED: "No worse than already known",
  THRESHOLD_EXCEEDED: "Crossed its alert line",
};

export function suppressedReasonLabel(reasonCode: string): string {
  const known = SUPPRESSED_REASON_LABELS[reasonCode];
  if (known) return known;
  const text = words(reasonCode).toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** ["Within normal range × 132", …] sorted by count desc, then label. */
export function suppressedReasonRows(
  suppressedReasons: Record<string, number>,
): string[] {
  return Object.entries(suppressedReasons)
    .map(([code, count]) => ({ label: suppressedReasonLabel(code), count }))
    .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label))
    .map((row) => `${row.label} × ${formatInt(row.count)}`);
}

// --------------------------------------------------------------------------
// Daily review — reuses the shared gate wording
// --------------------------------------------------------------------------

/** "Daily review — on track, no changes needed." */
export function dailyReviewLine(review: CausalFeedDailyReview): string {
  return `Daily review — ${dailyReviewOutcome({ decision: review.decision, gate: review.gate })}.`;
}
