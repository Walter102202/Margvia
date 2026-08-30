import assert from "node:assert/strict";

import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach } from "vitest";
import { describe, test } from "vitest";

import {
  aggregateBusinessActivity,
  businessErrorMessage,
  type DetectorRunDoc,
  storyStage,
  type LabAggregate,
  type RawEventDoc,
} from "@/lib/lab";
import type { BusinessStory, ScenarioRun } from "@/lib/types";
import BusinessActivity from "./BusinessActivity";
import RunStory from "./RunStory";

afterEach(cleanup);

test("turns technical scenario failures into merchant guidance", () => {
  assert.equal(
    businessErrorMessage(
      "NO_ACTIVE_GOAL: detector run suppressed with GOAL_NOT_AFFECTED (PRD 13.2)",
    ),
    "Prepare this scenario first. Margvia needs an active goal to decide whether and how it may act.",
  );
  assert.equal(
    businessErrorMessage("Traceback: detector_worker failed for run_123"),
    "Margvia could not complete this request. Open Technical details to inspect the cause.",
  );
});

const run = {
  scenario_run_id: "run_1",
  scenario_id: "inventory_risk",
  status: "running",
  current_index: 0,
  total_entries: 9,
} as ScenarioRun;

function aggregate(patch: Partial<LabAggregate> = {}): LabAggregate {
  return {
    incidents: [],
    eventsById: {},
    generatedEventIds: new Set(),
    detectorRuns: [],
    signals: [],
    agentRuns: [],
    modelCalls: [],
    actions: [],
    verifications: [],
    traceRefs: [],
    incidentByCorrelation: {},
    totals: {
      modelCallCount: 0,
      toolCallCount: 0,
      estimatedCostUsd: 0,
      callsWithoutUsage: 0,
      callsWithoutPricing: 0,
      tokens: {
        prompt_tokens: 0,
        candidate_tokens: 0,
        cached_content_tokens: 0,
        tool_use_prompt_tokens: 0,
        thought_tokens: 0,
        total_tokens: 0,
      },
    },
    ...patch,
  };
}

describe("per-story stage", () => {
  const ownStory = { decision_id: "inc_1" } as BusinessStory;

  test("advances only on the story's own persisted artifacts", () => {
    assert.equal(storyStage(ownStory, aggregate()), "Situation found");
    assert.equal(
      storyStage(
        ownStory,
        aggregate({
          agentRuns: [{ incident_id: "inc_1", selected_plan_id: "plan_1" }] as never,
        }),
      ),
      "Decision made",
    );
    assert.equal(
      storyStage(
        ownStory,
        aggregate({ actions: [{ incident_id: "inc_1", status: "SUCCESS" }] as never }),
      ),
      "Change live",
    );
    assert.equal(
      storyStage(
        ownStory,
        aggregate({
          verifications: [{ incident_id: "inc_1", outcome: "SUCCESS" }] as never,
        }),
      ),
      "Result measured",
    );
  });

  test("another incident's progress never advances this story", () => {
    const otherIncidentProgress = aggregate({
      agentRuns: [{ incident_id: "inc_2", selected_plan_id: "plan_2" }] as never,
      actions: [{ incident_id: "inc_2", status: "SUCCESS" }] as never,
      verifications: [{ incident_id: "inc_2", outcome: "SUCCESS" }] as never,
    });

    assert.equal(storyStage(ownStory, otherIncidentProgress), "Situation found");
  });
});

function event(
  eventId: string,
  eventType: RawEventDoc["event_type"],
  minute: number,
  payload: Record<string, unknown>,
): RawEventDoc {
  return {
    event_id: eventId,
    event_type: eventType,
    store_id: "demo_store",
    entity_ids: [],
    occurred_at: new Date(Date.UTC(2026, 7, 22, 12, minute)).toISOString(),
    source: "scenario",
    correlation_id: eventId,
    root_trigger_id: eventId,
    causation_ref: null,
    trace_context: null,
    payload,
  };
}

test("turns many raw events into two business activity sentences", () => {
  const quantities = [5, 5, 4, 4, 4, 4];
  const minutes = [0, 2, 4, 6, 8, 12];
  const events = quantities.map((quantity, index) =>
    event(`evt_order_${index}`, "order.created", minutes[index], {
      items: [{ sku: "HAIR-OIL-100", quantity }],
    }),
  );
  events.push(
    event("evt_damage", "inventory.adjusted", 13, {
      sku: "HAIR-OIL-100",
      delta: -8,
      reason: "damaged_shipment",
    }),
  );

  const activity = aggregateBusinessActivity(events, {
    "HAIR-OIL-100": "Silk Finish Hair Oil",
  });

  assert.deepEqual(
    activity.map((item) => item.text),
    [
      "Customers purchased 26 units of Silk Finish Hair Oil in 12 minutes.",
      "8 units were removed after a damaged shipment.",
    ],
  );
});

test("keeps repeated purchases, sessions, and checkouts in their virtual day", () => {
  const dayOneOrder = event("evt_order_day_1", "order.created", 0, {
    items: [{ sku: "HAIR-OIL-100", quantity: 2 }],
  });
  const dayTwoOrder = {
    ...event("evt_order_day_2", "order.created", 0, {
      items: [{ sku: "HAIR-OIL-100", quantity: 3 }],
    }),
    occurred_at: "2026-08-23T12:00:00.000Z",
  };
  const dayOneSession = event("evt_session_day_1", "session.completed", 1, {
    converted: false,
  });
  const dayTwoSession = {
    ...event("evt_session_day_2", "session.completed", 1, { converted: true }),
    occurred_at: "2026-08-23T12:01:00.000Z",
  };
  const dayOneCheckout = event("evt_checkout_day_1", "checkout.abandoned", 2, {
    abandon_reason: "shipping_cost",
  });
  const dayTwoCheckout = {
    ...event("evt_checkout_day_2", "checkout.completed", 2, {}),
    occurred_at: "2026-08-23T12:02:00.000Z",
  };

  const activity = aggregateBusinessActivity(
    [
      dayOneOrder,
      dayTwoOrder,
      dayOneSession,
      dayTwoSession,
      dayOneCheckout,
      dayTwoCheckout,
    ],
    { "HAIR-OIL-100": "Silk Finish Hair Oil" },
    { bucketByDayFrom: "2026-08-22T00:00:00.000Z" },
  );

  assert.deepEqual(
    activity.filter((item) => item.activityId.startsWith("purchases:"))
      .map((item) => ({ text: item.text, sources: item.sourceEventIds })),
    [
      {
        text: "Customers purchased 2 units of Silk Finish Hair Oil.",
        sources: ["evt_order_day_1"],
      },
      {
        text: "Customers purchased 3 units of Silk Finish Hair Oil.",
        sources: ["evt_order_day_2"],
      },
    ],
  );
  assert.deepEqual(
    activity.filter((item) => item.activityId.startsWith("sessions:"))
      .map((item) => item.text),
    [
      "1 shopping session completed; 0 resulted in a purchase.",
      "1 shopping session completed; 1 resulted in a purchase.",
    ],
  );
  assert.deepEqual(
    activity.filter((item) => item.activityId.startsWith("checkout:"))
      .map((item) => item.text),
    [
      "0 checkouts completed and 1 checkout was abandoned, most often because of shipping cost.",
      "1 checkout completed and 0 checkouts were abandoned.",
    ],
  );
});

test("shows a live storefront purchase on its business day and time", () => {
  const purchase: RawEventDoc = {
    ...event("evt_storefront_purchase", "order.created", 0, {
      items: [{ sku: "HAIR-CONDITIONER-250", quantity: 1 }],
    }),
    occurred_at: "2026-08-23T09:09:00.000Z",
    source: "storefront",
    source_context: { surface: "product_detail" },
  };

  render(
    <RunStory
      run={{
        ...run,
        scenario_id: "weekly_autopilot",
        injected_events: [],
        virtual_start: "2026-08-22T08:00:00.000Z",
      }}
      aggregate={aggregate({
        eventsById: { [purchase.event_id]: purchase },
      })}
      decisions={[]}
      goalSource="Increase revenue while protecting margin."
      productNamesBySku={{
        "HAIR-CONDITIONER-250": "Argan Repair Conditioner",
      }}
    />,
  );

  const dayTwo = screen.getByRole("heading", { name: "Day 2" }).closest("section");
  assert.ok(dayTwo);
  assert.ok(within(dayTwo).getByText("09:09"));
  assert.ok(
    within(dayTwo).getByText("Customers purchased 1 unit of Argan Repair Conditioner."),
  );
});

test("keeps post-midnight scenario flow in its authored day and live 04:00 activity visible", () => {
  const lateScenarioOrder: RawEventDoc = {
    ...event("evt_late_scenario", "order.created", 0, {
      items: [{ sku: "HAIR-OIL-100", quantity: 2 }],
    }),
    occurred_at: "2026-08-23T01:00:00.000Z",
    source_context: { scenario: true, scenario_day: 1 },
  };
  const liveOrder: RawEventDoc = {
    ...event("evt_live_04", "order.created", 0, {
      items: [{ sku: "HAIR-OIL-100", quantity: 1 }],
    }),
    occurred_at: "2026-08-23T04:00:00.000Z",
    source_context: { surface: "product_detail" },
  };

  const activity = aggregateBusinessActivity(
    [lateScenarioOrder, liveOrder],
    { "HAIR-OIL-100": "Silk Finish Hair Oil" },
    { bucketByDayFrom: "2026-08-22T00:00:00.000Z" },
  );
  const purchases = activity.filter((item) => item.activityId.startsWith("purchases:"));

  assert.deepEqual(
    purchases.map((item) => ({ occurredAt: item.occurredAt, day: item.day })),
    [
      { occurredAt: "2026-08-23T01:00:00.000Z", day: 1 },
      { occurredAt: "2026-08-23T04:00:00.000Z", day: undefined },
    ],
  );
});

test("weekly activity keeps all seven day chapters and places reversals in their day", () => {
  render(
    <BusinessActivity
      items={[
        {
          activityId: "activity_1",
          occurredAt: "2026-08-22T12:00:00Z",
          text: "Customers purchased 10 units.",
          sourceEventIds: ["evt_1"],
        },
      ]}
      weekly
      totalDays={7}
      virtualStart="2026-08-22T00:00:00Z"
      stories={[
        {
          decision_id: "inc_3",
          story_id: "inc_3",
          opened_at: "2026-08-24T08:00:00Z",
          status: "Change reversed",
          headline: "The storefront change reduced conversion and was reversed",
        } as BusinessStory,
      ]}
    />,
  );

  assert.ok(screen.getByRole("heading", { name: "Day 1" }));
  assert.ok(screen.getByRole("heading", { name: "Day 7" }));
  assert.ok(screen.getByText("The storefront change reduced conversion and was reversed"));
});

test("every activity line and story shows its time of day in UTC", () => {
  render(
    <BusinessActivity
      items={[
        {
          activityId: "activity_1",
          occurredAt: "2026-08-22T12:04:00Z",
          text: "Customers purchased 10 units.",
          sourceEventIds: ["evt_1"],
        },
      ]}
      weekly
      totalDays={7}
      virtualStart="2026-08-22T00:00:00Z"
      stories={[
        {
          decision_id: "inc_3",
          story_id: "inc_3",
          opened_at: "2026-08-24T08:30:00Z",
          status: "Change reversed",
          headline: "The storefront change reduced conversion and was reversed",
        } as BusinessStory,
      ]}
    />,
  );

  assert.ok(screen.getByText("12:04"));
  assert.ok(screen.getByText("08:30"));
});

function reviewGate(patch: Partial<DetectorRunDoc> = {}): DetectorRunDoc {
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
    correlation_id: "corr_gate_1",
    root_trigger_id: "evt_review_1",
    evaluated_at: "2026-08-23T00:00:00+00:00",
    ...patch,
  };
}

test("pairs each daily review with its gate outcome and pins it to its day", () => {
  const reviewEvent = {
    ...event("evt_review_1", "goal.daily_review_due", 0, {
      goal_id: "goal_1",
      virtual_day: 1,
    }),
    occurred_at: "2026-08-23T00:00:00.000Z",
  };

  const activity = aggregateBusinessActivity([reviewEvent], {}, {
    bucketByDayFrom: "2026-08-22T00:00:00.000Z",
    detectorRuns: [
      reviewGate({ decision: "TRIGGERED", reason_code: "THRESHOLD_EXCEEDED" }),
    ],
  });

  assert.equal(activity.length, 1);
  assert.equal(activity[0].text, "Daily review — Margvia took a closer look.");
  assert.equal(activity[0].kind, "daily_review");
  assert.equal(activity[0].day, 1);
  assert.deepEqual(activity[0].sourceEventIds, ["evt_review_1"]);
});

test("a daily review with no recorded gate run reads as in progress", () => {
  const reviewEvent = event("evt_review_1", "goal.daily_review_due", 0, {
    goal_id: "goal_1",
    virtual_day: 2,
  });

  const activity = aggregateBusinessActivity([reviewEvent], {}, {});

  assert.equal(activity[0].text, "Daily review — Margvia is checking in.");
  assert.equal(activity[0].kind, "daily_review");
  assert.equal(activity[0].day, 2);
});

test("the weekly grid shows the daily review on the day it reviewed", () => {
  render(
    <BusinessActivity
      items={[
        {
          activityId: "review:evt_review_1",
          occurredAt: "2026-08-23T00:00:00Z",
          text: "Daily review — on track, no changes needed.",
          sourceEventIds: ["evt_review_1"],
          kind: "daily_review",
          day: 1,
        },
      ]}
      weekly
      totalDays={7}
      virtualStart="2026-08-22T00:00:00Z"
    />,
  );

  const dayOne = screen.getByRole("heading", { name: "Day 1" }).closest("section");
  assert.ok(dayOne, "the review renders inside its own day card");
  assert.match(dayOne.textContent ?? "", /Daily review — on track, no changes needed\./);
  assert.match(dayOne.textContent ?? "", /00:00/, "the review instant is shown");
  const dayTwo = screen.getByRole("heading", { name: "Day 2" }).closest("section");
  assert.ok(dayTwo);
  assert.doesNotMatch(dayTwo.textContent ?? "", /Daily review/);
});

test("weekly days render as fixed-height cards that scroll internally", () => {
  render(
    <BusinessActivity
      items={[]}
      weekly
      totalDays={7}
      virtualStart="2026-08-22T00:00:00Z"
    />,
  );

  const dayOne = screen.getByRole("heading", { name: "Day 1" }).closest("section");
  assert.ok(dayOne, "each day is its own card");
  assert.match(dayOne.className, /h-\d+/, "day cards have a fixed height");
  const body = dayOne.querySelector("div");
  assert.ok(body);
  assert.match(body.className, /overflow-y-auto/, "day bodies scroll internally");
});

function story(id: string, headline: string): BusinessStory {
  return {
    decision_id: id,
    story_id: id,
    kind: "incident",
    day_index: null,
    opened_at: "2026-08-22T10:00:00Z",
    status: "Evaluating options",
    headline,
    category: "Inventory",
    goal_relevance: {
      relationship: "direct",
      objective_or_constraint: "risk_constraints.maximum_stockout_probability_after_action",
      explanation: "Projected availability exceeds the goal's accepted stockout-risk limit.",
      estimated_goal_impact: 100,
      impact_calculation: {},
      action_authorized: true,
    },
    what_happened: `${headline} — what happened.`,
    business_impact: `${headline} — why it matters.`,
    decision: {
      selected_action: null,
      affected_entity: null,
      before_value: null,
      after_value: null,
      duration: null,
      expected_effect: null,
      why_selected: null,
      goal_constraints_protected: [],
      alternatives_considered: [],
      fallback: null,
    },
    actions: [],
    outcome: null,
    next_check: null,
    supporting_metrics: [],
  } as BusinessStory;
}

test("shows up to three selectable stories and links to the rest", async () => {
  const { default: userEvent } = await import("@testing-library/user-event");
  const user = userEvent.setup();
  render(
    <RunStory
      run={{
        ...run,
        scenario_id: "weekly_autopilot",
        injected_events: [],
        virtual_start: "2026-08-22T00:00:00Z",
      }}
      aggregate={aggregate()}
      decisions={[
        story("inc_1", "Hair Oil may sell out before the goal ends"),
        story("inc_2", "Gross margin is slipping below the goal's minimum"),
        story("inc_3", "The active campaign is losing money"),
        story("inc_4", "Checkout abandonment is rising"),
      ]}
      goalSource="Increase revenue while protecting margin."
      productNamesBySku={{}}
    />,
  );

  const options = screen.getAllByRole("button", { name: /goal ends|minimum|losing money/ });
  assert.equal(options.length, 3, "at most three stories are offered");
  assert.equal(screen.queryByRole("button", { name: /Checkout abandonment/ }), null);
  assert.ok(screen.getByRole("link", { name: /all 4 decisions/i }));

  assert.ok(screen.getByText("Hair Oil may sell out before the goal ends — what happened."));
  await user.click(
    screen.getByRole("button", { name: /Gross margin is slipping below the goal's minimum/ }),
  );
  assert.ok(
    screen.getByText("Gross margin is slipping below the goal's minimum — what happened."),
  );
});

test("a strategic decision is never counted or staged as a situation", () => {
  render(
    <RunStory
      run={{ ...run, injected_events: [], virtual_start: "2026-08-22T00:00:00Z" }}
      aggregate={aggregate()}
      decisions={[
        {
          ...story("run_activation01", "Vitamin C Serum's discount changed from 0% to 8%"),
          kind: "goal_activation",
          status: "Measuring results",
        },
        story("inc_1", "Hair Oil may sell out before the goal ends"),
      ]}
      goalSource="Increase revenue while protecting margin."
      productNamesBySku={{}}
    />,
  );

  // A strategic decision carries no incident id, so every artifact join in
  // `storyStage` misses it: staged here, a change that is already live would
  // read "Situation found" and inflate the in-flight situation count.
  assert.equal(screen.queryByText(/discount changed from 0% to 8%/), null);
  assert.ok(
    screen.getByText(
      "The scenario is running. Margvia is watching your business — 1 situation in flight; " +
        "“Hair Oil may sell out before the goal ends” has reached “Situation found”.",
    ),
  );
  // The decisions link still counts every decision the Console lists.
  assert.ok(screen.getByRole("link", { name: /all 2 decisions/i }));
});

test("the stage rail is scoped and labeled to the selected story", async () => {
  const { default: userEvent } = await import("@testing-library/user-event");
  const user = userEvent.setup();
  render(
    <RunStory
      run={{ ...run, injected_events: [], virtual_start: "2026-08-22T00:00:00Z" }}
      aggregate={aggregate({
        actions: [{ incident_id: "inc_1", status: "SUCCESS" }] as never,
      })}
      decisions={[
        story("inc_1", "Hair Oil may sell out before the goal ends"),
        story("inc_2", "Gross margin is slipping below the goal's minimum"),
      ]}
      goalSource="Increase revenue while protecting margin."
      productNamesBySku={{}}
    />,
  );

  const rail = screen.getByRole("navigation", {
    name: "Progress of “Hair Oil may sell out before the goal ends”",
  });
  assert.equal(
    within(rail).getByText("Change live").closest("li")?.getAttribute("aria-current"),
    "step",
    "the selected story's own successful action puts it at Change live",
  );

  await user.click(
    screen.getByRole("button", { name: /Gross margin is slipping below the goal's minimum/ }),
  );
  const otherRail = screen.getByRole("navigation", {
    name: "Progress of “Gross margin is slipping below the goal's minimum”",
  });
  assert.equal(
    within(otherRail).getByText("Situation found").closest("li")?.getAttribute("aria-current"),
    "step",
    "the other story's chain has only reached Situation found",
  );
});

test("the running sentence reports in-flight situations, never a global stage", () => {
  render(
    <RunStory
      run={{ ...run, injected_events: [], virtual_start: "2026-08-22T00:00:00Z" }}
      aggregate={aggregate()}
      decisions={[
        story("inc_1", "Hair Oil may sell out before the goal ends"),
        {
          ...story("inc_2", "The VIP campaign change was blocked"),
          status: "Blocked — needs your review",
        },
      ]}
      goalSource="Increase revenue while protecting margin."
      productNamesBySku={{}}
    />,
  );

  assert.ok(
    screen.getByText(
      "The scenario is running. Margvia is watching your business — 1 situation in flight; " +
        "“Hair Oil may sell out before the goal ends” has reached “Situation found”.",
    ),
  );
});

test("tells the merchant business time keeps running on an extended run", () => {
  render(
    <RunStory
      run={{
        ...run,
        status: "extended",
        injected_events: [],
        virtual_start: "2026-08-22T00:00:00Z",
      }}
      aggregate={aggregate()}
      decisions={[]}
      goalSource="Increase revenue while protecting margin."
      productNamesBySku={{}}
    />,
  );

  assert.ok(
    screen.getByText(
      "The simulated week is over, but business time keeps running — Margvia stays on watch.",
    ),
  );
});

test("shows the operating summary as the final goal report", () => {
  render(
    <RunStory
      run={{
        ...run,
        status: "completed",
        injected_events: [],
        virtual_start: "2026-08-22T00:00:00Z",
      }}
      aggregate={aggregate()}
      decisions={[]}
      goalSource="Increase revenue while protecting margin."
      productNamesBySku={{}}
      operatingSummarySentence="The revenue goal finished on track with no unresolved situations."
    />,
  );

  assert.ok(screen.getByText("Final goal report"));
  assert.ok(screen.getByRole("heading", {
    name: "The revenue goal finished on track with no unresolved situations.",
  }));
});
