import assert from "node:assert/strict";

import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, test, vi } from "vitest";

import GoalContractHero from "./GoalContractHero";
import type { GoalContractHeroProps } from "./GoalContractHero";

afterEach(cleanup);

function props(overrides: Partial<GoalContractHeroProps> = {}): GoalContractHeroProps {
  return {
    goalText: "Grow revenue 10% this week without dropping margin below 40%",
    dayIndex: 4,
    totalDays: 7,
    health: "on_track",
    revenue: { realized: 6200, forecast: 12400, baseline: 11000 },
    margin: { current: 0.43, projected: 0.41, floor: 0.4 },
    marketing: {
      spent: 310,
      cap: 500,
      remaining: 190,
      ledgerOpen: false,
      onToggleLedger: () => undefined,
    },
    stockouts: {
      atRisk: [],
      trackedCount: 12,
      productNames: {},
      restockRequestedSkus: new Set(),
    },
    ...overrides,
  };
}

describe("GoalContractHero", () => {
  test("renders the goal as four formatted clauses", () => {
    render(<GoalContractHero {...props()} />);
    assert.ok(screen.getByRole("heading", { name: /Grow revenue 10% this week/ }));
    assert.ok(screen.getByText("This week, day 4 of 7"));
    assert.ok(screen.getByText("On track"));

    const revenue = screen.getByTestId("goal-clause-revenue");
    assert.ok(within(revenue).getByText("$6,200.00"));
    assert.ok(within(revenue).getByText("On pace for $12,400.00 · baseline $11,000.00"));

    const margin = screen.getByTestId("goal-clause-margin");
    assert.ok(within(margin).getByText("Gross margin ≥ 40.0%"));
    assert.ok(within(margin).getByText("41.0%"));
    assert.ok(within(margin).getByText("43.0% currently"));

    const marketing = screen.getByTestId("goal-clause-marketing");
    assert.ok(within(marketing).getByText("Marketing ≤ $500.00"));
    assert.ok(within(marketing).getByText("$310.00"));
    assert.ok(within(marketing).getByText("$190.00 left"));

    const stockouts = screen.getByTestId("goal-clause-stockouts");
    assert.ok(within(stockouts).getByText("Stockouts: none"));
  });

  test("the marketing clause is the ledger button and toggles through the callback", () => {
    const onToggleLedger = vi.fn();
    render(
      <GoalContractHero
        {...props({
          marketing: { spent: 310, cap: 500, remaining: 190, ledgerOpen: false, onToggleLedger },
        })}
      />,
    );
    const button = screen.getByRole("button", { name: /Marketing ≤/ });
    assert.equal(button.getAttribute("aria-expanded"), "false");
    assert.equal(button.getAttribute("aria-controls"), "marketing-ledger");
    assert.ok(within(button).getByText(/See spend and promotions/));
    assert.ok(within(button).getByText("→"));
    fireEvent.click(button);
    assert.equal(onToggleLedger.mock.calls.length, 1);
  });

  test("an open ledger flips the button state and the arrow", () => {
    render(
      <GoalContractHero
        {...props({
          marketing: {
            spent: 310,
            cap: 500,
            remaining: 190,
            ledgerOpen: true,
            onToggleLedger: () => undefined,
          },
        })}
      />,
    );
    const button = screen.getByRole("button", { name: /Marketing ≤/ });
    assert.equal(button.getAttribute("aria-expanded"), "true");
    assert.ok(within(button).getByText("↑"));
  });

  test("the stockout strip has one segment per tracked product, the at-risk ones red", () => {
    render(
      <GoalContractHero
        {...props({
          stockouts: {
            atRisk: [
              { sku: "SKU-A", available: 4, days_of_supply: 1.5 },
              { sku: "SKU-B", available: 9, days_of_supply: 3 },
            ],
            trackedCount: 12,
            productNames: { "SKU-A": "Hair Oil", "SKU-B": "Body Balm" },
            restockRequestedSkus: new Set(["SKU-A"]),
          },
        })}
      />,
    );
    const clause = screen.getByTestId("goal-clause-stockouts");
    const segments = within(clause).getAllByTestId("stockout-segment");
    assert.equal(segments.length, 12);
    assert.equal(segments.filter((s) => s.dataset.risk === "true").length, 2);
    assert.equal(segments[0].dataset.risk, "true");
    assert.equal(segments[1].dataset.risk, "true");
    assert.equal(segments[2].dataset.risk, "false");
    assert.ok(within(clause).getByText("of 12 products at risk of stockout"));
    assert.ok(within(clause).getByText("Hair Oil, Body Balm"));
    assert.ok(within(clause).getByText(/1 restock requested/));
    const link = within(clause).getByRole("link", { name: "see Stock" });
    assert.equal(link.getAttribute("href"), "#stock");
  });

  test("names at most two products and counts the rest", () => {
    render(
      <GoalContractHero
        {...props({
          stockouts: {
            atRisk: [
              { sku: "SKU-C", available: 1, days_of_supply: 5 },
              { sku: "SKU-A", available: 4, days_of_supply: 1.5 },
              { sku: "SKU-B", available: 9, days_of_supply: 3 },
            ],
            trackedCount: 12,
            productNames: { "SKU-A": "Hair Oil", "SKU-B": "Body Balm" },
            restockRequestedSkus: new Set(),
          },
        })}
      />,
    );
    const clause = screen.getByTestId("goal-clause-stockouts");
    // Sorted by days of supply: Hair Oil (1.5), Body Balm (3); SKU-C falls back to its sku.
    assert.ok(within(clause).getByText("Hair Oil, Body Balm"));
    assert.ok(within(clause).getByText(/and 1 more/));
    assert.equal(within(clause).queryByText(/restock/), null);
    assert.equal(within(clause).queryByText("SKU-C"), null);
  });

  test("with nothing at risk the clause says so and the strip is all green", () => {
    render(<GoalContractHero {...props()} />);
    const clause = screen.getByTestId("goal-clause-stockouts");
    assert.ok(within(clause).getByText("0 of 12"));
    assert.ok(within(clause).getByText("No products are projected to run out."));
    const segments = within(clause).getAllByTestId("stockout-segment");
    assert.equal(segments.length, 12);
    assert.equal(segments.every((s) => s.dataset.risk === "false"), true);
  });

  test("with no tracked count there is no strip and no Stock link", () => {
    render(
      <GoalContractHero
        {...props({
          stockouts: {
            atRisk: [],
            trackedCount: 0,
            productNames: {},
            restockRequestedSkus: new Set(),
          },
        })}
      />,
    );
    const clause = screen.getByTestId("goal-clause-stockouts");
    assert.ok(within(clause).getByText("No products are projected to run out."));
    assert.equal(within(clause).queryAllByTestId("stockout-segment").length, 0);
    assert.equal(within(clause).queryByRole("link", { name: "see Stock" }), null);
  });

  test("health badge and day label follow the props", () => {
    const { rerender } = render(<GoalContractHero {...props({ health: "at_risk" })} />);
    assert.ok(screen.getByText("Needs attention"));
    rerender(
      <GoalContractHero {...props({ health: "week_complete", dayIndex: null, totalDays: null })} />,
    );
    assert.ok(screen.getByText("Week complete"));
    assert.ok(screen.getByText("This week"));
    assert.equal(screen.queryByText(/day \d+ of/), null);
  });

  test("a missing margin never invents a number", () => {
    render(
      <GoalContractHero
        {...props({ margin: { current: null, projected: null, floor: 0.35 } })}
      />,
    );
    const margin = screen.getByTestId("goal-clause-margin");
    assert.ok(within(margin).getByText("Gross margin ≥ 35.0%"));
    assert.ok(within(margin).getByText("—"));
    assert.ok(within(margin).getByText("Current margin is not available"));
  });
});
