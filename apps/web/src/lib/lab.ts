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
import type {
  ActionRecord,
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
  /** Calls with no usage metadata (cost status USAGE_UNAVAILABLE). */
  callsWithoutCost: number;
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
    callsWithoutCost: 0,
    tokens: zeroTokens(),
  };
  for (const call of modelCalls.values()) {
    const cost = parseCost(call.estimated_cost_usd);
    if (cost === null) totals.callsWithoutCost += 1;
    else totals.estimatedCostUsd += cost;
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

export type ScenarioControlKind = "reset" | "run" | "step" | "pause";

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
