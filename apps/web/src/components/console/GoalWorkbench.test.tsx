import assert from "node:assert/strict";

import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, test, vi } from "vitest";

import GoalWorkbench from "./GoalWorkbench";

const apiMocks = vi.hoisted(() => ({
  compileGoal: vi.fn(),
  createGoal: vi.fn(),
  activateGoal: vi.fn(),
  pauseGoal: vi.fn(),
  resumeGoal: vi.fn(),
  cancelGoal: vi.fn(),
  currentGoal: null as Record<string, unknown> | null,
  goalCosts: null as Record<string, unknown> | null,
  goalSummary: null as Record<string, unknown> | null,
  morningBriefs: [] as Array<Record<string, unknown>>,
}));

vi.mock("@/lib/api", () => ({
  ApiError: class ApiError extends Error {},
  api: apiMocks,
  useCurrentGoal: () => ({
    data: apiMocks.currentGoal,
    error: undefined,
    isLoading: false,
    mutate: vi.fn(),
  }),
  useGoalCosts: () => ({ data: apiMocks.goalCosts }),
  useGoalSummary: () => ({ data: apiMocks.goalSummary }),
  useMorningBriefs: () => ({
    data: { briefs: apiMocks.morningBriefs, count: apiMocks.morningBriefs.length },
    error: undefined,
    isLoading: false,
  }),
}));

const provisionalDraft = {
  goal_id: "goal_preview",
  store_id: "demo_store",
  source_text: "I want to sell more",
  objective: {
    metric: "net_revenue",
    direction: "maximize",
    target_value: null,
    comparison_baseline: "forecast_no_action",
  },
  horizon: {
    start_at: "2026-08-22T12:00:00+00:00",
    end_at: "2026-08-29T12:00:00+00:00",
    timezone: "UTC",
  },
  hard_constraints: {
    minimum_gross_margin_pct: 0.25,
    maximum_marketing_spend: 300,
  },
  risk_constraints: {
    maximum_price_change_pct_per_action: 0.08,
    maximum_discount_pct: 0.125,
    maximum_stockout_probability_after_action: 0.2,
    maximum_expected_downside: 200,
    minimum_plan_confidence: 0.6,
  },
  allowed_actions: ["update_product_price", "create_campaign"],
  autonomy_mode: "autonomous_within_policy",
  status: "draft",
  version: 1,
};

const editedDraft = {
  ...provisionalDraft,
  hard_constraints: {
    ...provisionalDraft.hard_constraints,
    minimum_gross_margin_pct: 0.4,
  },
};

beforeEach(() => {
  apiMocks.currentGoal = null;
  apiMocks.goalCosts = null;
  apiMocks.createGoal.mockResolvedValue({ ...editedDraft, goal_id: "goal_saved" });
  apiMocks.compileGoal
    .mockResolvedValueOnce({
      status: "clarifying",
      assistant_message: "Got it. How long should we work toward this goal?",
      confirmed_fields: ["objective"],
      question: {
        field: "horizon",
        prompt: "Which horizon do you prefer?",
        options: [{ label: "7 days · recommended", value: "7 days", recommended: true }],
      },
      draft: provisionalDraft,
    })
    .mockResolvedValueOnce({
      status: "clarifying",
      assistant_message: "Good. Should we keep the recommended operating limits?",
      confirmed_fields: ["objective", "horizon"],
      question: {
        field: "guardrails",
        prompt: "Which safeguards should we use?",
        options: [
          {
            label: "Use recommended limits",
            value: "Use the recommended guardrails",
            recommended: true,
          },
        ],
      },
      draft: editedDraft,
    })
    .mockResolvedValueOnce({
      status: "ready",
      assistant_message: "Your goal is ready for review before activation.",
      confirmed_fields: ["objective", "horizon", "guardrails"],
      question: null,
      draft: editedDraft,
    });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  apiMocks.morningBriefs = [];
});

test("guides a short request while keeping its provisional contract visible", async () => {
  const user = userEvent.setup();
  render(<GoalWorkbench />);

  assert.ok(screen.getByRole("heading", { name: "Describe the outcome you want" }));
  await user.type(
    screen.getByLabelText("Describe the outcome you want"),
    "I want to sell more",
  );
  await user.click(screen.getByRole("button", { name: "Continue" }));

  assert.ok(await screen.findByText("Got it. How long should we work toward this goal?"));
  assert.ok(screen.getByRole("heading", { name: "Review goal" }));
  assert.ok(screen.getByRole("heading", { name: "What Margvia understood" }));
  assert.ok(screen.getByRole("heading", { name: "Boundaries Margvia must respect" }));
  assert.ok(screen.getByRole("heading", { name: "What Margvia may change" }));
  assert.ok(screen.getByText(/Increase net revenue/i));
  assert.equal((screen.getByLabelText("Metric") as HTMLInputElement).value, "net_revenue");
  const technicalDetails = screen.getByText("Technical details").closest("details");
  assert.ok(technicalDetails);
  assert.equal(technicalDetails.open, false);
  assert.equal(screen.getByText("update_product_price").closest("details"), technicalDetails);
  assert.equal(screen.queryByRole("button", { name: "Save goal for activation" }), null);
  await user.clear(screen.getByLabelText("Minimum gross margin (fraction)"));
  await user.type(screen.getByLabelText("Minimum gross margin (fraction)"), "0.4");

  await user.click(screen.getByRole("button", { name: "7 days · recommended" }));

  assert.ok(await screen.findByText("Good. Should we keep the recommended operating limits?"));
  assert.equal(screen.queryByRole("button", { name: "Save goal for activation" }), null);
  await user.click(screen.getByRole("button", { name: "Use recommended limits" }));

  assert.ok(await screen.findByText("Your goal is ready for review before activation."));
  assert.ok(screen.getByRole("heading", { name: "Review goal" }));
  assert.ok(screen.getByRole("button", { name: "Save goal for activation" }));
  await user.click(screen.getByRole("button", { name: "Save goal for activation" }));
  assert.ok(await screen.findByRole("button", { name: "Activate Margvia" }));
  await waitFor(() => assert.equal(apiMocks.compileGoal.mock.calls.length, 3));
  assert.equal(apiMocks.compileGoal.mock.calls[1][0].guided, true);
  assert.equal(apiMocks.compileGoal.mock.calls[1][0].draft.objective.metric, "net_revenue");
  assert.ok(
    apiMocks.compileGoal.mock.calls[1][0].edited_fields.includes(
      "hard_constraints.minimum_gross_margin_pct",
    ),
  );
  assert.equal(
    (screen.getByLabelText("Minimum gross margin (fraction)") as HTMLInputElement).value,
    "0.4",
  );
});

test("uses merchant language before exposing technical goal fields", () => {
  render(<GoalWorkbench />);

  assert.ok(screen.getByText(/Tell Margvia what success looks like/i));
  assert.equal(screen.queryByText(/Compile objective/i), null);
  assert.equal(screen.queryByText(/Parsed contract/i), null);
  assert.equal(screen.queryByText(/Model spend for this goal \(PRD 24\.7\)/i), null);
});

test("keeps goal setup failure codes and internal URLs collapsed", async () => {
  apiMocks.compileGoal.mockReset().mockResolvedValue({
    error: "AGENT_RUNTIME_UNAVAILABLE",
    explanation: "Could not reach http://localhost:8003/internal/compile",
  });
  const user = userEvent.setup();
  render(<GoalWorkbench />);

  await user.type(
    screen.getByLabelText("Describe the outcome you want"),
    "Increase revenue safely",
  );
  await user.click(screen.getByRole("button", { name: "Continue" }));

  assert.ok(
    await screen.findByText(
      "Margvia could not complete this goal setup step. Try again or open Technical details.",
    ),
  );
  const rawError = screen.getByText(/AGENT_RUNTIME_UNAVAILABLE/);
  const details = rawError.closest("details");
  assert.ok(details);
  assert.equal(details.open, false);
});

test("presents an active goal as an outcome with technical evidence collapsed", () => {
  apiMocks.currentGoal = { ...editedDraft, goal_id: "goal_active", status: "active" };
  apiMocks.goalCosts = {
    total: {
      model_call_count: 4,
      agent_run_count: 2,
      tokens: { total_tokens: 1200 },
      estimated_cost_usd: "0.0042",
    },
  };

  render(<GoalWorkbench />);

  assert.ok(screen.getByRole("heading", { name: "What Margvia is working toward" }));
  assert.ok(screen.getByRole("heading", { name: "What Margvia understood" }));
  assert.ok(screen.getByText("Keep gross margin at or above 40.0%."));
  assert.ok(screen.getByText("Adjust product prices"));
  assert.equal(screen.queryByText("Model spend for this goal (PRD 24.7)"), null);

  const rawTool = screen.getByText(/update_product_price/);
  const details = rawTool.closest("details");
  assert.ok(details);
  assert.equal(details.open, false);
  assert.equal(screen.getByText("Model usage").closest("details"), details);
});


test("lists every morning brief of the goal as the daily-review audit trail", () => {
  apiMocks.currentGoal = { ...editedDraft, goal_id: "goal_active", status: "active" };
  apiMocks.morningBriefs = [
    {
      brief_id: "brief_day2",
      business_date: "2026-08-23",
      day_index: 2,
      generated_business_at: "2026-08-23T05:14:00+00:00",
      workflow_run_id: "run_day2000000",
      headline: "Day 2: revenue is behind pace.",
      paragraphs: ["Yesterday was slow.", "Margvia discounted the serum."],
      status: "SUCCESS",
    },
    {
      brief_id: "brief_day1",
      business_date: "2026-08-22",
      day_index: 1,
      generated_business_at: "2026-08-22T05:14:00+00:00",
      workflow_run_id: "run_day1000000",
      headline: "Day 1: revenue is on pace.",
      paragraphs: ["A quiet start.", "Nothing needed changing."],
      status: "SUCCESS",
    },
  ];

  render(<GoalWorkbench />);

  assert.ok(screen.getByRole("heading", { name: "Morning briefs" }));
  assert.ok(screen.getByText("Day 2: revenue is behind pace."));
  assert.ok(screen.getByText("Day 1: revenue is on pace."));
  assert.ok(screen.getByText("Margvia discounted the serum."));
});

test("says so plainly when the goal has no morning brief yet", () => {
  apiMocks.currentGoal = { ...editedDraft, goal_id: "goal_active", status: "active" };

  render(<GoalWorkbench />);

  assert.ok(
    screen.getByText(
      "No morning brief yet — Margvia writes one at the end of each daily review.",
    ),
  );
});
