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

const dailyReviewStory: BusinessStory = {
  ...inventoryStory,
  story_id: "run_review00001",
  decision_id: "run_review00001",
  kind: "daily_review",
  day_index: 3,
  headline: "Vitamin C Serum became the featured product",
  status: "Measuring results",
  category: "Strategy",
  what_happened: "Day 3 review compared $820.00 realized against a $1,200.00 pace.",
  business_impact: "Revenue is $380.00 behind the goal's pace.",
  supporting_metrics: [{ label: "Realized revenue", value: "$820.00" }],
  morning_brief: {
    brief_id: "brief_day3aaaaaa",
    business_date: "2026-08-25",
    day_index: 3,
    headline: "Day 3: revenue is behind pace — $820 against $1,200 expected.",
    paragraphs: ["Yesterday the store took $820.", "Margvia featured the serum."],
    generated_business_at: "2026-08-25T00:00:40+00:00",
    status: "SUCCESS",
  },
};

const failedBriefReviewStory: BusinessStory = {
  ...dailyReviewStory,
  story_id: "run_review00002",
  decision_id: "run_review00002",
  headline: "Day 4 review made no change",
  morning_brief: {
    brief_id: "brief_day4aaaaaa",
    business_date: "2026-08-26",
    day_index: 4,
    headline: "",
    paragraphs: [],
    generated_business_at: "2026-08-26T00:00:40+00:00",
    status: "FAILED_SCHEMA",
  },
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
    data: { decisions: [inventoryStory, campaignStory, dailyReviewStory], count: 3 },
    error: undefined,
    isLoading: false,
  }),
  useDecision: (decisionId: string | null | undefined) => {
    const data = [
      inventoryStory,
      campaignStory,
      dailyReviewStory,
      failedBriefReviewStory,
      olderActiveStory,
    ].find(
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

  assert.equal(document.querySelectorAll("#decision-result").length, 1);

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

test("labels a strategic run so it is not read as a detected situation", async () => {
  const user = userEvent.setup();
  render(<DecisionsWorkspace />);

  const review = screen.getByRole("button", { name: /Vitamin C Serum became the featured/i });
  assert.match(review.textContent ?? "", /Daily review · Day 3/);
  // An incident carries no kind chip: the inbox is still a list of situations.
  const incident = screen.getByRole("button", { name: /Hair Oil may sell out/i });
  assert.equal(/Daily review|Goal activation/.test(incident.textContent ?? ""), false);

  await user.click(review);

  assert.ok(
    screen.getByRole("heading", { name: "Vitamin C Serum became the featured product" }),
  );
  // No incident behind a strategic run, so no incident conversation to open.
  assert.equal(screen.queryByRole("heading", { name: "Your say in this decision" }), null);
});

test("puts the day's morning brief on the daily review that wrote it", async () => {
  const user = userEvent.setup();
  render(<DecisionsWorkspace />);

  await user.click(
    screen.getByRole("button", { name: /Vitamin C Serum became the featured/i }),
  );

  // The brief lived only in the dashboard's half-hour window and on the Goal
  // tab. The decision page is where a merchant asks "what happened on day 3",
  // and it showed the numbers without the sentence Margvia wrote about them.
  assert.ok(
    screen.getByText("Day 3: revenue is behind pace — $820 against $1,200 expected."),
  );
  assert.ok(screen.getByText("Margvia featured the serum."));
});

test("says a brief failed instead of quietly leaving the page blank", () => {
  render(<DecisionsWorkspace selectedDecisionId="run_review00002" />);

  assert.ok(screen.getByText(/could not write this brief/i));
});

test("an incident decision shows no morning brief", () => {
  render(<DecisionsWorkspace selectedDecisionId="inc_older_active" />);

  assert.equal(screen.queryByText(/Morning brief/i), null);
});
