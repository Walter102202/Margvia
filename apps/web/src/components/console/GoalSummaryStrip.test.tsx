import assert from "node:assert/strict";

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, test } from "vitest";

import { GOAL_SUMMARY_REFRESH_MS, goalSummaryRefreshInterval } from "@/lib/api";
import { goalSummaryHeadline } from "@/lib/console";
import type { GoalSummary } from "@/lib/types";
import { goalSummary } from "@/test/narrative-fixtures";

import GoalSummaryStrip from "./GoalSummaryStrip";

afterEach(cleanup);

function summary(overrides: Partial<GoalSummary> = {}): GoalSummary {
  return structuredClone({ ...goalSummary, ...overrides });
}

describe("goalSummaryRefreshInterval", () => {
  test("polls while the horizon is open and stops once it has closed", () => {
    assert.equal(goalSummaryRefreshInterval(undefined), GOAL_SUMMARY_REFRESH_MS);
    assert.equal(goalSummaryRefreshInterval(summary({ partial: true })), GOAL_SUMMARY_REFRESH_MS);
    assert.equal(goalSummaryRefreshInterval(summary({ partial: false })), 0);
  });
});

describe("goalSummaryHeadline", () => {
  test("projects the fixed closing headline from the persisted counters", () => {
    assert.equal(
      goalSummaryHeadline(summary()),
      "7 days · 5 decisions · 0 approvals required · 34.2% gross margin · $0.0123 model cost",
    );
  });

  test("says partial (day k of n) while the horizon is open", () => {
    assert.equal(
      goalSummaryHeadline(
        summary({
          partial: true,
          day_index: 4,
          counts: { ...summary().counts, incidents: { total: 3, replans: 0, by_status: {} } },
        }),
      ),
      "Partial (day 4 of 7) · 3 decisions · 0 approvals required · 34.2% gross margin · $0.0123 model cost",
    );
  });

  test("never invents a number: missing margin or cost read as a dash", () => {
    const missing = summary();
    missing.financials.gross_margin_pct = null;
    missing.model_usage.cost.total.estimated_cost_usd = null;
    assert.equal(
      goalSummaryHeadline(missing),
      "7 days · 5 decisions · 0 approvals required · — gross margin · — model cost",
    );
  });
});

describe("GoalSummaryStrip", () => {
  test("renders the full-horizon headline and the line of numbers", () => {
    render(<GoalSummaryStrip summary={summary()} />);
    assert.ok(screen.getByRole("heading", { name: /7 days · 5 decisions · 0 approvals required/ }));
    assert.ok(screen.getByText("Goal summary"));
    assert.ok(screen.getByText("1,240"), "events observed");
    assert.ok(screen.getByText("6"), "plans executed");
    assert.ok(
      screen.getByText("5 maintained · 1 revised · 1 rolled back"),
      "plans maintained / revised / rolled back (PRD 9.6)",
    );
    assert.ok(screen.getByText("+9.6%"), "revenue vs baseline");
    assert.ok(screen.getByText("$210.00 / $300.00"), "marketing spend against the budget");
    // The raw pair is the value; the per-1,000 normalisation is the detail, so a
    // 338-event week is never read as a 1,000-event benchmark.
    assert.ok(screen.getByText("9 runs / 1,240 events"), "LLM runs vs raw events");
    assert.ok(screen.getByText("7.26 per 1,000 events · 27 model calls"));
    // Approvals (structural 0) and review requests (a real count) are distinct tiles.
    assert.ok(screen.getByText("Approvals required"));
    assert.ok(screen.getByText("Review requests opened"));
    assert.equal(screen.queryByText(/hours saved/i), null);
  });

  test("marks a partial summary and shows the review requests it has opened", () => {
    render(
      <GoalSummaryStrip
        summary={summary({
          partial: true,
          day_index: 4,
          autonomy: {
            approvals_required: 0,
            review_requests_opened: { total: 2, by_status: { OPEN: 1, ANSWERED: 1 } },
            human_interventions: {
              total: 1,
              manual_actions: 1,
              incident_records: 0,
              merchant_instructions: { total: 0, by_status: {} },
              goal_amendments_confirmed: 0,
            },
            actions_by_actor: { agent: 3, merchant: 1 },
          },
        })}
      />,
    );
    assert.ok(screen.getByRole("heading", { name: /^Partial \(day 4 of 7\)/ }));
    assert.ok(screen.getByText("In progress"));
    const reviewTile = screen.getByText("Review requests opened").closest("div");
    assert.ok(reviewTile);
    assert.ok(reviewTile.textContent?.includes("2"));
    assert.ok(screen.getByText("1 human intervention"));
  });

  test("a merchant message with no executing action is still a human intervention", () => {
    render(
      <GoalSummaryStrip
        summary={summary({
          autonomy: {
            approvals_required: 0,
            review_requests_opened: { total: 1, by_status: { ANSWERED: 1 } },
            human_interventions: {
              total: 2,
              manual_actions: 0,
              incident_records: 0,
              merchant_instructions: { total: 1, by_status: { UNSUPPORTED: 1 } },
              goal_amendments_confirmed: 1,
            },
            actions_by_actor: { agent: 6 },
          },
        })}
      />,
    );
    assert.equal(screen.queryByText("no human intervention"), null);
    assert.ok(screen.getByText("2 human interventions"));
  });

  test("renders nothing without a summary", () => {
    const { container } = render(<GoalSummaryStrip summary={null} />);
    assert.equal(container.innerHTML, "");
  });
});
