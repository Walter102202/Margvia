/**
 * Merchant Console derivations and presentation helpers (PRD section 22).
 *
 * Pure functions only: typed views over the loose audit-artifact records the
 * trace endpoint returns, deterministic label/format helpers, and the goal
 * contract <-> form conversions used by the goal page. Nothing here invents
 * data — every value shown in the Console comes from persisted artifacts.
 */

import type {
  ContextDropReason,
  ContextProjection,
  DailySalesQuery,
  DecisionKind,
  DecisionNotification,
  GoalContract,
  GoalContractDraft,
  GoalSummary,
  IncidentStatus,
  MarketingLedgerDecision,
  MarketingLedgerDecisionKind,
  MarketingLedgerOrigin,
  RollbackAttribution,
  Severity,
  ToolName,
  TraceEntry,
  TraceStage,
  UsageCategory,
} from "./types";

export type SalesPeriod = "7d" | "30d" | "custom";
export const MAX_SALES_RANGE_DAYS = 366;

export function salesRequestParams(
  period: SalesPeriod,
  startDate = "",
  endDate = "",
): DailySalesQuery | null {
  if (period === "7d") return { days: 7 };
  if (period === "30d") return { days: 30 };
  if (!startDate || !endDate || startDate > endDate) return null;
  const start = Date.parse(`${startDate}T00:00:00Z`);
  const end = Date.parse(`${endDate}T00:00:00Z`);
  const rangeDays = Math.floor((end - start) / 86_400_000) + 1;
  if (!Number.isFinite(rangeDays) || rangeDays > MAX_SALES_RANGE_DAYS) return null;
  return { startDate, endDate };
}

export function salesAxisMax(totals: number[]): number {
  let highest = 0;
  for (const total of totals) highest = Math.max(highest, total);
  if (highest <= 0) return 100;
  const magnitude = 10 ** Math.floor(Math.log10(highest));
  const ceiling = Math.ceil(highest / magnitude) * magnitude;
  return ceiling <= highest ? ceiling + magnitude : ceiling;
}

export function usdFromCents(cents: number): number {
  return cents / 100;
}

export function salesDateLabelAnchor(
  index: number,
  count: number,
): "start" | "middle" | "end" {
  if (index === 0) return "start";
  if (index === count - 1) return "end";
  return "middle";
}

// --------------------------------------------------------------------------
// Safe readers over Record<string, unknown> audit documents
// --------------------------------------------------------------------------

export type LooseDoc = Record<string, unknown>;

export function str(doc: LooseDoc | undefined, key: string): string | null {
  const value = doc?.[key];
  return typeof value === "string" && value.length > 0 ? value : null;
}

export function num(doc: LooseDoc | undefined, key: string): number | null {
  const value = doc?.[key];
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

export function rec(doc: LooseDoc | undefined, key: string): LooseDoc | null {
  const value = doc?.[key];
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as LooseDoc)
    : null;
}

export function list(doc: LooseDoc | undefined, key: string): unknown[] {
  const value = doc?.[key];
  return Array.isArray(value) ? value : [];
}

export function strList(doc: LooseDoc | undefined, key: string): string[] {
  return list(doc, key).filter((item): item is string => typeof item === "string");
}

export function recList(doc: LooseDoc | undefined, key: string): LooseDoc[] {
  return list(doc, key).filter(
    (item): item is LooseDoc =>
      item !== null && typeof item === "object" && !Array.isArray(item),
  );
}

// --------------------------------------------------------------------------
// Formatting (USD demo store, PRD section 8)
// --------------------------------------------------------------------------

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const integer = new Intl.NumberFormat("en-US");

export function formatUsd(value: number | string | null | undefined): string {
  const parsed = toNumber(value);
  return parsed === null ? "—" : usd.format(parsed);
}

/** Model costs are fractions of a cent locally; keep 4 decimals below $1. */
export function formatModelCost(value: number | string | null | undefined): string {
  const parsed = toNumber(value);
  if (parsed === null) return "—";
  if (parsed !== 0 && Math.abs(parsed) < 1) return `$${parsed.toFixed(4)}`;
  return usd.format(parsed);
}

/** Fraction -> percent label: 0.325 -> "32.5%". */
export function formatPct(value: number | string | null | undefined, digits = 1): string {
  const parsed = toNumber(value);
  return parsed === null ? "—" : `${(parsed * 100).toFixed(digits)}%`;
}

export function formatInt(value: number | string | null | undefined): string {
  const parsed = toNumber(value);
  return parsed === null ? "—" : integer.format(parsed);
}

export function formatFloat(value: number | string | null | undefined, digits = 2): string {
  const parsed = toNumber(value);
  return parsed === null ? "—" : parsed.toFixed(digits);
}

// --------------------------------------------------------------------------
// Goal summary (PRD section 9.6): a projection over the persisted summary doc
// --------------------------------------------------------------------------

/** Merchant-facing labels for the goal summary tiles (no "hours saved": not measured). */
export const GOAL_SUMMARY_LABELS = {
  title: "Goal summary",
  partial: "In progress",
  complete: "Horizon closed",
  events: "Events observed",
  signals: "Signals detected",
  suppressed: "Signals suppressed",
  plansExecuted: "Plans executed",
  replans: "Plans revised",
  rollbacks: "Rolled back",
  approvals: "Approvals required",
  reviewRequests: "Review requests opened",
  revenueVsBaseline: "Revenue vs baseline",
  marketingSpend: "Marketing spend / budget",
  stockouts: "Stockouts",
  modelCalls: "Model calls",
  llmRuns: "LLM runs vs raw events",
  perThousandEvents: "per 1,000 events",
} as const;

// --------------------------------------------------------------------------
// Marketing ledger: where the goal's budget went (margvia_domain.marketing_ledger)
// --------------------------------------------------------------------------

export const MARKETING_LEDGER_LABELS = {
  title: "Marketing and promotions",
  toggle: "See spend and promotions",
  empty: "No marketing spend since the goal started.",
  /** Every ledger line on screen spent money AFTER activation, so a line
   *  without a decision is unattributed spend — never older spend. */
  noDecision: "Charged to this goal; no Margvia decision recorded.",
  legacy:
    "This goal was activated before Margvia started scoping marketing spend, so these figures are the store's lifetime campaign spend.",
} as const;

/** Origin badge: was the campaign inherited, or opened by Margvia? */
export const MARKETING_ORIGIN_LABELS: Record<MarketingLedgerOrigin, string> = {
  inherited: "Running when the goal started",
  created_by_margvia: "Created by Margvia",
};

/** The decision Margvia made about the campaign, in the merchant's words. */
export const MARKETING_DECISION_LABELS: Record<MarketingLedgerDecisionKind, string> = {
  kept_at_activation: "Kept running by Margvia at activation",
  paused: "Paused by Margvia",
  created: "Created by Margvia",
};

/** The one place the null case is worded, so the panel cannot drift from it. */
export function marketingDecisionLabel(decision: MarketingLedgerDecision | null): string {
  return decision ? MARKETING_DECISION_LABELS[decision.kind] : MARKETING_LEDGER_LABELS.noDecision;
}

/** Signed percent label from a fraction: 0.0961 -> "+9.6%". */
export function formatSignedPct(value: number | string | null | undefined, digits = 1): string {
  const parsed = toNumber(value);
  if (parsed === null) return "—";
  const sign = parsed > 0 ? "+" : "";
  return `${sign}${(parsed * 100).toFixed(digits)}%`;
}

/**
 * The fixed closing headline: "7 days · N decisions · 0 approvals required ·
 * X% gross margin · $Y model cost". Every figure is read from the summary
 * document; a missing value reads as a dash, never as a number.
 */
export function goalSummaryHeadline(summary: GoalSummary): string {
  const span = summary.partial
    ? `Partial (day ${summary.day_index} of ${summary.total_days})`
    : `${summary.total_days} ${summary.total_days === 1 ? "day" : "days"}`;
  const decisions = summary.counts.incidents.total;
  return [
    span,
    `${formatInt(decisions)} ${decisions === 1 ? "decision" : "decisions"}`,
    `${summary.autonomy.approvals_required} approvals required`,
    `${formatPct(summary.financials.gross_margin_pct)} gross margin`,
    `${formatModelCost(summary.model_usage.cost.total.estimated_cost_usd)} model cost`,
  ].join(" · ");
}

export function toNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

export function formatDateTime(
  iso: string | null | undefined,
  timeZone?: string,
): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
    timeZone,
  });
}

// The business clock's own wording (see BusinessClockStrip): "Sun 06 Sept · 05:15 UTC".
// Always UTC — the whole console treats the business day as UTC, and every
// incident stamp is virtual scenario time, never the viewer's wall clock.
const BUSINESS_DATE = new Intl.DateTimeFormat("en-GB", {
  weekday: "short",
  day: "2-digit",
  month: "short",
  timeZone: "UTC",
});
const BUSINESS_TIME = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "UTC",
});

/** A persisted business-time stamp in the clock strip's format, or null if unparsable. */
export function formatBusinessStamp(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return `${BUSINESS_DATE.format(date)} · ${BUSINESS_TIME.format(date)} UTC`;
}

export function formatWindow(
  windowType: string | null | undefined,
  windowValue: number | string | null | undefined,
): string {
  const parsed = toNumber(windowValue);
  if (!windowType || parsed === null) return "—";
  return `${parsed} ${windowType}`;
}

/** Compact single-line rendering of an arbitrary artifact value. */
export function compactValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  if (typeof value === "number") {
    return Number.isInteger(value) ? String(value) : value.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
  }
  if (typeof value === "boolean") return value ? "true" : "false";
  try {
    const json = JSON.stringify(value);
    return json.length > 120 ? `${json.slice(0, 117)}...` : json;
  } catch {
    return String(value);
  }
}

// --------------------------------------------------------------------------
// Cloud Trace deep link (PRD 22.4 / build plan Task 4.3)
// --------------------------------------------------------------------------

export function cloudTraceUrl(traceId: string): string {
  return `https://console.cloud.google.com/traces/list?tid=${encodeURIComponent(traceId)}`;
}

// --------------------------------------------------------------------------
// Incident presentation (PRD section 18)
// --------------------------------------------------------------------------

export const INCIDENT_STATUSES: IncidentStatus[] = [
  "OPEN",
  "PLANNING",
  "POLICY_BLOCKED",
  "NO_ACTION",
  "EXECUTING",
  "MONITORING",
  "RESOLVED",
  "REPLANNING",
  "ROLLING_BACK",
  "ROLLED_BACK",
  "FAILED",
  "CLOSED_BY_MERCHANT",
];

export const SEVERITIES: Severity[] = ["low", "medium", "high", "critical"];

// --------------------------------------------------------------------------
// Decision kinds (incident vs strategic run)
// --------------------------------------------------------------------------

export const DECISION_KIND_LABELS: Record<DecisionKind, string> = {
  incident: "Situation",
  goal_activation: "Goal activation",
  daily_review: "Daily review",
};

/**
 * Chip copy for a decision. A daily review names the goal day it covered, so
 * seven of them in the inbox read as a sequence instead of seven identical rows.
 */
export function decisionKindLabel(
  kind: DecisionKind | undefined,
  dayIndex?: number | null,
): string {
  const label = DECISION_KIND_LABELS[kind ?? "incident"] ?? DECISION_KIND_LABELS.incident;
  if (kind === "daily_review" && typeof dayIndex === "number") {
    return `${label} · Day ${dayIndex}`;
  }
  return label;
}

/** Strategic decisions are the agent acting on the goal, not on a situation. */
export function isStrategicDecision(kind: DecisionKind | undefined): boolean {
  return kind === "goal_activation" || kind === "daily_review";
}

/** Attention color used for failure/critical states (palette has no red token). */
export const ALERT = "#8a3b2e";

type Tone = "neutral" | "progress" | "ok" | "alert" | "inverted";

const TONE_CLASSES: Record<Tone, string> = {
  neutral: "border-line bg-linen text-moss",
  progress: "border-brass/50 bg-linen text-brass",
  ok: "border-moss/50 bg-moss/10 text-moss",
  alert: "border-[#8a3b2e]/50 bg-[#8a3b2e]/10 text-[#8a3b2e]",
  inverted: "bg-ink text-paper border-ink",
};

const STATUS_TONES: Record<IncidentStatus, Tone> = {
  OPEN: "progress",
  PLANNING: "progress",
  POLICY_BLOCKED: "alert",
  // A deliberate no-action is a clean terminal outcome, not a failure: nothing
  // was forbidden and nothing is stuck, so it must not borrow the alert color.
  NO_ACTION: "neutral",
  EXECUTING: "progress",
  MONITORING: "ok",
  RESOLVED: "ok",
  REPLANNING: "progress",
  ROLLING_BACK: "alert",
  ROLLED_BACK: "alert",
  FAILED: "alert",
  CLOSED_BY_MERCHANT: "ok",
};

const SEVERITY_TONES: Record<Severity, Tone> = {
  low: "neutral",
  medium: "progress",
  high: "alert",
  critical: "inverted",
};

export function statusToneClass(status: string): string {
  return TONE_CLASSES[STATUS_TONES[status as IncidentStatus] ?? "neutral"];
}

export function severityToneClass(severity: string): string {
  return TONE_CLASSES[SEVERITY_TONES[severity as Severity] ?? "neutral"];
}

// --------------------------------------------------------------------------
// Post-rollback reads (PRD 9.5: the rollback is a natural experiment)
// --------------------------------------------------------------------------

/** A ``verifications`` document that is the post-rollback read, not a verdict. */
export function isPostRollbackRead(doc: LooseDoc | undefined): boolean {
  return str(doc, "kind") === "post_rollback";
}

export function rollbackAttribution(doc: LooseDoc | undefined): RollbackAttribution {
  const value = str(doc, "attribution");
  return value === "action" || value === "environment" ? value : "pending";
}

const POST_ROLLBACK_METRIC_LABELS: Record<string, string> = {
  conversion_rate: "conversion",
  checkout_completion_rate: "checkout completion",
  gross_margin_pct: "gross margin",
  net_revenue: "net revenue",
  campaign_incremental_profit: "campaign profit",
  stockout_probability: "stockout risk",
  days_of_supply: "days of supply",
};

export function postRollbackVerdict(attribution: RollbackAttribution): string {
  switch (attribution) {
    case "action":
      return "recovered · attributed to the change";
    case "environment":
      return "did not recover · attributed to the environment";
    default:
      return "not measured · attribution pending";
  }
}

/**
 * One line for the post-rollback read, rendered under the verification it
 * belongs to. Every number comes from the document; nothing is invented.
 * ``After the rollback: conversion 0.104 → 0.101 · did not recover · attributed
 * to the environment``.
 */
export function postRollbackLine(doc: LooseDoc | undefined): string {
  const metric = str(doc, "primary_metric") ?? "metric";
  const label = POST_ROLLBACK_METRIC_LABELS[metric] ?? metric.replace(/_/g, " ");
  const baseline = formatFloat(num(doc, "baseline_value"), 3);
  if (!str(doc, "evaluated_at")) {
    const due = str(doc, "business_due_at");
    return `After the rollback: ${label} ${baseline} → … · read due ${formatDateTime(due)}`;
  }
  const observed = formatFloat(num(doc, "observed_value"), 3);
  return `After the rollback: ${label} ${baseline} → ${observed} · ${postRollbackVerdict(rollbackAttribution(doc))}`;
}

export function attributionToneClass(attribution: RollbackAttribution): string {
  switch (attribution) {
    case "action":
      return TONE_CLASSES.alert;
    case "environment":
      return TONE_CLASSES.ok;
    default:
      return TONE_CLASSES.neutral;
  }
}

export function outcomeToneClass(outcome: string | null | undefined): string {
  switch (outcome) {
    case "SUCCESS":
      return TONE_CLASSES.ok;
    case "UNDERPERFORMING":
    case "INCONCLUSIVE":
      return TONE_CLASSES.progress;
    case "HARMFUL":
    case "POLICY_BREACH":
      return TONE_CLASSES.alert;
    default:
      return TONE_CLASSES.neutral;
  }
}

export function planStatusToneClass(status: string | null | undefined): string {
  switch (status) {
    case "SELECTED":
    case "EXECUTED":
      return TONE_CLASSES.ok;
    case "REJECTED_POLICY":
    case "REJECTED_AUDIT":
      return TONE_CLASSES.alert;
    default:
      return TONE_CLASSES.neutral;
  }
}

export function actionStatusToneClass(status: string | null | undefined): string {
  switch (status) {
    case "SUCCESS":
    case "SKIPPED_IDEMPOTENT":
      return TONE_CLASSES.ok;
    case "FAILED":
    case "FAILED_PARTIAL":
      return TONE_CLASSES.alert;
    default:
      return TONE_CLASSES.neutral;
  }
}

/** PRD section 18 priority ladder, 1 = most urgent. */
const PRIORITY_LABELS: Record<number, string> = {
  1: "Hard-constraint breach",
  2: "Imminent stockout / harmful action",
  3: "Margin risk",
  4: "Checkout or conversion degradation",
  5: "Campaign underperformance",
  6: "Goal off-track review",
  7: "Proactive opportunity",
};

export function priorityLabel(priority: number | null | undefined): string {
  if (priority === null || priority === undefined) return "—";
  const label = PRIORITY_LABELS[priority];
  return label ? `P${priority} · ${label}` : `P${priority}`;
}

// --------------------------------------------------------------------------
// Business trace stages (PRD 22.3, exact sequence)
// --------------------------------------------------------------------------

/**
 * Merchant wording for outbound notice kinds (`incidents.notifications[].kind`).
 * Decision kinds keep their token: the trace row already says what the decision
 * was. A stock notice is not a decision, so its token alone would not read.
 */
export const NOTIFICATION_KIND_LABELS: Partial<Record<DecisionNotification["kind"], string>> = {
  STOCK_EXHAUSTED: "Owner told: product sold out",
};

export const TRACE_STAGE_META: Record<TraceStage, { label: string; blurb: string }> = {
  raw_event: { label: "Raw event detected", blurb: "Operational event entered the pipeline" },
  state_updated: { label: "Business state updated", blurb: "Deterministic aggregates recomputed" },
  detector_run: {
    label: "DetectorRun persisted",
    blurb: "Activation or suppression reason recorded",
  },
  signal: { label: "Signal emitted", blurb: "Material business signal published" },
  incident_opened: { label: "Incident opened", blurb: "One open incident per deduplication key" },
  intervention_requested: {
    label: "Merchant input requested",
    blurb: "Margvia stopped before changing the business",
  },
  merchant_instruction: {
    label: "Merchant instruction received",
    blurb: "Natural language was retained as an audit artifact",
  },
  directive_compiled: {
    label: "Instruction compiled",
    blurb: "The model proposed one closed typed directive",
  },
  goal_amendment_proposed: {
    label: "Goal change proposed",
    blurb: "No policy changed before confirmation",
  },
  goal_amendment_confirmed: {
    label: "Goal change confirmed",
    blurb: "A new immutable goal version became active",
  },
  goal_reevaluated: {
    label: "Current state reevaluated",
    blurb: "Deterministic detectors ran under the new version",
  },
  agent_run: { label: "Agent workflow run", blurb: "Bounded ADK run with model calls" },
  plans_generated: { label: "Candidate plans generated", blurb: "Planner proposals materialized" },
  plan_simulated: { label: "Plans simulated", blurb: "Deterministic effect simulation" },
  policy_evaluated: { label: "Constraints evaluated", blurb: "Deterministic policy gate verdict" },
  plan_selected: { label: "Plan selected", blurb: "Risk-adjusted ranking outcome" },
  tool_executed: { label: "Tools executed", blurb: "Typed tool call through the gateway" },
  event_generated: {
    label: "State mutated, events generated",
    blurb: "Tool-caused events with causation refs",
  },
  verification_scheduled: { label: "Verification scheduled", blurb: "Deferred metric check enqueued" },
  notification_sent: {
    label: "Merchant notified",
    blurb: "The decision left the product (Telegram or console thread)",
  },
  verification_result: { label: "Result observed", blurb: "Metric evaluated against baseline" },
  merchant_terminal_decision: {
    label: "Closed by merchant",
    blurb: "The business condition may still exist",
  },
  terminal_decision: {
    label: "Maintained / replanned / rolled back",
    blurb: "Terminal decision for this incident",
  },
};

/** One concise line per timeline entry — persisted values only, no rationale text. */
export function traceEntrySummary(entry: TraceEntry): string {
  const d = entry.data as LooseDoc;
  switch (entry.stage) {
    case "raw_event":
    case "event_generated": {
      const type = str(d, "event_type") ?? "event";
      const entities = strList(d, "entity_ids");
      return entities.length > 0 ? `${type} · ${entities.join(", ")}` : type;
    }
    case "state_updated":
      return `state version ${num(d, "state_version") ?? "—"}`;
    case "detector_run": {
      const decision = str(d, "decision") ?? "—";
      const reason = str(d, "reason_code");
      const observed = num(d, "observed_value");
      const threshold = num(d, "threshold_value");
      const values =
        observed !== null && threshold !== null
          ? ` · observed ${formatFloat(observed)} vs threshold ${formatFloat(threshold)}`
          : "";
      return `${str(d, "detector_name") ?? "detector"}: ${decision}${reason ? ` (${reason})` : ""}${values}`;
    }
    case "signal": {
      const type = str(d, "type") ?? "signal";
      const severity = str(d, "severity");
      const materiality = num(d, "materiality_score");
      return `${type}${severity ? ` · ${severity}` : ""}${
        materiality !== null ? ` · materiality ${formatFloat(materiality)}` : ""
      }`;
    }
    case "incident_opened": {
      const severity = str(d, "severity");
      const priority = num(d, "priority");
      return `${str(d, "signal_type") ?? "incident"}${severity ? ` · ${severity}` : ""}${
        priority !== null ? ` · priority ${priority}` : ""
      }`;
    }
    case "intervention_requested":
      return str(d, "reason") ?? "merchant input requested";
    case "merchant_instruction":
      return str(d, "source_text") ?? "merchant instruction";
    case "directive_compiled":
      return str(d, "status") ?? "typed directive compiled";
    case "goal_amendment_proposed":
      return `${str(d, "effect") ?? "goal change"}`;
    case "goal_amendment_confirmed":
      return `goal v${num(d, "from_version") ?? "—"} → v${num(d, "to_version") ?? "—"}`;
    case "goal_reevaluated":
      return "deterministic detector sweep completed";
    case "agent_run": {
      const status = str(d, "status") ?? "—";
      const calls = num(d, "model_call_count");
      const cost = str(d, "estimated_model_cost_usd") ?? num(d, "estimated_model_cost_usd");
      return `${str(d, "trigger_type") ?? "run"} · ${status}${
        calls !== null ? ` · ${calls} model calls` : ""
      }${cost !== null && cost !== undefined ? ` · ${formatModelCost(cost as string | number)}` : ""}`;
    }
    case "plans_generated":
      return str(d, "hypothesis") ?? str(d, "plan_id") ?? "candidate plan";
    case "plan_simulated": {
      const sim = rec(d, "simulation");
      if (!sim) return "simulation recorded";
      return `revenue ${formatUsd(num(sim, "expected_incremental_revenue"))} · downside ${formatUsd(
        num(sim, "expected_downside"),
      )} · confidence ${formatPct(num(sim, "confidence"), 0)}`;
    }
    case "policy_evaluated": {
      const policy = rec(d, "policy");
      if (!policy) return "policy verdict recorded";
      const allowed = policy.allowed === true;
      const reasons = strList(policy, "reason_codes");
      return allowed ? "ALLOWED" : `REJECTED · ${reasons.join(", ") || "see evaluated values"}`;
    }
    case "plan_selected":
      return "selected for execution";
    case "tool_executed": {
      const tool = str(d, "tool") ?? "tool";
      const status = str(d, "status") ?? "—";
      const error = str(d, "error_code");
      return `${tool} · ${status}${error ? ` (${error})` : ""}`;
    }
    case "verification_scheduled": {
      const metric = str(d, "primary_metric") ?? "metric";
      const prefix = isPostRollbackRead(d) ? "after the rollback: " : "";
      return `${prefix}${metric} · window ${formatWindow(str(d, "window_type"), num(d, "window_value"))}`;
    }
    case "notification_sent": {
      const rawKind = str(d, "kind");
      const kind =
        (rawKind && NOTIFICATION_KIND_LABELS[rawKind as DecisionNotification["kind"]]) ??
        rawKind ??
        "notification";
      const channel = str(d, "channel") ?? "—";
      const status = str(d, "status") ?? "—";
      const error = str(d, "error");
      return `${kind} · ${channel} · ${status}${error ? ` (${error})` : ""}`;
    }
    case "verification_result": {
      if (isPostRollbackRead(d)) return postRollbackLine(d);
      const outcome = str(d, "outcome") ?? "—";
      const observed = num(d, "observed_value");
      const baseline = num(d, "baseline_value");
      const values =
        observed !== null || baseline !== null
          ? ` · observed ${formatFloat(observed)} vs baseline ${formatFloat(baseline)}`
          : "";
      const next = str(d, "next_decision");
      return `${outcome}${values}${next ? ` → ${next}` : ""}`;
    }
    case "terminal_decision": {
      const status = str(d, "status") ?? "—";
      const next = str(d, "next_decision");
      return next ? `${status} · ${next}` : status;
    }
    case "merchant_terminal_decision":
      return str(d, "merchant_disposition") ?? "closed by merchant";
    default:
      return "";
  }
}

// --------------------------------------------------------------------------
// Policy evaluated values (PRD 16.3: {rule: {limit, observed}})
// --------------------------------------------------------------------------

export interface PolicyRow {
  rule: string;
  limit: string;
  observed: string;
}

export function policyRows(policy: LooseDoc | null): PolicyRow[] {
  const evaluated = rec(policy ?? undefined, "evaluated_values");
  if (!evaluated) return [];
  return Object.entries(evaluated).map(([rule, value]) => {
    if (value !== null && typeof value === "object" && !Array.isArray(value)) {
      const inner = value as LooseDoc;
      return {
        rule,
        limit: compactValue(inner.limit),
        observed: compactValue(inner.observed),
      };
    }
    return { rule, limit: "—", observed: compactValue(value) };
  });
}

// --------------------------------------------------------------------------
// What the model was shown (PRD 15.4 projection, persisted per run — PRD 7.10)
// --------------------------------------------------------------------------

export const CONTEXT_PROJECTION_SECTION_TITLE = "What the model was shown";

export const CONTEXT_PROJECTION_COLUMNS = {
  received: "Received",
  shown: "Shown to Gemini",
} as const;

export const CONTEXT_PROJECTION_DROPPED_TITLE = "Dropped before the prompt";

/** The one fixed sentence under the window — a fact about the code, not a claim about a run. */
export const CONTEXT_PROJECTION_PRINCIPLE =
  "Free text never reaches a prompt through this path — projection is code, not a model.";

/** Placeholder the projection substitutes for an entity id that is not identifier-shaped. */
export const ENTITY_ID_PLACEHOLDER = "unrecognized_entity_id";

export const CONTEXT_DROP_REASON_LABELS: Record<ContextDropReason, string> = {
  unknown_key: "Unknown evidence key — dropped",
  non_numeric: "Numeric field carried a non-number — shown as null",
  not_token: "Free text where an identifier was expected — refused",
  placeholder: "Not an identifier — replaced by a placeholder",
};

export function contextDropReasonLabel(reason: string): string {
  return (CONTEXT_DROP_REASON_LABELS as Record<string, string>)[reason] ?? reason;
}

export interface ContextProjectionRow {
  key: string;
  received: string;
  shown: string;
  /** The projection refused (dropped or neutralised) this received item. */
  refused: boolean;
  /** The shown side is the placeholder that replaced a non-identifier entity id. */
  placeholder: boolean;
}

/**
 * One row per received item, evidence first then entity ids, straight from the
 * persisted projection: which rows were refused comes from its ``dropped`` list,
 * never from re-running the projection rules in the browser.
 */
export function contextProjectionRows(projection: ContextProjection): ContextProjectionRow[] {
  const droppedKeys = new Set(projection.dropped.map((item) => item.key));
  const refusedEvidence = (key: string): boolean =>
    droppedKeys.has(key) || projection.dropped.some((item) => item.key.startsWith(`${key}.`));
  const rows: ContextProjectionRow[] = Object.entries(projection.evidence_in).map(
    ([key, value]) => ({
      key,
      received: compactValue(value),
      shown: key in projection.evidence_out ? compactValue(projection.evidence_out[key]) : "—",
      refused: refusedEvidence(key),
      placeholder: false,
    }),
  );
  projection.entity_ids_in.forEach((received, index) => {
    const shown = projection.entity_ids_out[index] ?? "—";
    const placeholder = shown === ENTITY_ID_PLACEHOLDER;
    rows.push({
      key: `entity_ids[${index}]`,
      received,
      shown,
      refused: placeholder || droppedKeys.has(received),
      placeholder,
    });
  });
  return rows;
}

/** The persisted projection of an agent-run document, or null for older documents. */
export function contextProjectionOf(run: LooseDoc): ContextProjection | null {
  const raw = rec(run, "context_projection");
  if (!raw) return null;
  return {
    evidence_in: rec(raw, "evidence_in") ?? {},
    evidence_out: rec(raw, "evidence_out") ?? {},
    entity_ids_in: strList(raw, "entity_ids_in"),
    entity_ids_out: strList(raw, "entity_ids_out"),
    dropped: recList(raw, "dropped").flatMap((item) => {
      const key = str(item, "key");
      const reason = str(item, "reason");
      return key !== null && reason !== null
        ? [{ key, reason: reason as ContextDropReason }]
        : [];
    }),
    truncated: raw.truncated === true,
  };
}

// --------------------------------------------------------------------------
// Model calls (PRD 22.4, 24.5): tokens + cost per call, per stage, per run
// --------------------------------------------------------------------------

export const USAGE_KEYS: UsageCategory[] = [
  "prompt_tokens",
  "candidate_tokens",
  "cached_content_tokens",
  "tool_use_prompt_tokens",
  "thought_tokens",
  "total_tokens",
];

export function usageOf(call: LooseDoc): Record<UsageCategory, number> {
  const usage = rec(call, "usage");
  const out = {} as Record<UsageCategory, number>;
  for (const key of USAGE_KEYS) out[key] = usage ? (num(usage, key) ?? 0) : 0;
  return out;
}

export function sumCosts(docs: LooseDoc[], key = "estimated_cost_usd"): number {
  let total = 0;
  for (const doc of docs) {
    const value = toNumber(doc[key]);
    if (value !== null) total += value;
  }
  return total;
}

export function sumUsage(docs: LooseDoc[]): Record<UsageCategory, number> {
  const out = {} as Record<UsageCategory, number>;
  for (const key of USAGE_KEYS) out[key] = 0;
  for (const doc of docs) {
    const usage = usageOf(doc);
    for (const key of USAGE_KEYS) out[key] += usage[key];
  }
  return out;
}

export interface ModelCallGroup {
  workflowRunId: string;
  calls: LooseDoc[];
  cost: number;
  totalTokens: number;
}

export function groupModelCallsByRun(calls: LooseDoc[]): ModelCallGroup[] {
  const groups = new Map<string, LooseDoc[]>();
  for (const call of calls) {
    const runId = str(call, "workflow_run_id") ?? "unknown-run";
    const bucket = groups.get(runId);
    if (bucket) bucket.push(call);
    else groups.set(runId, [call]);
  }
  return Array.from(groups.entries()).map(([workflowRunId, runCalls]) => ({
    workflowRunId,
    calls: runCalls,
    cost: sumCosts(runCalls),
    totalTokens: sumUsage(runCalls).total_tokens,
  }));
}

// --------------------------------------------------------------------------
// Before/after state diff (PRD 22.4)
// --------------------------------------------------------------------------

export interface DiffRow {
  key: string;
  before: string;
  after: string;
  changed: boolean;
}

export function diffRows(before: LooseDoc | null, after: LooseDoc | null): DiffRow[] {
  const keys = new Set<string>([...Object.keys(before ?? {}), ...Object.keys(after ?? {})]);
  const rows: DiffRow[] = [];
  for (const key of Array.from(keys).sort()) {
    if (key.startsWith("_")) continue; // store bookkeeping fields
    const beforeValue = compactValue(before?.[key]);
    const afterValue = compactValue(after?.[key]);
    rows.push({ key, before: beforeValue, after: afterValue, changed: beforeValue !== afterValue });
  }
  return rows;
}

// --------------------------------------------------------------------------
// Goal contract <-> editable form (PRD 22.1)
// --------------------------------------------------------------------------

/** Every registered tool (the PRD section 17 table plus the two extensions). */
export const ALL_TOOLS: ToolName[] = [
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
  "update_product_status",
  "rollback_action",
];

export interface ContractFormState {
  goal_id: string | null;
  store_id: string | null;
  source_text: string;
  metric: string;
  direction: string;
  target_value: string;
  comparison_baseline: string;
  start_at: string;
  end_at: string;
  timezone: string;
  minimum_gross_margin_pct: string;
  maximum_marketing_spend: string;
  maximum_price_change_pct_per_action: string;
  maximum_discount_pct: string;
  maximum_stockout_probability_after_action: string;
  maximum_expected_downside: string;
  minimum_plan_confidence: string;
  allowed_actions: ToolName[];
  autonomy_mode: string;
  version: number;
}

export function formFromContract(contract: Partial<GoalContract>): ContractFormState {
  return {
    goal_id: contract.goal_id ?? null,
    store_id: contract.store_id ?? null,
    source_text: contract.source_text ?? "",
    metric: contract.objective?.metric ?? "",
    direction: contract.objective?.direction ?? "",
    target_value:
      contract.objective?.target_value === null || contract.objective?.target_value === undefined
        ? ""
        : String(contract.objective.target_value),
    comparison_baseline: contract.objective?.comparison_baseline ?? "",
    start_at: contract.horizon?.start_at ?? "",
    end_at: contract.horizon?.end_at ?? "",
    timezone: contract.horizon?.timezone ?? "UTC",
    minimum_gross_margin_pct: numToInput(contract.hard_constraints?.minimum_gross_margin_pct),
    maximum_marketing_spend: numToInput(contract.hard_constraints?.maximum_marketing_spend),
    maximum_price_change_pct_per_action: numToInput(
      contract.risk_constraints?.maximum_price_change_pct_per_action,
    ),
    maximum_discount_pct: numToInput(contract.risk_constraints?.maximum_discount_pct),
    maximum_stockout_probability_after_action: numToInput(
      contract.risk_constraints?.maximum_stockout_probability_after_action,
    ),
    maximum_expected_downside: numToInput(contract.risk_constraints?.maximum_expected_downside),
    minimum_plan_confidence: numToInput(contract.risk_constraints?.minimum_plan_confidence),
    allowed_actions: [...(contract.allowed_actions ?? [])],
    autonomy_mode: contract.autonomy_mode ?? "autonomous_within_policy",
    version: contract.version ?? 1,
  };
}

function numToInput(value: number | null | undefined): string {
  return value === null || value === undefined ? "" : String(value);
}

function inputToNum(value: string): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : NaN;
}

/**
 * Build the POST /v1/goals payload from the edited form. Numeric conversion is
 * intentionally permissive — the deterministic PRD 10.3 validator on the server
 * is the authority and its structured errors are surfaced in the UI.
 */
export function contractFromForm(form: ContractFormState): GoalContractDraft {
  const draft: GoalContractDraft = {
    source_text: form.source_text,
    objective: {
      metric: form.metric,
      direction: form.direction,
      target_value: form.target_value.trim() === "" ? null : inputToNum(form.target_value),
      comparison_baseline: form.comparison_baseline,
    },
    horizon: {
      start_at: form.start_at,
      end_at: form.end_at,
      timezone: form.timezone,
    },
    hard_constraints: {
      minimum_gross_margin_pct: inputToNum(form.minimum_gross_margin_pct),
      maximum_marketing_spend: inputToNum(form.maximum_marketing_spend),
    },
    risk_constraints: {
      maximum_price_change_pct_per_action: inputToNum(form.maximum_price_change_pct_per_action),
      maximum_discount_pct: inputToNum(form.maximum_discount_pct),
      maximum_stockout_probability_after_action: inputToNum(
        form.maximum_stockout_probability_after_action,
      ),
      maximum_expected_downside: inputToNum(form.maximum_expected_downside),
      minimum_plan_confidence: inputToNum(form.minimum_plan_confidence),
    },
    allowed_actions: [...form.allowed_actions],
    autonomy_mode: form.autonomy_mode,
    version: form.version,
  };
  if (form.goal_id) draft.goal_id = form.goal_id;
  if (form.store_id) draft.store_id = form.store_id;
  if (form.goal_id) draft.status = "draft";
  return draft;
}

// --------------------------------------------------------------------------
// API error detail -> readable lines (422 returns GoalValidationError[])
// --------------------------------------------------------------------------

export function errorLines(detail: unknown): string[] {
  if (typeof detail === "string") return [detail];
  if (Array.isArray(detail)) {
    return detail.map((item) => {
      if (item !== null && typeof item === "object") {
        const doc = item as LooseDoc;
        const code = str(doc, "code");
        const field = str(doc, "field");
        const message = str(doc, "message") ?? compactValue(item);
        return [code, field, message].filter(Boolean).join(" · ");
      }
      return compactValue(item);
    });
  }
  if (detail !== null && typeof detail === "object") return [compactValue(detail)];
  return ["Request failed"];
}
