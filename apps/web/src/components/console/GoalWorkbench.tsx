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
import type {
  GoalContract,
  GoalIntakeMessage,
  GuidedGoalCompileResponse,
} from "@/lib/types";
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

const FORM_EDIT_PATHS: Partial<Record<keyof ContractFormState, string>> = {
  metric: "objective.metric",
  direction: "objective.direction",
  target_value: "objective.target_value",
  comparison_baseline: "objective.comparison_baseline",
  start_at: "horizon.start_at",
  end_at: "horizon.end_at",
  timezone: "horizon.timezone",
  minimum_gross_margin_pct: "hard_constraints.minimum_gross_margin_pct",
  maximum_marketing_spend: "hard_constraints.maximum_marketing_spend",
  maximum_price_change_pct_per_action:
    "risk_constraints.maximum_price_change_pct_per_action",
  maximum_discount_pct: "risk_constraints.maximum_discount_pct",
  maximum_stockout_probability_after_action:
    "risk_constraints.maximum_stockout_probability_after_action",
  maximum_expected_downside: "risk_constraints.maximum_expected_downside",
  minimum_plan_confidence: "risk_constraints.minimum_plan_confidence",
  allowed_actions: "allowed_actions",
  autonomy_mode: "autonomy_mode",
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
  const [messageText, setMessageText] = useState("");
  const [messages, setMessages] = useState<GoalIntakeMessage[]>([]);
  const [intake, setIntake] = useState<GuidedGoalCompileResponse | null>(null);
  const [editedFields, setEditedFields] = useState<string[]>([]);
  const [form, setForm] = useState<ContractFormState | null>(null);
  const [draft, setDraft] = useState<GoalContract | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);

  const compile = async (suggestedAnswer?: string) => {
    const content = (suggestedAnswer ?? messageText).trim();
    if (!content || busy) return;
    const replacesUnsupportedObjective =
      intake?.status === "unsupported" && intake.question?.field === "objective";
    const originalRequest = replacesUnsupportedObjective ? content : sourceText || content;
    const nextMessages: GoalIntakeMessage[] = [...messages, { role: "user", content }];
    setBusy(true);
    setErrors([]);
    setConfirming(false);
    setMessages(nextMessages);
    setMessageText("");
    if (!sourceText || replacesUnsupportedObjective) setSourceText(originalRequest);
    try {
      const result = await api.compileGoal({
        source_text: originalRequest,
        guided: true,
        messages: nextMessages,
        ...(form ? { draft: contractFromForm(form) } : {}),
        ...(editedFields.length > 0 ? { edited_fields: editedFields } : {}),
      });
      if (isCompileError(result)) {
        setErrors([`${result.error}: ${result.explanation}`]);
      } else {
        setIntake(result);
        setMessages([
          ...nextMessages,
          { role: "assistant", content: result.assistant_message },
        ]);
        if (result.draft) setForm(formFromContract(result.draft));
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
      setMessageText("");
      setMessages([]);
      setIntake(null);
      setEditedFields([]);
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

  const ready = intake?.status === "ready";
  const confirmedCount = intake?.confirmed_fields.length ?? 0;

  const updateForm = (next: ContractFormState) => {
    if (form) {
      const paths = Object.entries(FORM_EDIT_PATHS)
        .filter(([key]) => {
          const field = key as keyof ContractFormState;
          return JSON.stringify(form[field]) !== JSON.stringify(next[field]);
        })
        .map(([, path]) => path);
      if (paths.length > 0) {
        setEditedFields((current) => Array.from(new Set([...current, ...paths])));
      }
    }
    setForm(next);
  };

  return (
    <Panel
      title="Goal conversation"
      aside={
        intake ? (
          <Badge
            toneClass={
              ready
                ? "border-moss/50 bg-moss/10 text-moss"
                : "border-brass/50 bg-linen text-brass"
            }
          >
            {ready ? "ready for review" : `${confirmedCount} / 3 decisions`}
          </Badge>
        ) : undefined
      }
    >
      <div
        role="log"
        aria-live="polite"
        aria-label="Goal conversation transcript"
        className="flex flex-col gap-3"
      >
        <article className="border-l-2 border-brass pl-3">
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-brass">Margvia</p>
          <p className="mt-1 text-sm leading-relaxed text-ink">
            Tell me what you want the store to accomplish. A short phrase is enough — I’ll help
            turn it into a safe operating goal.
          </p>
        </article>

        {messages.map((message, index) => (
          <article
            key={`${message.role}-${index}`}
            className={
              message.role === "assistant"
                ? "border-l-2 border-brass pl-3"
                : "ml-6 rounded-sm border border-line bg-linen px-3 py-2"
            }
          >
            <p
              className={`font-mono text-[10px] uppercase tracking-[0.18em] ${
                message.role === "assistant" ? "text-brass" : "text-moss"
              }`}
            >
              {message.role === "assistant" ? "Margvia" : "You"}
            </p>
            <p className="mt-1 text-sm leading-relaxed text-ink">{message.content}</p>
          </article>
        ))}

        {busy && (
          <p className="border-l-2 border-line pl-3 text-sm text-moss" role="status">
            Margvia is shaping the next step…
          </p>
        )}
      </div>

      {intake?.question && (
        <div className="mt-4 border-t border-line pt-3">
          <p className="text-sm font-medium text-ink">{intake.question.prompt}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {intake.question.options.map((option) => (
              <button
                key={option.value}
                type="button"
                className={option.recommended ? PRIMARY_BUTTON : SECONDARY_BUTTON}
                disabled={busy}
                onClick={() => void compile(option.value)}
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {!ready && (
        <form
          className="mt-4 border-t border-line pt-3"
          onSubmit={(event) => {
            event.preventDefault();
            void compile();
          }}
        >
          <label className="flex flex-col gap-1">
            <span className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
              {messages.length === 0 ? "Your goal" : "Your answer"}
            </span>
            <textarea
              value={messageText}
              onChange={(event) => setMessageText(event.target.value)}
              rows={2}
              disabled={busy}
              placeholder={
                messages.length === 0
                  ? "For example: I want to sell more"
                  : "Answer in your own words, or choose a recommendation above"
              }
              className="w-full rounded-sm border border-line bg-paper px-3 py-2 text-sm leading-relaxed text-ink placeholder:text-moss/60 disabled:opacity-60"
            />
          </label>
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <button
              type="submit"
              className={PRIMARY_BUTTON}
              disabled={busy || messageText.trim().length === 0}
            >
              {busy
                ? "Thinking…"
                : messages.length === 0
                  ? "Start conversation"
                  : "Send answer"}
            </button>
            <span className="text-[11px] text-moss">
              The ADK goal agent asks only for decisions it still needs.
            </span>
          </div>
        </form>
      )}

      {form && (
        <div className="mt-5 border-t border-line pt-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="font-display text-base font-medium text-ink">
                {ready ? "Contract ready for review" : "Contract in progress"}
              </h3>
              <p className="mt-0.5 text-[11px] text-moss">
                {ready
                  ? "Review or edit every value before saving the draft."
                  : "Recommended values keep the contract visible while the conversation continues."}
              </p>
            </div>
            {draft ? (
              <Badge toneClass={GOAL_STATUS_TONE.draft}>draft — not active</Badge>
            ) : (
              <Badge toneClass="border-line bg-linen text-moss">editable preview</Badge>
            )}
          </div>
          <ContractEditor form={form} onChange={updateForm} disabled={busy} />

          {ready ? (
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
                  <button
                    className={PRIMARY_BUTTON}
                    onClick={() => setConfirming(true)}
                    disabled={busy}
                  >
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
                  <button
                    className={SECONDARY_BUTTON}
                    onClick={() => setConfirming(false)}
                    disabled={busy}
                  >
                    Back
                  </button>
                </>
              )}
            </div>
          ) : (
            <p className="mt-5 border-t border-line pt-3 text-[12px] text-moss">
              Continue the conversation above. Editing this preview is safe; nothing can be saved or
              activated until the goal is complete.
            </p>
          )}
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
        <EmptyState>No goal is active or paused. Start a conversation below to create one.</EmptyState>
      )}

      {(!goal || goal.status === "completed" || goal.status === "cancelled") && (
        <GoalComposer onActivated={() => void mutate()} />
      )}
    </div>
  );
}
