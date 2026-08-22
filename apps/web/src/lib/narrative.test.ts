import assert from "node:assert/strict";

import { describe, test } from "vitest";

import { goalRelationLabel, merchantStatusTone } from "./narrative";

describe("merchant narrative labels", () => {
  test("explains direct and indirect goal relationships without internal paths", () => {
    assert.equal(
      goalRelationLabel({
        relationship: "direct",
        objective_or_constraint: "risk_constraints.maximum_stockout_probability_after_action",
        explanation: "Your goal requires keeping best sellers available.",
        estimated_goal_impact: 320,
        impact_calculation: {},
        action_authorized: true,
      }),
      "Your goal requires keeping best sellers available.",
    );
    assert.equal(
      goalRelationLabel({
        relationship: "indirect",
        objective_or_constraint: "objective.net_revenue",
        explanation: "Running out would put $320.00 in projected revenue at risk.",
        estimated_goal_impact: 320,
        impact_calculation: {},
        action_authorized: true,
      }),
      "Running out would put $320.00 in projected revenue at risk.",
    );
  });

  test("keeps status color mappings stable and readable", () => {
    assert.match(merchantStatusTone("Taking action"), /brass/);
    assert.match(merchantStatusTone("Resolved"), /moss/);
    assert.match(merchantStatusTone("Change reversed"), /8a3b2e/);
  });
});
