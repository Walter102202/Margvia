import assert from "node:assert/strict";

import { test } from "vitest";

import {
  dailyReviewGateForEvent,
  dailyReviewOutcome,
  latestDailyReviewGate,
} from "./daily-review";
import type { DetectorRunDoc } from "./lab";

function gateRun(patch: Partial<DetectorRunDoc> = {}): DetectorRunDoc {
  return {
    detector_run_id: "det_gate_1",
    detector_name: "daily_review_gate",
    decision: "SUPPRESSED",
    reason_code: "BELOW_THRESHOLD",
    observed_value: null,
    threshold_value: null,
    estimated_impact: null,
    eligible_actions_count: 2,
    cooldown_status: "CLEAR",
    input_state_version: 1,
    input_event_ids: ["evt_review_1"],
    correlation_id: "corr_1",
    root_trigger_id: "evt_review_1",
    evaluated_at: "2026-08-23T00:00:00+00:00",
    ...patch,
  };
}

test("translates each gate decision into merchant wording", () => {
  assert.equal(
    dailyReviewOutcome(gateRun({ decision: "TRIGGERED", reason_code: "THRESHOLD_EXCEEDED" })),
    "Margvia took a closer look",
  );
  assert.equal(dailyReviewOutcome(gateRun()), "on track, no changes needed");
  assert.equal(
    dailyReviewOutcome(
      gateRun({ reason_code: "GOAL_NOT_AFFECTED", gate: { reason: "no active goal" } }),
    ),
    "skipped because no goal was active",
  );
  assert.equal(
    dailyReviewOutcome(
      gateRun({ reason_code: "GOAL_NOT_AFFECTED", gate: { reason: "goal horizon ended" } }),
    ),
    "the goal week was already complete",
  );
  assert.equal(dailyReviewOutcome(null), "Margvia is checking in");
});

test("pairs a review event with its gate run and ignores other detectors", () => {
  const gate = gateRun();
  const otherDetector = gateRun({
    detector_run_id: "det_inv",
    detector_name: "inventory_risk",
    root_trigger_id: "evt_review_1",
  });
  assert.equal(dailyReviewGateForEvent("evt_review_1", [otherDetector, gate]), gate);
  assert.equal(dailyReviewGateForEvent("evt_missing", [otherDetector, gate]), null);
});

test("pairs by root trigger when input_event_ids is absent", () => {
  const gate = gateRun({ input_event_ids: [] });
  assert.equal(dailyReviewGateForEvent("evt_review_1", [gate]), gate);
});

test("finds the most recent gate run regardless of list order", () => {
  const older = gateRun({ detector_run_id: "det_1", evaluated_at: "2026-08-23T00:00:00+00:00" });
  const newer = gateRun({ detector_run_id: "det_2", evaluated_at: "2026-08-24T00:00:00+00:00" });
  const noise = gateRun({ detector_run_id: "det_3", detector_name: "conversion_drop" });
  assert.equal(latestDailyReviewGate([older, noise, newer]), newer);
  assert.equal(latestDailyReviewGate([noise]), null);
  assert.equal(latestDailyReviewGate([]), null);
});
