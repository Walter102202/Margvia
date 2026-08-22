import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import type { PerturbationCatalog } from "@/lib/types";

import PerturbationPalette from "./PerturbationPalette";

const mocks = vi.hoisted(() => ({
  injectPerturbation: vi.fn(),
  mutate: vi.fn(),
  catalog: null as PerturbationCatalog | null,
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  Object.assign(actual.api, { injectPerturbation: mocks.injectPerturbation });
  return {
    ...actual,
    useSandboxPerturbations: () => ({ data: mocks.catalog, mutate: mocks.mutate }),
  };
});

function catalog(overrides: Partial<PerturbationCatalog> = {}): PerturbationCatalog {
  return {
    recipes: [
      {
        recipe_id: "demand_spike",
        title: "Rush of orders",
        description: "A sudden burst of customers buys up this product's stock within minutes.",
        reaction: "Margvia should notice the stock running out within a few business hours.",
        target_kind: "product",
        expected_signal: "inventory_plan_at_risk",
        targets: [
          { target_id: "prod_hair_oil", label: "Silk Finish Hair Oil", detail: "58 in stock · $32.00" },
          { target_id: "prod_skin_serum", label: "Vitamin C Serum", detail: "110 in stock · $42.00" },
        ],
        intensities: [
          { intensity: "small", label: "Light nudge" },
          { intensity: "medium", label: "Noticeable — Margvia should react" },
          { intensity: "large", label: "Severe" },
        ],
      },
      {
        recipe_id: "checkout_errors",
        title: "Checkout trouble",
        description: "A wave of shoppers gives up at checkout because their payment fails.",
        reaction: "Margvia should catch the drop in completed checkouts.",
        target_kind: null,
        expected_signal: "checkout_friction_detected",
        targets: [],
        intensities: [
          { intensity: "small", label: "Light nudge" },
          { intensity: "medium", label: "Noticeable" },
          { intensity: "large", label: "Severe" },
        ],
      },
    ],
    run_status: "extended",
    can_inject: true,
    goal_active: true,
    goal_required_for_action: true,
    goal_hint: "Margvia notices problems even without a goal.",
    ...overrides,
  };
}

beforeEach(() => {
  mocks.catalog = catalog();
  mocks.injectPerturbation.mockResolvedValue({
    recipe_id: "checkout_errors",
    intensity: "medium",
    target_id: null,
    injected_events: 60,
    event_ids: ["evt_1"],
    business_time: "2026-08-25T03:40:00+00:00",
    summary: "Injected 60 checkouts — most failed at payment. Watch the feed.",
  });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("PerturbationPalette", () => {
  test("renders every recipe with its merchant copy and targets", () => {
    render(<PerturbationPalette runStatus="extended" />);
    expect(screen.getByText("Rush of orders")).toBeDefined();
    expect(screen.getByText("Checkout trouble")).toBeDefined();
    expect(screen.getByText(/stock running out/)).toBeDefined();
    expect(
      screen.getByRole("option", { name: /Silk Finish Hair Oil — 58 in stock/ }),
    ).toBeDefined();
    // No detector/signal jargon on the default surface.
    expect(screen.queryByText(/inventory_plan_at_risk/)).toBeNull();
    expect(screen.queryByText(/detector/i)).toBeNull();
  });

  test("injects with the selected target and intensity, then confirms", async () => {
    const user = userEvent.setup();
    render(<PerturbationPalette runStatus="extended" />);

    const [spikeIntensity] = screen.getAllByRole("group", { name: /intensity/i });
    await user.selectOptions(screen.getByRole("combobox"), "prod_skin_serum");
    await user.click(within(spikeIntensity).getByRole("button", { name: "large" }));
    await user.click(screen.getAllByRole("button", { name: /unleash/i })[0]);

    await waitFor(() =>
      expect(mocks.injectPerturbation).toHaveBeenCalledWith("demand_spike", {
        intensity: "large",
        target_id: "prod_skin_serum",
      }),
    );
    expect(mocks.mutate).toHaveBeenCalled();
  });

  test("shows the confirmation with the business-time stamp", async () => {
    const user = userEvent.setup();
    render(<PerturbationPalette runStatus="extended" />);

    // checkout_errors card has no target picker; second Unleash button.
    await user.click(screen.getAllByRole("button", { name: /unleash/i })[1]);

    const status = await screen.findByRole("status");
    expect(status.textContent).toContain("Injected 60 checkouts");
    expect(status.textContent).toContain("Tue 25 Aug 03:40 business time");
    expect(status.textContent).toContain("watch the feed");
  });

  test("surfaces API failures through the shared error pattern", async () => {
    mocks.injectPerturbation.mockRejectedValueOnce(
      new Error("Run the scenario — or continue the week — to poke the business."),
    );
    const user = userEvent.setup();
    render(<PerturbationPalette runStatus="extended" />);

    await user.click(screen.getAllByRole("button", { name: /unleash/i })[1]);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("continue the week");
  });

  test("disables everything with a clear line when the run is not live", () => {
    render(<PerturbationPalette runStatus="completed" />);
    expect(
      screen.getByText("Run the scenario — or continue the week — to poke the business."),
    ).toBeDefined();
    for (const button of screen.getAllByRole("button", { name: /unleash/i })) {
      expect((button as HTMLButtonElement).disabled).toBe(true);
    }
  });

  test("hints at activating a goal while the run is live without one", () => {
    mocks.catalog = catalog({ goal_active: false });
    render(<PerturbationPalette runStatus="running" />);
    expect(screen.getByText(/Activate a goal so Margvia can act/)).toBeDefined();
  });

  test("no goal hint while a goal is active", () => {
    render(<PerturbationPalette runStatus="running" />);
    expect(screen.queryByText(/Activate a goal/)).toBeNull();
  });
});
