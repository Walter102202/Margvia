import assert from "node:assert/strict";

import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, test } from "vitest";

import TodayPanel from "./TodayPanel";
import type { TodayPanelProps, TodayPulse } from "./TodayPanel";

afterEach(cleanup);

function pulse(overrides: Partial<TodayPulse> = {}): TodayPulse {
  return {
    business_date: "2026-09-03",
    window_start: "2026-09-03T08:00:00+00:00",
    as_of: "2026-09-03T14:20:00+00:00",
    orders: 14,
    units: 23,
    revenue_cents: 128550,
    top_sellers: [{ sku: "SKU-A", name: "Hair Oil", units: 9 }],
    same_weekday_last_week: {
      business_date: "2026-08-27",
      orders: 11,
      units: 20,
      revenue_cents: 101000,
    },
    ...overrides,
  };
}

const DAYS: NonNullable<TodayPanelProps["days"]> = [
  { date: "2026-08-28", total_cents: 50000 },
  { date: "2026-08-29", total_cents: 100000 },
  { date: "2026-08-30", total_cents: 0 },
  { date: "2026-08-31", total_cents: 75000 },
  { date: "2026-09-01", total_cents: 200000 },
  { date: "2026-09-02", total_cents: 150000 },
  { date: "2026-09-03", total_cents: 128550 },
];

describe("TodayPanel", () => {
  test("shows the business date and the three stats with formatted revenue", () => {
    render(<TodayPanel pulse={pulse()} days={DAYS} />);
    assert.ok(screen.getByRole("heading", { name: "Today" }));
    assert.ok(screen.getByText("Thu 03 Sept"));
    const orders = screen.getByTestId("today-stat-orders");
    assert.ok(within(orders).getByText("Orders"));
    assert.ok(within(orders).getByText("14"));
    const units = screen.getByTestId("today-stat-units");
    assert.ok(within(units).getByText("23"));
    const revenue = screen.getByTestId("today-stat-revenue");
    assert.ok(within(revenue).getByText("$1,285.50"));
  });

  test("draws one bar per day, proportional to the max, the last one green", () => {
    render(<TodayPanel pulse={pulse()} days={DAYS} />);
    const bars = screen.getAllByTestId("today-bar");
    assert.equal(bars.length, 7);
    assert.equal(bars[4].style.height, "100%");
    assert.equal(bars[0].style.height, "25%");
    // A zero day still shows a 2px floor rather than vanishing.
    assert.equal(bars[2].style.height, "2px");
    assert.ok(bars[6].className.includes("bg-moss"));
    assert.ok(!bars[6].className.includes("bg-[#dde6e8]"));
    for (const bar of bars.slice(0, 6)) {
      assert.ok(bar.className.includes("bg-[#dde6e8]"));
      assert.ok(!bar.className.includes("bg-moss"));
    }
    assert.ok(screen.getByText("Last 7 days · today so far in green"));
  });

  test("the week-ago comparison names the weekday and signs both deltas", () => {
    render(<TodayPanel pulse={pulse()} days={DAYS} />);
    assert.ok(screen.getByText("vs last Thursday"));
    const delta = screen.getByTestId("today-delta");
    assert.equal(delta.textContent, "+3 orders · +$275.50");
    assert.ok(delta.className.includes("text-moss"));
  });

  test("a worse day than last week reads in red with negative signs", () => {
    render(
      <TodayPanel
        pulse={pulse({
          orders: 8,
          revenue_cents: 60000,
          same_weekday_last_week: {
            business_date: "2026-08-27",
            orders: 11,
            units: 20,
            revenue_cents: 101000,
          },
        })}
        days={DAYS}
      />,
    );
    const delta = screen.getByTestId("today-delta");
    assert.equal(delta.textContent, "-3 orders · -$410.00");
    assert.ok(delta.className.includes("text-[#8a3b2e]"));
  });

  test("without a week-ago day the footer says so", () => {
    render(<TodayPanel pulse={pulse({ same_weekday_last_week: null })} days={DAYS} />);
    assert.ok(screen.getByText("No week-ago comparison yet."));
    assert.equal(screen.queryByTestId("today-delta"), null);
  });

  test("a null pulse never invents numbers", () => {
    render(<TodayPanel pulse={null} days={null} />);
    assert.ok(screen.getByText("Today's orders are not available yet."));
    assert.equal(screen.queryByTestId("today-stat-orders"), null);
    assert.equal(screen.queryAllByTestId("today-bar").length, 0);
    assert.equal(screen.queryByTestId("today-delta"), null);
    assert.ok(screen.getByText("No week-ago comparison yet."));
  });
});
