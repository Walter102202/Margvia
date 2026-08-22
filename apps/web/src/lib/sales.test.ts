import assert from "node:assert/strict";
import { test } from "vitest";

import { API_BASE, api } from "./api";
import * as consoleHelpers from "./console";

const SALES_RESPONSE = {
  currency: "USD",
  start_date: "2026-08-16",
  end_date: "2026-08-22",
  categories: ["hair", "skin", "body"],
  days: [
    {
      date: "2026-08-16",
      total_cents: 36500,
      by_category_cents: { hair: 12000, skin: 14500, body: 10000 },
    },
  ],
};

test("dailySales sends the selected preset to the live sales endpoint", async () => {
  const dailySales = (api as typeof api & {
    dailySales?: (query: { days: 7 | 30 }) => Promise<typeof SALES_RESPONSE>;
  }).dailySales;
  assert.equal(typeof dailySales, "function");

  const originalFetch = globalThis.fetch;
  let requestedUrl = "";
  globalThis.fetch = async (input) => {
    requestedUrl = String(input);
    return new Response(JSON.stringify(SALES_RESPONSE), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };

  try {
    const result = await dailySales({ days: 7 });
    assert.equal(requestedUrl, `${API_BASE}/v1/dashboard/sales?days=7`);
    assert.deepEqual(result, SALES_RESPONSE);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("salesRequestParams maps presets and valid custom dates without ambiguity", () => {
  const salesRequestParams = (
    consoleHelpers as typeof consoleHelpers & {
      salesRequestParams?: (
        period: "7d" | "30d" | "custom",
        startDate?: string,
        endDate?: string,
      ) => { days: 7 | 30 } | { startDate: string; endDate: string } | null;
    }
  ).salesRequestParams;
  assert.equal(typeof salesRequestParams, "function");

  assert.deepEqual(salesRequestParams("7d"), { days: 7 });
  assert.deepEqual(salesRequestParams("30d"), { days: 30 });
  assert.deepEqual(salesRequestParams("custom", "2026-07-01", "2026-07-31"), {
    startDate: "2026-07-01",
    endDate: "2026-07-31",
  });
  assert.equal(salesRequestParams("custom", "2026-07-31", "2026-07-01"), null);
  assert.equal(salesRequestParams("custom", "2026-07-01", ""), null);
  assert.equal(salesRequestParams("custom", "2025-01-01", "2026-01-02"), null);
  assert.deepEqual(salesRequestParams("custom", "2025-01-01", "2026-01-01"), {
    startDate: "2025-01-01",
    endDate: "2026-01-01",
  });
});

test("salesAxisMax leaves readable headroom above the highest daily total", () => {
  const salesAxisMax = (
    consoleHelpers as typeof consoleHelpers & {
      salesAxisMax?: (totals: number[]) => number;
    }
  ).salesAxisMax;
  assert.equal(typeof salesAxisMax, "function");

  assert.equal(salesAxisMax([]), 100);
  assert.equal(salesAxisMax([0, 0]), 100);
  assert.equal(salesAxisMax([250, 677, 331]), 700);
  assert.equal(salesAxisMax([700]), 800);
  assert.equal(salesAxisMax([18, 24]), 30);
});

test("usdFromCents converts the exact API money contract for chart rendering", () => {
  const usdFromCents = (
    consoleHelpers as typeof consoleHelpers & {
      usdFromCents?: (cents: number) => number;
    }
  ).usdFromCents;
  assert.equal(typeof usdFromCents, "function");

  assert.equal(usdFromCents(7600), 76);
  assert.equal(usdFromCents(1), 0.01);
});

test("salesDateLabelAnchor keeps edge labels inside the plot", () => {
  const salesDateLabelAnchor = (
    consoleHelpers as typeof consoleHelpers & {
      salesDateLabelAnchor?: (index: number, count: number) => "start" | "middle" | "end";
    }
  ).salesDateLabelAnchor;
  assert.equal(typeof salesDateLabelAnchor, "function");

  assert.equal(salesDateLabelAnchor(0, 30), "start");
  assert.equal(salesDateLabelAnchor(12, 30), "middle");
  assert.equal(salesDateLabelAnchor(29, 30), "end");
});

test("formatDateTime can keep the business day aligned with the UTC sales chart", () => {
  const formatDateTime = (
    consoleHelpers as typeof consoleHelpers & {
      formatDateTime?: (iso: string, timeZone?: string) => string;
    }
  ).formatDateTime;
  assert.equal(typeof formatDateTime, "function");

  const originalTimeZone = process.env.TZ;
  process.env.TZ = "America/Santiago";
  try {
    assert.equal(formatDateTime("2026-08-27T00:30:00Z", "UTC"), "Aug 27, 00:30:00");
  } finally {
    if (originalTimeZone === undefined) delete process.env.TZ;
    else process.env.TZ = originalTimeZone;
  }
});
