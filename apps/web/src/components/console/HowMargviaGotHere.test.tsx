import assert from "node:assert/strict";

import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, test } from "vitest";

import type { BusinessActionNarrative, BusinessStory } from "@/lib/types";

import HowMargviaGotHere from "./HowMargviaGotHere";

afterEach(cleanup);

function action(overrides: Partial<BusinessActionNarrative> = {}): BusinessActionNarrative {
  return {
    status: "SUCCESS",
    what_changed: "Lowered the price of Hair Oil by 8%",
    started_at: "2026-08-22T10:15:00+00:00",
    storefront_url: null,
    merchant_follow_up: null,
    ...overrides,
  };
}

function story(overrides: Partial<BusinessStory> = {}): BusinessStory {
  return {
    story_id: "inc_1",
    decision_id: "inc_1",
    kind: "incident",
    day_index: null,
    headline: "Hair Oil may sell out before the goal ends",
    status: "Measuring results",
    category: "inventory",
    opened_at: "2026-08-22T10:00:00+00:00",
    goal_relevance: {
      relationship: "direct",
      objective_or_constraint: "revenue",
      explanation: "",
      estimated_goal_impact: null,
      impact_calculation: {},
      action_authorized: true,
    },
    what_happened: "Hair Oil is selling faster than forecast.",
    business_impact: "Protects the week's revenue from a stockout.",
    decision: {} as BusinessStory["decision"],
    actions: [action()],
    outcome: null,
    next_check: null,
    supporting_metrics: [],
    ...overrides,
  };
}

describe("HowMargviaGotHere", () => {
  test("an executed action becomes a row with change, why and result, linking to the decision", () => {
    render(<HowMargviaGotHere decisions={[story()]} suppressedCount={null} />);
    assert.ok(screen.getByRole("heading", { name: "How Margvia got here" }));
    const row = screen.getByRole("row", { name: /Lowered the price of Hair Oil/ });
    assert.ok(within(row).getByText("Sat 22 Aug · 10:15 UTC"));
    assert.ok(within(row).getByText("Protects the week's revenue from a stockout."));
    assert.ok(within(row).getByText("Measuring results"));
    const link = within(row).getByRole("link", { name: "Lowered the price of Hair Oil by 8%" });
    assert.equal(link.getAttribute("href"), "/console/decisions/inc_1");
    const all = screen.getByRole("link", { name: "All decisions" });
    assert.equal(all.getAttribute("href"), "/console/decisions");
  });

  test("a merchant follow-up reads as the owner's call", () => {
    render(
      <HowMargviaGotHere
        decisions={[
          story({
            actions: [
              action({
                what_changed: "Requested 120 units of Hair Oil",
                merchant_follow_up: {
                  kind: "restock_confirmation",
                  sku: "SKU-A",
                  product_name: "Hair Oil",
                  units: 120,
                  lead_time_days: 3,
                  eta: null,
                },
              }),
            ],
          }),
        ]}
        suppressedCount={null}
      />,
    );
    const row = screen.getByRole("row", { name: /Requested 120 units/ });
    assert.ok(within(row).getByText("Your call"));
    assert.ok(within(row).getByText("place the order"));
    assert.equal(within(row).queryByText("Measuring results"), null);
  });

  test("a strategic decision without actions gets one row; an in-flight incident without actions does not", () => {
    render(
      <HowMargviaGotHere
        decisions={[
          story({
            decision_id: "run_review_3",
            kind: "daily_review",
            headline: "Day 3 review: on track, nothing to change",
            status: "Reviewed — no action worth taking",
            business_impact: "",
            what_happened: "Revenue is ahead of the baseline.",
            actions: [],
            outcome: "The store stays on its current course.",
          }),
          story({
            decision_id: "inc_open",
            headline: "Checkout friction is rising",
            status: "Evaluating options",
            actions: [],
          }),
        ]}
        suppressedCount={null}
      />,
    );
    const rows = screen.getAllByRole("row").slice(1); // drop the header row
    assert.equal(rows.length, 1);
    assert.ok(within(rows[0]).getByText("Day 3 review: on track, nothing to change"));
    assert.ok(within(rows[0]).getByText("Revenue is ahead of the baseline."));
    assert.ok(within(rows[0]).getByText("Reviewed — no action worth taking"));
    assert.ok(within(rows[0]).getByText("The store stays on its current course."));
    assert.equal(screen.queryByText("Checkout friction is rising"), null);
  });

  test("failed and unexecuted actions never count as changes", () => {
    render(
      <HowMargviaGotHere
        decisions={[
          story({
            status: "Attempt failed — needs you",
            actions: [action({ status: "FAILED", what_changed: "not applied" })],
          }),
        ]}
        suppressedCount={null}
      />,
    );
    // The decision itself is settled (needs review), so it still gets its headline row.
    assert.equal(screen.queryByText("not applied"), null);
    assert.ok(screen.getByText("Hair Oil may sell out before the goal ends"));
  });

  test("rows are newest first, limited, with an earlier-changes footer", () => {
    const decisions = [1, 2, 3].map((n) =>
      story({
        decision_id: `inc_${n}`,
        actions: [
          action({
            what_changed: `Change ${n}`,
            started_at: `2026-08-2${n}T10:00:00+00:00`,
          }),
        ],
      }),
    );
    render(<HowMargviaGotHere decisions={decisions} suppressedCount={0} limit={2} />);
    const rows = screen.getAllByRole("row").slice(1);
    assert.equal(rows.length, 2);
    assert.ok(within(rows[0]).getByText("Change 3"));
    assert.ok(within(rows[1]).getByText("Change 2"));
    assert.ok(screen.getByText(/1 earlier change/));
    assert.equal(screen.queryByText(/left alone/), null);
  });

  test("the suppressed footer counts the store changes Margvia evaluated and left alone", () => {
    render(<HowMargviaGotHere decisions={[story()]} suppressedCount={14} />);
    assert.ok(screen.getByText("14 other store changes were evaluated and left alone."));
  });

  test("empty state when nothing has changed", () => {
    render(<HowMargviaGotHere decisions={[]} suppressedCount={null} />);
    assert.ok(screen.getByText("Margvia has not changed anything yet."));
    assert.equal(screen.queryByRole("table"), null);
  });
});
