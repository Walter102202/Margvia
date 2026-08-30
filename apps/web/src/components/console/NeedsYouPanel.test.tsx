import assert from "node:assert/strict";

import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, test } from "vitest";

import NeedsYouPanel from "./NeedsYouPanel";
import type { NeedsYouItem } from "./NeedsYouPanel";

afterEach(cleanup);

function item(index: number, overrides: Partial<NeedsYouItem> = {}): NeedsYouItem {
  return {
    decisionId: `inc_${index}`,
    title: `Order more Hair Oil (${index})`,
    detail: "Margvia paused the promotion; the restock is your call.",
    when: `2026-08-2${index}T10:00:00+00:00`,
    ...overrides,
  };
}

describe("NeedsYouPanel", () => {
  test("shows at most two cards and counts the rest in the footer", () => {
    render(<NeedsYouPanel items={[item(1), item(2), item(3), item(4), item(5)]} />);
    assert.ok(screen.getByRole("heading", { name: "Needs you" }));
    assert.ok(screen.getByText("5"));
    const cards = screen.getAllByTestId("needs-you-card");
    assert.equal(cards.length, 2);
    assert.ok(within(cards[0]).getByText("Order more Hair Oil (1)"));
    assert.ok(within(cards[1]).getByText("Order more Hair Oil (2)"));
    assert.equal(screen.queryByText("Order more Hair Oil (3)"), null);
    assert.ok(screen.getByText("3 more waiting on you"));
    const all = screen.getByRole("link", { name: "All 5" });
    assert.equal(all.getAttribute("href"), "/console/decisions");
  });

  test("each card links to its decision and carries the detail", () => {
    render(<NeedsYouPanel items={[item(1), item(2)]} />);
    const cards = screen.getAllByTestId("needs-you-card");
    assert.equal(cards[0].getAttribute("href"), "/console/decisions/inc_1");
    assert.equal(cards[1].getAttribute("href"), "/console/decisions/inc_2");
    assert.ok(within(cards[0]).getByText("Margvia paused the promotion; the restock is your call."));
    assert.ok(screen.getByText("2"));
    assert.equal(screen.queryByText(/more waiting on you/), null);
    assert.equal(screen.queryByRole("link", { name: /^All \d+$/ }), null);
  });

  test("with nothing pending it says so and shows no count", () => {
    render(<NeedsYouPanel items={[]} />);
    assert.ok(screen.getByText("Nothing waits on you."));
    assert.equal(screen.queryAllByTestId("needs-you-card").length, 0);
    assert.equal(screen.queryByText("0"), null);
  });
});
