/**
 * Scenario Lab helpers (PRD section 23, build plan Task 4.4).
 *
 * The Lab is the developer-density surface: it shows every intermediate
 * artifact of the raw-event -> detector -> signal -> incident -> plan -> tool
 * -> verification chain. The merchant API exposes those artifacts through the
 * per-incident business trace (`GET /v1/incidents/{id}/trace`), so this module
 * aggregates every incident trace in the store into one deduplicated view the
 * live run page can render (detector runs including SUPPRESSED rows, signals,
 * model calls with token/cost totals, tool calls, trace references).
 *
 * Uses only the read/control surface of `lib/api.ts` (Task 4.2); nothing here
 * touches internal endpoints.
 */

import { useCallback, useState, useSyncExternalStore } from "react";
import useSWR from "swr";
import type { SWRResponse } from "swr";

import { ApiError, api, LIVE_REFRESH_MS } from "./api";
import { dailyReviewGateForEvent, dailyReviewOutcome } from "./daily-review";
import type {
  ActionRecord,
  BusinessStory,
  Incident,
  IncidentTrace,
  ScenarioRun,
  TraceRef,
  UsageCategory,
} from "./types";

// --------------------------------------------------------------------------
// Persisted-document shapes surfaced through incident traces
// --------------------------------------------------------------------------
// The trace endpoint types these as Record<string, unknown>; the concrete
// field names below mirror the pydantic models in packages/domain_models
// (margvia_domain.summaries) and packages/event_schemas (margvia_events).

/** RawEvent envelope (PRD 12.1) as persisted in the `events` collection. */
export interface RawEventDoc {
  event_id: string;
  event_type: string;
  store_id: string;
  entity_ids: string[];
  occurred_at: string;
  source: string;
  /** Present on sandbox-injected events: the recipe + intensity that caused them. */
  source_context?: Record<string, unknown> | null;
  correlation_id: string;
  root_trigger_id: string;
  causation_ref: { artifact_type: string; artifact_id: string } | null;
  trace_context: { trace_id: string; span_id: string } | null;
  payload: Record<string, unknown>;
  [key: string]: unknown;
}

/** DetectorRun (PRD 13.3): persisted for every evaluation, including suppressions. */
export interface DetectorRunDoc {
  detector_run_id: string;
  detector_name: string;
  decision: string;
  reason_code: string;
  observed_value: number | null;
  threshold_value: number | null;
  estimated_impact: number | null;
  eligible_actions_count: number;
  cooldown_status: string;
  input_state_version: number;
  input_event_ids: string[];
  correlation_id: string;
  root_trigger_id: string;
  evaluated_at: string;
  [key: string]: unknown;
}

/** BusinessSignal (PRD 13.1). */
export interface SignalDoc {
  signal_id: string;
  type: string;
  severity: string;
  detected_at: string;
  detector_run_id: string;
  materiality_score: number;
  deduplication_key: string;
  incident_id: string | null;
  entity_ids: string[];
  eligible_actions: string[];
  evidence: Record<string, unknown>;
  [key: string]: unknown;
}

/** AgentRunSummary (PRD 24.6). */
export interface AgentRunDoc {
  workflow_run_id: string;
  status: string;
  trigger_type: string;
  incident_id: string | null;
  started_at: string;
  completed_at: string | null;
  model_call_count: number;
  tool_call_count: number;
  schema_repair_count: number;
  token_totals: Partial<Record<UsageCategory, number>> | null;
  estimated_model_cost_usd: string | number | null;
  selected_plan_id: string | null;
  agents_visited: string[];
  trace_id: string | null;
  [key: string]: unknown;
}

/** ModelCallSummary (PRD 24.5). */
export interface ModelCallDoc {
  model_call_id: string;
  workflow_run_id: string;
  incident_id: string | null;
  agent_stage: string;
  model: string;
  prompt_template_id: string;
  prompt_template_version: string;
  started_at: string;
  latency_ms: number;
  status: string;
  usage: Partial<Record<UsageCategory, number>> | null;
  pricing_catalog_version: string | null;
  estimated_cost_usd: string | number | null;
  trace_id: string | null;
  [key: string]: unknown;
}

/** VerificationRun (PRD 24.4). */
export interface VerificationDoc {
  verification_run_id: string;
  incident_id?: string | null;
  /** ``post_rollback`` for the read scheduled after a HARMFUL rollback; absent = outcome. */
  kind?: string | null;
  /** post_rollback only: pending | action | environment. */
  attribution?: string | null;
  metric?: string;
  outcome?: string | null;
  next_decision?: string | null;
  scheduled_for?: string;
  evaluated_at?: string | null;
  observed_value?: number | null;
  baseline_value?: number | null;
  trace_id?: string | null;
  [key: string]: unknown;
}

// --------------------------------------------------------------------------
// Aggregation across every incident trace in the store
// --------------------------------------------------------------------------

export const USAGE_CATEGORIES: readonly UsageCategory[] = [
  "prompt_tokens",
  "candidate_tokens",
  "cached_content_tokens",
  "tool_use_prompt_tokens",
  "thought_tokens",
  "total_tokens",
] as const;

export interface LabTotals {
  modelCallCount: number;
  toolCallCount: number;
  /** Sum over model calls whose estimated_cost_usd is present, in USD. */
  estimatedCostUsd: number;
  /** Calls the provider reported no usage for (cost status USAGE_UNAVAILABLE). */
  callsWithoutUsage: number;
  /** Calls with usage the catalog could not price (cost status NO_PRICING). */
  callsWithoutPricing: number;
  tokens: Record<UsageCategory, number>;
}

export interface LabAggregate {
  incidents: Incident[];
  /** Raw input events observed via incident traces, by event_id. */
  eventsById: Record<string, RawEventDoc>;
  /** Event ids that were generated by tool executions (vs injected/raw). */
  generatedEventIds: Set<string>;
  detectorRuns: DetectorRunDoc[];
  signals: SignalDoc[];
  agentRuns: AgentRunDoc[];
  modelCalls: ModelCallDoc[];
  actions: ActionRecord[];
  verifications: VerificationDoc[];
  traceRefs: TraceRef[];
  /** correlation_id -> incident_id, to link detector rows to their incident. */
  incidentByCorrelation: Record<string, string>;
  totals: LabTotals;
}

export const BUSINESS_STAGES = [
  "Activity detected",
  "Situation found",
  "Decision made",
  "Change live",
  "Result measured",
] as const;

export type BusinessStage = (typeof BUSINESS_STAGES)[number];

/**
 * Derive how far ONE story's own causal chain has progressed, from persisted
 * artifacts only. Incidents open concurrently, each with its own chain, so a
 * stage is only meaningful per story — never as a global maximum across the
 * store (that would paint independent incidents as one sequential pipeline).
 * A story exists because its incident (and signal) exists, so the floor is
 * "Situation found".
 */
export function storyStage(
  story: BusinessStory,
  aggregate: LabAggregate | null | undefined,
): BusinessStage {
  const incidentId = story.decision_id;
  if (
    aggregate?.verifications.some(
      (verification) =>
        verification.incident_id === incidentId && Boolean(verification.outcome),
    )
  ) {
    return "Result measured";
  }
  if (
    aggregate?.actions.some(
      (action) => action.incident_id === incidentId && action.status === "SUCCESS",
    )
  ) {
    return "Change live";
  }
  if (
    aggregate?.agentRuns.some(
      (agentRun) =>
        agentRun.incident_id === incidentId && Boolean(agentRun.selected_plan_id),
    )
  ) {
    return "Decision made";
  }
  return "Situation found";
}

export interface BusinessActivityItem {
  activityId: string;
  occurredAt: string;
  text: string;
  sourceEventIds: string[];
  /** Facts that deserve a distinct rendering (currently the daily review). */
  kind?: "daily_review";
  /**
   * Explicit day-card assignment for the weekly grid. A daily review closes
   * the day it reviewed (`payload.virtual_day`) but occurs at the next day's
   * 00:00 boundary, so bucketing it by `occurredAt` would shift it one card.
   */
  day?: number;
}

export interface BusinessActivityOptions {
  /** Keep repeated activity in separate virtual-day chapters. */
  bucketByDayFrom?: string;
  /** Detector runs used to pair each daily review with its gate outcome. */
  detectorRuns?: DetectorRunDoc[];
}

/** Merchant-facing product name: catalog name if known, else a humanized token. */
/**
 * Identifier shape an id must have before it is read as words (the same token
 * rule the agent-runtime projection applies to entity ids). SKUs arrive verbatim
 * from the public order endpoint, so anything else is free text: it is named
 * generically here rather than quoted into merchant copy (PRD 26 / 31).
 */
const IDENTIFIER_TOKEN = /^[A-Za-z0-9][A-Za-z0-9_.:+-]{0,63}$/;

export function businessName(identifier: unknown, namesBySku: Record<string, string>): string {
  const token = String(identifier ?? "");
  if (namesBySku[token]) return namesBySku[token];
  if (token && !IDENTIFIER_TOKEN.test(token)) return "an unlisted product";
  const words = token
    .split(/[-_.:]+/)
    .filter((word) => word && !/^\d+$/.test(word))
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase());
  return words.join(" ") || "the product";
}

/** "damaged_shipment" -> "after a damaged shipment"; generic reasons read as "because of …". */
export function reasonPhrase(reason: unknown): string {
  const text = String(reason ?? "an inventory update").replaceAll("_", " ");
  if (text === "damaged shipment") return "after a damaged shipment";
  if (text === "warehouse recount") return "after a warehouse recount";
  return `because of ${text}`;
}

function money(value: unknown): string | null {
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed)
    ? new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(parsed)
    : null;
}

function authoredScenarioDay(event: RawEventDoc): number | undefined {
  const value = Number(event.source_context?.scenario_day);
  return Number.isInteger(value) && value >= 1 ? value : undefined;
}

function firstAuthoredScenarioDay(events: RawEventDoc[]): number | undefined {
  for (const event of events) {
    const day = authoredScenarioDay(event);
    if (day !== undefined) return day;
  }
  return undefined;
}

/** Collapse noisy raw events into chronological, merchant-readable activity. */
export function aggregateBusinessActivity(
  events: RawEventDoc[],
  productNamesBySku: Record<string, string> = {},
  options: BusinessActivityOptions = {},
): BusinessActivityItem[] {
  const rows: BusinessActivityItem[] = [];
  const purchases = new Map<
    string,
    {
      sku: string;
      bucket: string;
      units: number;
      timestamps: number[];
      eventIds: string[];
      occurredAt: string;
      day?: number;
    }
  >();
  const sessions = new Map<string, RawEventDoc[]>();
  const checkout = new Map<string, RawEventDoc[]>();
  const bucketStart = options.bucketByDayFrom
    ? new Date(options.bucketByDayFrom).getTime()
    : null;

  function eventBucket(event: RawEventDoc): string {
    const authoredDay = authoredScenarioDay(event);
    if (authoredDay !== undefined) return `day-${authoredDay - 1}`;
    if (bucketStart === null || !Number.isFinite(bucketStart)) return "all";
    const occurredAt = new Date(event.occurred_at).getTime();
    if (!Number.isFinite(occurredAt)) return "all";
    return `day-${Math.max(0, Math.floor((occurredAt - bucketStart) / 86_400_000))}`;
  }

  for (const event of [...events].sort((a, b) => a.occurred_at.localeCompare(b.occurred_at))) {
    const bucket = eventBucket(event);
    if (event.event_type === "order.created") {
      const items = Array.isArray(event.payload.items) ? event.payload.items : [];
      for (const rawItem of items) {
        if (rawItem === null || typeof rawItem !== "object") continue;
        const item = rawItem as Record<string, unknown>;
        const sku = String(item.sku ?? "");
        const quantity = Number(item.quantity ?? 0);
        if (!sku || !Number.isFinite(quantity) || quantity <= 0) continue;
        const purchaseKey = `${bucket}:${sku}`;
        const current = purchases.get(purchaseKey) ?? {
          sku,
          bucket,
          units: 0,
          timestamps: [],
          eventIds: [],
          occurredAt: event.occurred_at,
          day: authoredScenarioDay(event),
        };
        current.units += quantity;
        current.timestamps.push(new Date(event.occurred_at).getTime());
        current.eventIds.push(event.event_id);
        purchases.set(purchaseKey, current);
      }
      continue;
    }

    if (event.event_type === "inventory.adjusted") {
      const delta = Number(event.payload.delta ?? 0);
      if (!Number.isFinite(delta) || delta === 0) continue;
      const units = Math.abs(delta);
      const product = businessName(event.payload.sku, productNamesBySku);
      rows.push({
        activityId: `inventory:${event.event_id}`,
        occurredAt: event.occurred_at,
        text:
          delta < 0
            ? `${units} ${units === 1 ? "unit was" : "units were"} removed ${reasonPhrase(event.payload.reason)}.`
            : `${units} ${units === 1 ? "unit of" : "units of"} ${product} ${units === 1 ? "was" : "were"} added to inventory.`,
        sourceEventIds: [event.event_id],
        ...(authoredScenarioDay(event) !== undefined
          ? { day: authoredScenarioDay(event) }
          : {}),
      });
      continue;
    }

    if (event.event_type === "inventory.inbound_confirmed") {
      const quantity = Number(event.payload.quantity ?? 0);
      const product = businessName(event.payload.sku, productNamesBySku);
      rows.push({
        activityId: `inbound:${event.event_id}`,
        occurredAt: event.occurred_at,
        text: `${quantity} units of ${product} were confirmed as incoming inventory.`,
        sourceEventIds: [event.event_id],
        ...(authoredScenarioDay(event) !== undefined
          ? { day: authoredScenarioDay(event) }
          : {}),
      });
      continue;
    }

    if (event.event_type === "product.cost_changed") {
      const product = businessName(event.payload.sku ?? event.entity_ids.at(-1), productNamesBySku);
      const before = money(event.payload.old_unit_cost ?? event.payload.unit_cost_before);
      const after = money(event.payload.new_unit_cost ?? event.payload.unit_cost_after);
      rows.push({
        activityId: `cost:${event.event_id}`,
        occurredAt: event.occurred_at,
        text:
          before && after
            ? `${product}'s supplier cost changed from ${before} to ${after}.`
            : `${product}'s supplier cost changed.`,
        sourceEventIds: [event.event_id],
        ...(authoredScenarioDay(event) !== undefined
          ? { day: authoredScenarioDay(event) }
          : {}),
      });
      continue;
    }

    if (event.event_type === "session.completed") {
      sessions.set(bucket, [...(sessions.get(bucket) ?? []), event]);
      continue;
    }
    if (event.event_type.startsWith("checkout.")) {
      checkout.set(bucket, [...(checkout.get(bucket) ?? []), event]);
      continue;
    }
    if (event.event_type === "campaign.metrics_updated") {
      const spend = money(event.payload.spend);
      const revenue = money(event.payload.attributable_revenue);
      rows.push({
        activityId: `campaign:${event.event_id}`,
        occurredAt: event.occurred_at,
        text:
          spend && revenue
            ? `The active campaign spent ${spend} and generated ${revenue} in attributable revenue.`
            : "The active campaign reported new performance results.",
        sourceEventIds: [event.event_id],
        ...(authoredScenarioDay(event) !== undefined
          ? { day: authoredScenarioDay(event) }
          : {}),
      });
      continue;
    }
    if (event.event_type === "goal.daily_review_due") {
      const gate = dailyReviewGateForEvent(event.event_id, options.detectorRuns ?? []);
      const virtualDay = Number(event.payload.virtual_day);
      rows.push({
        activityId: `review:${event.event_id}`,
        occurredAt: event.occurred_at,
        text: `Daily review — ${dailyReviewOutcome(gate)}.`,
        sourceEventIds: [event.event_id],
        kind: "daily_review",
        ...(Number.isInteger(virtualDay) && virtualDay >= 1 ? { day: virtualDay } : {}),
      });
    }
  }

  for (const purchase of purchases.values()) {
    const earliest = Math.min(...purchase.timestamps);
    const latest = Math.max(...purchase.timestamps);
    const minutes = Math.round((latest - earliest) / 60_000);
    const duration = purchase.timestamps.length > 1 && minutes > 0 ? ` in ${minutes} minutes` : "";
    const product = businessName(purchase.sku, productNamesBySku);
    rows.push({
      activityId: `purchases:${purchase.bucket}:${purchase.sku}`,
      occurredAt: purchase.occurredAt,
      text: `Customers purchased ${purchase.units} ${purchase.units === 1 ? "unit" : "units"} of ${product}${duration}.`,
      sourceEventIds: purchase.eventIds,
      ...(purchase.day !== undefined ? { day: purchase.day } : {}),
    });
  }

  for (const [bucket, bucketSessions] of sessions) {
    const converted = bucketSessions.filter((event) => event.payload.converted === true).length;
    const sessionLabel = bucketSessions.length === 1 ? "shopping session" : "shopping sessions";
    const day = firstAuthoredScenarioDay(bucketSessions);
    rows.push({
      activityId: `sessions:${bucket}`,
      occurredAt: bucketSessions[0].occurred_at,
      text: `${bucketSessions.length} ${sessionLabel} completed; ${converted} resulted in a purchase.`,
      sourceEventIds: bucketSessions.map((event) => event.event_id),
      ...(day !== undefined ? { day } : {}),
    });
  }

  for (const [bucket, bucketCheckout] of checkout) {
    const completed = bucketCheckout.filter(
      (event) => event.event_type === "checkout.completed",
    ).length;
    const abandoned = bucketCheckout.filter(
      (event) => event.event_type === "checkout.abandoned",
    );
    const reasons = new Map<string, number>();
    for (const event of abandoned) {
      const reason = String(event.payload.abandon_reason ?? "other").replaceAll("_", " ");
      reasons.set(reason, (reasons.get(reason) ?? 0) + 1);
    }
    const topReason = [...reasons].sort((a, b) => b[1] - a[1])[0]?.[0];
    const completedLabel = completed === 1 ? "checkout" : "checkouts";
    const abandonedLabel = abandoned.length === 1 ? "checkout was" : "checkouts were";
    const day = firstAuthoredScenarioDay(bucketCheckout);
    rows.push({
      activityId: `checkout:${bucket}`,
      occurredAt: bucketCheckout[0].occurred_at,
      text: `${completed} ${completedLabel} completed and ${abandoned.length} ${abandonedLabel} abandoned${topReason ? `, most often because of ${topReason}` : ""}.`,
      sourceEventIds: bucketCheckout.map((event) => event.event_id),
      ...(day !== undefined ? { day } : {}),
    });
  }

  return rows.sort((a, b) => a.occurredAt.localeCompare(b.occurredAt));
}

function zeroTokens(): Record<UsageCategory, number> {
  return {
    prompt_tokens: 0,
    candidate_tokens: 0,
    cached_content_tokens: 0,
    tool_use_prompt_tokens: 0,
    thought_tokens: 0,
    total_tokens: 0,
  };
}

/** Parse a persisted Decimal (string) or number into a finite number, else null. */
export function parseCost(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const num = typeof value === "number" ? value : Number(String(value));
  return Number.isFinite(num) ? num : null;
}

function byStringField<T extends Record<string, unknown>>(field: string, descending = false) {
  return (a: T, b: T): number => {
    const cmp = String(a[field] ?? "").localeCompare(String(b[field] ?? ""));
    return descending ? -cmp : cmp;
  };
}

/** Merge every incident trace into one deduplicated Lab view (pure function). */
export function aggregateTraces(
  incidents: Incident[],
  traces: IncidentTrace[],
  liveDetectorRuns: DetectorRunDoc[] = [],
): LabAggregate {
  const eventsById: Record<string, RawEventDoc> = {};
  const generatedEventIds = new Set<string>();
  const detectorRuns = new Map<string, DetectorRunDoc>();
  // Live reads first so every sweep shows as it happens; trace-surfaced copies
  // of the same run overwrite below (same doc, but tied to incident context).
  for (const doc of liveDetectorRuns) {
    if (doc.detector_run_id) detectorRuns.set(doc.detector_run_id, doc);
  }
  const signals = new Map<string, SignalDoc>();
  const agentRuns = new Map<string, AgentRunDoc>();
  const modelCalls = new Map<string, ModelCallDoc>();
  const actions = new Map<string, ActionRecord>();
  const verifications = new Map<string, VerificationDoc>();
  const traceRefs = new Map<string, TraceRef>();
  const incidentByCorrelation: Record<string, string> = {};

  for (const trace of traces) {
    if (trace.correlation_id) incidentByCorrelation[trace.correlation_id] = trace.incident_id;
    for (const raw of trace.artifacts.events as unknown as RawEventDoc[]) {
      if (raw.event_id) eventsById[raw.event_id] = raw;
    }
    for (const raw of trace.artifacts.generated_events as unknown as RawEventDoc[]) {
      if (raw.event_id) {
        eventsById[raw.event_id] = raw;
        generatedEventIds.add(raw.event_id);
      }
    }
    for (const doc of trace.artifacts.detector_runs as unknown as DetectorRunDoc[]) {
      if (doc.detector_run_id) detectorRuns.set(doc.detector_run_id, doc);
    }
    for (const doc of trace.artifacts.signals as unknown as SignalDoc[]) {
      if (doc.signal_id) signals.set(doc.signal_id, doc);
    }
    for (const doc of trace.artifacts.agent_runs as unknown as AgentRunDoc[]) {
      if (doc.workflow_run_id) agentRuns.set(doc.workflow_run_id, doc);
    }
    for (const doc of trace.artifacts.model_calls as unknown as ModelCallDoc[]) {
      if (doc.model_call_id) modelCalls.set(doc.model_call_id, doc);
    }
    for (const doc of trace.artifacts.actions) {
      if (doc.action_id) actions.set(doc.action_id, doc);
    }
    for (const doc of trace.artifacts.verifications as unknown as VerificationDoc[]) {
      if (doc.verification_run_id) verifications.set(doc.verification_run_id, doc);
    }
    for (const ref of trace.trace_refs) {
      traceRefs.set(`${ref.trace_id}:${ref.artifact_id}`, ref);
    }
  }

  const totals: LabTotals = {
    modelCallCount: modelCalls.size,
    toolCallCount: actions.size,
    estimatedCostUsd: 0,
    callsWithoutUsage: 0,
    callsWithoutPricing: 0,
    tokens: zeroTokens(),
  };
  for (const call of modelCalls.values()) {
    const cost = parseCost(call.estimated_cost_usd);
    if (cost === null) {
      // ModelCallSummary persists no cost status (PRD 24.5 fixes its fields), but
      // the two reasons are distinguishable: the provider reported no usage at
      // all, or it did and the catalog had no price for the model.
      if (call.usage === null || call.usage === undefined) totals.callsWithoutUsage += 1;
      else totals.callsWithoutPricing += 1;
    } else totals.estimatedCostUsd += cost;
    const usage = call.usage ?? {};
    for (const category of USAGE_CATEGORIES) {
      totals.tokens[category] += Number(usage[category] ?? 0) || 0;
    }
  }

  return {
    incidents,
    eventsById,
    generatedEventIds,
    detectorRuns: [...detectorRuns.values()].sort(byStringField("evaluated_at", true)),
    signals: [...signals.values()].sort(byStringField("detected_at", true)),
    agentRuns: [...agentRuns.values()].sort(byStringField("started_at", true)),
    modelCalls: [...modelCalls.values()].sort(byStringField("started_at", true)),
    actions: [...actions.values()].sort(byStringField("started_at", true)),
    verifications: [...verifications.values()].sort(byStringField("scheduled_for", true)),
    traceRefs: [...traceRefs.values()],
    incidentByCorrelation,
    totals,
  };
}

async function fetchLabAggregate(): Promise<LabAggregate> {
  const [list, liveRuns] = await Promise.all([
    api.listIncidents({ limit: 200 }),
    api.listDetectorRuns({ limit: 200 }).catch(() => null),
  ]);
  const traces = await Promise.all(
    list.incidents.map((incident) =>
      api.incidentTrace(incident.incident_id).catch(() => null),
    ),
  );
  return aggregateTraces(
    list.incidents,
    traces.filter((trace): trace is IncidentTrace => trace !== null),
    liveRuns?.detector_runs ?? [],
  );
}

/** Live (2s) aggregate of every incident trace, for the Lab run view. */
export function useLabAggregate(): SWRResponse<LabAggregate, Error> {
  return useSWR<LabAggregate, Error>("lab/aggregate", fetchLabAggregate, {
    refreshInterval: LIVE_REFRESH_MS,
    keepPreviousData: true,
    dedupingInterval: 500,
  });
}

// --------------------------------------------------------------------------
// Scenario controls (PRD 23: reset / run / step / pause)
// --------------------------------------------------------------------------

export type ScenarioControlKind = "reset" | "run" | "step" | "pause" | "continue";

export interface ScenarioControls {
  pending: ScenarioControlKind | null;
  error: string | null;
  clearError: () => void;
  invoke: (kind: ScenarioControlKind) => Promise<ScenarioRun | null>;
}

/** Human-readable message for control/API failures (409s carry the reason). */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 0) {
      return "commerce API unreachable — is the local stack running on :8001?";
    }
    return typeof error.detail === "string" ? error.detail : JSON.stringify(error.detail);
  }
  return error instanceof Error ? error.message : String(error);
}

/** Keep technical failure details out of the default merchant layer. */
export function businessErrorMessage(error: unknown): string {
  const detail = errorMessage(error);
  if (detail.startsWith("Prepare this scenario before playback.")) return detail;
  if (detail.includes("NO_ACTIVE_GOAL") || detail.includes("GOAL_NOT_AFFECTED")) {
    return (
      "Prepare this scenario first. Margvia needs an active goal to decide whether " +
      "and how it may act."
    );
  }
  if (detail.includes("has no run") || detail.includes("reset it first")) {
    return "Prepare this scenario before starting it.";
  }
  if (detail.includes("already completed")) {
    return (
      "This scenario's timeline is complete. Continue the week to keep business " +
      "time running, or prepare it again for a fresh simulation."
    );
  }
  if (detail.includes("continued after the run completes")) {
    return "The business week is still in progress; it can only be continued after it completes.";
  }
  if (detail.includes("playing automatically")) {
    return "Pause the automatic run before stepping through it manually.";
  }
  if (detail.includes("commerce API unreachable")) {
    return "Margvia cannot reach the business service right now. Try again in a moment.";
  }
  return "Margvia could not complete this request. Open Technical details to inspect the cause.";
}

/**
 * Stateful wrapper around the four scenario control endpoints. Every
 * successful call remembers the run id (so /lab can re-link to the live run)
 * and reports the updated run doc through `onUpdate`.
 */
export function useScenarioControls(
  scenarioId: string | null | undefined,
  onUpdate?: (run: ScenarioRun, kind: ScenarioControlKind) => void,
): ScenarioControls {
  const [pending, setPending] = useState<ScenarioControlKind | null>(null);
  const [error, setError] = useState<string | null>(null);

  const invoke = useCallback(
    async (kind: ScenarioControlKind): Promise<ScenarioRun | null> => {
      if (!scenarioId) return null;
      setPending(kind);
      setError(null);
      try {
        const call = {
          reset: api.resetScenario,
          run: api.runScenario,
          step: api.stepScenario,
          pause: api.pauseScenario,
          continue: api.continueScenario,
        }[kind];
        const run = await call(scenarioId);
        rememberRunId(scenarioId, run.scenario_run_id);
        onUpdate?.(run, kind);
        return run;
      } catch (cause) {
        setError(errorMessage(cause));
        return null;
      } finally {
        setPending(null);
      }
    },
    [scenarioId, onUpdate],
  );

  const clearError = useCallback(() => setError(null), []);
  return { pending, error, clearError, invoke };
}

// --------------------------------------------------------------------------
// Last-run memory (per browser) so /lab re-links to live runs after navigation
// --------------------------------------------------------------------------

const RUN_STORAGE_PREFIX = "margvia.lab.run.";
const RUN_STORAGE_EVENT = "margvia-lab-run";

export function rememberRunId(scenarioId: string, runId: string): void {
  try {
    window.localStorage.setItem(`${RUN_STORAGE_PREFIX}${scenarioId}`, runId);
    window.dispatchEvent(new Event(RUN_STORAGE_EVENT));
  } catch {
    // Storage unavailable (private mode / SSR): links just will not persist.
  }
}

export function recallRunId(scenarioId: string): string | null {
  try {
    return window.localStorage.getItem(`${RUN_STORAGE_PREFIX}${scenarioId}`);
  } catch {
    return null;
  }
}

function subscribeRunStore(onChange: () => void): () => void {
  window.addEventListener(RUN_STORAGE_EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(RUN_STORAGE_EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

/**
 * Last remembered run id for a scenario, hydration-safe (server snapshot is
 * null) and reactive to control calls in this tab and to other tabs.
 */
export function useRememberedRunId(scenarioId: string): string | null {
  return useSyncExternalStore(
    subscribeRunStore,
    () => recallRunId(scenarioId),
    () => null,
  );
}

// --------------------------------------------------------------------------
// Formatting + presentation maps (developer-density UI)
// --------------------------------------------------------------------------

/** Cloud Trace deep-link for a technical trace id (PRD 22.4 / 24.2). */
export function cloudTraceUrl(traceId: string): string {
  return `https://console.cloud.google.com/traces/list?tid=${encodeURIComponent(traceId)}`;
}

/** Compact UTC stamp "MM-DD HH:mm:ss" (scenario virtual time spans days). */
export function formatStamp(iso: unknown): string {
  if (typeof iso !== "string" || iso === "") return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toISOString().slice(5, 19).replace("T", " ");
}

export function formatInt(value: unknown): string {
  const num = typeof value === "number" ? value : Number(value ?? Number.NaN);
  return Number.isFinite(num) ? num.toLocaleString("en-US") : "—";
}

/** Observed/threshold style numbers: short but not lossy for small floats. */
export function formatNumber(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  const num = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(num)) return "—";
  if (Math.abs(num) >= 1000) {
    return num.toLocaleString("en-US", { maximumFractionDigits: 1 });
  }
  return String(Number(num.toFixed(4)));
}

/** Model cost in USD with micro-dollar precision, e.g. "$0.004213". */
export function formatCost(value: unknown): string {
  const num = parseCost(value);
  if (num === null) return "—";
  if (num === 0) return "$0";
  const text = num.toFixed(6).replace(/0+$/, "").replace(/\.$/, "");
  return `$${text}`;
}

/** Shorten long ids for tight table cells; full id belongs in `title`. */
export function shortId(id: unknown, keep = 14): string {
  const text = String(id ?? "");
  if (text === "") return "—";
  return text.length <= keep ? text : `${text.slice(0, keep)}…`;
}

export type ChipTone = "moss" | "brass" | "amber" | "red" | "neutral" | "ink";

export function runStatusTone(status: string): ChipTone {
  switch (status) {
    case "running":
    case "extended":
      return "brass";
    case "completed":
      return "moss";
    case "failed":
      return "red";
    case "paused":
      return "amber";
    default:
      return "neutral";
  }
}

export function decisionTone(decision: string): ChipTone {
  switch (decision) {
    case "TRIGGERED":
      return "moss";
    case "UPDATED_EXISTING_INCIDENT":
      return "brass";
    case "SUPPRESSED":
      return "amber";
    default:
      return "neutral";
  }
}

export function severityTone(severity: string): ChipTone {
  switch (severity) {
    case "critical":
      return "red";
    case "high":
      return "brass";
    case "medium":
      return "amber";
    default:
      return "neutral";
  }
}

export function incidentStatusTone(status: string): ChipTone {
  switch (status) {
    case "RESOLVED":
      return "moss";
    case "FAILED":
    case "POLICY_BLOCKED":
      return "red";
    case "REPLANNING":
    case "ROLLING_BACK":
    case "ROLLED_BACK":
      return "amber";
    case "PLANNING":
    case "EXECUTING":
    case "MONITORING":
      return "brass";
    default:
      return "neutral";
  }
}

export function actionStatusTone(status: string): ChipTone {
  switch (status) {
    case "SUCCESS":
      return "moss";
    case "SKIPPED_IDEMPOTENT":
      return "amber";
    default:
      return status.startsWith("FAILED") ? "red" : "neutral";
  }
}

/** Tone of a post-rollback read's attribution: the change (alert) or the environment (fine). */
export function attributionTone(attribution: string | null | undefined): ChipTone {
  switch (attribution) {
    case "action":
      return "red";
    case "environment":
      return "moss";
    default:
      return "neutral";
  }
}

export function verificationTone(outcome: string | null | undefined): ChipTone {
  switch (outcome) {
    case "SUCCESS":
      return "moss";
    case "UNDERPERFORMING":
      return "amber";
    case "HARMFUL":
    case "POLICY_BREACH":
      return "red";
    case "INCONCLUSIVE":
      return "brass";
    default:
      return "neutral";
  }
}
