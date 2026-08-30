"use client";

import Link from "next/link";
import { useState } from "react";

import { isStrategicDecision } from "@/lib/console";
import { aggregateBusinessActivity, storyStage } from "@/lib/lab";
import type { BusinessStage, LabAggregate } from "@/lib/lab";
import { isStoryInFlight } from "@/lib/narrative";
import type { BusinessStory, GoalSummary, ScenarioRun } from "@/lib/types";

import GoalSummaryStrip from "../console/GoalSummaryStrip";
import BusinessStoryView from "../narrative/BusinessStoryView";
import DecisionStatus from "../narrative/DecisionStatus";
import BusinessActivity from "./BusinessActivity";
import BusinessStageRail from "./BusinessStageRail";

/**
 * One honest global line. Progress through the pipeline is per story (each
 * incident has its own causal chain), so the global sentence only reports
 * continuous operation: how many situations are in flight and how far the
 * selected story has come.
 */
function statusSentence(
  run: ScenarioRun,
  inFlightCount: number,
  storyCount: number,
  selected: { headline: string; stage: BusinessStage } | null,
): string {
  if (run.status === "ready") {
    return "The business is ready. Start the scenario when you want Margvia to begin observing it.";
  }
  if (run.status === "paused") {
    return "The scenario is paused. Resume it whenever you are ready.";
  }
  if (run.status === "completed") {
    if (storyCount === 0) {
      return "The scenario is complete. No business situation needed Margvia's attention.";
    }
    return inFlightCount > 0
      ? "The business activity is complete; Margvia is waiting for enough evidence to measure the results."
      : "The scenario is complete. Every story below shows how its situation ended.";
  }
  if (run.status === "extended") {
    return "The simulated week is over, but business time keeps running — Margvia stays on watch.";
  }
  if (run.status === "failed") {
    return "The scenario hit a technical problem. Open Technical details to inspect the cause.";
  }
  if (storyCount === 0) {
    return "The scenario is running. Margvia is watching your business — no situations have needed attention yet.";
  }
  const flight =
    inFlightCount === 0
      ? "no situations are in flight right now"
      : `${inFlightCount} ${inFlightCount === 1 ? "situation" : "situations"} in flight`;
  const selectedPart = selected
    ? `; “${selected.headline}” has reached “${selected.stage}”`
    : "";
  return `The scenario is running. Margvia is watching your business — ${flight}${selectedPart}.`;
}

export default function RunStory({
  run,
  aggregate,
  decisions,
  goalSource,
  productNamesBySku,
  operatingSummarySentence,
  goalSummary,
}: {
  run: ScenarioRun;
  aggregate: LabAggregate;
  decisions: BusinessStory[];
  goalSource: string | null;
  productNamesBySku: Record<string, string>;
  operatingSummarySentence?: string | null;
  /** PRD 9.6 projection for the active goal; shown once the run has completed. */
  goalSummary?: GoalSummary | null;
}) {
  const [selectedStoryId, setSelectedStoryId] = useState<string | null>(null);
  // Only an incident is a "situation". A strategic decision (goal activation,
  // daily review) is Margvia acting on the goal itself: it has no incident id,
  // so every artifact join in `storyStage` misses it and a change that is
  // already live and verified would render at "Situation found" and count as a
  // situation in flight. Strategic decisions are first-class in the Console
  // decisions workspace; this panel — and its stage rail, its counts and the
  // day cards below — stays about situations.
  const situations = decisions.filter(
    (decision) => !isStrategicDecision(decision.kind),
  );
  const visibleStories = situations.slice(0, 3);
  const story =
    visibleStories.find((candidate) => candidate.decision_id === selectedStoryId) ??
    visibleStories[0] ??
    null;
  const stage = story ? storyStage(story, aggregate) : null;
  const inFlightCount = situations.filter((decision) =>
    isStoryInFlight(decision.status),
  ).length;
  const events = run.injected_events
    .map((eventId) => aggregate.eventsById[eventId])
    .filter((event) => event !== undefined);
  const activity = aggregateBusinessActivity(events, productNamesBySku, {
    ...(run.scenario_id === "weekly_autopilot"
      ? { bucketByDayFrom: run.virtual_start }
      : {}),
    detectorRuns: aggregate.detectorRuns,
  });

  return (
    <div className="flex flex-col gap-5">
      <section className="rounded-md border border-line bg-paper px-5 py-4">
        <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
          Business status
        </p>
        <h2 className="mt-1 max-w-4xl font-display text-2xl font-medium leading-tight text-ink">
          {statusSentence(
            run,
            inFlightCount,
            situations.length,
            story && stage ? { headline: story.headline, stage } : null,
          )}
        </h2>
        {goalSource ? (
          <p className="mt-3 text-sm text-moss">
            Active goal: <Link href="/console/goal" className="underline underline-offset-4 hover:text-ink">{goalSource}</Link>
          </p>
        ) : (
          <p className="mt-3 text-sm text-brass">No active goal is available for this run.</p>
        )}
      </section>

      <section className="rounded-md border border-line bg-paper p-5">
        <p className="mb-4 font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
          {visibleStories.length > 1 ? "Business stories" : "Current business story"}
        </p>
        {visibleStories.length > 1 && (
          <div className="mb-5 grid gap-2 sm:grid-cols-3">
            {visibleStories.map((candidate) => {
              const selected = candidate.decision_id === story?.decision_id;
              return (
                <button
                  key={candidate.decision_id}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => setSelectedStoryId(candidate.decision_id)}
                  className={`rounded-sm border p-3 text-left transition-colors ${
                    selected
                      ? "border-brass bg-brass/10"
                      : "border-line bg-paper hover:border-brass/50"
                  }`}
                >
                  <DecisionStatus status={candidate.status} />
                  <span className="mt-2 block text-sm font-medium leading-snug text-ink">
                    {candidate.headline}
                  </span>
                </button>
              );
            })}
          </div>
        )}
        {decisions.length > visibleStories.length && (
          <p className="mb-4 text-[12px] text-moss">
            {visibleStories.length > 0 && (
              <>
                Showing the {visibleStories.length} highest-priority{" "}
                {visibleStories.length === 1 ? "situation" : "situations"}.{" "}
              </>
            )}
            <Link
              href="/console/decisions"
              className="text-brass underline underline-offset-4 hover:text-ink"
            >
              View all {decisions.length} decisions
            </Link>
          </p>
        )}
        {story && stage && (
          <div className="mb-5">
            <BusinessStageRail current={stage} headline={story.headline} />
          </div>
        )}
        {story ? (
          <BusinessStoryView
            story={story}
            showGoalContext
            showTechnicalDetails={false}
            headingLevel={2}
          />
        ) : (
          <p className="rounded-sm border border-dashed border-line px-4 py-6 text-center text-sm text-moss">
            Margvia is observing business activity. A complete story will appear when a material
            situation is found.
          </p>
        )}
      </section>

      <section className="rounded-md border border-line bg-paper p-5">
        <h2 className="font-display text-lg font-medium text-ink">Business activity</h2>
        <p className="mt-1 mb-4 text-sm text-moss">
          Similar operational events are combined so the business change is clear at a glance.
        </p>
        <BusinessActivity
          items={activity}
          weekly={run.scenario_id === "weekly_autopilot"}
          virtualStart={run.virtual_start}
          stories={situations}
          totalDays={7}
        />
      </section>

      {run.status === "completed" && (
        <section className="rounded-md border border-moss/40 bg-moss/5 p-5">
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
            Final goal report
          </p>
          <h2 className="mt-2 max-w-4xl font-display text-2xl font-medium leading-tight text-ink">
            {operatingSummarySentence ??
              "The scenario is complete. Review the measured decisions above against the active goal."}
          </h2>
          {goalSummary && (
            <div className="mt-4">
              <GoalSummaryStrip summary={goalSummary} />
            </div>
          )}
        </section>
      )}
    </div>
  );
}
