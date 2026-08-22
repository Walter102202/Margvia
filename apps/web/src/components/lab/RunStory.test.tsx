import assert from "node:assert/strict";

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach } from "vitest";
import { describe, test } from "vitest";

import {
  aggregateBusinessActivity,
  businessErrorMessage,
  businessStage,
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
      callsWithoutCost: 0,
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

describe("live business stage", () => {
  test("advances only when authoritative artifacts exist", () => {
    assert.equal(businessStage(run, aggregate(), []), "Business activity");
    assert.equal(
      businessStage(run, aggregate({ signals: [{ signal_id: "sig_1" }] as never }), []),
      "Situation found",
    );
    assert.equal(
      businessStage(
        run,
        aggregate({ agentRuns: [{ selected_plan_id: "plan_1" }] as never }),
        [],
      ),
      "Decision made",
    );
    assert.equal(
      businessStage(
        run,
        aggregate({ actions: [{ status: "SUCCESS" }] as never }),
        [],
      ),
      "Change live",
    );
    assert.equal(
      businessStage(
        run,
        aggregate({ verifications: [{ outcome: "SUCCESS" }] as never }),
        [],
      ),
      "Result measured",
    );
    assert.equal(
      businessStage(run, aggregate(), [{ decision_id: "inc_1" }] as BusinessStory[]),
      "Situation found",
    );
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
