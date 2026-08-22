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
}));

vi.mock("@/lib/api", () => ({
  ApiError: class ApiError extends Error {},
  api: apiMocks,
  useCurrentGoal: () => ({
    data: null,
    error: undefined,
    isLoading: false,
    mutate: vi.fn(),
  }),
  useGoalCosts: () => ({ data: null }),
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
});

test("guides a short request while keeping its provisional contract visible", async () => {
  const user = userEvent.setup();
  render(<GoalWorkbench />);

  await user.type(screen.getByLabelText("Your goal"), "I want to sell more");
  await user.click(screen.getByRole("button", { name: "Start conversation" }));

  assert.ok(await screen.findByText("Got it. How long should we work toward this goal?"));
  assert.ok(screen.getByRole("heading", { name: "Contract in progress" }));
  assert.equal((screen.getByLabelText("Metric") as HTMLInputElement).value, "net_revenue");
  assert.equal(screen.queryByRole("button", { name: "Save draft goal" }), null);
  await user.clear(screen.getByLabelText("Minimum gross margin (fraction)"));
  await user.type(screen.getByLabelText("Minimum gross margin (fraction)"), "0.4");

  await user.click(screen.getByRole("button", { name: "7 days · recommended" }));

  assert.ok(await screen.findByText("Good. Should we keep the recommended operating limits?"));
  assert.equal(screen.queryByRole("button", { name: "Save draft goal" }), null);
  await user.click(screen.getByRole("button", { name: "Use recommended limits" }));

  assert.ok(await screen.findByText("Your goal is ready for review before activation."));
  assert.ok(screen.getByRole("heading", { name: "Contract ready for review" }));
  assert.ok(screen.getByRole("button", { name: "Save draft goal" }));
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
