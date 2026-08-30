import assert from "node:assert/strict";

import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, test, vi } from "vitest";

import ConsoleDashboard from "../console/ConsoleDashboard";
import DecisionsWorkspace from "../console/DecisionsWorkspace";
import GoalWorkbench from "../console/GoalWorkbench";
import { ErrorState } from "../console/primitives";
import LabHome from "../lab/LabHome";
import { goalSummary, inventoryStory, operatingSummary } from "@/test/narrative-fixtures";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("../console/TickerValue", () => ({
  default: ({ value, format }: { value: number | null; format: (value: number) => string }) => (
    <span>{value === null ? "—" : format(value)}</span>
  ),
}));

vi.mock("@/lib/api", () => ({
  ApiError: class ApiError extends Error {},
  ScenarioPreparationError: class ScenarioPreparationError extends Error {},
  api: {
    compileGoal: vi.fn(),
    createGoal: vi.fn(),
    activateGoal: vi.fn(),
    pauseGoal: vi.fn(),
    resumeGoal: vi.fn(),
    cancelGoal: vi.fn(),
    submitIncidentMessage: vi.fn(),
    confirmGoalAmendment: vi.fn(),
    declineGoalAmendment: vi.fn(),
  },
  prepareScenario: vi.fn(),
  useDashboard: () => ({
    data: {
      store_id: "demo_store",
      as_of: "2026-08-22T12:00:00Z",
      state_version: 42,
      revenue_realized: 24404,
      baseline_forecast: 28000,
      current_forecast: 29100,
      revenue_lift: 1100,
      gross_margin_current: 0.42,
      gross_margin_projected: 0.43,
      marketing_spend: 120,
      remaining_budget: 180,
      stockout_risk: { at_risk_count: 1, skus: [] },
      autonomy: { mode: "autonomous_within_policy", goal_status: "active" },
      next_daily_review: "2026-08-23T00:00:00Z",
      active_incidents: [],
      active_incident_count: 1,
      goal: {
        goal_id: "goal_1",
        source_text: "Increase revenue while protecting margin and availability.",
        status: "active",
        horizon: { start_at: "2026-08-22T00:00:00Z", end_at: "2026-08-29T00:00:00Z" },
      },
      model_call_count: 4,
      estimated_model_cost_usd: "0.0042",
      lab: null,
    },
    error: undefined,
  }),
  useOperatingSummary: () => ({ data: operatingSummary, error: undefined }),
  useDailySales: () => ({
    data: {
      currency: "USD",
      start_date: "2026-08-16",
      end_date: "2026-08-22",
      categories: [],
      days: [],
    },
    error: undefined,
  }),
  useCurrentGoal: () => ({
    data: null,
    error: undefined,
    isLoading: false,
    mutate: vi.fn(),
  }),
  useGoalCosts: () => ({ data: null }),
  useDecisions: () => ({
    data: { decisions: [inventoryStory], count: 1 },
    error: undefined,
  }),
  useDetectorRuns: () => ({
    data: { detector_runs: [], count: 0 },
    error: undefined,
  }),
  useDecision: () => ({
    data: inventoryStory,
    error: undefined,
  }),
  useIncident: () => ({
    data: { incident_id: inventoryStory.decision_id, goal_version: 1, _version: 1 },
  }),
  useIncidentThread: () => ({
    data: {
      incident_id: inventoryStory.decision_id,
      requests: [],
      instructions: [],
      amendments: [],
      goal_revisions: [],
      turns: [],
      goal_comparisons: [],
      can_submit: true,
      active_instruction_id: null,
    },
    error: undefined,
    mutate: vi.fn(),
  }),
  useShopifyActivity: () => ({
    data: { enabled: false, shop_domain: null, items: [], count: 0 },
    error: undefined,
    mutate: vi.fn(),
  }),
  useScenarios: () => ({
    data: {
      count: 1,
      scenarios: [
        {
          scenario_id: "inventory_risk",
          title: "Unexpected inventory reduction",
          description: "A technical stock scenario (PRD 14.1).",
          goal_text: "Increase revenue while protecting margin and availability.",
          time_scale: 4000,
          timeline_entries: 10,
          expected: { signal_type: "inventory_plan_at_risk" },
        },
      ],
    },
    error: undefined,
  }),
  useScenarioRun: () => ({ data: null, error: undefined }),
  useGoalSummary: () => ({ data: goalSummary, error: undefined }),
  useStorefront: () => ({ data: { products: [] }, error: undefined }),
  useTodayPulse: () => ({ data: undefined, error: undefined }),
}));

vi.mock("@/lib/lab", () => ({
  businessErrorMessage: (error: unknown) => String(error),
  errorMessage: (error: unknown) => String(error),
  rememberRunId: vi.fn(),
  runStatusTone: () => "neutral",
  useRememberedRunId: () => null,
  useScenarioControls: () => ({
    pending: null,
    error: null,
    clearError: vi.fn(),
    invoke: vi.fn(),
  }),
}));

afterEach(cleanup);

function visibleText(container: HTMLElement): string {
  const texts: string[] = [];
  const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
  let node = walker.nextNode();
  while (node) {
    const element = node.parentElement;
    const closedDetails = element?.closest("details:not([open])");
    if (!closedDetails && node.textContent?.trim()) texts.push(node.textContent.trim());
    node = walker.nextNode();
  }
  return texts.join(" ");
}

const FORBIDDEN = [
  /DetectorRun/i,
  /signal_type/i,
  /workflow_run/i,
  /update_product_price/i,
  /inventory_plan_at_risk/i,
  /PRD \d/i,
  /\b(?:inc|sig|det|run|act)_[a-z0-9_]+\b/i,
];

test("default merchant views contain business language only", () => {
  for (const view of [
    <ConsoleDashboard key="overview" />,
    <GoalWorkbench key="goal" />,
    <DecisionsWorkspace key="decisions" />,
    <LabHome key="lab" />,
  ]) {
    const { container, unmount } = render(view);
    const text = visibleText(container);
    for (const forbidden of FORBIDDEN) {
      assert.doesNotMatch(text, forbidden);
    }
    unmount();
  }
});

test("technical vocabulary appears only after the disclosure opens", async () => {
  const user = userEvent.setup();
  const { container } = render(<DecisionsWorkspace />);

  assert.doesNotMatch(visibleText(container), /inventory_plan_at_risk/i);
  await user.click(screen.getByText("Technical details"));
  assert.match(visibleText(container), /inventory_plan_at_risk/i);
});

test("technical API failures stay behind a disclosure", async () => {
  const user = userEvent.setup();
  const { container } = render(
    <ErrorState
      error={
        {
          status: 503,
          detail: "detector_worker failed for run_123",
        } as never
      }
    />,
  );

  assert.doesNotMatch(visibleText(container), /HTTP 503|detector_worker|run_123/i);
  await user.click(screen.getByText("Technical details"));
  assert.match(visibleText(container), /HTTP 503|detector_worker|run_123/i);
});
