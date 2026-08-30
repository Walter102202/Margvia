import assert from "node:assert/strict";

import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, test } from "vitest";

import { inventoryStory } from "@/test/narrative-fixtures";

import BusinessStoryView from "./BusinessStoryView";

afterEach(cleanup);

test("tells the complete business story before technical evidence", async () => {
  const user = userEvent.setup();
  const { container } = render(
    <BusinessStoryView
      story={inventoryStory}
      interventionSlot={<section data-testid="intervention-slot">Decision channel</section>}
    />,
  );

  assert.ok(
    screen.getByRole("heading", {
      name: "Silk Finish Hair Oil may sell out before the goal ends",
    }),
  );
  assert.ok(screen.getByRole("heading", { name: "What happened" }));
  assert.ok(screen.getByRole("heading", { name: "Why it matters" }));
  assert.ok(screen.getByRole("heading", { name: "Decision" }));
  assert.ok(screen.getByRole("heading", { name: "What changed" }));
  assert.ok(screen.getByRole("heading", { name: "Did it work?" }));
  assert.equal(screen.getAllByText(/from \$32\.00 to \$33\.60/).length, 2);
  assert.ok(screen.getByText(/Your goal requires keeping best sellers available/));
  const storefrontProof = screen.getByRole("link", {
    name: "View the change on the storefront",
  });
  assert.equal(storefrontProof.getAttribute("href"), "/product/prod_hair_oil");

  const details = container.querySelector("details");
  assert.ok(details);
  const slot = screen.getByTestId("intervention-slot");
  assert.ok(
    Boolean(slot.compareDocumentPosition(details) & Node.DOCUMENT_POSITION_FOLLOWING),
    "the merchant channel must appear before technical evidence",
  );
  assert.equal(details.open, false);
  await user.click(screen.getByText("Technical details"));
  assert.equal(details.open, true);
  assert.ok(screen.getByText(/inventory_plan_at_risk/));
  for (const section of [
    "Evidence",
    "Alternatives",
    "Policy checks",
    "Actions",
    "Verification",
    "Merchant notified",
    "Model usage",
    "Raw events",
    "Cloud Trace",
  ]) {
    assert.ok(screen.getByRole("heading", { name: section }));
  }
});

test("asks for the owner's confirmation only when an action carries a follow-up", () => {
  render(<BusinessStoryView story={inventoryStory} />);
  assert.equal(screen.queryByText("Your call"), null);
  cleanup();

  const withFollowUp = structuredClone(inventoryStory);
  withFollowUp.actions[0] = {
    ...withFollowUp.actions[0],
    merchant_follow_up: {
      kind: "restock_confirmation",
      sku: "SKU-HAIR-OIL",
      product_name: "Silk Finish Hair Oil",
      units: 120,
      lead_time_days: null,
      eta: null,
    },
  };
  render(<BusinessStoryView story={withFollowUp} />);
  assert.ok(screen.getByText("Your call"));
  assert.ok(
    screen.getByRole("heading", { name: "Restock requested — 120 units of Silk Finish Hair Oil" }),
  );
});
