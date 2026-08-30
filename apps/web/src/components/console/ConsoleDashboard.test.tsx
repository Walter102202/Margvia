import assert from "node:assert/strict";

import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";

import ConsoleDashboard from "./ConsoleDashboard";

vi.mock("./TickerValue", () => ({
  default: ({ value, format }: { value: number | null; format: (value: number) => string }) => (
    <span>{value === null ? "—" : format(value)}</span>
  ),
}));

const apiState = vi.hoisted(() => ({
  dashboardError: undefined as { status: number; detail: string } | undefined,
  operatingError: undefined as { status: number; detail: string } | undefined,
  businessClock: {
    mode: "real",
    now: "2026-08-22T00:30:00+00:00",
    day: null,
    total_days: null,
    speed: 1,
    scenario_id: null,
    scenario_run_id: null,
    virtual_start: null,
  } as Record<string, unknown>,
  decisions: [
    {
      decision_id: "inc_inventory_1",
      story_id: "inc_inventory_1",
      kind: "incident",
      day_index: null,
      status: "Evaluating options",
      headline: "Hair Oil may sell out before the goal ends",
      opened_at: "2026-08-22T00:15:00+00:00",
    },
  ] as Array<Record<string, unknown>>,
  lastDailyReview: null as Record<string, unknown> | null,
  changesSentence: null as string | null,
  morningBrief: null as Record<string, unknown> | null,
  todaysBriefId: null as string | null,
  outboundNotifications: [] as Array<Record<string, unknown>> | undefined,
}));

vi.mock("@/lib/api", () => {
  const dashboard = {
    store_id: "demo_store",
    as_of: "2026-08-22T00:30:00+00:00",
    get business_clock() {
      return apiState.businessClock;
    },
    state_version: 42,
    revenue_realized: 24404,
    baseline_forecast: 28000,
    current_forecast: 29100,
    revenue_lift: 1100,
    gross_margin_current: 0.42,
    gross_margin_projected: 0.43,
    marketing_spend: 120,
    remaining_budget: 180,
    stockout_risk: { at_risk_count: 0, skus: [] },
    autonomy: { mode: "autonomous_within_policy", goal_status: "active" },
    next_daily_review: "2026-08-23T00:00:00+00:00",
    get last_daily_review() {
      return apiState.lastDailyReview;
    },
    get morning_brief() {
      return apiState.morningBrief;
    },
    get todays_brief_id() {
      return apiState.todaysBriefId;
    },
    active_incidents: [
      {
        incident_id: "inc_inventory_1",
        signal_type: "inventory_plan_at_risk",
        severity: "high",
        status: "MONITORING",
        priority: 2,
        opened_at: "2026-08-22T00:15:00+00:00",
      },
    ],
    active_incident_count: 1,
    get outbound_notifications() {
      return apiState.outboundNotifications;
    },
    goal: {
      goal_id: "goal_1",
      source_text: "Maximize net revenue within policy.",
      status: "active",
      horizon: {
        start_at: "2026-08-22T00:00:00+00:00",
        end_at: "2026-08-29T00:00:00+00:00",
      },
    },
    model_call_count: 4,
    estimated_model_cost_usd: "0.0042",
  };
  const sales7 = {
    currency: "USD",
    start_date: "2026-08-16",
    end_date: "2026-08-22",
    categories: ["hair", "skin", "body"],
    days: Array.from({ length: 7 }, (_, index) => ({
      date: `2026-08-${String(16 + index).padStart(2, "0")}`,
      total_cents: (300 + index * 20) * 100,
      by_category_cents: {
        hair: (100 + index * 10) * 100,
        skin: 12000,
        body: (80 + index * 10) * 100,
      },
    })),
  };
  const sales30 = {
    currency: "USD",
    start_date: "2026-07-24",
    end_date: "2026-08-22",
    categories: ["hair", "skin", "body"],
    days: Array.from({ length: 30 }, (_, index) => ({
      date: new Date(Date.UTC(2026, 6, 24 + index)).toISOString().slice(0, 10),
      total_cents: 40000,
      by_category_cents: { hair: 15000, skin: 14000, body: 11000 },
    })),
  };

  return {
    useDashboard: () => ({
      data: dashboard,
      error: apiState.dashboardError,
      isLoading: false,
      isValidating: false,
      mutate: vi.fn(),
    }),
    useOperatingSummary: () => ({
      data: {
        goal_health: "on_track",
        goal_clause: "Your revenue goal is on track.",
        active_work_clause: "Margvia is handling one situation: Hair Oil may sell out before the goal ends.",
        sentence:
          "Your revenue goal is on track; Margvia is handling one situation: Hair Oil may sell out before the goal ends.",
        changes_sentence: apiState.changesSentence,
        changes_count: apiState.changesSentence ? 1 : 0,
        primary_story_id: "inc_inventory_1",
        primary_headline: "Hair Oil may sell out before the goal ends",
        active_story_count: 1,
        generated_at: "2026-08-22T00:30:00+00:00",
        evidence_refs: ["inc_inventory_1"],
      },
      error: apiState.operatingError,
      isLoading: false,
      isValidating: false,
      mutate: vi.fn(),
    }),
    useDecisions: () => ({
      data: { decisions: apiState.decisions, count: apiState.decisions.length },
      error: undefined,
      isLoading: false,
      isValidating: false,
      mutate: vi.fn(),
    }),
    useMarketingLedger: () => ({
      data: {
        goal_id: "goal_1",
        goal_version: 1,
        baseline_missing: false,
        maximum_marketing_spend: 300,
        spent: 120,
        remaining: 180,
        lines: [
          {
            campaign_id: "cmp_active_skin_ritual",
            name: "Skin Ritual VIP Preview",
            origin: "inherited",
            status: "active",
            spend_at_activation: 18,
            spend_now: 138,
            spend_since_activation: 120,
            decision: {
              kind: "kept_at_activation",
              action_id: null,
              workflow_run_id: "run_activation",
              incident_id: null,
            },
          },
        ],
      },
      error: undefined,
      isLoading: false,
      isValidating: false,
      mutate: vi.fn(),
    }),
    api: {
      pauseScenario: vi.fn(async () => ({})),
      runScenario: vi.fn(async () => ({})),
      continueScenario: vi.fn(async () => ({})),
      resetScenario: vi.fn(async () => ({})),
    },
    ApiError: class ApiError extends Error {
      status = 0;
      detail: unknown = null;
    },
    useDailySales: (query: { days?: number; startDate?: string; endDate?: string } | null) => {
      const hasApiError = query && "startDate" in query && query.startDate === "2026-01-01";
      return {
        data: hasApiError
          ? sales7
          :
        query && "startDate" in query && query.startDate && query.endDate
          ? { ...sales7, start_date: query.startDate, end_date: query.endDate }
          : query && "days" in query && query.days === 30
            ? sales30
            : sales7,
        error: hasApiError ? { status: 503, detail: "temporarily unavailable" } : undefined,
        isLoading: false,
        isValidating: false,
        mutate: vi.fn(),
      };
    },
  };
});

afterEach(() => {
  apiState.dashboardError = undefined;
  apiState.operatingError = undefined;
  apiState.businessClock = {
    mode: "real",
    now: "2026-08-22T00:30:00+00:00",
    day: null,
    total_days: null,
    speed: 1,
    scenario_id: null,
    scenario_run_id: null,
    virtual_start: null,
  };
  apiState.decisions = [
    {
      decision_id: "inc_inventory_1",
      story_id: "inc_inventory_1",
      kind: "incident",
      day_index: null,
      status: "Evaluating options",
      headline: "Hair Oil may sell out before the goal ends",
      opened_at: "2026-08-22T00:15:00+00:00",
    },
  ];
  apiState.lastDailyReview = null;
  apiState.changesSentence = null;
  apiState.morningBrief = null;
  apiState.todaysBriefId = null;
  apiState.outboundNotifications = [];
  vi.useRealTimers();
  cleanup();
});

describe("Merchant overview", () => {
  test("stays quiet about connectivity while live updates are healthy", () => {
    render(<ConsoleDashboard />);

    assert.equal(screen.queryByText(/showing the last good view/i), null);
  });

  test("flags interrupted live updates instead of silently going stale", () => {
    apiState.dashboardError = { status: 503, detail: "temporarily unavailable" };
    render(<ConsoleDashboard />);

    const notice = screen.getByRole("status");
    assert.match(
      notice.textContent ?? "",
      /Live updates are interrupted — showing the last good view/i,
    );
    assert.equal(screen.queryByText(/temporarily unavailable/i), null);
  });

  test("queues every outbound outcome temporarily without leaving a replay control", () => {
    vi.useFakeTimers();
    const view = render(<ConsoleDashboard />);
    assert.equal(screen.queryByText(/Telegram · Sent/i), null);

    apiState.decisions = [
      ...apiState.decisions,
      {
        decision_id: "inc_campaign_2",
        story_id: "inc_campaign_2",
        kind: "incident",
        day_index: null,
        status: "Measuring results",
        headline: "Skin Ritual VIP Preview is losing money",
        opened_at: "2026-08-22T00:20:00+00:00",
      },
    ];
    apiState.outboundNotifications = [
      {
        delivery_id: "inc_inventory_1:POLICY_BLOCKED:console-103",
        incident_id: "inc_inventory_1",
        kind: "POLICY_BLOCKED",
        channel: "console",
        status: "AVAILABLE_IN_THREAD",
        sent_at: "2026-08-22T00:23:00+00:00",
      },
      {
        delivery_id: "inc_campaign_2:ROLLED_BACK:message-102",
        incident_id: "inc_campaign_2",
        kind: "ROLLED_BACK",
        channel: "telegram",
        status: "FAILED",
        sent_at: "2026-08-22T00:22:00+00:00",
      },
      {
        delivery_id: "inc_inventory_1:ACTION_EXECUTED:message-101",
        incident_id: "inc_inventory_1",
        kind: "ACTION_EXECUTED",
        channel: "telegram",
        status: "SENT",
        sent_at: "2026-08-22T00:21:00+00:00",
      },
    ];
    view.rerender(<ConsoleDashboard />);

    assert.match(
      screen.getByRole("status").textContent ?? "",
      /Message sent to Telegram about Hair Oil may sell out before the goal ends/i,
    );
    assert.equal(screen.queryByRole("button", { name: /replay/i }), null);

    act(() => vi.advanceTimersByTime(5000));
    assert.match(
      screen.getByRole("status").textContent ?? "",
      /Telegram could not send the message about Skin Ritual VIP Preview is losing money/i,
    );

    act(() => vi.advanceTimersByTime(5000));
    assert.match(
      screen.getByRole("status").textContent ?? "",
      /Telegram is not connected.*Hair Oil may sell out before the goal ends.*decision thread/i,
    );

    act(() => vi.advanceTimersByTime(5000));
    assert.equal(screen.queryByText(/Telegram · Sent/i), null);
  });

  test("waits for the first fresh notification snapshot before baselining history", () => {
    vi.useFakeTimers();
    apiState.outboundNotifications = undefined;
    const view = render(<ConsoleDashboard />);

    apiState.outboundNotifications = [
      {
        delivery_id: "inc_inventory_1:ACTION_EXECUTED:historical",
        incident_id: "inc_inventory_1",
        kind: "ACTION_EXECUTED",
        channel: "telegram",
        status: "SENT",
        sent_at: "2026-08-22T00:20:00+00:00",
      },
    ];
    view.rerender(<ConsoleDashboard />);
    assert.equal(screen.queryByText(/Telegram · Sent/i), null);

    apiState.outboundNotifications = [
      {
        delivery_id: "inc_inventory_1:POLICY_BLOCKED:new",
        incident_id: "inc_inventory_1",
        kind: "POLICY_BLOCKED",
        channel: "console",
        status: "AVAILABLE_IN_THREAD",
        sent_at: "2026-08-22T00:21:00+00:00",
      },
      ...apiState.outboundNotifications,
    ];
    view.rerender(<ConsoleDashboard />);

    assert.match(screen.getByRole("status").textContent ?? "", /Telegram is not connected/i);
  });

  test("leads with the operating sentence and goal-relative metrics", () => {
    render(<ConsoleDashboard />);

    const headings = screen.getAllByRole("heading", { level: 2 });
    assert.equal(
      headings[0].textContent,
      "Your revenue goal is on track; Margvia is handling one situation: Hair Oil may sell out before the goal ends.",
    );

    const summary = headings[0];
    for (const label of [
      "Revenue vs no-action baseline",
      "Projected gross margin",
      "Remaining marketing budget",
    ]) {
      const metric = screen.getByText(label);
      assert.ok(summary.compareDocumentPosition(metric) & Node.DOCUMENT_POSITION_FOLLOWING);
    }

    const decision = screen.getByRole("link", {
      name: /Hair Oil may sell out before the goal ends/i,
    });
    assert.equal(decision.getAttribute("href"), "/console/decisions/inc_inventory_1");
  });

  test("hands the brief slot to the morning brief while its window is open", () => {
    apiState.morningBrief = {
      brief_id: "brief_day3",
      day_index: 3,
      business_date: "2026-08-22",
      headline: "Day 3: revenue is behind pace — $1,200 against $1,500 expected.",
      paragraphs: ["Yesterday was slow.", "Margvia discounted the serum."],
      visible_until: "2026-08-22T15:30:00+00:00",
    };
    apiState.todaysBriefId = "brief_day3";

    render(<ConsoleDashboard />);

    const headings = screen.getAllByRole("heading", { level: 2 });
    assert.equal(
      headings[0].textContent,
      "Day 3: revenue is behind pace — $1,200 against $1,500 expected.",
    );
    assert.ok(screen.getByText("Morning brief · Day 3"));
    assert.ok(screen.getByText("Margvia discounted the serum."));
    // The deterministic operating sentence yields the slot for the morning.
    assert.equal(screen.queryByText(/Your revenue goal is on track;/), null);
    assert.equal(screen.queryByRole("link", { name: /Read today/i }), null);
  });

  test("returns the slot to the operating brief with a link to today's brief", () => {
    apiState.todaysBriefId = "brief_day3";

    render(<ConsoleDashboard />);

    const headings = screen.getAllByRole("heading", { level: 2 });
    assert.match(headings[0].textContent ?? "", /Your revenue goal is on track;/);
    const link = screen.getByRole("link", { name: /Read today.s morning brief/i });
    assert.equal(link.getAttribute("href"), "/console/goal");
  });

  test("offers no morning-brief link before the first review has written one", () => {
    render(<ConsoleDashboard />);

    assert.equal(screen.queryByRole("link", { name: /Read today.s morning brief/i }), null);
  });

  test("lists at most three active situations, ordered by business priority", () => {
    apiState.decisions = [
      {
        decision_id: "inc_1",
        story_id: "inc_1",
        status: "Evaluating options",
        headline: "Hair Oil may sell out before the goal ends",
        opened_at: "2026-08-22T00:15:00+00:00",
      },
      {
        decision_id: "inc_2",
        story_id: "inc_2",
        status: "Taking action",
        headline: "Gross margin is slipping below the goal's minimum",
        opened_at: "2026-08-22T00:16:00+00:00",
      },
      {
        decision_id: "inc_3",
        story_id: "inc_3",
        status: "Measuring results",
        headline: "The active campaign is losing money",
        opened_at: "2026-08-22T00:17:00+00:00",
      },
      {
        decision_id: "inc_4",
        story_id: "inc_4",
        status: "Watching",
        headline: "Checkout abandonment is rising",
        opened_at: "2026-08-22T00:18:00+00:00",
      },
      {
        decision_id: "inc_5",
        story_id: "inc_5",
        status: "Resolved",
        headline: "A resolved situation stays out of the handling list",
        opened_at: "2026-08-22T00:10:00+00:00",
      },
      {
        decision_id: "inc_6",
        story_id: "inc_6",
        status: "Blocked — needs your review",
        headline: "A blocked change waits for the merchant",
        opened_at: "2026-08-22T00:11:00+00:00",
      },
      {
        decision_id: "inc_7",
        story_id: "inc_7",
        status: "Attempt failed — needs you",
        headline: "A failed attempt waits for the merchant",
        opened_at: "2026-08-22T00:12:00+00:00",
      },
    ];
    render(<ConsoleDashboard />);

    assert.ok(screen.getByRole("link", { name: /Hair Oil may sell out/ }));
    assert.ok(screen.getByRole("link", { name: /Gross margin is slipping/ }));
    assert.ok(screen.getByRole("link", { name: /campaign is losing money/ }));
    assert.equal(screen.queryByRole("link", { name: /Checkout abandonment/ }), null);
    assert.equal(screen.queryByText(/resolved situation stays out/), null);

    // Terminal blocked/failed work is never counted or listed as "handled" —
    // it moves to the explicit review block instead.
    const handled = screen
      .getByText("4 active situations, ordered by business priority.")
      .closest("div");
    assert.ok(handled);
    assert.equal(within(handled).queryByRole("link", { name: /waits for the merchant/ }), null);

    const review = screen.getByText("Waiting on your review").closest("div");
    assert.ok(review);
    assert.ok(within(review).getByRole("link", { name: /A blocked change waits for the merchant/ }));
    assert.ok(within(review).getByRole("link", { name: /A failed attempt waits for the merchant/ }));
  });

  test("keeps the business clock out of sight in real time", () => {
    render(<ConsoleDashboard />);

    assert.equal(screen.queryByLabelText("Business time"), null);
  });

  test("shows the running business clock above the operating brief", () => {
    apiState.businessClock = {
      mode: "paused",
      now: "2026-08-26T09:30:00+00:00",
      day: 5,
      total_days: 7,
      speed: 20000,
      scenario_id: "weekly_autopilot",
      scenario_run_id: "scn_1",
      virtual_start: "2026-08-22T09:30:00+00:00",
    };
    render(<ConsoleDashboard />);

    const strip = screen.getByLabelText("Business time");
    assert.match(strip.textContent ?? "", /Day 5 of 7/);
    const brief = screen.getAllByRole("heading", { level: 2 })[0];
    assert.ok(strip.compareDocumentPosition(brief) & Node.DOCUMENT_POSITION_FOLLOWING);
  });

  test("goal health reports the completed simulated week", () => {
    apiState.businessClock = {
      mode: "completed",
      now: "2026-08-29T01:00:00+00:00",
      day: 7,
      total_days: 7,
      speed: 20000,
      scenario_id: "weekly_autopilot",
      scenario_run_id: "scn_1",
      virtual_start: "2026-08-22T00:00:00+00:00",
    };
    render(<ConsoleDashboard />);

    assert.ok(screen.getByText("Week complete"));
    assert.ok(screen.getByText("The simulated week is complete."));
  });

  test("goal health shows the last daily review the API served, not a scavenged one", () => {
    apiState.lastDailyReview = {
      evaluated_at: "2026-08-24T00:00:00+00:00",
      decision: "TRIGGERED",
      reason_code: "THRESHOLD_EXCEEDED",
      gate: {
        realized_revenue: 820,
        target_pace: 1200,
        underperforming: true,
        remaining_budget: 133,
        reason: null,
        opportunities_count: 1,
      },
      decision_id: "run_review00001",
    };
    render(<ConsoleDashboard />);

    const link = screen.getByRole("link", { name: "Margvia took a closer look" });
    assert.equal(link.getAttribute("href"), "/console/decisions/run_review00001");
    assert.ok(screen.getByText(/Last review Aug 24, 00:00:00/));
    assert.equal(screen.queryByText(/on track, no changes needed/), null);
  });

  test("a suppressed review reads its wording without offering a decision link", () => {
    apiState.lastDailyReview = {
      evaluated_at: "2026-08-24T00:00:00+00:00",
      decision: "SUPPRESSED",
      reason_code: "BELOW_THRESHOLD",
      gate: {
        realized_revenue: 1400,
        target_pace: 1200,
        underperforming: false,
        remaining_budget: 300,
        reason: null,
        opportunities_count: 0,
      },
      decision_id: null,
    };
    render(<ConsoleDashboard />);

    assert.ok(screen.getByText(/Last review Aug 24, 00:00:00 — on track, no changes needed\./));
    assert.equal(screen.queryByRole("link", { name: /no changes needed/ }), null);
  });

  test("a strategic decision is never listed as a situation being handled", () => {
    apiState.decisions = [
      {
        decision_id: "run_activation01",
        story_id: "run_activation01",
        kind: "goal_activation",
        day_index: null,
        status: "Measuring results",
        headline: "Vitamin C Serum's discount changed from 0% to 8%",
        opened_at: "2026-08-22T00:05:00+00:00",
      },
    ];
    render(<ConsoleDashboard />);

    assert.equal(screen.queryByRole("link", { name: /Vitamin C Serum/ }), null);
    assert.equal(screen.queryByText(/Vitamin C Serum/), null);
  });

  test("the brief says how many changes Margvia has made", () => {
    apiState.changesSentence =
      "Since activation Margvia made one change; latest: Vitamin C Serum's discount changed from 0% to 8%.";
    render(<ConsoleDashboard />);

    assert.ok(
      screen.getByText(
        "Since activation Margvia made one change; latest: Vitamin C Serum's discount changed from 0% to 8%.",
      ),
    );
  });

  test("goal health stays quiet before the first daily review", () => {
    render(<ConsoleDashboard />);

    assert.equal(screen.queryByText(/Last review/), null);
  });

  test("keeps the marketing ledger closed until the merchant asks where the budget went", () => {
    render(<ConsoleDashboard />);

    const card = screen.getByRole("button", { name: /Remaining marketing budget/ });
    assert.equal(card.getAttribute("aria-expanded"), "false");
    assert.equal(screen.queryByText("Skin Ritual VIP Preview"), null);
  });

  test("opens the marketing ledger from the budget card and closes it again", async () => {
    const user = userEvent.setup();
    render(<ConsoleDashboard />);
    const card = screen.getByRole("button", { name: /Remaining marketing budget/ });

    await user.click(card);

    assert.equal(card.getAttribute("aria-expanded"), "true");
    assert.ok(screen.getByRole("heading", { name: "Where the budget went" }));
    assert.ok(screen.getByText("Skin Ritual VIP Preview"));

    await user.click(card);

    assert.equal(card.getAttribute("aria-expanded"), "false");
    assert.equal(screen.queryByText("Skin Ritual VIP Preview"), null);
  });

  test("keeps implementation telemetry out of the business overview", () => {
    render(<ConsoleDashboard />);

    assert.equal(screen.queryByText(/Model calls/i), null);
    assert.equal(screen.queryByText(/Estimated model cost/i), null);
    assert.equal(screen.queryByText(/state v42/i), null);
    assert.equal(screen.queryByText(/inventory_plan_at_risk/i), null);
    assert.equal(screen.queryByText(/inc_inventory_1/i), null);
  });
});

describe("Console sales chart", () => {
  test("keeps the AS OF business day aligned with the UTC sales chart", () => {
    const originalTimeZone = process.env.TZ;
    process.env.TZ = "America/Santiago";
    try {
      render(<ConsoleDashboard />);

      assert.ok(screen.getByText(/Updated Aug 22, 00:30:00/i));
    } finally {
      if (originalTimeZone === undefined) delete process.env.TZ;
      else process.env.TZ = originalTimeZone;
    }
  });

  test("shows seven stacked daily bars by default", () => {
    render(<ConsoleDashboard />);

    assert.ok(screen.queryByRole("heading", { name: "Sales by category" }));
    assert.ok(screen.getByRole("group", { name: "Sales period" }));
    assert.equal(screen.getByRole("button", { name: "7 days" }).getAttribute("aria-pressed"), "true");
    assert.equal(screen.getAllByRole("button", { name: /2026 · total/i }).length, 7);
    assert.ok(screen.getByText("Hair"));
    assert.ok(screen.getByText("Skin"));
    assert.ok(screen.getByText("Body"));
  });

  test("switches the visible range to thirty days", async () => {
    const user = userEvent.setup();
    render(<ConsoleDashboard />);

    await user.click(screen.getByRole("button", { name: "30 days" }));

    assert.equal(screen.getByRole("button", { name: "30 days" }).getAttribute("aria-pressed"), "true");
    assert.ok(screen.getByText("Jul 24–Aug 22, 2026"));
  });

  test("reveals an explicit date form for a custom range", async () => {
    const user = userEvent.setup();
    render(<ConsoleDashboard />);

    await user.click(screen.getByRole("button", { name: "Custom" }));

    assert.ok(screen.getByLabelText("Start date"));
    assert.ok(screen.getByLabelText("End date"));
    assert.ok(screen.getByRole("button", { name: "Apply range" }));
  });

  test("applies both custom dates to the visible sales range", async () => {
    const user = userEvent.setup();
    render(<ConsoleDashboard />);
    await user.click(screen.getByRole("button", { name: "Custom" }));

    fireEvent.change(screen.getByLabelText("Start date"), {
      target: { value: "2026-08-01" },
    });
    fireEvent.change(screen.getByLabelText("End date"), {
      target: { value: "2026-08-10" },
    });
    await user.click(screen.getByRole("button", { name: "Apply range" }));

    assert.ok(screen.getByText("Aug 1–Aug 10, 2026"));
  });

  test("blocks custom ranges longer than 366 days", async () => {
    const user = userEvent.setup();
    render(<ConsoleDashboard />);
    await user.click(screen.getByRole("button", { name: "Custom" }));

    fireEvent.change(screen.getByLabelText("Start date"), {
      target: { value: "2025-01-01" },
    });
    fireEvent.change(screen.getByLabelText("End date"), {
      target: { value: "2026-01-02" },
    });

    assert.equal(screen.getByRole("button", { name: "Apply range" }).hasAttribute("disabled"), true);
    assert.ok(screen.getByText("Custom ranges can include up to 366 days."));
  });

  test("shows an API error instead of stale chart data", async () => {
    const user = userEvent.setup();
    render(<ConsoleDashboard />);
    await user.click(screen.getByRole("button", { name: "Custom" }));

    fireEvent.change(screen.getByLabelText("Start date"), {
      target: { value: "2026-01-01" },
    });
    fireEvent.change(screen.getByLabelText("End date"), {
      target: { value: "2026-01-02" },
    });
    await user.click(screen.getByRole("button", { name: "Apply range" }));

    assert.ok(screen.getByText("Sales history is unavailable."));
    assert.equal(screen.queryByRole("button", { name: /August 16, 2026 · total/i }), null);
  });
});

describe("Merchant overview — what is at stake", () => {
  test("says why each active situation matters, straight from the decision's business impact", () => {
    apiState.decisions = [
      {
        decision_id: "inc_impact",
        story_id: "inc_impact",
        status: "Evaluating options",
        headline: "Hair Oil may sell out before the goal ends",
        business_impact: "Stockout risk is 98%, putting an estimated $1,335.45 in revenue at risk.",
        opened_at: "2026-08-22T00:15:00+00:00",
      },
      {
        decision_id: "inc_review",
        story_id: "inc_review",
        status: "Blocked — needs your review",
        headline: "Fewer visitors are completing a purchase",
        business_impact: "The conversion decline puts an estimated $749.93 in revenue at risk.",
        opened_at: "2026-08-22T00:16:00+00:00",
      },
    ];
    render(<ConsoleDashboard />);
    expect(
      screen.getByText("Stockout risk is 98%, putting an estimated $1,335.45 in revenue at risk."),
    ).toBeTruthy();
    expect(
      screen.getByText("The conversion decline puts an estimated $749.93 in revenue at risk."),
    ).toBeTruthy();
  });

  test("shows nothing extra when a decision carries no business impact", () => {
    apiState.decisions = [
      {
        decision_id: "inc_bare",
        story_id: "inc_bare",
        status: "Evaluating options",
        headline: "Hair Oil may sell out before the goal ends",
        business_impact: "",
        opened_at: "2026-08-22T00:15:00+00:00",
      },
    ];
    const { container } = render(<ConsoleDashboard />);
    expect(container.querySelectorAll("[data-testid='situation-impact']").length).toBe(0);
  });
});
