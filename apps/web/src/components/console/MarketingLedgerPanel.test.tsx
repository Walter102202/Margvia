import assert from "node:assert/strict";

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, test, vi } from "vitest";

import MarketingLedgerPanel from "./MarketingLedgerPanel";

const apiState = vi.hoisted(() => ({
  ledger: {
    goal_id: "goal_1",
    goal_version: 1,
    baseline_missing: false,
    maximum_marketing_spend: 300,
    spent: 42,
    remaining: 258,
    lines: [
      {
        campaign_id: "cmp_active_skin_ritual",
        name: "Skin Ritual VIP Preview",
        origin: "inherited",
        status: "active",
        spend_at_activation: 18,
        spend_now: 60,
        spend_since_activation: 42,
        decision: {
          kind: "kept_at_activation",
          action_id: null,
          workflow_run_id: "run_activation",
          incident_id: null,
        },
      },
      {
        campaign_id: "cmp_hist_spring_glow",
        name: "Spring Glow Skincare Push",
        origin: "inherited",
        status: "ended",
        spend_at_activation: 45,
        spend_now: 45,
        spend_since_activation: 0,
        decision: null,
      },
    ],
  } as Record<string, unknown>,
  error: undefined as { status: number; detail: string } | undefined,
}));

vi.mock("@/lib/api", () => ({
  useMarketingLedger: () => ({
    data: apiState.error ? undefined : apiState.ledger,
    error: apiState.error,
    isLoading: false,
    isValidating: false,
    mutate: vi.fn(),
  }),
  ApiError: class ApiError extends Error {
    status = 0;
    detail: unknown = null;
  },
}));

afterEach(() => {
  apiState.error = undefined;
  cleanup();
});

describe("Marketing ledger", () => {
  test("names the campaign that spent the goal's budget and the decision behind it", () => {
    render(<MarketingLedgerPanel goalId="goal_1" />);

    assert.ok(screen.getByRole("heading", { name: "Where the budget went" }));
    assert.ok(screen.getByText("Skin Ritual VIP Preview"));
    assert.ok(screen.getByText("Running when the goal started"));
    assert.ok(screen.getByText("Kept running by Margvia at activation"));
    assert.ok(screen.getByText("$42.00"));
    assert.ok(screen.getByText("$42.00 of $300.00"));
  });

  test("keeps campaigns that spent nothing since activation out of the charges", () => {
    render(<MarketingLedgerPanel goalId="goal_1" />);

    assert.equal(screen.queryByText("Spring Glow Skincare Push"), null);
    assert.ok(
      screen.getByText(/1 campaign spent nothing since the goal started/i),
    );
  });

  test("links a decision that came from an incident to its decision page", () => {
    apiState.ledger = {
      ...apiState.ledger,
      lines: [
        {
          campaign_id: "cmp_bleeding",
          name: "VIP Preview",
          origin: "inherited",
          status: "paused",
          spend_at_activation: 18,
          spend_now: 60,
          spend_since_activation: 42,
          decision: {
            kind: "paused",
            action_id: "act_1",
            workflow_run_id: "run_1",
            incident_id: "inc_campaign_1",
          },
        },
      ],
    };
    render(<MarketingLedgerPanel goalId="goal_1" />);

    const link = screen.getByRole("link", { name: "Paused by Margvia" });
    assert.equal(link.getAttribute("href"), "/console/decisions/inc_campaign_1");
  });

  test("links a strategic decision to the run that made it", () => {
    // A campaign kept at activation was decided on by the goal-activation run,
    // which has no incident behind it (PRD 9.2 point 5). That run IS a decision
    // page — its workflow_run_id is the decision id — so "Kept running by
    // Margvia at activation" must lead somewhere, not sit as dead text.
    apiState.ledger = {
      ...apiState.ledger,
      lines: [
        {
          campaign_id: "cmp_active_skin_ritual",
          name: "Skin Ritual VIP Preview",
          origin: "inherited",
          status: "active",
          spend_at_activation: 18,
          spend_now: 60,
          spend_since_activation: 42,
          decision: {
            kind: "kept_at_activation",
            action_id: null,
            workflow_run_id: "run_activation",
            incident_id: null,
          },
        },
      ],
    };
    render(<MarketingLedgerPanel goalId="goal_1" />);

    const link = screen.getByRole("link", {
      name: "Kept running by Margvia at activation",
    });
    assert.equal(link.getAttribute("href"), "/console/decisions/run_activation");
  });

  test("prefers the incident page when the decision has both ids", () => {
    apiState.ledger = {
      ...apiState.ledger,
      lines: [
        {
          campaign_id: "cmp_bleeding",
          name: "VIP Preview",
          origin: "inherited",
          status: "paused",
          spend_at_activation: 18,
          spend_now: 60,
          spend_since_activation: 42,
          decision: {
            kind: "paused",
            action_id: "act_1",
            workflow_run_id: "run_1",
            incident_id: "inc_campaign_1",
          },
        },
      ],
    };
    render(<MarketingLedgerPanel goalId="goal_1" />);

    const link = screen.getByRole("link", { name: "Paused by Margvia" });
    assert.equal(link.getAttribute("href"), "/console/decisions/inc_campaign_1");
  });

  test("stays plain text when the decision leads nowhere", () => {
    apiState.ledger = {
      ...apiState.ledger,
      lines: [
        {
          campaign_id: "cmp_created",
          name: "Margvia Weekend Push",
          origin: "created_by_margvia",
          status: "active",
          spend_at_activation: 0,
          spend_now: 25,
          spend_since_activation: 25,
          decision: {
            kind: "created",
            action_id: "act_2",
            workflow_run_id: null,
            incident_id: null,
          },
        },
      ],
    };
    render(<MarketingLedgerPanel goalId="goal_1" />);

    assert.equal(screen.queryByRole("link", { name: "Created by Margvia" }), null);
    // "Created by Margvia" is also the origin badge, so count both plain nodes
    // rather than asserting on one: what matters is that neither is a link.
    assert.equal(screen.getAllByText("Created by Margvia").length, 2);
  });

  test("never calls money spent after activation a charge from before the goal", () => {
    // Every rendered line spent since activation by construction (the zero
    // lines are filtered out), so no line may be described as older spend.
    // Reachable state: the activation run did not end SUCCESS, so the ledger
    // attributes no decision to a campaign that is charging the goal anyway.
    apiState.ledger = {
      ...apiState.ledger,
      lines: [
        {
          campaign_id: "cmp_active_skin_ritual",
          name: "Skin Ritual VIP Preview",
          origin: "inherited",
          status: "active",
          spend_at_activation: 18,
          spend_now: 60,
          spend_since_activation: 42,
          decision: null,
        },
      ],
    };
    render(<MarketingLedgerPanel goalId="goal_1" />);

    assert.ok(screen.getByText("Skin Ritual VIP Preview"));
    assert.equal(screen.queryByText(/before the goal started/i), null);
    assert.equal(screen.queryByText(/no decision needed/i), null);
    assert.ok(screen.getByText(/no Margvia decision recorded/i));
  });

  test("says plainly when nothing has been spent since the goal started", () => {
    apiState.ledger = { ...apiState.ledger, spent: 0, remaining: 300, lines: [] };
    render(<MarketingLedgerPanel goalId="goal_1" />);

    assert.ok(screen.getByText("No marketing spend since the goal started."));
  });

  test("warns when the goal predates the per-campaign baseline", () => {
    apiState.ledger = { ...apiState.ledger, baseline_missing: true };
    render(<MarketingLedgerPanel goalId="goal_1" />);

    assert.ok(screen.getByText(/lifetime campaign spend/i));
  });

  test("shows the failure instead of an empty ledger", () => {
    apiState.error = { status: 503, detail: "temporarily unavailable" };
    render(<MarketingLedgerPanel goalId="goal_1" />);

    assert.ok(screen.getByText(/cannot load this information right now/i));
  });
});
