/**
 * Typed fetch client + SWR hooks for the Margvia commerce API (PRD section 21).
 *
 * Every merchant, commerce-event and Scenario Lab endpoint is covered, plus the
 * commerce API's internal tool endpoints (demo-only from the browser — they
 * require the X-Margvia-Internal token). Live views poll with SWR at a 2s
 * refresh interval so agent tool mutations are visibly reflected (PRD 22.5).
 */

import useSWR from "swr";
import type { SWRConfiguration, SWRResponse } from "swr";
import type {
  ActionRecord,
  AgentRunTrigger,
  CampaignMetricsIn,
  CheckoutIn,
  CompileError,
  CompileGoalResponse,
  CostChangeIn,
  DailySales,
  DailySalesQuery,
  Dashboard,
  DecisionList,
  BusinessStory,
  GoalContract,
  GoalContractDraft,
  GoalAmendment,
  GoalCosts,
  GoalSummary,
  GuidedGoalCompileRequest,
  GuidedGoalCompileResponse,
  Health,
  Incident,
  IncidentList,
  IncidentTrace,
  IncidentThread,
  IngestResult,
  MorningBriefList,
  InventoryAdjustmentIn,
  MarketingLedger,
  InventoryInboundIn,
  OrderIn,
  OperatingSummary,
  PerturbationCatalog,
  PerturbationInjection,
  PerturbationIntensity,
  PubSubPushEnvelope,
  ScenarioList,
  ScenarioRun,
  ScenarioSummary,
  SessionIn,
  ShopifyActivity,
  StorefrontView,
  SubmitIncidentMessage,
  MerchantInstruction,
  StorefrontPurchaseIn,
  StorefrontPurchaseResult,
  ToolCallRequest,
  ToolCallResult,
  TodayPulse,
} from "./types";
import { isCompileError } from "./types";
// Type-only import (no runtime cycle): the persisted DetectorRun doc shape
// lives with the other trace-surfaced document shapes in lib/lab.
import type { DetectorRunDoc, RawEventDoc } from "./lab";
// Type-only import (no runtime cycle): the causal-feed wire shapes live with
// their merchant view-model helpers in lib/causal-feed.
import type { CausalFeed } from "./causal-feed";

/** `GET /v1/detector-runs` response. */
export interface DetectorRunList {
  detector_runs: DetectorRunDoc[];
  count: number;
}

export interface ScenarioEventList {
  events: RawEventDoc[];
  count: number;
}

export const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8001";
const OPERATOR_HEADER = "X-Margvia-Operator";
const OPERATOR_TOKEN_SESSION_KEY = "margvia.operator-token";

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, detail: unknown, path: string) {
    super(`API ${status} on ${path}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function requestUrl<T>(
  url: string,
  path: string,
  init: RequestInit = {},
  extraHeaders: Record<string, string> = {},
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init.body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...extraHeaders,
      },
      cache: "no-store",
    });
  } catch (cause) {
    // Network-level failure: the commerce API is unreachable.
    throw new ApiError(0, cause instanceof Error ? cause.message : String(cause), path);
  }
  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!response.ok) {
    const detail =
      body !== null && typeof body === "object" && "detail" in body
        ? (body as { detail: unknown }).detail
        : body;
    throw new ApiError(response.status, detail, path);
  }
  return body as T;
}

const request = async <T>(
  path: string,
  init: RequestInit = {},
  extraHeaders: Record<string, string> = {},
): Promise<T> => {
  const method = (init.method ?? "GET").toUpperCase();
  const isMutation = !["GET", "HEAD", "OPTIONS"].includes(method);
  const isInternal = Object.keys(extraHeaders).some(
    (name) => name.toLowerCase() === "x-margvia-internal",
  );
  let operatorHeaders: Record<string, string> = {};
  if (
    process.env.NEXT_PUBLIC_REQUIRE_OPERATOR_TOKEN === "true" &&
    isMutation &&
    !isInternal
  ) {
    if (typeof window === "undefined") {
      throw new ApiError(401, "Operator access code required", path);
    }
    let token = window.sessionStorage.getItem(OPERATOR_TOKEN_SESSION_KEY)?.trim() ?? "";
    if (!token) {
      token = window.prompt("Enter the Margvia demo access code")?.trim() ?? "";
    }
    if (!token) {
      throw new ApiError(401, "Operator access code required", path);
    }
    window.sessionStorage.setItem(OPERATOR_TOKEN_SESSION_KEY, token);
    operatorHeaders = { [OPERATOR_HEADER]: token };
  }
  try {
    return await requestUrl<T>(`${API_BASE}${path}`, path, init, {
      ...operatorHeaders,
      ...extraHeaders,
    });
  } catch (error) {
    if (operatorHeaders[OPERATOR_HEADER] && error instanceof ApiError && error.status === 401) {
      window.sessionStorage.removeItem(OPERATOR_TOKEN_SESSION_KEY);
    }
    throw error;
  }
};

const post = <T>(path: string, body?: unknown): Promise<T> =>
  request<T>(path, { method: "POST", body: body !== undefined ? JSON.stringify(body) : "{}" });

const get = <T>(path: string): Promise<T> => request<T>(path);

function compileGoal(sourceText: string): Promise<CompileGoalResponse>;
function compileGoal(
  requestBody: GuidedGoalCompileRequest,
): Promise<GuidedGoalCompileResponse | CompileError>;
function compileGoal(
  input: string | GuidedGoalCompileRequest,
): Promise<CompileGoalResponse | GuidedGoalCompileResponse> {
  const body = typeof input === "string" ? { source_text: input } : input;
  return post<CompileGoalResponse | GuidedGoalCompileResponse>("/v1/goals/compile", body);
}

export const api = {
  // -- Merchant: goals (PRD 21) -------------------------------------------
  compileGoal,
  createGoal: (contract: GoalContractDraft) => post<GoalContract>("/v1/goals", contract),
  activateGoal: (goalId: string) =>
    post<GoalContract>(`/v1/goals/${encodeURIComponent(goalId)}/activate`),
  pauseGoal: (goalId: string) =>
    post<GoalContract>(`/v1/goals/${encodeURIComponent(goalId)}/pause`),
  resumeGoal: (goalId: string) =>
    post<GoalContract>(`/v1/goals/${encodeURIComponent(goalId)}/resume`),
  cancelGoal: (goalId: string) =>
    post<GoalContract>(`/v1/goals/${encodeURIComponent(goalId)}/cancel`),
  /** Resolves to null when no goal is active or paused (the API answers 404). */
  currentGoal: async (): Promise<GoalContract | null> => {
    try {
      return await get<GoalContract>("/v1/goals/current");
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return null;
      throw error;
    }
  },
  goalCosts: (goalId: string) => get<GoalCosts>(`/v1/goals/${encodeURIComponent(goalId)}/costs`),
  /** PRD 9.6 end-of-horizon summary; `partial` until business time reaches the horizon end. */
  goalSummary: (goalId: string) =>
    get<GoalSummary>(`/v1/goals/${encodeURIComponent(goalId)}/summary`),
  /** Where the goal's marketing budget went, campaign by campaign. */
  goalMarketingLedger: (goalId: string) =>
    get<MarketingLedger>(`/v1/goals/${encodeURIComponent(goalId)}/marketing-ledger`),
  /** Every morning brief written for the goal, newest business date first. */
  goalBriefs: (goalId: string) =>
    get<MorningBriefList>(`/v1/goals/${encodeURIComponent(goalId)}/briefs`),

  // -- Merchant: dashboard, incidents, actions (PRD 21) --------------------
  dashboard: () => get<Dashboard>("/v1/dashboard"),
  todayPulse: () => get<TodayPulse>("/v1/dashboard/today"),
  operatingSummary: () => get<OperatingSummary>("/v1/operating-summary"),
  listDecisions: (options: { limit?: number } = {}) => {
    const params = new URLSearchParams();
    if (options.limit) params.set("limit", String(options.limit));
    const query = params.toString();
    return get<DecisionList>(`/v1/decisions${query ? `?${query}` : ""}`);
  },
  decision: (decisionId: string) =>
    get<BusinessStory>(`/v1/decisions/${encodeURIComponent(decisionId)}`),
  dailySales: (query: DailySalesQuery) => {
    const params = new URLSearchParams();
    if ("days" in query) {
      params.set("days", String(query.days));
    } else {
      params.set("start_date", query.startDate);
      params.set("end_date", query.endDate);
    }
    return get<DailySales>(`/v1/dashboard/sales?${params.toString()}`);
  },
  listIncidents: (options: { status?: string; limit?: number } = {}) => {
    const params = new URLSearchParams();
    if (options.status) params.set("status", options.status);
    if (options.limit) params.set("limit", String(options.limit));
    const query = params.toString();
    return get<IncidentList>(`/v1/incidents${query ? `?${query}` : ""}`);
  },
  incident: (incidentId: string) =>
    get<Incident>(`/v1/incidents/${encodeURIComponent(incidentId)}`),
  /**
   * Live DetectorRun list — read companion to the incident trace so the Lab
   * can show each detector sweep as it happens (every evaluation is
   * persisted, even suppressed) instead of waiting for the first incident
   * trace to surface the correlated history in bulk.
   */
  listDetectorRuns: (options: { limit?: number } = {}) => {
    const params = new URLSearchParams();
    if (options.limit) params.set("limit", String(options.limit));
    const query = params.toString();
    return get<DetectorRunList>(`/v1/detector-runs${query ? `?${query}` : ""}`);
  },
  incidentTrace: (incidentId: string) =>
    get<IncidentTrace>(`/v1/incidents/${encodeURIComponent(incidentId)}/trace`),
  incidentThread: (incidentId: string) =>
    get<IncidentThread>(`/v1/incidents/${encodeURIComponent(incidentId)}/thread`),
  submitIncidentMessage: (incidentId: string, body: SubmitIncidentMessage) =>
    post<MerchantInstruction>(
      `/v1/incidents/${encodeURIComponent(incidentId)}/messages`,
      body,
    ),
  confirmGoalAmendment: (
    goalId: string,
    amendmentId: string,
    body: {
      expected_goal_store_version: number;
      expected_goal_version: number;
      expected_amendment_version: number;
    },
  ) =>
    post<{ amendment: GoalAmendment; event_id: string; reevaluation_status: string }>(
      `/v1/goals/${encodeURIComponent(goalId)}/amendments/` +
        `${encodeURIComponent(amendmentId)}/confirm`,
      body,
    ),
  declineGoalAmendment: (
    goalId: string,
    amendmentId: string,
    body: { expected_amendment_version: number },
  ) =>
    post<GoalAmendment>(
      `/v1/goals/${encodeURIComponent(goalId)}/amendments/` +
        `${encodeURIComponent(amendmentId)}/decline`,
      body,
    ),
  action: (actionId: string) => get<ActionRecord>(`/v1/actions/${encodeURIComponent(actionId)}`),
  rollbackAction: (actionId: string) =>
    post<ToolCallResult>(`/v1/actions/${encodeURIComponent(actionId)}/rollback`),

  // -- Commerce events (PRD 21) --------------------------------------------
  postOrder: (body: OrderIn) => post<IngestResult>("/v1/orders", body),
  postInventoryAdjustment: (body: InventoryAdjustmentIn) =>
    post<IngestResult>("/v1/inventory/adjustments", body),
  postInventoryInbound: (body: InventoryInboundIn) =>
    post<IngestResult>("/v1/inventory/inbound", body),
  postProductCost: (productId: string, body: CostChangeIn) =>
    post<IngestResult>(`/v1/products/${encodeURIComponent(productId)}/cost`, body),
  postSession: (body: SessionIn) => post<IngestResult>("/v1/sessions", body),
  postCheckout: (body: CheckoutIn) => post<IngestResult>("/v1/checkouts", body),
  postCampaignMetrics: (campaignId: string, body: CampaignMetricsIn) =>
    post<IngestResult>(`/v1/campaigns/${encodeURIComponent(campaignId)}/metrics`, body),

  // -- Scenario Lab (PRD 21, 23) ---------------------------------------------
  listScenarios: () => get<ScenarioList>("/v1/scenarios"),
  resetScenario: (scenarioId: string) =>
    post<ScenarioRun>(`/v1/scenarios/${encodeURIComponent(scenarioId)}/reset`),
  runScenario: (scenarioId: string) =>
    post<ScenarioRun>(`/v1/scenarios/${encodeURIComponent(scenarioId)}/run`),
  stepScenario: (scenarioId: string) =>
    post<ScenarioRun>(`/v1/scenarios/${encodeURIComponent(scenarioId)}/step`),
  pauseScenario: (scenarioId: string) =>
    post<ScenarioRun>(`/v1/scenarios/${encodeURIComponent(scenarioId)}/pause`),
  /** Resume the business clock past a completed timeline (post-week play). */
  continueScenario: (scenarioId: string) =>
    post<ScenarioRun>(`/v1/scenarios/${encodeURIComponent(scenarioId)}/continue`),
  scenarioRun: (runId: string) => get<ScenarioRun>(`/v1/scenarios/runs/${encodeURIComponent(runId)}`),
  scenarioRunEvents: (runId: string) =>
    get<ScenarioEventList>(`/v1/scenarios/runs/${encodeURIComponent(runId)}/events`),
  /** Chronological operations journal: one causal cycle per correlation_id. */
  causalFeed: (runId: string) =>
    get<CausalFeed>(`/v1/scenarios/runs/${encodeURIComponent(runId)}/causal-feed`),

  /** Read-only proof that Shopify facts entered Margvia's deterministic pipeline. */
  shopifyActivity: () => get<ShopifyActivity>("/v1/shopify/activity?limit=20"),

  // -- Sandbox palette (PRD 23): perturb a live scenario run -------------------
  sandboxPerturbations: () => get<PerturbationCatalog>("/v1/sandbox/perturbations"),
  injectPerturbation: (
    recipeId: string,
    body: { target_id?: string; intensity: PerturbationIntensity },
  ) =>
    post<PerturbationInjection>(
      `/v1/sandbox/perturbations/${encodeURIComponent(recipeId)}`,
      body,
    ),

  // -- Storefront read --------------------------------------------------------
  /**
   * Aggregate storefront view: products + bundles + `stores/{id}.storefront`
   * config (the exact documents mutated by the layout/pricing tools).
   *
   * Companion read endpoint to PRD 22.5 ("the storefront must visibly reflect
   * real state changes made by tools"); the write-side shapes are documented in
   * `packages/tool_gateway/margvia_tools/tools/common.py`.
   */
  storefront: () => get<StorefrontView>("/v1/storefront"),
  purchaseProduct: (body: StorefrontPurchaseIn) =>
    post<StorefrontPurchaseResult>("/v1/storefront/purchases", body),

  // -- Internal (PRD 21 "Internal"; demo-only token auth in local mode) -------
  /** POST /internal/actions/{tool_name} through the ToolGateway. */
  internalExecuteTool: (internalToken: string, body: ToolCallRequest) =>
    request<ToolCallResult>(
      `/internal/actions/${encodeURIComponent(body.tool)}`,
      { method: "POST", body: JSON.stringify(body) },
      { "X-Margvia-Internal": internalToken },
    ),
  /** POST /internal/actions/rollback (WF3 addendum item 2). */
  internalRollback: (internalToken: string, actionId: string, requestedBy: string) =>
    request<ToolCallResult>(
      "/internal/actions/rollback",
      { method: "POST", body: JSON.stringify({ action_id: actionId, requested_by: requestedBy }) },
      { "X-Margvia-Internal": internalToken },
    ),

  // -- Health ------------------------------------------------------------------
  health: () => get<Health>("/healthz"),
};

export type ScenarioPreparationStep =
  | "resetting demo data"
  | "understanding the goal"
  | "saving the goal"
  | "activating the goal"
  | "refreshing the active goal";

export class ScenarioPreparationError extends Error {
  readonly step: ScenarioPreparationStep;

  constructor(step: ScenarioPreparationStep, cause: unknown) {
    const message = cause instanceof Error ? cause.message : String(cause);
    super(message);
    this.name = "ScenarioPreparationError";
    this.step = step;
  }
}

/** Reset the demo, create the scenario goal and activate it as one ordered operation. */
export async function prepareScenario(
  scenario: ScenarioSummary,
  refreshGoal: () => void | Promise<void>,
): Promise<{ run: ScenarioRun; goal: GoalContract }> {
  let step: ScenarioPreparationStep = "resetting demo data";
  try {
    const run = await api.resetScenario(scenario.scenario_id);
    step = "understanding the goal";
    const compiled = await api.compileGoal(scenario.goal_text);
    if (isCompileError(compiled)) {
      throw new Error(`${compiled.error}: ${compiled.explanation}`);
    }
    step = "saving the goal";
    const created = await api.createGoal(compiled as GoalContractDraft);
    step = "activating the goal";
    const goal = await api.activateGoal(created.goal_id);
    step = "refreshing the active goal";
    await refreshGoal();
    return { run, goal };
  } catch (cause) {
    throw new ScenarioPreparationError(step, cause);
  }
}

/**
 * Internal endpoints hosted by the OTHER services (PRD 21 "Internal" spans the
 * whole system). Not reachable from the storefront in normal operation — they
 * require the demo internal token — but typed here so the full PRD 21 surface
 * has one client. PRD 21's `POST /internal/signals/process` was realized as the
 * Pub/Sub-push-compatible `POST /internal/events/push` on the signal worker
 * (build plan WF3 addendum); the push variant is what exists on the wire.
 */
export const internalServices = {
  /** signal_worker: deliver a commerce event push envelope. */
  pushCommerceEvent: (
    envelope: PubSubPushEnvelope,
    internalToken: string,
    baseUrl = "http://localhost:8002",
  ) =>
    requestUrl<Record<string, unknown>>(
      `${baseUrl}/internal/events/push`,
      "/internal/events/push",
      { method: "POST", body: JSON.stringify(envelope) },
      { "X-Margvia-Internal": internalToken },
    ),
  /** agent_runtime: POST /internal/agent-runs (direct trigger). */
  triggerAgentRun: (
    trigger: AgentRunTrigger,
    internalToken: string,
    baseUrl = "http://localhost:8003",
  ) =>
    requestUrl<Record<string, unknown>>(
      `${baseUrl}/internal/agent-runs`,
      "/internal/agent-runs",
      { method: "POST", body: JSON.stringify(trigger) },
      { "X-Margvia-Internal": internalToken },
    ),
  /** agent_runtime: POST /internal/verifications/{verification_id}/run. */
  runVerification: (
    verificationId: string,
    internalToken: string,
    baseUrl = "http://localhost:8003",
  ) =>
    requestUrl<Record<string, unknown>>(
      `${baseUrl}/internal/verifications/${encodeURIComponent(verificationId)}/run`,
      "/internal/verifications/run",
      { method: "POST", body: "{}" },
      { "X-Margvia-Internal": internalToken },
    ),
};

// --------------------------------------------------------------------------
// SWR hooks — 2s polling so live views track agent mutations (PRD 22.5, 23)
// --------------------------------------------------------------------------

/** Poll fast enough that tool mutations land on screen within ~2 seconds. */
export const LIVE_REFRESH_MS = 2000;

const live: SWRConfiguration = {
  refreshInterval: LIVE_REFRESH_MS,
  keepPreviousData: true,
  revalidateOnFocus: true,
  dedupingInterval: 500,
};

const narrativeDetailLive: SWRConfiguration = {
  ...live,
  refreshInterval: 5000,
  dedupingInterval: 1000,
};

export function useStorefront(): SWRResponse<StorefrontView, ApiError> {
  return useSWR<StorefrontView, ApiError>("storefront", () => api.storefront(), live);
}

export function useShopifyActivity(): SWRResponse<ShopifyActivity, ApiError> {
  return useSWR<ShopifyActivity, ApiError>(
    "shopify/activity",
    () => api.shopifyActivity(),
    live,
  );
}

export function useDashboard(): SWRResponse<Dashboard, ApiError> {
  return useSWR<Dashboard, ApiError>("dashboard", () => api.dashboard(), live);
}

export function useTodayPulse(): SWRResponse<TodayPulse, ApiError> {
  return useSWR<TodayPulse, ApiError>("dashboard/today", () => api.todayPulse(), live);
}

export function useOperatingSummary(): SWRResponse<OperatingSummary, ApiError> {
  return useSWR<OperatingSummary, ApiError>(
    "operating-summary",
    () => api.operatingSummary(),
    live,
  );
}

export function useDecisions(): SWRResponse<DecisionList, ApiError> {
  return useSWR<DecisionList, ApiError>("decisions", () => api.listDecisions(), live);
}

/** Live detector-run list (used to surface the daily-review gate outcomes). */
export function useDetectorRuns(): SWRResponse<DetectorRunList, ApiError> {
  return useSWR<DetectorRunList, ApiError>(
    "detector-runs",
    () => api.listDetectorRuns({ limit: 200 }),
    live,
  );
}

export function useDecision(
  decisionId: string | null | undefined,
): SWRResponse<BusinessStory, ApiError> {
  return useSWR<BusinessStory, ApiError>(
    decisionId ? `decisions/${decisionId}` : null,
    () => api.decision(decisionId as string),
    narrativeDetailLive,
  );
}

export function useDailySales(
  query: DailySalesQuery | null,
): SWRResponse<DailySales, ApiError> {
  return useSWR<DailySales, ApiError>(
    query ? ["dashboard/sales", query] : null,
    () => api.dailySales(query as DailySalesQuery),
    live,
  );
}

export function useCurrentGoal(): SWRResponse<GoalContract | null, ApiError> {
  return useSWR<GoalContract | null, ApiError>("goals/current", () => api.currentGoal(), live);
}

export function useGoalCosts(goalId: string | null | undefined): SWRResponse<GoalCosts, ApiError> {
  return useSWR<GoalCosts, ApiError>(
    goalId ? `goals/${goalId}/costs` : null,
    () => api.goalCosts(goalId as string),
    live,
  );
}

/** Poll cadence for the goal summary: nothing in it changes faster than a
 *  scenario step, each GET re-projects every artifact of the goal, and once
 *  the horizon has closed the document is final — stop polling altogether. */
export const GOAL_SUMMARY_REFRESH_MS = 5000;

export function goalSummaryRefreshInterval(latest: GoalSummary | undefined): number {
  return latest && !latest.partial ? 0 : GOAL_SUMMARY_REFRESH_MS;
}

const goalSummaryLive: SWRConfiguration<GoalSummary, ApiError> = {
  ...narrativeDetailLive,
  refreshInterval: goalSummaryRefreshInterval,
};

export function useGoalSummary(
  goalId: string | null | undefined,
): SWRResponse<GoalSummary, ApiError> {
  return useSWR<GoalSummary, ApiError>(
    goalId ? `goals/${goalId}/summary` : null,
    () => api.goalSummary(goalId as string),
    goalSummaryLive,
  );
}

/** The audit behind the budget card; only fetched while the panel is open. */
export function useMarketingLedger(
  goalId: string | null | undefined,
): SWRResponse<MarketingLedger, ApiError> {
  return useSWR<MarketingLedger, ApiError>(
    goalId ? `goals/${goalId}/marketing-ledger` : null,
    () => api.goalMarketingLedger(goalId as string),
    live,
  );
}

/**
 * The goal's morning briefs — the audit trail behind the dashboard slot.
 * One document per business day, so the dashboard's 2s cadence is overkill.
 */
export function useMorningBriefs(
  goalId: string | null | undefined,
): SWRResponse<MorningBriefList, ApiError> {
  return useSWR<MorningBriefList, ApiError>(
    goalId ? `goals/${goalId}/briefs` : null,
    () => api.goalBriefs(goalId as string),
    narrativeDetailLive,
  );
}

export function useIncidents(status?: string): SWRResponse<IncidentList, ApiError> {
  return useSWR<IncidentList, ApiError>(
    ["incidents", status ?? "all"],
    () => api.listIncidents({ status }),
    live,
  );
}

export function useIncident(incidentId: string | null | undefined): SWRResponse<Incident, ApiError> {
  return useSWR<Incident, ApiError>(
    incidentId ? `incidents/${incidentId}` : null,
    () => api.incident(incidentId as string),
    live,
  );
}

export function useIncidentTrace(
  incidentId: string | null | undefined,
): SWRResponse<IncidentTrace, ApiError> {
  return useSWR<IncidentTrace, ApiError>(
    incidentId ? `incidents/${incidentId}/trace` : null,
    () => api.incidentTrace(incidentId as string),
    live,
  );
}

export function useIncidentThread(
  incidentId: string | null | undefined,
): SWRResponse<IncidentThread, ApiError> {
  return useSWR<IncidentThread, ApiError>(
    incidentId ? `incidents/${incidentId}/thread` : null,
    () => api.incidentThread(incidentId as string),
    live,
  );
}

export function useAction(actionId: string | null | undefined): SWRResponse<ActionRecord, ApiError> {
  return useSWR<ActionRecord, ApiError>(
    actionId ? `actions/${actionId}` : null,
    () => api.action(actionId as string),
    live,
  );
}

export function useScenarios(): SWRResponse<ScenarioList, ApiError> {
  // Scenario definitions are static files; no need to poll aggressively.
  return useSWR<ScenarioList, ApiError>("scenarios", () => api.listScenarios(), {
    revalidateOnFocus: true,
  });
}

export function useScenarioRun(runId: string | null | undefined): SWRResponse<ScenarioRun, ApiError> {
  return useSWR<ScenarioRun, ApiError>(
    runId ? `scenarios/runs/${runId}` : null,
    () => api.scenarioRun(runId as string),
    live,
  );
}

export function useScenarioEvents(
  runId: string | null | undefined,
): SWRResponse<ScenarioEventList, ApiError> {
  return useSWR<ScenarioEventList, ApiError>(
    runId ? `scenarios/runs/${runId}/events` : null,
    () => api.scenarioRunEvents(runId as string),
    live,
  );
}

/** Live causal feed for one run — the Lab's operations journal (2s polling). */
export function useCausalFeed(
  runId: string | null | undefined,
): SWRResponse<CausalFeed, ApiError> {
  return useSWR<CausalFeed, ApiError>(
    runId ? `scenarios/runs/${runId}/causal-feed` : null,
    () => api.causalFeed(runId as string),
    live,
  );
}

export function useSandboxPerturbations(): SWRResponse<PerturbationCatalog, ApiError> {
  // Live: target stock counts and campaign spend move while the run plays.
  return useSWR<PerturbationCatalog, ApiError>(
    "sandbox/perturbations",
    () => api.sandboxPerturbations(),
    live,
  );
}

export function useHealth(): SWRResponse<Health, ApiError> {
  return useSWR<Health, ApiError>("healthz", () => api.health(), live);
}
