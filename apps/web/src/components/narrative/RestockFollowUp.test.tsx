import assert from "node:assert/strict";

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, test } from "vitest";

import type { MerchantFollowUp } from "@/lib/types";

import RestockFollowUp, { formatRestockEta } from "./RestockFollowUp";

afterEach(cleanup);

const followUp: MerchantFollowUp = {
  kind: "restock_confirmation",
  sku: "SKU-HAIR-OIL",
  product_name: "Silk Finish Hair Oil",
  units: 120,
  lead_time_days: 3,
  eta: "2026-09-02",
};

describe("formatRestockEta", () => {
  test("a date-only ETA (what request_restock persists) never grows a fake time", () => {
    assert.equal(formatRestockEta("2026-09-02"), "Wed 02 Sept");
  });

  test("a full timestamp keeps the business stamp", () => {
    assert.equal(formatRestockEta("2026-09-02T00:00:00+00:00"), "Wed 02 Sept · 00:00 UTC");
  });

  test("nothing in, nothing out", () => {
    assert.equal(formatRestockEta(null), null);
    assert.equal(formatRestockEta("not-a-date"), null);
  });
});

describe("RestockFollowUp", () => {
  test("tells the owner what Margvia asked for and when it should land", () => {
    render(<RestockFollowUp followUp={followUp} />);
    assert.ok(screen.getByText("Your call"));
    assert.ok(
      screen.getByRole("heading", {
        name: "Restock requested — 120 units of Silk Finish Hair Oil",
      }),
    );
    assert.ok(
      screen.getByText(
        "Margvia asked for 120 units, 3-day lead time, expected Wed 02 Sept.",
      ),
    );
    assert.ok(
      screen.getByText(
        "Place the order with your supplier to make it real. Margvia is already counting these units in its forecast.",
      ),
    );
  });

  test("never invents a date or lead time it was not given", () => {
    render(<RestockFollowUp followUp={{ ...followUp, lead_time_days: null, eta: null }} />);
    assert.ok(screen.getByText("Margvia asked for 120 units."));
    assert.equal(screen.queryByText(/expected/), null);
    assert.equal(screen.queryByText(/lead time/), null);
  });
});
