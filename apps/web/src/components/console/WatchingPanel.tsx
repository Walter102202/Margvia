/**
 * "Watching": the store changes Margvia's detectors evaluated recently and
 * deliberately did not act on, each with the reason the detector persisted on
 * its DetectorRun (PRD 13.3 — every evaluation is recorded, even suppressed).
 * Inaction shown as explainable control: only persisted reason codes are
 * worded here (PRD 7.10), never invented ones. Pure leaf — the integrator
 * passes the raw runs, the product-name map and the business "now".
 */

import Link from "next/link";
import type { ReactNode } from "react";

import { suppressedReasonLabel } from "@/lib/causal-feed";
import { formatBusinessStamp } from "@/lib/console";
import type { DetectorRunDoc } from "@/lib/lab";

export interface WatchingRow {
  key: string;
  when: string;
  subject: string;
  reason: string;
}

export interface WatchingPanelProps {
  /** Raw detector runs (`useDetectorRuns().data.detector_runs`); null while loading. */
  runs: DetectorRunDoc[] | null;
  /** sku -> product name for the subject. */
  productNames: Record<string, string>;
  /** Business "now" (ISO) — the window is business time, not wall-clock. */
  now: string;
  /** Rows shown before the footer counts the rest. */
  limit?: number;
}

const DEFAULT_LIMIT = 4;
const SUPPRESSED = "SUPPRESSED";

// Keyed on the PERSISTED detector_name, which is the detector's signal_type
// (materiality persists detector_name = detector.signal_type) plus the
// hand-built daily_review_gate rows. Local copy: causal-feed.ts keeps its map
// private and this slice may not edit it.
const DETECTOR_LABELS: Record<string, string> = {
  inventory_plan_at_risk: "Inventory risk",
  conversion_drop_detected: "Conversion drop",
  margin_floor_at_risk: "Margin floor",
  campaign_underperforming: "Campaign performance",
  bundle_opportunity_detected: "Bundle opportunity",
  overstock_risk_detected: "Overstock",
  checkout_friction_detected: "Checkout friction",
  daily_review_gate: "Daily goal review",
};

function humanise(token: string): string {
  const text = token.replace(/_/g, " ").toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function detectorLabel(detectorName: string): string {
  return DETECTOR_LABELS[detectorName] ?? humanise(detectorName);
}

/** Merchant wording for a persisted reason code; unknown codes are humanised, never invented. */
export function reasonCodeLabel(reasonCode: string): string {
  return suppressedReasonLabel(reasonCode);
}

/**
 * The entity a run was about, if the document carries one. Today's
 * DetectorRun persists no entity (only the Signal does), so most rows name
 * the detector alone; the lookup is forward-compatible with `entity_ids`,
 * `entity_id` or `sku` should a run start carrying them.
 */
function runEntity(run: DetectorRunDoc): string | null {
  const ids = run.entity_ids;
  if (Array.isArray(ids) && ids.length > 0 && typeof ids[0] === "string") return ids[0];
  for (const field of ["entity_id", "sku"]) {
    const value = run[field];
    if (typeof value === "string" && value) return value;
  }
  return null;
}

export function buildWatchingRows(
  runs: DetectorRunDoc[],
  productNames: Record<string, string>,
  now: string,
  windowHours = 24,
): WatchingRow[] {
  const end = new Date(now).getTime();
  if (Number.isNaN(end)) return [];
  const start = end - windowHours * 60 * 60 * 1000;

  const newest = new Map<string, { run: DetectorRunDoc; entity: string | null; at: number }>();
  for (const run of runs) {
    if (run.decision !== SUPPRESSED) continue;
    const at = new Date(run.evaluated_at).getTime();
    if (Number.isNaN(at) || at < start || at > end) continue;
    const entity = runEntity(run);
    const key = `${run.detector_name}|${entity ?? ""}|${run.reason_code}`;
    const current = newest.get(key);
    if (!current || at > current.at) newest.set(key, { run, entity, at });
  }

  return [...newest.entries()]
    .sort((a, b) => b[1].at - a[1].at)
    .map(([key, { run, entity }]) => {
      const label = detectorLabel(run.detector_name);
      const subject = entity ? `${label} on ${productNames[entity] ?? entity}` : label;
      return { key, when: run.evaluated_at, subject, reason: reasonCodeLabel(run.reason_code) };
    });
}

function WatchIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true" className="shrink-0">
      <circle cx="10" cy="10" r="9" fill="currentColor" fillOpacity="0.12" stroke="currentColor" strokeOpacity="0.55" />
      <path d="M4.5 10c1.4-2.4 3.3-3.6 5.5-3.6s4.1 1.2 5.5 3.6c-1.4 2.4-3.3 3.6-5.5 3.6S5.9 12.4 4.5 10z" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
      <circle cx="10" cy="10" r="1.6" fill="currentColor" />
    </svg>
  );
}

export default function WatchingPanel({ runs, productNames, now, limit = DEFAULT_LIMIT }: WatchingPanelProps) {
  const rows = runs === null ? [] : buildWatchingRows(runs, productNames, now);
  const visible = rows.slice(0, limit);
  const more = Math.max(0, rows.length - visible.length);

  let body: ReactNode;
  if (runs === null) {
    body = <p className="text-sm text-moss">Loading what Margvia is watching…</p>;
  } else if (visible.length === 0) {
    body = <p className="text-sm text-moss">Nothing evaluated in the last 24 h.</p>;
  } else {
    body = (
      <ul className="flex flex-col gap-2.5">
        {visible.map((row) => {
          const stamp = formatBusinessStamp(row.when);
          return (
            <li key={row.key} data-testid="watching-row" className="flex items-start justify-between gap-4 text-[12px]">
              <div className="min-w-0">
                <p className="truncate text-ink">{row.subject}</p>
                {stamp && <p className="font-mono text-[11px] text-moss">{stamp}</p>}
              </div>
              <span className="shrink-0 text-right text-moss">{row.reason}</span>
            </li>
          );
        })}
      </ul>
    );
  }

  return (
    <section className="flex h-full flex-col rounded-md border border-line bg-paper">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
        <h2 className="flex items-center gap-2 font-display text-base font-medium text-ink">
          <span className="text-moss">
            <WatchIcon />
          </span>
          Watching
        </h2>
        <span className="font-mono text-[11px] text-moss">last 24 h</span>
      </header>
      <div className="flex flex-1 flex-col px-4 py-3">
        {body}
        <div className="mt-auto flex items-center justify-between gap-3 border-t border-line pt-2">
          <span className="text-[12px] text-moss">
            {more > 0 ? `${more} more evaluated` : "Every evaluation is recorded, even when nothing changes."}
          </span>
          <Link
            href="/lab"
            className="whitespace-nowrap font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline underline-offset-4 hover:text-ink"
          >
            Scenario Lab
          </Link>
        </div>
      </div>
    </section>
  );
}
