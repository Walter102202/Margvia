import assert from "node:assert/strict";

import { describe, test } from "vitest";

import {
  goalRelationLabel,
  isStoryInFlight,
  merchantStatusTone,
  storyNeedsReview,
} from "./narrative";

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
    assert.match(merchantStatusTone("Blocked — needs your review"), /8a3b2e/);
    assert.match(merchantStatusTone("Attempt failed — needs you"), /8a3b2e/);
    assert.match(merchantStatusTone("Closed by you"), /moss/);
    // A considered no-action is neither an alarm nor a success.
    assert.doesNotMatch(merchantStatusTone("Reviewed — no action worth taking"), /8a3b2e/);
    assert.equal(
      merchantStatusTone("Reviewed — no action worth taking"),
      merchantStatusTone("Evaluating options"),
    );
  });

  test("terminal stories are settled, live work stays in flight", () => {
    assert.ok(isStoryInFlight("Evaluating options"));
    assert.ok(isStoryInFlight("Taking action"));
    assert.ok(isStoryInFlight("Measuring results"));
    assert.ok(isStoryInFlight("Adjusting strategy"));
    assert.ok(isStoryInFlight("Watching"));
    assert.ok(!isStoryInFlight("Resolved"));
    assert.ok(!isStoryInFlight("Change reversed"));
    assert.ok(!isStoryInFlight("Blocked — needs your review"));
    assert.ok(!isStoryInFlight("Attempt failed — needs you"));
    assert.ok(!isStoryInFlight("Reviewed — no action worth taking"));
    assert.ok(!isStoryInFlight("Closed by you"));
  });

  test("only blocked and failed outcomes wait on the merchant", () => {
    assert.ok(storyNeedsReview("Blocked — needs your review"));
    assert.ok(storyNeedsReview("Attempt failed — needs you"));
    assert.ok(!storyNeedsReview("Resolved"));
    assert.ok(!storyNeedsReview("Change reversed"));
    assert.ok(!storyNeedsReview("Taking action"));
    // Settled, but nothing is stuck and nothing is the merchant's to unblock:
    // the agent evaluated permitted options and judged none worth taking.
    assert.ok(!storyNeedsReview("Reviewed — no action worth taking"));
    assert.ok(!storyNeedsReview("Closed by you"));
  });
});
