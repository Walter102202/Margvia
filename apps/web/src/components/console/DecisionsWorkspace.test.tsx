import assert from "node:assert/strict";

import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, test, vi } from "vitest";

import type { BusinessStory } from "@/lib/types";
import { inventoryStory } from "@/test/narrative-fixtures";

import DecisionsWorkspace from "./DecisionsWorkspace";

const routerPush = vi.fn();

const campaignStory: BusinessStory = {
  ...inventoryStory,
  story_id: "inc_campaign",
  decision_id: "inc_campaign",
  headline: "VIP campaign is losing money",
  status: "Evaluating options",
  category: "Marketing",
  what_happened: "The campaign spent $140.00 and generated $20.38 in revenue.",
  business_impact:
    "Incremental profit is -$119.62, so continued spend would reduce goal performance.",
  decision: {
    ...inventoryStory.decision,
    selected_action: "Pause the VIP campaign before it spends more.",
    affected_entity: "VIP campaign",
  },
  actions: [],
  outcome: null,
  next_check: null,
  supporting_metrics: [{ label: "Incremental profit", value: "-$119.62" }],
};

const olderActiveStory: BusinessStory = {
  ...inventoryStory,
  story_id: "inc_older_active",
  decision_id: "inc_older_active",
  headline: "An older active situation still needs attention",
  status: "Measuring results",
};

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: routerPush }),
}));

vi.mock("@/lib/api", () => ({
  api: {
    submitIncidentMessage: vi.fn(),
    confirmGoalAmendment: vi.fn(),
    declineGoalAmendment: vi.fn(),
  },
  useDecisions: () => ({
    data: { decisions: [inventoryStory, campaignStory], count: 2 },
    error: undefined,
    isLoading: false,
  }),
  useDecision: (decisionId: string | null | undefined) => {
    const data = [inventoryStory, campaignStory, olderActiveStory].find(
      (story) => story.decision_id === decisionId,
    );
    return {
      data,
      error:
        decisionId === "inc_missing"
          ? { status: 404, detail: "decision does not exist" }
          : undefined,
      isLoading: !data && decisionId !== "inc_missing",
    };
  },
  useIncident: (incidentId: string) => ({
    data: { incident_id: incidentId, goal_version: 1, _version: 1 },
  }),
  useIncidentThread: (incidentId: string) => ({
    data: {
      incident_id: incidentId,
      requests: [],
      instructions: [],
      amendments: [],
      goal_revisions: [],
      turns: [],
      goal_comparisons: [],
      active_instruction_id: null,
      can_submit: true,
      allowed_directives: ["REQUEST_EXPLANATION"],
    },
    mutate: vi.fn(),
  }),
}));

afterEach(() => {
  cleanup();
  routerPush.mockReset();
});

test("keeps every decision visible while switching the complete story", async () => {
  const user = userEvent.setup();
  render(<DecisionsWorkspace />);

  assert.ok(screen.getByRole("heading", { name: "What Margvia is working on" }));
  assert.ok(screen.getByRole("button", { name: /Hair Oil may sell out/i }));
  assert.ok(screen.getByRole("button", { name: /VIP campaign is losing money/i }));
  assert.ok(
    screen.getByRole("heading", {
      name: "Silk Finish Hair Oil may sell out before the goal ends",
    }),
  );

  await user.click(screen.getByRole("button", { name: /VIP campaign is losing money/i }));

  assert.ok(screen.getByRole("heading", { name: "VIP campaign is losing money" }));
  assert.ok(screen.getAllByText(/-\$119\.62/).length >= 1);
  assert.equal(routerPush.mock.calls.at(-1)?.[0], "/console/decisions/inc_campaign");
});

test("opens a deep-linked decision even when it is outside the inbox page", () => {
  render(<DecisionsWorkspace selectedDecisionId="inc_older_active" />);

  assert.ok(
    screen.getByRole("heading", {
      name: "An older active situation still needs attention",
    }),
  );
});

test("shows a clear state for a missing deep-linked decision", () => {
  render(<DecisionsWorkspace selectedDecisionId="inc_missing" />);

  assert.ok(
    screen.getByText(
      "This decision is no longer available. Choose another situation from the inbox.",
    ),
  );
});
