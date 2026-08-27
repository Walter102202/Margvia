import assert from "node:assert/strict";

import { describe, test } from "vitest";

import {
  actionLine,
  type CausalFeedCycle,
  type CausalFeedDay,
  type CausalFeedDetectionRow,
  type CausalFeedQuiet,
  type CausalFeedTrigger,
  cycleStatus,
  dailyReviewLine,
  dayCountsLine,
  dayHeader,
  detectionWording,
  goalRelevanceText,
  journalTotalsLine,
  quietLine,
  recipeLabel,
  sandboxChipLabel,
  suppressedReasonLabel,
  suppressedReasonRows,
  timeOfDayUtc,
  triggerWording,
  verificationLine,
} from "./causal-feed";
import type { BusinessStory } from "./types";

function trigger(patch: Partial<CausalFeedTrigger> = {}): CausalFeedTrigger {
  return {
    event_id: "evt_1",
    event_type: "inventory.adjusted",
    entity_ids: ["HAIR-OIL-100"],
    payload: { sku: "HAIR-OIL-100", delta: -8, reason: "damaged_shipment" },
    ...patch,
  };
}

// detector_name carries the PERSISTED signal type (detector.name ≠ signal_type;
// materiality persists detector_name = detector.signal_type) — the values the
// backend's test_causal_feed.py asserts on the wire.
function detectionRow(patch: Partial<CausalFeedDetectionRow> = {}): CausalFeedDetectionRow {
  return {
    detector_name: "inventory_plan_at_risk",
    decision: "TRIGGERED",
    reason_code: "THRESHOLD_EXCEEDED",
    observed_value: 0.12,
    threshold_value: 0.05,
    estimated_impact: 380,
    goal_relevance: null,
    ...patch,
  };
}

function cycle(patch: Partial<CausalFeedCycle> = {}): CausalFeedCycle {
  return {
    correlation_id: "corr_1",
    root_trigger_id: "evt_1",
    business_at: "2026-08-22T14:32:00Z",
    merchant_caused: false,
    sandbox: null,
    trigger: trigger(),
    detection: { evaluated_count: 7, triggered: [detectionRow()], suppressed_reasons: {} },
    incident: {
      incident_id: "inc_1",
      status: "EXECUTING",
      severity: "high",
      signal_type: "inventory_plan_at_risk",
    },
    decision_id: "inc_1",
    actions: [],
    verification: null,
    resolved_at: null,
    ...patch,
  };
}

function quiet(patch: Partial<CausalFeedQuiet> = {}): CausalFeedQuiet {
  return {
    cycles: 20,
    events: 46,
    detector_runs: 140,
    merchant_caused_events: 0,
    suppressed_reasons: { BELOW_THRESHOLD: 120, COOLDOWN_ACTIVE: 20 },
    ...patch,
  };
}

const NAMES = { "HAIR-OIL-100": "Silk Finish Hair Oil" };

describe("trigger wording", () => {
  test("orders, inventory, checkout and campaign events read as merchant sentences", () => {
    assert.equal(
      triggerWording(
        trigger({
          event_type: "order.created",
          payload: { items: [{ sku: "HAIR-OIL-100", quantity: 3 }] },
        }),
        NAMES,
      ),
      "Customers ordered 3 units of Silk Finish Hair Oil.",
    );
    assert.equal(
      triggerWording(trigger(), NAMES),
      "8 units of Silk Finish Hair Oil were removed from inventory after a damaged shipment.",
    );
    assert.equal(
      triggerWording(
        trigger({
          event_type: "checkout.abandoned",
          payload: { abandon_reason: "shipping_cost" },
        }),
      ),
      "A customer abandoned checkout because of shipping cost.",
    );
    assert.equal(
      triggerWording(
        trigger({
          event_type: "campaign.metrics_updated",
          payload: { spend: 120, attributable_revenue: 40 },
        }),
      ),
      "The campaign reported $120.00 spent and $40.00 earned back.",
    );
    assert.equal(
      triggerWording(trigger({ event_type: "session.completed", payload: { converted: true } })),
      "A shopping session ended in a purchase.",
    );
    assert.equal(
      triggerWording(trigger({ event_type: "goal.daily_review_due", payload: {} })),
      "The daily goal review came due.",
    );
  });

  test("an unknown event type is humanized, never shown raw", () => {
    const wording = triggerWording(
      trigger({ event_type: "loyalty.points_awarded", payload: {} }),
    );
    assert.equal(wording, "A business event was recorded: loyalty points awarded.");
    assert.doesNotMatch(wording, /loyalty\.points_awarded/);
  });
});

describe("detection wording", () => {
  test("each detector phrases observed vs threshold in its own units", () => {
    assert.equal(
      detectionWording(detectionRow()),
      "Stockout probability 12% against the 5% limit",
    );
    assert.equal(
      detectionWording(
        detectionRow({
          detector_name: "conversion_drop_detected",
          observed_value: 0.35,
          threshold_value: 0.2,
        }),
      ),
      "Conversion fell 35% against the 20% alert level",
    );
    assert.equal(
      detectionWording(
        detectionRow({
          detector_name: "margin_floor_at_risk",
          observed_value: 0.28,
          threshold_value: 0.3,
        }),
      ),
      "Gross margin 28% against the 30% floor",
    );
    assert.equal(
      detectionWording(
        detectionRow({
          detector_name: "campaign_underperforming",
          observed_value: -45.2,
          threshold_value: 0,
        }),
      ),
      "Campaign profit -$45.20 against a break-even mark",
    );
    assert.equal(
      detectionWording(
        detectionRow({
          detector_name: "campaign_underperforming",
          observed_value: 0.4,
          threshold_value: 0.3,
        }),
      ),
      "Campaign conversion fell 40% against the 30% alert level",
    );
    assert.equal(
      detectionWording(
        detectionRow({
          detector_name: "bundle_opportunity_detected",
          observed_value: 2.5,
          threshold_value: 2,
        }),
      ),
      "Products bought together 2.5× as often as chance against the 2× threshold",
    );
    assert.equal(
      detectionWording(
        detectionRow({
          detector_name: "overstock_risk_detected",
          observed_value: 120.5,
          threshold_value: 60,
        }),
      ),
      "120.5 days of stock on hand against the 60-day limit",
    );
    assert.equal(
      detectionWording(
        detectionRow({
          detector_name: "checkout_friction_detected",
          observed_value: 0.12,
          threshold_value: 0.08,
        }),
      ),
      "Checkout completion 12 points below normal against the 8-point alert level",
    );
    assert.equal(
      detectionWording(
        detectionRow({
          detector_name: "daily_review_gate",
          observed_value: 180,
          threshold_value: 240,
        }),
      ),
      "Revenue $180.00 against the $240.00 target pace",
    );
  });

  test("a missing value falls back to a claim the data can support", () => {
    assert.equal(
      detectionWording(detectionRow({ observed_value: null })),
      "Inventory risk crossed its alert line",
    );
  });

  test("the goal-relevance explanation is surfaced only when recorded", () => {
    assert.equal(goalRelevanceText(detectionRow()), null);
    assert.equal(
      goalRelevanceText(
        detectionRow({ goal_relevance: { explanation: "Lower conversion puts revenue at risk." } }),
      ),
      "Lower conversion puts revenue at risk.",
    );
    assert.equal(goalRelevanceText(detectionRow({ goal_relevance: { explanation: 4 } })), null);
  });
});

describe("cycle status", () => {
  const story = {
    decision_id: "inc_1",
    story_id: "inc_1",
    headline: "Silk Finish Hair Oil may sell out before the goal ends",
    status: "Taking action",
  } as BusinessStory;

  test("joins the console story by decision id", () => {
    const status = cycleStatus(cycle(), [story]);
    assert.equal(status.headline, "Silk Finish Hair Oil may sell out before the goal ends");
    assert.equal(status.status, "Taking action");
    assert.equal(status.decisionId, "inc_1");
    assert.equal(status.fromStory, true);
  });

  test("falls back to incident-derived wording when no story matches", () => {
    const status = cycleStatus(
      cycle({
        decision_id: "inc_9",
        incident: {
          incident_id: "inc_9",
          status: "POLICY_BLOCKED",
          severity: "medium",
          signal_type: "checkout_friction_detected",
        },
      }),
      [story],
    );
    assert.equal(status.headline, "More customers are abandoning checkout");
    assert.equal(status.status, "Blocked — needs your review");
    assert.equal(status.fromStory, false);
  });

  test("a deliberate no-action is not reported as a policy block", () => {
    const status = cycleStatus(
      cycle({
        decision_id: "inc_9",
        incident: {
          incident_id: "inc_9",
          status: "NO_ACTION",
          severity: "medium",
          signal_type: "checkout_friction_detected",
        },
      }),
      [story],
    );
    assert.equal(status.status, "Reviewed — no action worth taking");
  });

  test("merchant acceptance stays closed instead of falling back to watching", () => {
    const status = cycleStatus(
      cycle({
        decision_id: "inc_closed",
        incident: {
          incident_id: "inc_closed",
          status: "CLOSED_BY_MERCHANT",
          severity: "high",
          signal_type: "inventory_plan_at_risk",
        },
      }),
      [],
    );
    assert.equal(status.status, "Closed by you");
  });

  test("with no incident it derives from the triggered detector and stays Watching", () => {
    const status = cycleStatus(
      cycle({
        incident: null,
        decision_id: null,
        detection: {
          evaluated_count: 7,
          triggered: [detectionRow({ detector_name: "margin_floor_at_risk" })],
          suppressed_reasons: {},
        },
      }),
      [],
    );
    assert.equal(status.headline, "Projected margin is below the goal minimum");
    assert.equal(status.status, "Watching");
    assert.equal(status.decisionId, null);
  });

  test("a daily-review-triggered cycle claims only what the gate decision supports", () => {
    // The gate also fires for opportunities and plan revisions with the goal
    // perfectly on pace — the headline must not claim "off track".
    const status = cycleStatus(
      cycle({
        trigger: trigger({ event_type: "goal.daily_review_due", payload: {} }),
        incident: null,
        decision_id: null,
        detection: { evaluated_count: 0, triggered: [], suppressed_reasons: {} },
      }),
      [],
    );
    assert.equal(status.headline, "The daily review found something worth acting on");
    assert.equal(status.status, "Watching");
  });
});

describe("actions and measured results", () => {
  test("action lines carry the tool in merchant words plus outcome and time", () => {
    assert.equal(
      actionLine({
        tool_name: "update_product_price",
        status: "SUCCESS",
        business_at: "2026-08-22T14:40:00Z",
      }),
      "Price adjustment — live at 14:40",
    );
    assert.equal(
      actionLine({ tool_name: "create_campaign", status: "FAILED", business_at: null }),
      "New marketing campaign — the attempt failed",
    );
    assert.equal(
      actionLine({
        tool_name: "update_checkout_message",
        status: "SKIPPED_IDEMPOTENT",
        business_at: "2026-08-22T15:00:00Z",
      }),
      "Checkout message update — already in place",
    );
  });

  test("verification lines report outcome plus metric movement when present", () => {
    assert.equal(verificationLine(null), null);
    assert.equal(
      verificationLine({
        metric: "stockout_probability",
        baseline_value: 0.12,
        observed_value: 0.03,
        outcome: "SUCCESS",
        business_at: "2026-08-22T20:40:00Z",
      }),
      "The change worked — stockout probability moved from 0.12 to 0.03, measured at 20:40.",
    );
    assert.equal(
      verificationLine({
        metric: null,
        baseline_value: null,
        observed_value: null,
        outcome: null,
        business_at: null,
      }),
      "The result is scheduled to be measured.",
    );
  });
});

describe("sandbox attribution", () => {
  test("merchant-caused cycles get the chip with the recipe label", () => {
    assert.equal(
      sandboxChipLabel(
        cycle({
          merchant_caused: true,
          sandbox: { recipe_id: "inventory_shock", intensity: "medium" },
        }),
      ),
      "You caused this — Stock miscount",
    );
    assert.equal(
      sandboxChipLabel(cycle({ merchant_caused: true, sandbox: null })),
      "You caused this",
    );
    assert.equal(sandboxChipLabel(cycle()), null);
  });

  test("an unknown recipe id is humanized, never shown raw", () => {
    assert.equal(recipeLabel("supplier_delay"), "Supplier delay");
  });
});

describe("quiet days", () => {
  test("the quiet line is evidence of vigilance, never silence", () => {
    assert.equal(
      quietLine(quiet()),
      "46 events — Margvia evaluated all of them; nothing needed action.",
    );
    assert.equal(
      quietLine(quiet({ merchant_caused_events: 3 })),
      "46 events — Margvia evaluated all of them, including 3 you injected; nothing needed action.",
    );
    assert.equal(
      quietLine(quiet({ events: 0 })),
      "Margvia kept checking; nothing needed action.",
    );
  });

  test("suppression reasons map to merchant words, sorted by count", () => {
    assert.equal(suppressedReasonLabel("COOLDOWN_ACTIVE"), "A recent change is still settling");
    assert.equal(suppressedReasonLabel("SOME_NEW_CODE"), "Some new code");
    assert.deepEqual(suppressedReasonRows(quiet().suppressed_reasons), [
      "Within normal range × 120",
      "A recent change is still settling × 20",
    ]);
  });
});

describe("daily review and headers", () => {
  test("the daily review reuses the shared gate wording", () => {
    assert.equal(
      dailyReviewLine({ decision: "SUPPRESSED", reason_code: "BELOW_THRESHOLD", gate: {} }),
      "Daily review — on track, no changes needed.",
    );
    assert.equal(
      dailyReviewLine({ decision: "TRIGGERED", reason_code: "THRESHOLD_EXCEEDED", gate: {} }),
      "Daily review — Margvia took a closer look.",
    );
    assert.equal(
      dailyReviewLine({
        decision: "SUPPRESSED",
        reason_code: "GOAL_NOT_AFFECTED",
        gate: { reason: "no active goal" },
      }),
      "Daily review — skipped because no goal was active.",
    );
  });

  test("day headers show the virtual date in UTC when the feed carries one", () => {
    const day: CausalFeedDay = {
      day: 3,
      date: "2026-08-24T00:00:00Z",
      cycles: [cycle()],
      quiet: quiet(),
      daily_review: null,
    };
    assert.equal(dayHeader(day), "Day 3 — Mon 24 Aug");
    assert.equal(dayHeader({ ...day, date: null }), "Day 3");
    assert.equal(dayCountsLine(day), "1 situation · 46 quiet events");
    assert.equal(
      dayCountsLine({ ...day, cycles: [], quiet: null }),
      null,
    );
  });

  test("times render in UTC with a 23-hour clock", () => {
    assert.equal(timeOfDayUtc("2026-08-22T14:32:00Z"), "14:32");
    assert.equal(timeOfDayUtc("2026-08-22T00:05:00Z"), "00:05");
    assert.equal(timeOfDayUtc("not-a-date"), null);
    assert.equal(timeOfDayUtc(null), null);
  });

  test("the journal totals line reports the whole week's evidence", () => {
    assert.equal(
      journalTotalsLine({
        events: 328,
        detector_runs: 2296,
        cycles: 40,
        material_cycles: 6,
        merchant_caused_events: 3,
      }),
      "328 events · 2,296 evaluations · 6 situations raised · 3 injected by you",
    );
    assert.equal(
      journalTotalsLine({
        events: 1,
        detector_runs: 1,
        cycles: 1,
        material_cycles: 1,
        merchant_caused_events: 0,
      }),
      "1 event · 1 evaluation · 1 situation raised",
    );
  });
});
