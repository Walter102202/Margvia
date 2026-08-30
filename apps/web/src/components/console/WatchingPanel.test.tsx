import assert from "node:assert/strict";

import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, test } from "vitest";

import WatchingPanel, { buildWatchingRows } from "./WatchingPanel";
import type { DetectorRunDoc } from "@/lib/lab";

afterEach(cleanup);

const NOW = "2026-08-30T14:00:00+00:00";
const NAMES: Record<string, string> = { "SKU-A": "Hair Oil", "SKU-B": "Body Balm" };

let counter = 0;

function run(overrides: Partial<DetectorRunDoc> = {}): DetectorRunDoc {
  counter += 1;
  return {
    detector_run_id: `det_${counter}`,
    detector_name: "inventory_plan_at_risk",
    decision: "SUPPRESSED",
    reason_code: "BELOW_THRESHOLD",
    observed_value: 1,
    threshold_value: 2,
    estimated_impact: null,
    eligible_actions_count: 3,
    cooldown_status: "CLEAR",
    input_state_version: 1,
    input_event_ids: [],
    correlation_id: "corr",
    root_trigger_id: "root",
    evaluated_at: "2026-08-30T12:00:00+00:00",
    ...overrides,
  };
}

describe("buildWatchingRows", () => {
  test("keeps suppressed runs inside the window, newest first, and drops triggered or stale ones", () => {
    const rows = buildWatchingRows(
      [
        run({ evaluated_at: "2026-08-30T09:00:00+00:00", detector_name: "margin_floor_at_risk" }),
        run({ evaluated_at: "2026-08-30T13:00:00+00:00", detector_name: "checkout_friction_detected" }),
        run({ decision: "TRIGGERED", reason_code: "THRESHOLD_EXCEEDED", detector_name: "overstock_risk_detected" }),
        run({ evaluated_at: "2026-08-29T13:00:00+00:00", detector_name: "conversion_drop_detected" }),
        run({ evaluated_at: "2026-08-30T15:00:00+00:00", detector_name: "bundle_opportunity_detected" }),
      ],
      NAMES,
      NOW,
    );
    assert.deepEqual(
      rows.map((row) => row.subject),
      ["Checkout friction", "Margin floor"],
    );
    assert.equal(rows[0].reason, "Within normal range");
  });

  test("dedupes by detector, entity and reason, keeping the newest", () => {
    const rows = buildWatchingRows(
      [
        run({ evaluated_at: "2026-08-30T10:00:00+00:00", entity_ids: ["SKU-A"] }),
        run({ evaluated_at: "2026-08-30T12:00:00+00:00", entity_ids: ["SKU-A"] }),
        run({ evaluated_at: "2026-08-30T11:00:00+00:00", entity_ids: ["SKU-B"] }),
        run({ evaluated_at: "2026-08-30T11:30:00+00:00", entity_ids: ["SKU-A"], reason_code: "COOLDOWN_ACTIVE" }),
      ],
      NAMES,
      NOW,
    );
    assert.equal(rows.length, 3);
    assert.equal(rows[0].subject, "Inventory risk on Hair Oil");
    assert.equal(rows[0].when, "2026-08-30T12:00:00+00:00");
    assert.equal(rows[1].subject, "Inventory risk on Hair Oil");
    assert.equal(rows[1].reason, "A recent change is still settling");
    assert.equal(rows[2].subject, "Inventory risk on Body Balm");
  });

  test("an unknown reason code falls back to the humanised code", () => {
    const rows = buildWatchingRows([run({ reason_code: "SOME_NEW_REASON" })], NAMES, NOW);
    assert.equal(rows[0].reason, "Some new reason");
  });
});

describe("WatchingPanel", () => {
  test("renders subject, business stamp and reason for each row", () => {
    render(
      <WatchingPanel
        runs={[
          run({ detector_name: "checkout_friction_detected", reason_code: "BELOW_MATERIALITY" }),
          run({ detector_name: "campaign_underperforming", reason_code: "DUPLICATE_INCIDENT", entity_ids: ["cmp_1"] }),
        ]}
        productNames={NAMES}
        now={NOW}
      />,
    );
    assert.ok(screen.getByRole("heading", { name: "Watching" }));
    assert.ok(screen.getByText("last 24 h"));
    const rows = screen.getAllByTestId("watching-row");
    assert.equal(rows.length, 2);
    assert.ok(within(rows[0]).getByText("Checkout friction"));
    assert.ok(within(rows[0]).getByText("Too small to matter yet"));
    assert.ok(within(rows[0]).getByText(/12:00 UTC/));
    assert.ok(within(rows[1]).getByText("Campaign performance on cmp_1"));
    assert.ok(within(rows[1]).getByText("Already being handled"));
    assert.ok(screen.getByText("Every evaluation is recorded, even when nothing changes."));
    const lab = screen.getByRole("link", { name: "Scenario Lab" });
    assert.equal(lab.getAttribute("href"), "/lab");
  });

  test("caps the list at the limit and counts the rest in the footer", () => {
    const runs = ["a", "b", "c", "d", "e", "f"].map((sku) => run({ entity_ids: [sku] }));
    render(<WatchingPanel runs={runs} productNames={NAMES} now={NOW} limit={4} />);
    assert.equal(screen.getAllByTestId("watching-row").length, 4);
    assert.ok(screen.getByText("2 more evaluated"));
    assert.equal(screen.queryByText("Every evaluation is recorded, even when nothing changes."), null);
  });

  test("says so when nothing was evaluated in the window", () => {
    render(
      <WatchingPanel
        runs={[run({ evaluated_at: "2026-08-28T12:00:00+00:00" })]}
        productNames={NAMES}
        now={NOW}
      />,
    );
    assert.ok(screen.getByText("Nothing evaluated in the last 24 h."));
    assert.equal(screen.queryAllByTestId("watching-row").length, 0);
  });

  test("shows a loading line while the runs are null", () => {
    render(<WatchingPanel runs={null} productNames={NAMES} now={NOW} />);
    assert.ok(screen.getByText("Loading what Margvia is watching…"));
    assert.equal(screen.queryByText(/more evaluated/), null);
  });
});
