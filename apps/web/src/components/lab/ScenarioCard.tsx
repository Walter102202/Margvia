"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import {
  prepareScenario,
  ScenarioPreparationError,
  useScenarioRun,
} from "@/lib/api";
import {
  businessErrorMessage,
  rememberRunId,
  runStatusTone,
  useRememberedRunId,
  useScenarioControls,
} from "@/lib/lab";
import type { ScenarioControlKind } from "@/lib/lab";
import { scenarioBusinessCopy } from "@/lib/scenario-copy";
import type { GoalContract, ScenarioRun, ScenarioSummary } from "@/lib/types";

import JsonViewer from "./JsonViewer";
import { Chip, ErrorNote, LabButton } from "./ui";

const RUNNABLE_STATUSES = new Set<ScenarioRun["status"]>(["ready", "paused"]);
type CommerceAuthority = "checking" | "unavailable" | "shopify" | "simulated";

function StoryPoint({ title, children }: { title: string; children: string }) {
  return (
    <section className="border-l-2 border-line pl-3">
      <h3 className="font-display text-sm font-medium text-ink">{title}</h3>
      <p className="mt-1 text-sm leading-relaxed text-ink/80">{children}</p>
    </section>
  );
}

export default function ScenarioCard({
  scenario,
  goal,
  refreshGoal,
  liveRunId = null,
  commerceAuthority = "simulated",
}: {
  scenario: ScenarioSummary;
  goal: GoalContract | null | undefined;
  refreshGoal: () => void | Promise<void>;
  /** The run the server currently has for THIS scenario, if any (LabHome reads
   *  it from the business clock). Null when another scenario holds the clock. */
  liveRunId?: string | null;
  /** Controls stay closed until the activity capability positively confirms
   *  that simulated commerce owns the store. */
  commerceAuthority?: CommerceAuthority;
}) {
  const router = useRouter();
  const copy = scenarioBusinessCopy(scenario.scenario_id);
  const rememberedRunId = useRememberedRunId(scenario.scenario_id);
  // Two different questions, and localStorage can only answer one of them.
  // "Is something running right now?" is global server state — a run started
  // from another browser, another machine, or the API is just as real, and the
  // card used to offer "Prepare scenario" straight through a live week.
  // "What did I run last?" is genuinely per-browser, and outlives the server's
  // memory of it once another scenario takes the clock. So the server wins for
  // the present and the remembered id remains the fallback.
  const trackedRunId = liveRunId ?? rememberedRunId;
  const { data: rememberedRun } = useScenarioRun(trackedRunId);
  const [preparedRun, setPreparedRun] = useState<ScenarioRun | null>(null);
  const [preparedGoalActive, setPreparedGoalActive] = useState(false);
  const [preparing, setPreparing] = useState(false);
  const [preparationError, setPreparationError] = useState<string | null>(null);
  const [confirmPrepare, setConfirmPrepare] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  const [wipedGoal, setWipedGoal] = useState<ScenarioRun["wiped_goal"]>(null);

  const currentRun = rememberedRun ?? preparedRun;
  const goalActive = goal?.status === "active" || goal?.status === "paused";
  const matchingGoalActive =
    goal?.status === "active" && goal.source_text === scenario.goal_text;
  const goalRunnable =
    preparationError === null &&
    (preparedGoalActive || matchingGoalActive) &&
    currentRun != null &&
    RUNNABLE_STATUSES.has(currentRun.status);

  useEffect(() => {
    if (!confirmPrepare && !confirmReset) return;
    const timer = setTimeout(() => {
      setConfirmPrepare(false);
      setConfirmReset(false);
    }, 6000);
    return () => clearTimeout(timer);
  }, [confirmPrepare, confirmReset]);

  const onUpdate = useCallback(
    (run: ScenarioRun, kind: ScenarioControlKind) => {
      setPreparedRun(run);
      if (kind === "run") {
        router.push(`/lab/runs/${encodeURIComponent(run.scenario_run_id)}`);
      }
    },
    [router],
  );
  const controls = useScenarioControls(scenario.scenario_id, onUpdate);

  const prepare = async () => {
    if (goalActive && !confirmPrepare) {
      setConfirmPrepare(true);
      return;
    }
    setConfirmPrepare(false);
    setPreparing(true);
    setPreparationError(null);
    setPreparedGoalActive(false);
    try {
      const result = await prepareScenario(scenario, refreshGoal);
      rememberRunId(scenario.scenario_id, result.run.scenario_run_id);
      setPreparedRun(result.run);
      setPreparedGoalActive(true);
      setWipedGoal(null);
    } catch (cause) {
      const step =
        cause instanceof ScenarioPreparationError ? cause.step : "preparing the scenario";
      setPreparationError(
        `Preparation failed while ${step}: ${businessErrorMessage(cause)}`,
      );
      if (cause instanceof ScenarioPreparationError && cause.step !== "resetting demo data") {
        await refreshGoal();
      }
    } finally {
      setPreparing(false);
    }
  };

  const reset = async () => {
    if (goalActive && !confirmReset) {
      setConfirmReset(true);
      return;
    }
    setConfirmReset(false);
    const result = await controls.invoke("reset");
    if (result) {
      setPreparedRun(result);
      setPreparedGoalActive(false);
      setWipedGoal(result.wiped_goal ?? null);
    }
    await refreshGoal();
  };

  return (
    <article className="rounded-md border border-line bg-paper p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-display text-xl font-medium text-ink">{scenario.title}</h2>
          <p className="mt-1 font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
            {copy.durationLabel}
          </p>
        </div>
        {(preparedGoalActive || (matchingGoalActive && currentRun)) && (
          <Chip tone="moss">Prepared</Chip>
        )}
      </div>

      <div className="mt-4 grid gap-4 md:grid-cols-2">
        <StoryPoint title="Situation">{copy.situation}</StoryPoint>
        <StoryPoint title="Why it matters">{copy.whyItMatters}</StoryPoint>
        <StoryPoint title="What to watch">{copy.whatToWatch}</StoryPoint>
        <StoryPoint title="Success looks like">{copy.successLooksLike}</StoryPoint>
      </div>

      {commerceAuthority !== "simulated" ? (
        <div
          role="status"
          className="mt-5 border-t border-line pt-4 text-sm leading-relaxed text-moss"
        >
          {commerceAuthority === "shopify"
            ? "Scenario playback is temporarily unavailable while Shopify owns this connected demo store. Live Shopify activity above remains active."
            : commerceAuthority === "checking"
              ? "Scenario controls are unavailable while Margvia confirms which store owns commerce data."
              : "Scenario controls remain unavailable because store authority could not be confirmed. Margvia will retry automatically."}
        </div>
      ) : (
        <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-line pt-4">
          <LabButton
            label={
              confirmPrepare
                ? "Confirm preparation — replaces active goal"
                : preparedGoalActive
                  ? "Prepare again"
                  : "Prepare scenario"
            }
            primary
            busy={preparing}
            disabled={preparing || controls.pending !== null}
            onClick={() => void prepare()}
          />
          <span title={goalRunnable ? undefined : "Prepare this scenario first"}>
            <LabButton
              label="Run automatically"
              busy={controls.pending === "run"}
              disabled={!goalRunnable || controls.pending !== null}
              onClick={() => void controls.invoke("run")}
            />
          </span>
          <span title={goalRunnable ? undefined : "Prepare this scenario first"}>
            <LabButton
              label="Step through"
              busy={controls.pending === "step"}
              disabled={!goalRunnable || controls.pending !== null}
              onClick={() => void controls.invoke("step")}
            />
          </span>
          <LabButton
            label="Pause"
            busy={controls.pending === "pause"}
            disabled={currentRun?.status !== "running" || controls.pending !== null}
            onClick={() => void controls.invoke("pause")}
          />
          {currentRun && (
            <Chip tone={runStatusTone(currentRun.status)} live={currentRun.status === "running"}>
              {currentRun.status === "ready"
                ? "Ready"
                : currentRun.status === "running"
                  ? "Running"
                  : currentRun.status === "completed"
                    ? "Completed"
                    : currentRun.status}
            </Chip>
          )}
          {currentRun?.scenario_run_id && (
            <Link
              href={`/lab/runs/${encodeURIComponent(currentRun.scenario_run_id)}`}
              className="font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline underline-offset-4 hover:text-ink"
            >
              Open business story →
            </Link>
          )}
        </div>
      )}

      {preparationError && (
        <div className="mt-3">
          <ErrorNote message={preparationError} />
        </div>
      )}
      {controls.error && (
        <div className="mt-3">
          <ErrorNote message={businessErrorMessage(controls.error)} />
        </div>
      )}

      <details className="group mt-4 border-t border-line pt-3">
        <summary className="cursor-pointer select-none font-mono text-[10px] uppercase tracking-[0.16em] text-brass hover:text-ink">
          Technical details
        </summary>
        <div className="mt-3 space-y-3 rounded-sm border border-line bg-linen p-3 text-[12px] text-ink">
          <dl className="grid gap-2 sm:grid-cols-3">
            <div>
              <dt className="font-mono text-[10px] uppercase text-moss">Scenario id</dt>
              <dd className="font-mono">{scenario.scenario_id}</dd>
            </div>
            <div>
              <dt className="font-mono text-[10px] uppercase text-moss">Time scale</dt>
              <dd className="font-mono">×{scenario.time_scale}</dd>
            </div>
            <div>
              <dt className="font-mono text-[10px] uppercase text-moss">Timeline entries</dt>
              <dd className="font-mono">{scenario.timeline_entries}</dd>
            </div>
          </dl>
          <p>{scenario.description}</p>
          <div>
            <p className="font-mono text-[10px] uppercase text-moss">Goal sentence</p>
            <p className="mt-1 font-mono text-[11px]">{scenario.goal_text}</p>
          </div>
          {Object.keys(scenario.expected).length > 0 && (
            <JsonViewer value={scenario.expected} label="Expected raw outcome" />
          )}
          {commerceAuthority === "simulated" && (
            <div className="border-t border-line pt-3">
              <p className="mb-2 text-moss">
                Reset demo data deletes the current store state and active goal.
              </p>
              <LabButton
                label={confirmReset ? "Confirm reset — deletes active goal" : "Reset demo data"}
                busy={controls.pending === "reset"}
                disabled={preparing || controls.pending !== null}
                onClick={() => void reset()}
              />
            </div>
          )}
          {wipedGoal && (
            <p role="status" className="text-amber-800">
              Reset removed goal {wipedGoal.goal_id}. Prepare the scenario before playback.
            </p>
          )}
        </div>
      </details>
    </article>
  );
}
