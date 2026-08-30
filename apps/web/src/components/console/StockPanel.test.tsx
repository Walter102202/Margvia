import assert from "node:assert/strict";

import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, test } from "vitest";

import StockPanel from "./StockPanel";
import type { StockPanelProps } from "./StockPanel";

afterEach(cleanup);

const NAMES: Record<string, string> = {
  "SKU-A": "Hair Oil",
  "SKU-B": "Body Balm",
  "SKU-C": "Face Mist",
  "SKU-D": "Lip Tint",
};

function props(overrides: Partial<StockPanelProps> = {}): StockPanelProps {
  return {
    atRisk: [],
    trackedCount: 12,
    productNames: NAMES,
    restockRequestedSkus: new Set(),
    ...overrides,
  };
}

describe("StockPanel", () => {
  test("lists at most three products, soonest to run out first, and counts the rest", () => {
    render(
      <StockPanel
        {...props({
          atRisk: [
            { sku: "SKU-C", available: 1, days_of_supply: 5.4 },
            { sku: "SKU-A", available: 4, days_of_supply: 1.5 },
            { sku: "SKU-D", available: 2, days_of_supply: 0.3 },
            { sku: "SKU-B", available: 9, days_of_supply: 3 },
          ],
        })}
      />,
    );
    assert.ok(screen.getByText("4 products at risk"));
    const rows = screen.getAllByTestId("stock-row");
    assert.equal(rows.length, 3);
    assert.ok(within(rows[0]).getByText("Lip Tint"));
    assert.ok(within(rows[0]).getByText("2 left · ~1 day"));
    assert.ok(within(rows[1]).getByText("Hair Oil"));
    assert.ok(within(rows[1]).getByText("4 left · ~2 days"));
    assert.ok(within(rows[2]).getByText("Body Balm"));
    assert.ok(within(rows[2]).getByText("9 left · ~3 days"));
    assert.equal(screen.queryByText("Face Mist"), null);
    assert.ok(screen.getByText("1 more at risk · 8 cover the week"));
  });

  test("a requested restock shows under the product name", () => {
    render(
      <StockPanel
        {...props({
          atRisk: [
            { sku: "SKU-A", available: 4, days_of_supply: 1.5 },
            { sku: "SKU-B", available: 9, days_of_supply: 3 },
          ],
          restockRequestedSkus: new Set(["SKU-A"]),
        })}
      />,
    );
    assert.ok(screen.getByText("2 products at risk"));
    const rows = screen.getAllByTestId("stock-row");
    assert.ok(within(rows[0]).getByText("restock requested"));
    assert.equal(within(rows[1]).queryByText("restock requested"), null);
    assert.ok(screen.getByText("10 cover the week"));
    assert.equal(screen.queryByText(/more at risk/), null);
  });

  test("a single product at risk reads in the singular", () => {
    render(<StockPanel {...props({ atRisk: [{ sku: "SKU-A", available: 4, days_of_supply: 1.5 }] })} />);
    assert.ok(screen.getByText("1 product at risk"));
  });

  test("with nothing at risk every product covers the week", () => {
    render(<StockPanel {...props()} />);
    assert.ok(screen.getByText("All products covered"));
    assert.ok(screen.getByText("Every product covers the week."));
    assert.equal(screen.queryAllByTestId("stock-row").length, 0);
    assert.ok(screen.getByText("12 cover the week"));
  });

  test("is the Stock anchor and links to every product on the storefront", () => {
    const { container } = render(<StockPanel {...props()} />);
    const section = container.querySelector("section#stock");
    assert.ok(section);
    const link = screen.getByRole("link", { name: "All 12 products" });
    assert.equal(link.getAttribute("href"), "/");
  });
});
