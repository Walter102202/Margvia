import assert from "node:assert/strict";

import { describe, expect, it, test } from "vitest";

import {
  NOTIFICATION_KIND_LABELS,
  TRACE_STAGE_META,
  attributionToneClass,
  formatBusinessStamp,
  isPostRollbackRead,
  postRollbackLine,
  rollbackAttribution,
  traceEntrySummary,
} from "./console";
import type { TraceEntry } from "./types";

describe("business trace stage registry", () => {
  test("names the outbound notification stage for the merchant", () => {
    assert.equal(TRACE_STAGE_META.notification_sent.label, "Merchant notified");
    assert.ok(TRACE_STAGE_META.notification_sent.blurb.length > 0);
  });

  test("summarizes a notification from persisted delivery fields only", () => {
    const entry: TraceEntry = {
      stage: "notification_sent",
      occurred_at: "2026-08-19T10:09:00+00:00",
      artifact_type: "notification",
      artifact_id: "4242",
      data: { channel: "telegram", status: "SENT", kind: "ACTION_EXECUTED" },
      trace_id: null,
      span_id: null,
    };
    assert.equal(traceEntrySummary(entry), "ACTION_EXECUTED · telegram · SENT");
    assert.equal(
      traceEntrySummary({
        ...entry,
        data: { channel: "telegram", status: "FAILED", kind: "ROLLED_BACK", error: "HTTP 502" },
      }),
      "ROLLED_BACK · telegram · FAILED (HTTP 502)",
    );
  });

  test("reads the sold-out notice in the owner's words, from the persisted kind alone", () => {
    const entry: TraceEntry = {
      stage: "notification_sent",
      occurred_at: "2026-08-19T10:09:00+00:00",
      artifact_type: "notification",
      artifact_id: null,
      data: { channel: "console", status: "AVAILABLE_IN_THREAD", kind: "STOCK_EXHAUSTED" },
      trace_id: null,
      span_id: null,
    };
    assert.equal(
      traceEntrySummary(entry),
      "Owner told: product sold out · console · AVAILABLE_IN_THREAD",
    );
    assert.equal(NOTIFICATION_KIND_LABELS.STOCK_EXHAUSTED, "Owner told: product sold out");
  });
});

// The post-rollback read (PRD 9.5: the rollback is a natural experiment) is
// rendered as one line under the verification it belongs to. Numbers come
// from the document — nothing is invented.

const evaluated = {
  verification_run_id: "ver_h1:post_rollback",
  kind: "post_rollback",
  source_verification_id: "ver_h1",
  primary_metric: "conversion_rate",
  baseline_value: 0.104,
  observed_value: 0.101,
  attribution: "environment",
  evaluated_at: "2026-08-24T22:00:00+00:00",
};

describe("post-rollback reads", () => {
  it("recognises the read by its kind, never by its id", () => {
    expect(isPostRollbackRead(evaluated)).toBe(true);
    expect(isPostRollbackRead({ verification_run_id: "ver_h1", outcome: "HARMFUL" })).toBe(false);
    expect(isPostRollbackRead(undefined)).toBe(false);
  });

  it("reads the attribution defensively", () => {
    expect(rollbackAttribution(evaluated)).toBe("environment");
    expect(rollbackAttribution({ attribution: "action" })).toBe("action");
    expect(rollbackAttribution({ attribution: "bogus" })).toBe("pending");
    expect(rollbackAttribution({})).toBe("pending");
  });

  it("says the metric did not recover and blames the environment", () => {
    expect(postRollbackLine(evaluated)).toBe(
      "After the rollback: conversion 0.104 → 0.101 · did not recover · attributed to the environment",
    );
  });

  it("says the metric recovered and blames the change", () => {
    expect(
      postRollbackLine({ ...evaluated, observed_value: 0.104, attribution: "action" }),
    ).toBe("After the rollback: conversion 0.104 → 0.104 · recovered · attributed to the change");
  });

  it("keeps a pending read pending, with its due moment", () => {
    const pending = {
      ...evaluated,
      observed_value: null,
      attribution: "pending",
      evaluated_at: null,
      business_due_at: "2026-08-24T22:00:00+00:00",
    };
    const line = postRollbackLine(pending);
    expect(line.startsWith("After the rollback: conversion 0.104 → … · read due ")).toBe(true);
    expect(line).not.toContain("recover");
    // Evaluated but unobservable: stamped, still pending.
    expect(
      postRollbackLine({ ...evaluated, observed_value: null, attribution: "pending" }),
    ).toBe("After the rollback: conversion 0.104 → — · not measured · attribution pending");
  });

  it("labels every metric the verifier can read", () => {
    expect(postRollbackLine({ ...evaluated, primary_metric: "net_revenue" })).toContain("net revenue");
    expect(postRollbackLine({ ...evaluated, primary_metric: "stockout_probability" })).toContain(
      "stockout risk",
    );
    expect(postRollbackLine({ ...evaluated, primary_metric: "some_new_metric" })).toContain(
      "some new metric",
    );
  });

  it("tones the change as alert and the environment as fine", () => {
    expect(attributionToneClass("action")).not.toBe(attributionToneClass("environment"));
    expect(attributionToneClass("pending")).toBe(attributionToneClass("pending"));
  });

  it("renders the timeline entries of the read without a fake outcome", () => {
    expect(
      traceEntrySummary({
        stage: "verification_result",
        occurred_at: "2026-08-24T22:00:00+00:00",
        artifact_type: "verification",
        artifact_id: "ver_h1:post_rollback",
        data: evaluated,
        trace_id: null,
        span_id: null,
      }),
    ).toBe(
      "After the rollback: conversion 0.104 → 0.101 · did not recover · attributed to the environment",
    );
    expect(
      traceEntrySummary({
        stage: "verification_scheduled",
        occurred_at: "2026-08-24T16:00:00+00:00",
        artifact_type: "verification",
        artifact_id: "ver_h1:post_rollback",
        data: { ...evaluated, window_type: "sessions", window_value: 100 },
        trace_id: null,
        span_id: null,
      }),
    ).toBe("after the rollback: conversion_rate · window 100 sessions");
  });
});

describe("formatBusinessStamp", () => {
  test("renders the business clock's own format, in UTC", () => {
    // Same wording as the BusinessClockStrip: "Sun 06 Sept · 05:15 UTC".
    expect(formatBusinessStamp("2026-09-06T05:15:00+00:00")).toBe("Sun 06 Sept · 05:15 UTC");
  });

  test("never converts to the viewer's timezone", () => {
    expect(formatBusinessStamp("2026-08-19T23:59:00-03:00")).toBe("Thu 20 Aug · 02:59 UTC");
  });

  test("returns null for a missing or unparsable stamp", () => {
    expect(formatBusinessStamp(null)).toBeNull();
    expect(formatBusinessStamp("")).toBeNull();
    expect(formatBusinessStamp("not-a-date")).toBeNull();
  });
});
