/**
 * Daily-review pulse helpers (PRD 9.3 / 22.2 / 23).
 *
 * The scenario engine (and, on GCP, Cloud Scheduler through
 * `POST /internal/reviews/daily-due`) emits one `goal.daily_review_due` root
 * event per business day; the signal worker's deterministic gate persists its
 * decision as a `daily_review_gate` detector run. These helpers pair the two
 * client-side and translate the gate's decision into the merchant wording
 * shared by the Lab week grid and the console Goal health panel.
 */

import type { DetectorRunDoc } from "./lab";

export const DAILY_REVIEW_GATE = "daily_review_gate";
export const DAILY_REVIEW_EVENT_TYPE = "goal.daily_review_due";

export function isDailyReviewGate(run: DetectorRunDoc): boolean {
  return run.detector_name === DAILY_REVIEW_GATE;
}

/** The gate run recorded for one `goal.daily_review_due` event, if any. */
export function dailyReviewGateForEvent(
  eventId: string,
  detectorRuns: DetectorRunDoc[],
): DetectorRunDoc | null {
  return (
    detectorRuns.find(
      (run) =>
        isDailyReviewGate(run) &&
        ((run.input_event_ids ?? []).includes(eventId) || run.root_trigger_id === eventId),
    ) ?? null
  );
}

/** Most recent gate run by `evaluated_at` (the review's business-time instant). */
export function latestDailyReviewGate(
  detectorRuns: DetectorRunDoc[],
): DetectorRunDoc | null {
  let latest: DetectorRunDoc | null = null;
  for (const run of detectorRuns) {
    if (!isDailyReviewGate(run)) continue;
    if (latest === null || String(run.evaluated_at).localeCompare(String(latest.evaluated_at)) > 0) {
      latest = run;
    }
  }
  return latest;
}

/**
 * Minimal shape `dailyReviewOutcome` needs: the gate decision plus the run's
 * raw `gate` mapping. `DetectorRunDoc` satisfies it structurally (via its index
 * signature), and so does the causal feed's `daily_review` payload — both
 * surfaces share this one wording table instead of duplicating the strings.
 */
export interface DailyReviewGateView {
  decision: string;
  [key: string]: unknown;
}

/**
 * Merchant wording for a gate decision; `null` (no gate run recorded yet)
 * reads as the review being in progress. Composed after an em dash, e.g.
 * "Daily review — on track, no changes needed."
 */
export function dailyReviewOutcome(gate: DailyReviewGateView | null): string {
  if (gate === null) return "Margvia is checking in";
  if (gate.decision === "TRIGGERED") return "Margvia took a closer look";
  if (gate.decision === "SUPPRESSED") {
    const reason = String((gate.gate as Record<string, unknown> | undefined)?.reason ?? "");
    if (reason === "no active goal") return "skipped because no goal was active";
    if (reason === "goal horizon ended") return "the goal week was already complete";
    return "on track, no changes needed";
  }
  return "Margvia is checking in";
}
