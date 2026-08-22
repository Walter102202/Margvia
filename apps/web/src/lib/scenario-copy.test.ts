import assert from "node:assert/strict";

import { describe, test } from "vitest";

import { SCENARIO_COPY } from "./scenario-copy";

const IDS = [
  "inventory_risk",
  "conversion_drop",
  "margin_risk",
  "campaign_failure",
  "bundle_opportunity",
  "overstock",
  "checkout_friction",
  "weekly_autopilot",
] as const;

describe("scenario business copy", () => {
  test("covers every Lab scenario with a complete merchant story", () => {
    assert.deepEqual(Object.keys(SCENARIO_COPY).sort(), [...IDS].sort());

    for (const id of IDS) {
      const copy = SCENARIO_COPY[id];
      for (const value of [
        copy.situation,
        copy.whyItMatters,
        copy.whatToWatch,
        copy.successLooksLike,
        copy.durationLabel,
      ]) {
        assert.ok(value.length > 0, `${id} has complete copy`);
        assert.doesNotMatch(value, /PRD|[a-z]+_[a-z]+/i);
      }
    }
  });
});
