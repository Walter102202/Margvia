"use client";

/**
 * Operations journal (causal feed, PRD 23): the visual proof that Margvia
 * operates continuously. One chronological timeline in merchant language —
 * every raw event, what Margvia saw against which threshold, what it decided,
 * the change applied and the measured result. Quiet stretches collapse into a
 * single line per day that is evidence of vigilance, never silence; events
 * injected from the sandbox palette are labeled as merchant-caused.
 */

import Link from "next/link";
import type { ReactNode } from "react";

import type {
  CausalFeed as CausalFeedPayload,
  CausalFeedCycle,
  CausalFeedDay,
  CausalFeedQuiet,
} from "@/lib/causal-feed";
import {
  actionLine,
  cycleStatus,
  dailyReviewLine,
  dayCountsLine,
  dayHeader,
  detectionWording,
  goalRelevanceText,
  journalTotalsLine,
  quietLine,
  sandboxChipLabel,
  suppressedReasonRows,
  timeOfDayUtc,
  triggerWording,
  verificationLine,
} from "@/lib/causal-feed";
import { businessErrorMessage } from "@/lib/lab";
import type { BusinessStory, ScenarioRun } from "@/lib/types";

import DecisionStatus from "../narrative/DecisionStatus";
import { ErrorNote } from "./ui";

const ROW_LABEL =
  "shrink-0 pt-0.5 font-mono text-[10px] uppercase tracking-[0.16em] text-moss sm:w-36";

function CycleRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1 sm:flex-row sm:gap-3">
      <span className={ROW_LABEL}>{label}</span>
      <div className="min-w-0 flex-1 text-sm leading-relaxed text-ink">{children}</div>
    </div>
  );
}

function CycleCard({
  cycle,
  stories,
  productNamesBySku,
}: {
  cycle: CausalFeedCycle;
  stories: BusinessStory[];
  productNamesBySku: Record<string, string>;
}) {
  const status = cycleStatus(cycle, stories);
  const sandboxChip = sandboxChipLabel(cycle);
  const time = timeOfDayUtc(cycle.business_at);
  const detections = cycle.detection.triggered;
  const measured = verificationLine(cycle.verification);
  const resolvedTime = timeOfDayUtc(cycle.resolved_at);

  return (
    <article className="rounded-md border border-brass/40 bg-brass/5 p-3.5">
      <div className="flex flex-wrap items-center gap-2">
        {time && (
          <span className="font-mono text-[10px] tabular-nums text-moss">{time}</span>
        )}
        {sandboxChip && (
          <span className="inline-flex max-w-full items-center rounded-sm border border-brass/50 bg-brass/10 px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-[0.14em] text-brass">
            {sandboxChip}
          </span>
        )}
        <DecisionStatus status={status.status} />
      </div>

      <div className="mt-3 flex flex-col gap-2.5">
        <CycleRow label="What happened">
          {triggerWording(cycle.trigger, productNamesBySku)}
        </CycleRow>

        <CycleRow label="What Margvia saw">
          {detections.length > 0 ? (
            detections.map((row, index) => {
              const relevance = goalRelevanceText(row);
              // Index in the key: one merged cycle can carry two rows for the
              // same detector with the same reason code (trigger + follow-on).
              return (
                <p key={`${row.detector_name}:${index}`}>
                  {detectionWording(row)}.{relevance ? ` ${relevance}` : ""}
                </p>
              );
            })
          ) : (
            <p>Margvia took a closer look at the business against the goal.</p>
          )}
        </CycleRow>

        <CycleRow label="What it decided">
          {status.decisionId ? (
            <Link
              href={`/console/decisions/${encodeURIComponent(status.decisionId)}`}
              className="font-medium text-ink underline underline-offset-4 hover:text-brass"
            >
              {status.headline}
            </Link>
          ) : (
            <span className="font-medium">{status.headline}</span>
          )}
        </CycleRow>

        {cycle.actions.length > 0 && (
          <CycleRow label="What changed">
            <ul className="flex flex-col gap-0.5">
              {cycle.actions.map((action, index) => (
                <li key={`${action.tool_name}:${index}`}>{actionLine(action)}</li>
              ))}
            </ul>
          </CycleRow>
        )}

        {measured && (
          <CycleRow label="What was measured">
            <p>{measured}</p>
            {resolvedTime && (
              <p className="mt-0.5 text-[12px] text-moss">
                This situation closed at {resolvedTime}.
              </p>
            )}
          </CycleRow>
        )}
      </div>
    </article>
  );
}

function QuietDetails({ quiet }: { quiet: CausalFeedQuiet }) {
  const rows = suppressedReasonRows(quiet.suppressed_reasons);
  return (
    <details className="group rounded-md border border-line bg-linen/50">
      <summary className="flex cursor-pointer list-none items-baseline gap-2 px-3 py-2 [&::-webkit-details-marker]:hidden">
        <span
          aria-hidden="true"
          className="font-mono text-[10px] text-moss motion-safe:transition-transform group-open:rotate-90"
        >
          ▸
        </span>
        <span className="text-[13px] leading-relaxed text-moss">{quietLine(quiet)}</span>
      </summary>
      <div className="border-t border-line px-3 py-2">
        <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
          Why nothing needed action
        </p>
        {rows.length > 0 ? (
          <ul className="mt-1.5 flex flex-col gap-0.5 text-[12px] text-ink">
            {rows.map((row) => (
              <li key={row}>{row}</li>
            ))}
          </ul>
        ) : (
          <p className="mt-1.5 text-[12px] text-ink">
            Every check found the business inside its normal range.
          </p>
        )}
      </div>
    </details>
  );
}

function DayBlock({
  day,
  stories,
  productNamesBySku,
}: {
  day: CausalFeedDay;
  stories: BusinessStory[];
  productNamesBySku: Record<string, string>;
}) {
  const counts = dayCountsLine(day);
  return (
    <section aria-label={`Day ${day.day}`} className="border-t border-line pt-3">
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="font-display text-base font-medium text-ink">{dayHeader(day)}</h3>
        {counts && (
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
            {counts}
          </span>
        )}
      </header>
      <div className="mt-2.5 flex flex-col gap-2.5">
        {day.cycles.map((cycle) => (
          <CycleCard
            key={cycle.correlation_id}
            cycle={cycle}
            stories={stories}
            productNamesBySku={productNamesBySku}
          />
        ))}
        {day.quiet && <QuietDetails quiet={day.quiet} />}
        {day.daily_review && (
          <p className="flex items-baseline gap-2 text-sm font-medium leading-relaxed text-ink">
            <span
              aria-hidden="true"
              className="mt-1 h-2 w-2 shrink-0 self-center rounded-full border border-brass bg-brass/20"
            />
            {dailyReviewLine(day.daily_review)}
          </p>
        )}
      </div>
    </section>
  );
}

export default function CausalFeed({
  feed,
  error,
  runStatus,
  stories,
  productNamesBySku,
}: {
  feed: CausalFeedPayload | undefined;
  error: unknown;
  runStatus: ScenarioRun["status"] | undefined;
  stories: BusinessStory[];
  productNamesBySku: Record<string, string>;
}) {
  return (
    <section className="rounded-md border border-line bg-paper p-4" aria-label="Operations journal">
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <div>
          <h2 className="font-display text-lg font-medium text-ink">Operations journal</h2>
          <p className="mt-1 text-[12px] text-moss">
            Every event, seen; every decision, explained; every change, measured. Margvia never
            stops watching.
          </p>
        </div>
        {feed && (
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
            {journalTotalsLine(feed.totals)}
          </span>
        )}
      </header>

      <div className="mt-3 flex flex-col gap-3">
        {!feed && error !== undefined && error !== null && (
          <ErrorNote message={businessErrorMessage(error)} />
        )}
        {!feed && (error === undefined || error === null) && (
          <p className="rounded-md border border-line bg-linen/60 px-4 py-6 text-center text-[12px] text-moss">
            Preparing the operations journal…
          </p>
        )}
        {feed && feed.days.length === 0 && (
          <p className="rounded-sm border border-dashed border-line px-4 py-6 text-center text-sm text-moss">
            {runStatus === "ready"
              ? "The journal fills as the week unfolds — once the scenario starts, every event your store produces is seen, weighed and answered here."
              : "No business activity has been recorded yet. The journal fills as the week unfolds."}
          </p>
        )}
        {feed &&
          feed.days.map((day) => (
            <DayBlock
              key={day.day}
              day={day}
              stories={stories}
              productNamesBySku={productNamesBySku}
            />
          ))}
      </div>
    </section>
  );
}
