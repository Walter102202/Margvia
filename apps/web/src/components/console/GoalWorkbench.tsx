"use client";

/**
 * Goal page (PRD 22.1, 9.1): natural-language objective -> POST
 * /v1/goals/compile -> editable parsed contract fields -> create draft ->
 * explicit confirmation to activate. Also renders the current goal with its
 * status and pause / resume / cancel controls, plus the goal's model-cost
 * roll-up (PRD 24.7). Nothing executes before the merchant confirms
 * activation (PRD 25 goal criteria).
 */

import { useState } from "react";

import { ApiError, api, useCurrentGoal, useGoalCosts } from "@/lib/api";
import {
  contractFromForm,
  errorLines,
  formFromContract,
  formatDateTime,
  formatInt,
  formatModelCost,
  formatPct,
  formatUsd,
} from "@/lib/console";
import type { ContractFormState } from "@/lib/console";
import type { GoalContract } from "@/lib/types";
import { isCompileError } from "@/lib/types";
import ContractEditor from "./ContractEditor";
import { Badge, EmptyState, KeyValueGrid, LoadingState, Panel } from "./primitives";

const BUTTON =
  "rounded-sm border px-3 py-1.5 font-mono text-[11px] uppercase tracking-[0.14em] transition-colors disabled:cursor-not-allowed disabled:opacity-50";
const PRIMARY_BUTTON = `${BUTTON} border-ink bg-ink text-paper hover:bg-moss hover:border-moss`;
const SECONDARY_BUTTON = `${BUTTON} border-line bg-paper text-ink hover:border-moss hover:text-moss`;
const DANGER_BUTTON = `${BUTTON} border-[#8a3b2e]/60 bg-paper text-[#8a3b2e] hover:bg-[#8a3b2e]/10`;

const GOAL_STATUS_TONE: Record<string, string> = {
  draft: "border-line bg-linen text-moss",
  active: "border-moss/50 bg-moss/10 text-moss",
  paused: "border-brass/50 bg-linen text-brass",
  completed: "border-line bg-linen text-moss",
  cancelled: "border-[#8a3b2e]/50 bg-[#8a3b2e]/10 text-[#8a3b2e]",
};

function ErrorLines({ lines }: { lines: string[] }) {
  if (lines.length === 0) return null;
  return (
    <ul className="mt-2 flex flex-col gap-1 rounded-sm border border-[#8a3b2e]/50 bg-[#8a3b2e]/10 px-3 py-2">
      {lines.map((line) => (
        <li key={line} className="text-[12px] text-[#8a3b2e]">
          {line}
        </li>
      ))}
    </ul>
  );
}

function toLines(error: unknown): string[] {
  if (error instanceof ApiError) return errorLines(error.detail);
  return [error instanceof Error ? error.message : String(error)];
}

// ---------------------------------------------------------------- current goal

function CurrentGoalCard({
  goal,
  onChanged,
}: {
  goal: GoalContract;
  onChanged: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);
  const costs = useGoalCosts(goal.goal_id);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setErrors([]);
    try {
      await fn();
      onChanged();
    } catch (error) {
      setErrors(toLines(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel
      title="Current goal"
      aside={
        <Badge toneClass={GOAL_STATUS_TONE[goal.status] ?? GOAL_STATUS_TONE.draft}>
          {goal.status}
        </Badge>
      }
    >
      <p className="text-[15px] leading-relaxed text-ink">“{goal.source_text}”</p>

      <div className="mt-4 grid gap-5 lg:grid-cols-2">
        <KeyValueGrid
          entries={[
            ["Goal id", <span key="g" className="font-mono text-[12px]">{goal.goal_id}</span>],
            [
              "Objective",
              `${goal.objective.direction} ${goal.objective.metric}` +
                (goal.objective.target_value !== null
                  ? ` → ${goal.objective.target_value}`
                  : ""),
            ],
            ["Baseline", goal.objective.comparison_baseline],
            [
              "Horizon",
              `${formatDateTime(goal.horizon.start_at)} → ${formatDateTime(goal.horizon.end_at)} (${goal.horizon.timezone})`,
            ],
            ["Autonomy mode", <span key="a" className="font-mono text-[12px]">{goal.autonomy_mode}</span>],
          ]}
          columns={1}
        />
        <KeyValueGrid
          entries={[
            ["Minimum gross margin", formatPct(goal.hard_constraints.minimum_gross_margin_pct)],
            [
              "Maximum marketing spend",
              formatUsd(goal.hard_constraints.maximum_marketing_spend),
            ],
            [
              "Max price change / action",
              formatPct(goal.risk_constraints.maximum_price_change_pct_per_action),
            ],
            ["Max discount", formatPct(goal.risk_constraints.maximum_discount_pct)],
            [
              "Max stockout probability",
              formatPct(goal.risk_constraints.maximum_stockout_probability_after_action),
            ],
            [
              "Max expected downside",
              formatUsd(goal.risk_constraints.maximum_expected_downside),
            ],
            [
              "Minimum plan confidence",
              formatPct(goal.risk_constraints.minimum_plan_confidence),
            ],
          ]}
          columns={2}
        />
      </div>

      <div className="mt-4">
        <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
          Allowed actions
        </p>
        <div className="mt-1 flex flex-wrap gap-1.5">
          {goal.allowed_actions.map((tool) => (
            <span
              key={tool}
              className="rounded-sm border border-line bg-linen px-1.5 py-0.5 font-mono text-[11px] text-ink"
            >
              {tool}
            </span>
          ))}
        </div>
      </div>

      {costs.data && (
        <div className="mt-4 border-t border-line pt-3">
          <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
            Model spend for this goal (PRD 24.7)
          </p>
          <div className="mt-1 flex flex-wrap gap-x-6 gap-y-1 text-sm text-ink">
            <span>{formatInt(costs.data.total.model_call_count)} model calls</span>
            <span>{formatInt(costs.data.total.agent_run_count)} agent runs</span>
            <span>{formatInt(costs.data.total.tokens.total_tokens)} tokens</span>
            <span className="font-medium">
              {formatModelCost(costs.data.total.estimated_cost_usd)}
            </span>
          </div>
        </div>
      )}

      <div className="mt-4 flex flex-wrap gap-2 border-t border-line pt-3">
        {goal.status === "active" && (
          <button className={SECONDARY_BUTTON} disabled={busy} onClick={() => run(() => api.pauseGoal(goal.goal_id))}>
            Pause
          </button>
        )}
        {goal.status === "paused" && (
          <button className={PRIMARY_BUTTON} disabled={busy} onClick={() => run(() => api.resumeGoal(goal.goal_id))}>
            Resume
          </button>
        )}
        {(goal.status === "active" || goal.status === "paused" || goal.status === "draft") && (
          <button className={DANGER_BUTTON} disabled={busy} onClick={() => run(() => api.cancelGoal(goal.goal_id))}>
            Cancel goal
          </button>
        )}
      </div>
      <ErrorLines lines={errors} />
    </Panel>
  );
}

// -------------------------------------------------------------- creation flow

function GoalComposer({ onActivated }: { onActivated: () => void }) {
  const [sourceText, setSourceText] = useState("");
  const [form, setForm] = useState<ContractFormState | null>(null);
  const [draft, setDraft] = useState<GoalContract | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);

  const compile = async () => {
    setBusy(true);
    setErrors([]);
    setDraft(null);
    setConfirming(false);
    try {
      const result = await api.compileGoal(sourceText);
      if (isCompileError(result)) {
        setForm(null);
        setErrors([`${result.error}: ${result.explanation}`]);
      } else {
        setForm(formFromContract(result));
      }
    } catch (error) {
      setErrors(toLines(error));
    } finally {
      setBusy(false);
    }
  };

  const createDraft = async () => {
    if (!form) return;
    setBusy(true);
    setErrors([]);
    try {
      const created = await api.createGoal(contractFromForm(form));
      setDraft(created);
      setForm(formFromContract(created));
      setConfirming(false);
    } catch (error) {
      setErrors(toLines(error));
    } finally {
      setBusy(false);
    }
  };

  const activate = async () => {
    if (!draft) return;
    setBusy(true);
    setErrors([]);
    try {
      await api.activateGoal(draft.goal_id);
      setSourceText("");
      setForm(null);
      setDraft(null);
      setConfirming(false);
      onActivated();
    } catch (error) {
      setErrors(toLines(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel title="Create a goal">
      <label className="flex flex-col gap-1">
        <span className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
          Natural-language objective
        </span>
        <textarea
          value={sourceText}
          onChange={(event) => setSourceText(event.target.value)}
          rows={3}
          disabled={busy}
          placeholder="Maximize net revenue for the next 7 days. Keep gross margin at or above 30%, spend at most $300 on campaigns, and avoid stockouts on best sellers."
          className="w-full rounded-sm border border-line bg-paper px-3 py-2 text-sm leading-relaxed text-ink placeholder:text-moss/60 disabled:opacity-60"
        />
      </label>
      <div className="mt-2 flex items-center gap-3">
        <button
          className={PRIMARY_BUTTON}
          onClick={compile}
          disabled={busy || sourceText.trim().length === 0}
        >
          {busy && !form ? "Compiling…" : "Compile objective"}
        </button>
        <span className="text-[11px] text-moss">
          The Objective Compiler parses the sentence into a typed contract you can edit.
        </span>
      </div>

      {form && (
        <div className="mt-5 border-t border-line pt-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <p className="font-display text-base font-medium text-ink">
              Parsed contract {draft ? `· ${draft.goal_id}` : "(editable draft)"}
            </p>
            {draft && <Badge toneClass={GOAL_STATUS_TONE.draft}>draft — not active</Badge>}
          </div>
          <ContractEditor form={form} onChange={setForm} disabled={busy} />

          <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-line pt-3">
            {!draft ? (
              <button className={PRIMARY_BUTTON} onClick={createDraft} disabled={busy}>
                {busy ? "Saving…" : "Save draft goal"}
              </button>
            ) : !confirming ? (
              <>
                <button className={SECONDARY_BUTTON} onClick={createDraft} disabled={busy}>
                  Save edits to draft
                </button>
                <button className={PRIMARY_BUTTON} onClick={() => setConfirming(true)} disabled={busy}>
                  Activate goal…
                </button>
              </>
            ) : (
              <>
                <span className="text-[12px] text-ink">
                  Activation hands operation to the agent within these constraints. No action runs
                  before this confirmation.
                </span>
                <button className={PRIMARY_BUTTON} onClick={activate} disabled={busy}>
                  {busy ? "Activating…" : "Confirm activation"}
                </button>
                <button className={SECONDARY_BUTTON} onClick={() => setConfirming(false)} disabled={busy}>
                  Back
                </button>
              </>
            )}
          </div>
        </div>
      )}
      <ErrorLines lines={errors} />
    </Panel>
  );
}

// ----------------------------------------------------------------------- page

export default function GoalWorkbench() {
  const { data: goal, error, isLoading, mutate } = useCurrentGoal();

  return (
    <div className="flex flex-col gap-5 pb-4">
      {isLoading && !goal ? (
        <LoadingState label="Loading the current goal…" />
      ) : goal ? (
        <CurrentGoalCard goal={goal} onChanged={() => void mutate()} />
      ) : error ? (
        <EmptyState>Could not load the current goal (API unreachable?). Retrying…</EmptyState>
      ) : (
        <EmptyState>No goal is active or paused. Compile one below to begin.</EmptyState>
      )}

      {(!goal || goal.status === "completed" || goal.status === "cancelled") && (
        <GoalComposer onActivated={() => void mutate()} />
      )}
    </div>
  );
}
