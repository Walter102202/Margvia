import assert from "node:assert/strict";

import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, test, vi } from "vitest";

import type { ScenarioSummary } from "@/lib/types";
import ScenarioCard from "./ScenarioCard";

const mocks = vi.hoisted(() => ({
  order: [] as string[],
  resetScenario: vi.fn(),
  compileGoal: vi.fn(),
  createGoal: vi.fn(),
  activateGoal: vi.fn(),
  invoke: vi.fn(),
  push: vi.fn(),
  /** Every run id the card asked the server about, in order. */
  trackedRunIds: [] as (string | null | undefined)[],
}));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: mocks.push }) }));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  Object.assign(actual.api, {
    resetScenario: mocks.resetScenario,
    compileGoal: mocks.compileGoal,
    createGoal: mocks.createGoal,
    activateGoal: mocks.activateGoal,
  });
  return {
    ...actual,
    useScenarioRun: (runId: string | null | undefined) => {
      mocks.trackedRunIds.push(runId);
      return { data: null, error: undefined };
    },
  };
});

vi.mock("@/lib/lab", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/lab")>();
  return {
    ...actual,
    useRememberedRunId: () => null,
    useScenarioControls: () => ({
      pending: null,
      error: null,
      clearError: vi.fn(),
      invoke: mocks.invoke,
    }),
  };
});

const scenario: ScenarioSummary = {
  scenario_id: "inventory_risk",
  title: "Unexpected inventory reduction",
  description: "Technical scenario description (PRD 14.1).",
  goal_text:
    "Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts.",
  time_scale: 120,
  timeline_entries: 9,
  expected: { signal_type: "inventory_plan_at_risk" },
};

const resetRun = {
  scenario_run_id: "scenario_run_1",
  scenario_id: "inventory_risk",
  store_id: "demo_store",
  status: "ready" as const,
  current_index: 0,
  total_entries: 9,
  injected_events: [],
  notes: [],
  errors: [],
  virtual_day: 0,
  virtual_start: "2026-08-22T00:00:00Z",
  started_at: null,
  completed_at: null,
  time_scale: 120,
  seed_counts: {},
};

const draftGoal = {
  goal_id: "goal_1",
  store_id: "demo_store",
  source_text: scenario.goal_text,
  objective: {
    metric: "net_revenue",
    direction: "maximize",
    target_value: null,
    comparison_baseline: "forecast_no_action",
  },
  horizon: {
    start_at: "2026-08-22T00:00:00Z",
    end_at: "2026-08-29T00:00:00Z",
    timezone: "UTC",
  },
  hard_constraints: { minimum_gross_margin_pct: 0.3, maximum_marketing_spend: 300 },
  risk_constraints: {
    maximum_price_change_pct_per_action: 0.08,
    maximum_discount_pct: 0.12,
    maximum_stockout_probability_after_action: 0.3,
    maximum_expected_downside: 200,
    minimum_plan_confidence: 0.6,
  },
  allowed_actions: ["update_product_price" as const],
  autonomy_mode: "autonomous_within_policy",
  status: "draft" as const,
  version: 1,
};

beforeEach(() => {
  mocks.order.length = 0;
  mocks.resetScenario.mockReset().mockImplementation(async () => {
    mocks.order.push("resetScenario");
    return resetRun;
  });
  mocks.compileGoal.mockReset().mockImplementation(async () => {
    mocks.order.push("compileGoal");
    return draftGoal;
  });
  mocks.createGoal.mockReset().mockImplementation(async () => {
    mocks.order.push("createGoal");
    return draftGoal;
  });
  mocks.activateGoal.mockReset().mockImplementation(async () => {
    mocks.order.push("activateGoal");
    return { ...draftGoal, status: "active" };
  });
  mocks.invoke.mockReset();
  mocks.push.mockReset();
});

afterEach(cleanup);

test("prepares reset data and the goal in one ordered business flow", async () => {
  const user = userEvent.setup();
  const refreshGoal = vi.fn(() => {
    mocks.order.push("refreshGoal");
  });
  render(<ScenarioCard scenario={scenario} goal={null} refreshGoal={refreshGoal} />);

  assert.ok(screen.getByRole("heading", { name: "Situation" }));
  assert.ok(screen.getByRole("heading", { name: "Why it matters" }));
  assert.ok(screen.getByRole("heading", { name: "What to watch" }));
  assert.ok(screen.getByRole("heading", { name: "Success looks like" }));
  assert.equal(screen.getByRole("button", { name: "Run automatically" }).hasAttribute("disabled"), true);

  await user.click(screen.getByRole("button", { name: "Prepare scenario" }));

  await waitFor(() =>
    assert.deepEqual(mocks.order, [
      "resetScenario",
      "compileGoal",
      "createGoal",
      "activateGoal",
      "refreshGoal",
    ]),
  );
  assert.equal(screen.getByRole("button", { name: "Run automatically" }).hasAttribute("disabled"), false);
});

test("names the failed preparation step and keeps playback disabled", async () => {
  const user = userEvent.setup();
  mocks.compileGoal.mockReset().mockImplementation(async () => {
    mocks.order.push("compileGoal");
    throw new Error("goal could not be understood");
  });
  render(<ScenarioCard scenario={scenario} goal={null} refreshGoal={vi.fn()} />);

  await user.click(screen.getByRole("button", { name: "Prepare scenario" }));

  assert.ok(
    await screen.findByText(/Preparation failed while understanding the goal/i),
  );
  assert.equal(screen.getByRole("button", { name: "Run automatically" }).hasAttribute("disabled"), true);
});

test("follows the run the server has going, not only the one this browser started", () => {
  // The Lab used to read the run id from localStorage alone, so a week started
  // from the API — or from any other browser or machine — left the card
  // offering "Prepare scenario" while that week was mid-flight.
  mocks.trackedRunIds.length = 0;

  render(
    <ScenarioCard
      scenario={scenario}
      goal={null}
      refreshGoal={vi.fn()}
      liveRunId="scn_live"
    />,
  );

  assert.ok(mocks.trackedRunIds.includes("scn_live"));
});

test("falls back to this browser's remembered run when the server has none", () => {
  // Nothing is live here (liveRunId omitted, and useRememberedRunId is mocked
  // to null): the card must ask for nothing rather than invent an id.
  mocks.trackedRunIds.length = 0;

  render(<ScenarioCard scenario={scenario} goal={null} refreshGoal={vi.fn()} />);

  assert.deepEqual([...new Set(mocks.trackedRunIds)], [null]);
});

test("does not offer simulated scenario mutations while Shopify is authoritative", () => {
  render(
    <ScenarioCard
      scenario={scenario}
      goal={null}
      refreshGoal={vi.fn()}
      commerceAuthority="shopify"
    />,
  );

  assert.ok(screen.getByText(/scenario playback is temporarily unavailable/i));
  assert.equal(screen.queryByRole("button", { name: "Prepare scenario" }), null);
  assert.equal(screen.queryByRole("button", { name: "Run automatically" }), null);
  assert.equal(screen.queryByRole("button", { name: "Reset demo data" }), null);
});

test.each(["checking", "unavailable"] as const)(
  "keeps mutation controls closed while commerce authority is %s",
  (commerceAuthority) => {
    render(
      <ScenarioCard
        scenario={scenario}
        goal={null}
        refreshGoal={vi.fn()}
        commerceAuthority={commerceAuthority}
      />,
    );

    assert.equal(screen.queryByRole("button", { name: "Prepare scenario" }), null);
    assert.equal(screen.queryByRole("button", { name: "Reset demo data" }), null);
  },
);
