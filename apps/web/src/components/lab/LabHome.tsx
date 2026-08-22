"use client";

/**
 * Scenario Lab home (PRD 23): the list of deterministic scenarios with the
 * reset / run / step / pause controls. Scenario playback injects raw
 * operational events only — every signal, incident, plan and action seen in a
 * run is produced by the normal pipeline.
 *
 * Because `reset` clears the store (goals included) and detector signals must
 * pass the goal gate (PRD 13.2), each card also offers a one-click
 * compile-and-activate of the scenario's goal sentence via the normal
 * /v1/goals endpoints, and enforces the canonical order (PRD 23 "Reset
 * semantics"): reset asks for confirmation while a goal is active and reports
 * the goal it wiped; run/step stay disabled until a goal is active, mirroring
 * the backend's 409 NO_ACTIVE_GOAL guardrail.
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { api, useCurrentGoal, useScenarioRun, useScenarios } from "@/lib/api";
import {
  errorMessage,
  runStatusTone,
  useRememberedRunId,
  useScenarioControls,
} from "@/lib/lab";
import type { ScenarioControlKind } from "@/lib/lab";
import { isCompileError } from "@/lib/types";
import type { GoalContract, GoalContractDraft, ScenarioRun, ScenarioSummary } from "@/lib/types";

import JsonViewer from "./JsonViewer";
import { Chip, ErrorNote, LabButton } from "./ui";

function ScenarioCard({
  scenario,
  goal,
  refreshGoal,
}: {
  scenario: ScenarioSummary;
  goal: GoalContract | null | undefined;
  refreshGoal: () => void;
}) {
  const router = useRouter();
  const [goalBusy, setGoalBusy] = useState(false);
  const [goalError, setGoalError] = useState<string | null>(null);

  // Last run started from this browser (localStorage-backed, hydration-safe;
  // useScenarioControls remembers every new run id, which re-renders this).
  const runId = useRememberedRunId(scenario.scenario_id);

  const onUpdate = useCallback(
    (run: ScenarioRun, kind: ScenarioControlKind) => {
      if (kind === "run") {
        router.push(`/lab/runs/${encodeURIComponent(run.scenario_run_id)}`);
      }
    },
    [router],
  );
  const controls = useScenarioControls(scenario.scenario_id, onUpdate);
  const { data: run } = useScenarioRun(runId);

  const goalActive = goal != null && (goal.status === "active" || goal.status === "paused");
  // Playback (run/step) needs status "active": the backend refuses otherwise
  // (409 NO_ACTIVE_GOAL) because a goal-less run only records suppressed detectors.
  const goalRunnable = goal?.status === "active";

  // Reset deletes the whole store, active goal included: arm a confirm step
  // while a goal exists, and surface what a reset actually wiped afterwards.
  const [confirmReset, setConfirmReset] = useState(false);
  const [wipedGoal, setWipedGoal] = useState<ScenarioRun["wiped_goal"]>(null);
  useEffect(() => {
    if (!confirmReset) return;
    const timer = setTimeout(() => setConfirmReset(false), 6000);
    return () => clearTimeout(timer);
  }, [confirmReset]);

  const resetScenario = async () => {
    if (goalActive && !confirmReset) {
      setConfirmReset(true);
      return;
    }
    setConfirmReset(false);
    const result = await controls.invoke("reset");
    if (result?.wiped_goal) setWipedGoal(result.wiped_goal);
    refreshGoal();
  };

  const activateGoal = async () => {
    setGoalBusy(true);
    setGoalError(null);
    try {
      const compiled = await api.compileGoal(scenario.goal_text);
      if (isCompileError(compiled)) {
        throw new Error(`${compiled.error}: ${compiled.explanation}`);
      }
      const created = await api.createGoal(compiled as GoalContractDraft);
      await api.activateGoal(created.goal_id);
      setWipedGoal(null);
      refreshGoal();
    } catch (cause) {
      setGoalError(errorMessage(cause));
    } finally {
      setGoalBusy(false);
    }
  };

  return (
    <article className="rounded-md border border-line bg-paper p-4">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h2 className="font-display text-lg text-ink">{scenario.title}</h2>
        <span className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
          {scenario.scenario_id}
        </span>
        <span className="font-mono text-[10px] text-moss/70">
          ×{scenario.time_scale} time · {scenario.timeline_entries} timeline entries
        </span>
      </div>
      <p className="mt-1 max-w-3xl text-sm text-ink/80">{scenario.description}</p>

      {scenario.goal_text && (
        <details className="mt-2">
          <summary className="cursor-pointer select-none font-mono text-[10px] uppercase tracking-[0.16em] text-brass hover:text-ink">
            goal sentence
          </summary>
          <p className="mt-1 max-w-3xl border-l-2 border-line pl-3 font-mono text-[11px] text-ink/80">
            {scenario.goal_text}
          </p>
        </details>
      )}
      {Object.keys(scenario.expected).length > 0 && (
        <div className="mt-1">
          <JsonViewer value={scenario.expected} label="expected outcome" />
        </div>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <span title={goalActive ? "Reset deletes the whole store, active goal included" : undefined}>
          <LabButton
            label={confirmReset ? "Confirm reset — deletes goal" : "Reset"}
            busy={controls.pending === "reset"}
            disabled={controls.pending !== null}
            onClick={() => void resetScenario()}
          />
        </span>
        {scenario.goal_text && (
          <LabButton
            label={goalActive ? "Goal active" : "Activate goal"}
            busy={goalBusy}
            disabled={goalActive || goalBusy || controls.pending !== null}
            onClick={() => void activateGoal()}
          />
        )}
        <span title={goalRunnable ? undefined : "Activate a goal first — playback refuses without one"}>
          <LabButton
            label="Run"
            primary
            busy={controls.pending === "run"}
            disabled={!goalRunnable || controls.pending !== null}
            onClick={() => void controls.invoke("run")}
          />
        </span>
        <span title={goalRunnable ? undefined : "Activate a goal first — playback refuses without one"}>
          <LabButton
            label="Step"
            busy={controls.pending === "step"}
            disabled={!goalRunnable || controls.pending !== null}
            onClick={() => void controls.invoke("step")}
          />
        </span>
        <LabButton
          label="Pause"
          busy={controls.pending === "pause"}
          disabled={controls.pending !== null}
          onClick={() => void controls.invoke("pause")}
        />

        {run && (
          <span className="ml-1 flex flex-wrap items-center gap-2">
            <Chip tone={runStatusTone(run.status)} live={run.status === "running"}>
              {run.status}
            </Chip>
            <span className="font-mono text-[10px] text-moss/70">
              entry {run.current_index}/{run.total_entries} · day {run.virtual_day}
            </span>
          </span>
        )}
        {runId && (
          <Link
            href={`/lab/runs/${encodeURIComponent(runId)}`}
            className="font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
          >
            open live run →
          </Link>
        )}
      </div>

      {!goalRunnable && scenario.goal_text && (
        <p className="mt-2 font-mono text-[10px] uppercase tracking-[0.16em] text-amber-700">
          run &amp; step need an active goal — a goal-less run only records suppressed
          detector runs (GOAL_NOT_AFFECTED)
        </p>
      )}
      {wipedGoal && !goalActive && (
        <div
          role="status"
          className="mt-2 rounded-sm border border-amber-700/40 bg-amber-500/10 px-2.5 py-1.5 font-mono text-[11px] text-amber-800"
        >
          reset deleted the active goal ({wipedGoal.goal_id}) — activate a goal again
          before running
        </div>
      )}
      {controls.error && (
        <div className="mt-2">
          <ErrorNote message={controls.error} />
        </div>
      )}
      {goalError && (
        <div className="mt-2">
          <ErrorNote message={`Goal activation failed — ${goalError}`} />
        </div>
      )}
    </article>
  );
}

export default function LabHome() {
  const scenarios = useScenarios();
  const { data: goal, mutate: mutateGoal } = useCurrentGoal();
  const refreshGoal = useCallback(() => {
    void mutateGoal();
  }, [mutateGoal]);

  return (
    <div className="mx-auto w-full max-w-6xl px-5 py-8 sm:px-8">
      <header>
        <h1 className="font-display text-2xl text-ink">Scenario Lab</h1>
        <p className="mt-1 max-w-3xl text-sm text-ink/80">
          Deterministic scenarios for reproducibility, testing and the unedited demo. Every
          control injects raw operational events through the normal ingestion path — never
          synthetic signals — so what you watch is the real pipeline: state update, detector
          run, signal, incident, plan, tools, verification, cost.
        </p>
        <div className="mt-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <span className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
            goal gate
          </span>
          {goal ? (
            <>
              <Chip tone={goal.status === "active" ? "moss" : "amber"}>{goal.status}</Chip>
              <span className="max-w-2xl font-mono text-[11px] text-ink/80">
                {goal.source_text}
              </span>
            </>
          ) : (
            <span className="font-mono text-[11px] text-moss/80">
              no goal is active — reset a scenario, then activate its goal so detector
              signals pass the goal gate (PRD 13.2)
            </span>
          )}
        </div>
      </header>

      <div className="mt-6 flex flex-col gap-4">
        {scenarios.error && <ErrorNote message={errorMessage(scenarios.error)} />}
        {!scenarios.data && !scenarios.error && (
          <p className="font-mono text-[11px] text-moss/70">loading scenarios…</p>
        )}
        {scenarios.data?.scenarios.map((scenario) => (
          <ScenarioCard
            key={scenario.scenario_id}
            scenario={scenario}
            goal={goal}
            refreshGoal={refreshGoal}
          />
        ))}
        {scenarios.data && scenarios.data.count === 0 && (
          <p className="font-mono text-[11px] text-moss/70">
            no scenario definitions found under the scenarios directory
          </p>
        )}
      </div>
    </div>
  );
}
