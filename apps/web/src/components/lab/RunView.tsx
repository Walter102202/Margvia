"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback } from "react";

import {
  useCausalFeed,
  useCurrentGoal,
  useGoalSummary,
  useDecisions,
  useOperatingSummary,
  useScenarioEvents,
  useScenarioRun,
  useScenarios,
  useStorefront,
} from "@/lib/api";
import {
  businessErrorMessage,
  errorMessage,
  formatCost,
  formatInt,
  formatStamp,
  runStatusTone,
  useLabAggregate,
  useScenarioControls,
} from "@/lib/lab";
import type { ScenarioRun } from "@/lib/types";

import BusinessClockStrip from "../BusinessClockStrip";
import { ErrorState } from "../console/primitives";
import CausalFeed from "./CausalFeed";
import DetectorRunsTable from "./DetectorRunsTable";
import EventFeed from "./EventFeed";
import IncidentsPanel from "./IncidentsPanel";
import ModelCallsPanel from "./ModelCallsPanel";
import PerturbationPalette from "./PerturbationPalette";
import RunStory from "./RunStory";
import SignalsPanel from "./SignalsPanel";
import ToolCallsPanel from "./ToolCallsPanel";
import TraceRefsPanel from "./TraceRefsPanel";
import VerificationsPanel from "./VerificationsPanel";
import { Chip, EmptyState, ErrorNote, LabButton, Section } from "./ui";

function friendlyRunStatus(status: ScenarioRun["status"]): string {
  return {
    ready: "Ready",
    running: "Running",
    paused: "Paused",
    completed: "Completed",
    extended: "Week extended",
    failed: "Needs attention",
  }[status];
}

export default function RunView({ runId }: { runId: string }) {
  const router = useRouter();
  const { data: run, error: runError, mutate } = useScenarioRun(runId);
  const scenarioEvents = useScenarioEvents(runId);
  const { data: scenarioList } = useScenarios();
  const aggregate = useLabAggregate();
  const causalFeed = useCausalFeed(runId);
  const decisions = useDecisions();
  const operatingSummary = useOperatingSummary();
  const { data: goal } = useCurrentGoal();
  // The final goal report only renders once the run has completed; do not
  // re-project the whole goal every poll for the entire run before that.
  const goalSummary = useGoalSummary(run?.status === "completed" ? goal?.goal_id : null);
  const storefront = useStorefront();

  const onUpdate = useCallback(
    (updated: ScenarioRun) => {
      if (updated.scenario_run_id === runId) {
        void mutate(updated, { revalidate: false });
      } else {
        router.push(`/lab/runs/${encodeURIComponent(updated.scenario_run_id)}`);
      }
    },
    [runId, mutate, router],
  );
  const controls = useScenarioControls(run?.scenario_id, onUpdate);

  if (runError && !run) {
    return (
      <div className="mx-auto w-full max-w-6xl px-5 py-8 sm:px-8">
        <Link
          href="/lab"
          className="font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline underline-offset-4 hover:text-ink"
        >
          ← Scenario Lab
        </Link>
        <div className="mt-4">
          <ErrorState
            error={runError}
            label="This scenario run is no longer available. It may have been replaced when the scenario was prepared again."
          />
        </div>
      </div>
    );
  }

  const scenario = scenarioList?.scenarios.find((item) => item.scenario_id === run?.scenario_id);
  const data = aggregate.data
    ? {
        ...aggregate.data,
        eventsById: {
          ...aggregate.data.eventsById,
          ...Object.fromEntries(
            (scenarioEvents.data?.events ?? []).map((event) => [event.event_id, event]),
          ),
        },
      }
    : undefined;
  // Decisions are store-wide by construction: preparing a scenario clears the
  // entire store (PRD section 23 reset semantics), so every incident — and
  // therefore every decision — belongs to the current run. No per-run filter
  // exists in the data, and pretending to scope here would be a no-op.
  const runDecisions = decisions.data?.decisions ?? [];
  const productNamesBySku = Object.fromEntries(
    storefront.data?.products.map((product) => [product.sku, product.name]) ?? [],
  );
  const progressPct =
    run && run.total_entries > 0
      ? Math.min(100, Math.round((run.current_index / run.total_entries) * 100))
      : 0;
  // "Did not trigger" spans every non-emitting decision — NO_MATERIAL_CHANGE is
  // by far the most common one, SUPPRESSED is the explicit gate.
  const suppressedCount =
    data?.detectorRuns.filter(
      (detectorRun) =>
        detectorRun.decision !== "TRIGGERED" &&
        detectorRun.decision !== "UPDATED_EXISTING_INCIDENT",
    ).length ?? 0;
  const technicalErrors = [
    controls.error ? `control: ${controls.error}` : null,
    aggregate.error ? `evidence: ${errorMessage(aggregate.error)}` : null,
    ...(run?.errors.map((entry) => `entry ${entry.index}: ${entry.error}`) ?? []),
  ].filter((message): message is string => message !== null);

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-5 px-5 py-8 sm:px-8">
      <header>
        <Link
          href="/lab"
          className="font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline underline-offset-4 hover:text-ink"
        >
          ← Scenario Lab
        </Link>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <h1 className="font-display text-3xl font-medium text-ink">
            {scenario?.title ?? "Business scenario"}
          </h1>
          {run && (
            <Chip
              tone={runStatusTone(run.status)}
              live={run.status === "running" || run.status === "extended"}
            >
              {friendlyRunStatus(run.status)}
            </Chip>
          )}
        </div>
      </header>

      {run && <BusinessClockStrip clock={run.business_clock} onChanged={() => void mutate()} />}

      {run && data ? (
        <RunStory
          run={run}
          aggregate={data}
          decisions={runDecisions}
          goalSource={goal?.source_text ?? scenario?.goal_text ?? null}
          productNamesBySku={productNamesBySku}
          operatingSummarySentence={operatingSummary.data?.sentence}
          goalSummary={goalSummary.data ?? null}
        />
      ) : (
        <p className="rounded-md border border-line bg-paper px-4 py-8 text-center text-sm text-moss">
          Preparing the live business story…
        </p>
      )}

      {run && (
        <section className="rounded-md border border-line bg-paper p-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="font-display text-lg font-medium text-ink">Scenario controls</h2>
              <p className="mt-1 text-[12px] text-moss">{progressPct}% of the scenario is complete.</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <LabButton
                label="Run automatically"
                primary
                busy={controls.pending === "run"}
                disabled={
                  controls.pending !== null ||
                  run.status === "completed" ||
                  run.status === "extended"
                }
                onClick={() => void controls.invoke("run")}
              />
              <LabButton
                label="Step through"
                busy={controls.pending === "step"}
                disabled={
                  controls.pending !== null ||
                  run.status === "running" ||
                  run.status === "completed" ||
                  run.status === "extended"
                }
                onClick={() => void controls.invoke("step")}
              />
              <LabButton
                label="Pause"
                busy={controls.pending === "pause"}
                disabled={
                  controls.pending !== null ||
                  (run.status !== "running" && run.status !== "extended")
                }
                onClick={() => void controls.invoke("pause")}
              />
              <LabButton
                label="Continue the week"
                busy={controls.pending === "continue"}
                disabled={controls.pending !== null || run.status !== "completed"}
                onClick={() => void controls.invoke("continue")}
              />
            </div>
          </div>
          <div
            className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-linen"
            role="progressbar"
            aria-valuenow={progressPct}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="Scenario progress"
          >
            <div
              className="h-full bg-brass motion-safe:transition-[width] motion-safe:duration-500"
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </section>
      )}

      {run && (
        <PerturbationPalette
          runStatus={run.status}
          onInjected={() => {
            // An injection lands as ordinary raw events: refresh the journal
            // and the evidence aggregate right away so the reaction is visible.
            void causalFeed.mutate();
            void aggregate.mutate();
          }}
        />
      )}

      <CausalFeed
        feed={causalFeed.data}
        error={causalFeed.error}
        runStatus={run?.status}
        stories={runDecisions}
        productNamesBySku={productNamesBySku}
      />

      {controls.error && <ErrorNote message={businessErrorMessage(controls.error)} />}
      {aggregate.error && (
        <ErrorNote message={businessErrorMessage(aggregate.error)} />
      )}
      {run && run.errors.length > 0 && (
        <ErrorNote message="Margvia could not complete part of this scenario. Open Technical details to inspect the cause." />
      )}

      <details className="group rounded-md border border-line bg-paper">
        <summary className="cursor-pointer select-none border-line bg-linen px-4 py-3 font-mono text-[11px] uppercase tracking-[0.18em] text-brass group-open:border-b hover:text-ink">
          Technical details
        </summary>
        <div className="flex flex-col gap-4 p-4">
          {technicalErrors.length > 0 && (
            <section className="rounded-md border border-line bg-paper p-3">
              <h2 className="font-display text-base font-medium text-ink">Runtime errors</h2>
              <pre className="mt-2 whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-ink">
                {technicalErrors.join("\n")}
              </pre>
            </section>
          )}
          {run && (
            <section className="rounded-md border border-line bg-paper p-3">
              <div className="grid gap-2 font-mono text-[11px] text-ink sm:grid-cols-2 lg:grid-cols-4">
                <span>run {run.scenario_run_id}</span>
                <span>entry {run.current_index}/{run.total_entries}</span>
                <span>virtual day {run.virtual_day}</span>
                <span>×{run.time_scale} time</span>
                <span>started {formatStamp(run.started_at)}</span>
                <span>completed {formatStamp(run.completed_at)}</span>
              </div>
              {run.notes.length > 0 && (
                <ul className="mt-3 border-l-2 border-line pl-3 font-mono text-[10px] text-moss">
                  {run.notes.map((note) => (
                    <li key={`${note.index}-${note.note}`}>[{note.index}] {note.note}</li>
                  ))}
                </ul>
              )}
              <p className="mt-3 font-mono text-[10px] text-moss">
                seed: {Object.entries(run.seed_counts).map(([name, count]) => `${name} ${count}`).join(" · ")}
              </p>
              <div className="mt-3 border-t border-line pt-3">
                <LabButton
                  label="Reset scenario data"
                  busy={controls.pending === "reset"}
                  disabled={controls.pending !== null}
                  onClick={() => void controls.invoke("reset")}
                />
              </div>
            </section>
          )}

          <Section
            title="Detector runs"
            meta={data ? `${data.detectorRuns.length} evaluations · ${suppressedCount} did not trigger` : "…"}
          >
            {data ? (
              <DetectorRunsTable runs={data.detectorRuns} incidentByCorrelation={data.incidentByCorrelation} />
            ) : (
              <EmptyState>Aggregating traces…</EmptyState>
            )}
          </Section>

          <Section title="Signals" meta={data ? `${data.signals.length} emitted` : "…"}>
            {data ? <SignalsPanel signals={data.signals} /> : <EmptyState>Aggregating traces…</EmptyState>}
          </Section>

          <Section title="Incidents" meta={data ? `${data.incidents.length} opened` : "…"}>
            {data ? <IncidentsPanel incidents={data.incidents} /> : <EmptyState>Aggregating traces…</EmptyState>}
          </Section>

          <Section
            title="Model calls · tokens · estimated cost"
            meta={
              data
                ? `${formatInt(data.totals.modelCallCount)} calls · ${formatInt(data.totals.tokens.total_tokens)} tokens · ${formatCost(data.totals.estimatedCostUsd)}`
                : "…"
            }
          >
            {data ? (
              <ModelCallsPanel totals={data.totals} agentRuns={data.agentRuns} modelCalls={data.modelCalls} />
            ) : (
              <EmptyState>Aggregating traces…</EmptyState>
            )}
          </Section>

          <Section title="Tool calls" meta={data ? `${data.actions.length} executed` : "…"}>
            {data ? <ToolCallsPanel actions={data.actions} /> : <EmptyState>Aggregating traces…</EmptyState>}
          </Section>

          <Section title="Verifications" meta={data ? `${data.verifications.length} scheduled` : "…"}>
            {data ? <VerificationsPanel verifications={data.verifications} /> : <EmptyState>Aggregating traces…</EmptyState>}
          </Section>

          <Section title="Injected raw events" meta={run ? `${run.injected_events.length} injected` : "…"}>
            {run ? (
              <EventFeed injectedIds={run.injected_events} eventsById={data?.eventsById ?? {}} />
            ) : (
              <EmptyState>Loading run…</EmptyState>
            )}
          </Section>

          <Section title="Trace references" meta={data ? `${data.traceRefs.length} technical refs` : "…"}>
            {data ? (
              <TraceRefsPanel incidents={data.incidents} traceRefs={data.traceRefs} />
            ) : (
              <EmptyState>Aggregating traces…</EmptyState>
            )}
          </Section>
        </div>
      </details>
    </div>
  );
}
