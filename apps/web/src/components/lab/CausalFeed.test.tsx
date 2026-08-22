import assert from "node:assert/strict";

import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, test } from "vitest";

import type { CausalFeed as CausalFeedPayload } from "@/lib/causal-feed";
import type { BusinessClock, BusinessStory } from "@/lib/types";

import CausalFeed from "./CausalFeed";

afterEach(cleanup);

const clock: BusinessClock = {
  mode: "running",
  now: "2026-08-24T09:00:00Z",
  until: null,
  day: 3,
  total_days: 7,
  speed: 1008,
  scenario_id: "weekly_autopilot",
  scenario_run_id: "run_1",
  virtual_start: "2026-08-22T00:00:00Z",
};

const story = {
  decision_id: "inc_1",
  story_id: "inc_1",
  headline: "Silk Finish Hair Oil may sell out before the goal ends",
  status: "Taking action",
} as BusinessStory;

function feed(patch: Partial<CausalFeedPayload> = {}): CausalFeedPayload {
  return {
    run_id: "run_1",
    scenario_id: "weekly_autopilot",
    status: "running",
    virtual_start: "2026-08-22T00:00:00Z",
    total_days: 7,
    business_clock: clock,
    totals: {
      events: 328,
      detector_runs: 2296,
      cycles: 40,
      material_cycles: 2,
      merchant_caused_events: 3,
    },
    days: [
      {
        day: 1,
        date: "2026-08-22T00:00:00Z",
        cycles: [
          {
            correlation_id: "corr_1",
            root_trigger_id: "evt_1",
            business_at: "2026-08-22T14:32:00Z",
            merchant_caused: true,
            sandbox: { recipe_id: "inventory_shock", intensity: "medium" },
            trigger: {
              event_id: "evt_1",
              event_type: "inventory.adjusted",
              entity_ids: ["HAIR-OIL-100"],
              payload: { sku: "HAIR-OIL-100", delta: -8, reason: "damaged_shipment" },
            },
            // detector_name values are the wire truth — the persisted signal
            // types asserted by services/commerce_api/tests/test_causal_feed.py
            // (test_full_mixed_day), never the detector registry short names.
            detection: {
              evaluated_count: 7,
              triggered: [
                {
                  detector_name: "inventory_plan_at_risk",
                  decision: "TRIGGERED",
                  reason_code: "THRESHOLD_EXCEEDED",
                  observed_value: 0.12,
                  threshold_value: 0.05,
                  estimated_impact: 380,
                  goal_relevance: {
                    relationship: "direct",
                    objective_or_constraint:
                      "risk_constraints.maximum_stockout_probability_after_action",
                    explanation:
                      "Projected availability exceeds the goal's accepted stockout-risk limit.",
                  },
                },
              ],
              suppressed_reasons: { BELOW_THRESHOLD: 6 },
            },
            incident: {
              incident_id: "inc_1",
              status: "EXECUTING",
              severity: "high",
              signal_type: "inventory_plan_at_risk",
            },
            decision_id: "inc_1",
            actions: [
              {
                tool_name: "update_product_price",
                status: "SUCCESS",
                business_at: "2026-08-22T14:40:00Z",
              },
            ],
            verification: {
              metric: "stockout_probability",
              baseline_value: 0.12,
              observed_value: 0.03,
              outcome: "SUCCESS",
              business_at: "2026-08-22T20:40:00Z",
            },
            resolved_at: "2026-08-22T20:41:00Z",
          },
        ],
        quiet: {
          cycles: 20,
          events: 46,
          detector_runs: 140,
          merchant_caused_events: 3,
          suppressed_reasons: { BELOW_THRESHOLD: 120, COOLDOWN_ACTIVE: 20 },
        },
        daily_review: { decision: "SUPPRESSED", reason_code: "BELOW_THRESHOLD", gate: {} },
      },
      {
        day: 3,
        date: "2026-08-24T00:00:00Z",
        cycles: [
          {
            correlation_id: "corr_9",
            root_trigger_id: "evt_9",
            business_at: "2026-08-24T09:12:00Z",
            merchant_caused: false,
            sandbox: null,
            trigger: {
              event_id: "evt_9",
              event_type: "checkout.abandoned",
              entity_ids: [],
              payload: { abandon_reason: "shipping_cost" },
            },
            detection: {
              evaluated_count: 7,
              triggered: [
                {
                  detector_name: "checkout_friction_detected",
                  decision: "TRIGGERED",
                  reason_code: "THRESHOLD_EXCEEDED",
                  observed_value: 0.12,
                  threshold_value: 0.08,
                  estimated_impact: 210,
                  goal_relevance: null,
                },
              ],
              suppressed_reasons: {},
            },
            incident: {
              incident_id: "inc_9",
              status: "PLANNING",
              severity: "medium",
              signal_type: "checkout_friction_detected",
            },
            decision_id: "inc_9",
            actions: [],
            verification: null,
            resolved_at: null,
          },
        ],
        quiet: null,
        daily_review: null,
      },
    ],
    ...patch,
  };
}

function renderFeed(patch: Partial<CausalFeedPayload> = {}, stories: BusinessStory[] = [story]) {
  return render(
    <CausalFeed
      feed={feed(patch)}
      error={undefined}
      runStatus="running"
      stories={stories}
      productNamesBySku={{ "HAIR-OIL-100": "Silk Finish Hair Oil" }}
    />,
  );
}

test("groups the journal by day with virtual dates and per-day counts", () => {
  renderFeed();

  const dayOne = screen.getByRole("heading", { name: "Day 1 — Sat 22 Aug" }).closest("section");
  assert.ok(dayOne, "day 1 renders as its own block");
  assert.match(dayOne.textContent ?? "", /1 situation · 46 quiet events/);
  assert.ok(screen.getByRole("heading", { name: "Day 3 — Mon 24 Aug" }));
  assert.ok(
    screen.getByText("328 events · 2,296 evaluations · 2 situations raised · 3 injected by you"),
    "the section header carries the whole week's totals",
  );
});

test("a material cycle card tells the full causal story in merchant words", () => {
  renderFeed();
  const dayOne = screen.getByRole("heading", { name: "Day 1 — Sat 22 Aug" }).closest("section");
  assert.ok(dayOne);
  const card = within(dayOne).getByRole("article");

  assert.ok(within(card).getByText("14:32"), "the business time chip is shown");
  assert.ok(within(card).getByText("You caused this — Stock miscount"));
  assert.ok(
    within(card).getByText(
      "8 units of Silk Finish Hair Oil were removed from inventory after a damaged shipment.",
    ),
  );
  assert.ok(
    within(card).getByText(
      "Stockout probability 12% against the 5% limit. " +
        "Projected availability exceeds the goal's accepted stockout-risk limit.",
    ),
  );
  const decisionLink = within(card).getByRole("link", {
    name: "Silk Finish Hair Oil may sell out before the goal ends",
  });
  assert.equal(decisionLink.getAttribute("href"), "/console/decisions/inc_1");
  assert.ok(within(card).getByText("Taking action"), "the joined story's merchant status shows");
  assert.ok(within(card).getByText("Price adjustment — live at 14:40"));
  assert.ok(
    within(card).getByText(
      "The change worked — stockout probability moved from 0.12 to 0.03, measured at 20:40.",
    ),
  );
  assert.ok(within(card).getByText("This situation closed at 20:41."));
});

test("with no matching story the cycle falls back to incident-derived wording", () => {
  renderFeed({}, []);
  const dayThree = screen.getByRole("heading", { name: "Day 3 — Mon 24 Aug" }).closest("section");
  assert.ok(dayThree);
  const card = within(dayThree).getByRole("article");
  assert.ok(within(card).getByText("More customers are abandoning checkout"));
  assert.ok(within(card).getByText("Evaluating options"));
  assert.doesNotMatch(card.textContent ?? "", /checkout_friction_detected/);
});

test("quiet stretches read as vigilance and expand into the reasons", () => {
  renderFeed();
  assert.ok(
    screen.getByText(
      "46 events — Margvia evaluated all of them, including 3 you injected; nothing needed action.",
    ),
  );
  assert.ok(screen.getByText("Within normal range × 120"));
  assert.ok(screen.getByText("A recent change is still settling × 20"));
});

test("the daily review line reuses the shared gate wording", () => {
  renderFeed();
  assert.ok(screen.getByText("Daily review — on track, no changes needed."));
});

test("a ready run explains that the journal fills as the week unfolds", () => {
  render(
    <CausalFeed
      feed={feed({
        status: "ready",
        days: [],
        totals: {
          events: 0,
          detector_runs: 0,
          cycles: 0,
          material_cycles: 0,
          merchant_caused_events: 0,
        },
      })}
      error={undefined}
      runStatus="ready"
      stories={[]}
      productNamesBySku={{}}
    />,
  );
  assert.ok(
    screen.getByText(
      "The journal fills as the week unfolds — once the scenario starts, every event your " +
        "store produces is seen, weighed and answered here.",
    ),
  );
});
