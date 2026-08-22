import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";

import type { BusinessClock } from "@/lib/types";

import BusinessClockStrip from "./BusinessClockStrip";

const apiMocks = vi.hoisted(() => ({
  pauseScenario: vi.fn(async () => ({})),
  runScenario: vi.fn(async () => ({})),
  continueScenario: vi.fn(async () => ({})),
  resetScenario: vi.fn(async () => ({})),
}));

vi.mock("@/lib/api", () => ({
  api: apiMocks,
  ApiError: class ApiError extends Error {
    status = 0;
    detail: unknown = null;
  },
}));

function clock(overrides: Partial<BusinessClock> = {}): BusinessClock {
  return {
    mode: "paused",
    now: "2026-08-26T09:30:00+00:00",
    day: 5,
    total_days: 7,
    speed: 20000,
    scenario_id: "weekly_autopilot",
    scenario_run_id: "scn_1",
    virtual_start: "2026-08-22T09:30:00+00:00",
    ...overrides,
  };
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe("BusinessClockStrip", () => {
  test("renders nothing in real-time mode", () => {
    const { container } = render(<BusinessClockStrip clock={clock({ mode: "real" })} />);
    expect(container.innerHTML).toBe("");
  });

  test("shows the frozen business instant, day counter and speed while paused", () => {
    render(<BusinessClockStrip clock={clock()} />);
    expect(screen.getByText(/Day 5 of 7/)).toBeDefined();
    expect(screen.getByText(/09:30/)).toBeDefined();
    expect(screen.getByText(/20,000× real time/)).toBeDefined();
    expect(screen.getByRole("button", { name: /resume/i })).toBeDefined();
  });

  test("ticks forward at the simulation speed while running", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-08-22T17:00:00Z"));
    render(<BusinessClockStrip clock={clock({ mode: "running" })} />);
    expect(screen.getByText(/09:30/)).toBeDefined();

    // 2 real seconds x 20000 = 40000 virtual seconds (~11 hours).
    // advanceTimersByTime also advances the mocked Date.now().
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(screen.getByText(/20:3\d/)).toBeDefined();
  });

  test("pauses a running clock", () => {
    render(<BusinessClockStrip clock={clock({ mode: "running" })} />);
    fireEvent.click(screen.getByRole("button", { name: /pause/i }));
    expect(apiMocks.pauseScenario).toHaveBeenCalledWith("weekly_autopilot");
  });

  test("a completed week offers play to continue the simulation", () => {
    render(<BusinessClockStrip clock={clock({ mode: "completed", day: 7 })} />);
    expect(screen.getByText(/week complete/i)).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: /continue the week/i }));
    expect(apiMocks.continueScenario).toHaveBeenCalledWith("weekly_autopilot");
  });

  test("ending the simulation needs an explicit confirmation and warns about the goal", () => {
    render(<BusinessClockStrip clock={clock()} />);
    fireEvent.click(screen.getByRole("button", { name: /end simulation/i }));
    expect(apiMocks.resetScenario).not.toHaveBeenCalled();
    expect(screen.getByText(/active goal/i)).toBeDefined();

    fireEvent.click(screen.getByRole("button", { name: /yes, end/i }));
    expect(apiMocks.resetScenario).toHaveBeenCalledWith("weekly_autopilot");
  });

  test("the confirmation can be dismissed without ending anything", () => {
    render(<BusinessClockStrip clock={clock()} />);
    fireEvent.click(screen.getByRole("button", { name: /end simulation/i }));
    fireEvent.click(screen.getByRole("button", { name: /keep/i }));
    expect(apiMocks.resetScenario).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /yes, end/i })).toBeNull();
  });
});
