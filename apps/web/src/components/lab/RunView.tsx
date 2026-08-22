"use client";

/**
 * Live scenario-run view (PRD 23 controls list): SWR-polled (2s) view of one
 * `scenario_runs` document plus the aggregate of every incident business
 * trace — injected raw events with payloads, DetectorRuns (including
 * suppressions with reason codes and observed/threshold values), signals,
 * incidents (linking into the Console), model calls / tokens / estimated
 * cost, tool calls with state mutations, and business + technical trace
 * references.
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback } from "react";

import { useScenarioRun, useScenarios } from "@/lib/api";
import {
  errorMessage,
  formatCost,
  formatInt,
  formatStamp,
  runStatusTone,
  useLabAggregate,
  useScenarioControls,
} from "@/lib/lab";
import type { ScenarioRun } from "@/lib/types";

import DetectorRunsTable from "./DetectorRunsTable";
import EventFeed from "./EventFeed";
import IncidentsPanel from "./IncidentsPanel";
import ModelCallsPanel from "./ModelCallsPanel";
import SignalsPanel from "./SignalsPanel";
import ToolCallsPanel from "./ToolCallsPanel";
import TraceRefsPanel from "./TraceRefsPanel";
import VerificationsPanel from "./VerificationsPanel";
import { Chip, EmptyState, ErrorNote, LabButton, Section } from "./ui";

export default function RunView({ runId }: { runId: string }) {
  const router = useRouter();
  const { data: run, error: runError, mutate } = useScenarioRun(runId);
  const { data: scenarioList } = useScenarios();
  const aggregate = useLabAggregate();

  const onUpdate = useCallback(
    (updated: ScenarioRun) => {
      if (updated.scenario_run_id === runId) {
        void mutate(updated, { revalidate: false });
      } else {
        // Reset opens a fresh run document: follow it.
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
          className="font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
        >
          ← Scenario Lab
        </Link>
        <div className="mt-4">
          <ErrorNote
            message={`scenario run ${runId} is not available (${errorMessage(
              runError,
            )}) — a scenario reset clears previous runs`}
          />
        </div>
      </div>
    );
  }

  const scenario = scenarioList?.scenarios.find((s) => s.scenario_id === run?.scenario_id);
  const data = aggregate.data;
  const progressPct =
    run && run.total_entries > 0
      ? Math.min(100, Math.round((run.current_index / run.total_entries) * 100))
      : 0;
  const suppressedCount =
    data?.detectorRuns.filter((d) => d.decision === "SUPPRESSED").length ?? 0;

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-4 px-5 py-8 sm:px-8">
      <header>
        <Link
          href="/lab"
          className="font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
        >
          ← Scenario Lab
        </Link>
        <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h1 className="font-display text-2xl text-ink">
            {scenario?.title ?? run?.scenario_id ?? "Scenario run"}
          </h1>
          {run && (
            <>
              <Chip tone={runStatusTone(run.status)} live={run.status === "running"}>
                {run.status}
              </Chip>
              <span
                key={run.current_index}
                className="value-tick font-mono text-[11px] text-ink"
              >
                entry {run.current_index}/{run.total_entries}
              </span>
              <span className="font-mono text-[11px] text-moss">
                virtual day {run.virtual_day}
              </span>
              <span className="font-mono text-[11px] text-moss/70">×{run.time_scale} time</span>
              <span className="font-mono text-[10px] text-moss/70" title={run.scenario_run_id}>
                {run.scenario_run_id}
              </span>
            </>
          )}
        </div>

        {run && (
          <div
            className="mt-3 h-1 w-full overflow-hidden rounded-full bg-linen"
            role="progressbar"
            aria-valuenow={progressPct}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="timeline progress"
          >
            <div
              className="h-full bg-brass motion-safe:transition-[width] motion-safe:duration-500"
              style={{ width: `${progressPct}%` }}
            />
          </div>
        )}

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <LabButton
            label="Run"
            primary
            busy={controls.pending === "run"}
            disabled={!run || controls.pending !== null || run.status === "completed"}
            onClick={() => void controls.invoke("run")}
          />
          <LabButton
            label="Step"
            busy={controls.pending === "step"}
            disabled={
              !run ||
              controls.pending !== null ||
              run.status === "running" ||
              run.status === "completed"
            }
            onClick={() => void controls.invoke("step")}
          />
          <LabButton
            label="Pause"
            busy={controls.pending === "pause"}
            disabled={!run || controls.pending !== null || run.status !== "running"}
            onClick={() => void controls.invoke("pause")}
          />
          <LabButton
            label="Reset"
            busy={controls.pending === "reset"}
            disabled={!run || controls.pending !== null}
            onClick={() => void controls.invoke("reset")}
          />
          {run && (
            <span className="font-mono text-[10px] text-moss/70">
              started {formatStamp(run.started_at)} · completed {formatStamp(run.completed_at)}
            </span>
          )}
        </div>
        {controls.error && (
          <div className="mt-2">
            <ErrorNote message={controls.error} />
          </div>
        )}
        {aggregate.error && (
          <div className="mt-2">
            <ErrorNote message={`trace aggregation failed: ${errorMessage(aggregate.error)}`} />
          </div>
        )}

        {run && run.errors.length > 0 && (
          <ul className="mt-2 flex flex-col gap-1">
            {run.errors.map((entry) => (
              <li key={`${entry.index}-${entry.error}`}>
                <ErrorNote message={`timeline entry ${entry.index}: ${entry.error}`} />
              </li>
            ))}
          </ul>
        )}
        {run && run.notes.length > 0 && (
          <ul className="mt-2 flex flex-col gap-1 border-l-2 border-line pl-3">
            {run.notes.map((note) => (
              <li key={`${note.index}-${note.note}`} className="font-mono text-[10px] text-moss">
                [{note.expect ? "expect" : "note"} @ entry {note.index}] {note.note}
              </li>
            ))}
          </ul>
        )}
        {run && (
          <p className="mt-2 font-mono text-[10px] text-moss/70">
            seed:{" "}
            {Object.entries(run.seed_counts)
              .map(([name, count]) => `${name} ${count}`)
              .join(" · ")}
          </p>
        )}
      </header>

      <Section
        title="Detector runs"
        meta={
          data
            ? `${data.detectorRuns.length} evaluations · ${suppressedCount} suppressed`
            : "…"
        }
      >
        {data ? (
          <DetectorRunsTable
            runs={data.detectorRuns}
            incidentByCorrelation={data.incidentByCorrelation}
          />
        ) : (
          <EmptyState>aggregating incident traces…</EmptyState>
        )}
      </Section>

      <Section title="Signals" meta={data ? `${data.signals.length} emitted` : "…"}>
        {data ? (
          <SignalsPanel signals={data.signals} />
        ) : (
          <EmptyState>aggregating incident traces…</EmptyState>
        )}
      </Section>

      <Section title="Incidents" meta={data ? `${data.incidents.length} opened` : "…"}>
        {data ? (
          <IncidentsPanel incidents={data.incidents} />
        ) : (
          <EmptyState>aggregating incident traces…</EmptyState>
        )}
      </Section>

      <Section
        title="Model calls · tokens · estimated cost"
        meta={
          data
            ? `${formatInt(data.totals.modelCallCount)} calls · ${formatInt(
                data.totals.tokens.total_tokens,
              )} tokens · ${formatCost(data.totals.estimatedCostUsd)}`
            : "…"
        }
      >
        {data ? (
          <ModelCallsPanel
            totals={data.totals}
            agentRuns={data.agentRuns}
            modelCalls={data.modelCalls}
          />
        ) : (
          <EmptyState>aggregating incident traces…</EmptyState>
        )}
      </Section>

      <Section title="Tool calls" meta={data ? `${data.actions.length} executed` : "…"}>
        {data ? (
          <ToolCallsPanel actions={data.actions} />
        ) : (
          <EmptyState>aggregating incident traces…</EmptyState>
        )}
      </Section>

      <Section
        title="Verifications"
        meta={data ? `${data.verifications.length} scheduled` : "…"}
      >
        {data ? (
          <VerificationsPanel verifications={data.verifications} />
        ) : (
          <EmptyState>aggregating incident traces…</EmptyState>
        )}
      </Section>

      <Section
        title="Injected raw events"
        meta={run ? `${run.injected_events.length} injected` : "…"}
        collapsible
        defaultOpen={false}
      >
        {run ? (
          <EventFeed injectedIds={run.injected_events} eventsById={data?.eventsById ?? {}} />
        ) : (
          <EmptyState>loading run…</EmptyState>
        )}
      </Section>

      <Section
        title="Trace references"
        meta={data ? `${data.traceRefs.length} technical refs` : "…"}
      >
        {data ? (
          <TraceRefsPanel incidents={data.incidents} traceRefs={data.traceRefs} />
        ) : (
          <EmptyState>aggregating incident traces…</EmptyState>
        )}
      </Section>
    </div>
  );
}
