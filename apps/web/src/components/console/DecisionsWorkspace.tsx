"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { useDecision, useDecisions } from "@/lib/api";
import { decisionKindLabel, formatBusinessStamp, isStrategicDecision } from "@/lib/console";

import BusinessStoryView from "../narrative/BusinessStoryView";
import DecisionStatus from "../narrative/DecisionStatus";
import GoalContext from "../narrative/GoalContext";
import DecisionMorningBrief from "./DecisionMorningBrief";
import { EmptyState, ErrorState, LoadingState } from "./primitives";
import IncidentInterventionThread from "./IncidentInterventionThread";

export default function DecisionsWorkspace({
  selectedDecisionId,
}: {
  selectedDecisionId?: string;
}) {
  const router = useRouter();
  const { data, error } = useDecisions();
  const [selectedId, setSelectedId] = useState(selectedDecisionId ?? "");

  const requestedId = selectedId || data?.decisions[0]?.decision_id;
  const selectedSummary = useMemo(() => {
    const decisions = data?.decisions ?? [];
    return decisions.find((story) => story.decision_id === requestedId) ?? null;
  }, [data?.decisions, requestedId]);
  const detail = useDecision(requestedId);
  const selected =
    detail.data?.decision_id === requestedId ? detail.data : selectedSummary;

  if (!data) {
    return error ? <ErrorState error={error} /> : <LoadingState label="Loading decisions…" />;
  }
  if (requestedId && !selected) {
    if (detail.error?.status === 404) {
      return (
        <div className="rounded-md border border-line bg-paper px-5 py-6">
          <h1 className="font-display text-2xl font-medium text-ink">Decision unavailable</h1>
          <p className="mt-2 text-sm text-moss">
            This decision is no longer available. Choose another situation from the inbox.
          </p>
          <Link
            href="/console/decisions"
            className="mt-4 inline-flex text-sm text-brass underline underline-offset-4 hover:text-ink"
          >
            Return to Decision inbox
          </Link>
        </div>
      );
    }
    if (detail.error) {
      return <ErrorState error={detail.error} label="This decision is temporarily unavailable." />;
    }
    return <LoadingState label="Loading this decision…" />;
  }
  if (!selected) {
    return (
      <EmptyState>
        Your goal is on track and no business situation currently requires action.
      </EmptyState>
    );
  }

  const choose = (decisionId: string) => {
    setSelectedId(decisionId);
    router.push(`/console/decisions/${encodeURIComponent(decisionId)}`);
  };

  return (
    <div className="pb-5">
      <header className="mb-5">
        <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
          Autonomous activity · {data.count} active and recent
        </p>
        <h1 className="mt-1 font-display text-2xl font-medium text-ink">
          What Margvia is working on
        </h1>
        <p className="mt-1 max-w-2xl text-sm text-moss">
          Select a situation to see what happened, why it matters, what changed and whether
          it worked.
        </p>
      </header>

      <div className="grid gap-5 lg:grid-cols-[17rem_minmax(0,1fr)_16rem]">
        <aside aria-label="Business decisions" className="bg-linen p-2">
          <div className="flex flex-col gap-1.5">
            {data.decisions.map((story) => {
              const active = story.decision_id === selected.decision_id;
              const primaryMetric = story.supporting_metrics[0];
              const openedAt = formatBusinessStamp(story.opened_at);
              return (
                <button
                  key={story.decision_id}
                  type="button"
                  aria-current={active ? "true" : undefined}
                  onClick={() => choose(story.decision_id)}
                  className={`border p-3 text-left transition-colors ${
                    active
                      ? "border-line bg-paper shadow-[inset_3px_0_0_var(--brass)]"
                      : "border-transparent bg-transparent hover:bg-paper/60"
                  }`}
                >
                  <span className="flex flex-wrap items-center gap-1.5">
                    <DecisionStatus status={story.status} />
                    {isStrategicDecision(story.kind) && (
                      <span className="inline-flex items-center rounded-full border border-line bg-linen px-2 py-1 font-mono text-[10px] uppercase tracking-[0.12em] text-moss">
                        {decisionKindLabel(story.kind, story.day_index)}
                      </span>
                    )}
                  </span>
                  {openedAt && (
                    <time
                      dateTime={story.opened_at}
                      className="mt-1.5 block font-mono text-[10px] uppercase tracking-[0.12em] text-ink/60"
                    >
                      {openedAt}
                    </time>
                  )}
                  <span className="mt-2 block text-sm font-medium leading-snug text-ink">
                    {story.headline}
                  </span>
                  {primaryMetric && (
                    <span className="mt-1 block font-mono text-[10px] text-moss">
                      {primaryMetric.label} · {primaryMetric.value}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </aside>

        <main className="min-w-0">
          {/* What Margvia SAID about the day this decision covered, above what
              it did: the brief is the merchant's account of the morning and
              the story below is the mechanics. */}
          {selected.morning_brief ? (
            <DecisionMorningBrief brief={selected.morning_brief} />
          ) : null}
          <div id="decision-result">
            <BusinessStoryView
              story={selected}
              showGoalContext={false}
              interventionSlot={
                // The thread is an incident conversation. A strategic run has no
                // incident to reply to, so asking for one would 404 the panel.
                isStrategicDecision(selected.kind) ? null : (
                  <IncidentInterventionThread incidentId={selected.decision_id} />
                )
              }
            />
          </div>
        </main>

        <div>
          <div className="sticky top-4 border border-line bg-paper p-4">
            <GoalContext
              relevance={selected.goal_relevance}
              metrics={selected.supporting_metrics}
            />
          </div>
        </div>
      </div>
    </div>
  );
}
