"use client";

/**
 * Goal page (PRD 22.1, 9.1): natural-language objective -> POST
 * /v1/goals/compile -> editable parsed contract fields -> create draft ->
 * explicit confirmation to activate. Also renders the current goal with its
 * status and pause / resume / cancel controls, plus the goal's model-cost
 * roll-up (PRD 24.7) and, above it, the end-of-horizon summary strip
 * (PRD 9.6; partial while the horizon is open). Nothing executes before the
 * merchant confirms activation (PRD 25 goal criteria).
 */

import { useState } from "react";

import {
  ApiError,
  api,
  useCurrentGoal,
  useGoalCosts,
  useGoalSummary,
  useMorningBriefs,
} from "@/lib/api";
import {
  contractFromForm,
  errorLines,
  formatDateTime,
  formFromContract,
  formatInt,
  formatModelCost,
} from "@/lib/console";
import type { ContractFormState } from "@/lib/console";
import type {
  GoalContract,
  GoalIntakeMessage,
  GuidedGoalCompileResponse,
} from "@/lib/types";
import { isCompileError } from "@/lib/types";
import ContractEditor from "./ContractEditor";
import GoalBoundaries from "./GoalBoundaries";
import GoalSummaryStrip from "./GoalSummaryStrip";
import { Badge, EmptyState, KeyValueGrid, LoadingState, MonoId, Panel } from "./primitives";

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

function ErrorLines({
  lines,
  message,
}: {
  lines: string[];
  message: string;
}) {
  if (lines.length === 0) return null;
  return (
    <div className="mt-2 rounded-sm border border-[#8a3b2e]/50 bg-[#8a3b2e]/10 px-3 py-2 text-[#8a3b2e]">
      <p className="text-[12px]">{message}</p>
      <details className="mt-2 border-t border-[#8a3b2e]/20 pt-2">
        <summary className="cursor-pointer font-mono text-[10px] uppercase tracking-[0.14em]">
          Technical details
        </summary>
        <ul className="mt-2 flex flex-col gap-1">
          {lines.map((line) => (
            <li key={line} className="break-words font-mono text-[11px] text-ink">
              {line}
            </li>
          ))}
        </ul>
      </details>
    </div>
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
      title="What Margvia is working toward"
      aside={
        <Badge toneClass={GOAL_STATUS_TONE[goal.status] ?? GOAL_STATUS_TONE.draft}>
          {goal.status === "active" ? "Active" : goal.status === "paused" ? "Paused" : goal.status}
        </Badge>
      }
    >
      <GoalBoundaries goal={goal} />

      <details className="group mt-5 border-t border-line pt-4">
        <summary className="cursor-pointer select-none font-mono text-[10px] uppercase tracking-[0.16em] text-brass hover:text-ink">
          Technical details
        </summary>
        <div className="mt-3 rounded-sm border border-line bg-linen p-3">
          <KeyValueGrid
            entries={[
              ["Goal id", <span key="g" className="font-mono text-[12px]">{goal.goal_id}</span>],
              ["Objective", `${goal.objective.direction} ${goal.objective.metric}`],
              ["Baseline", goal.objective.comparison_baseline],
              ["Autonomy mode", <span key="a" className="font-mono text-[12px]">{goal.autonomy_mode}</span>],
            ]}
            columns={2}
          />
          <p className="mt-4 font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
            Allowed action identifiers
          </p>
          <p className="mt-1 break-words font-mono text-[11px] text-ink">
            {goal.allowed_actions.join(", ")}
          </p>
          {costs.data && (
            <div className="mt-4 border-t border-line pt-3">
              <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
                Model usage
              </p>
              <div className="mt-1 flex flex-wrap gap-x-6 gap-y-1 text-sm text-ink">
                <span>{formatInt(costs.data.total.model_call_count)} model calls</span>
                <span>{formatInt(costs.data.total.agent_run_count)} agent runs</span>
                <span>{formatInt(costs.data.total.tokens.total_tokens)} tokens</span>
                <span className="font-medium">
                  {formatModelCost(costs.data.total.estimated_cost_usd)}
                </span>
              </div>
              {costs.data.total.unpriced_call_count > 0 && (
                // Without this the total reads as the full cost of the goal when
                // it is only a partial sum (PRD 25: no value is fabricated).
                <p className="mt-1 text-sm text-amber-700">
                  {formatInt(costs.data.total.unpriced_call_count)} of those calls could not
                  be priced and are excluded from this total.
                </p>
              )}
            </div>
          )}
        </div>
      </details>

      <div className="mt-4 flex flex-wrap gap-2 border-t border-line pt-3">
        {goal.status === "active" && (
          <button className={SECONDARY_BUTTON} disabled={busy} onClick={() => run(() => api.pauseGoal(goal.goal_id))}>
            Pause Margvia
          </button>
        )}
        {goal.status === "paused" && (
          <button className={PRIMARY_BUTTON} disabled={busy} onClick={() => run(() => api.resumeGoal(goal.goal_id))}>
            Resume Margvia
          </button>
        )}
        {(goal.status === "active" || goal.status === "paused" || goal.status === "draft") && (
          <button className={DANGER_BUTTON} disabled={busy} onClick={() => run(() => api.cancelGoal(goal.goal_id))}>
            End goal
          </button>
        )}
      </div>
      <ErrorLines
        lines={errors}
        message="Margvia could not update this goal. Try again or open Technical details."
      />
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
      title="Describe the outcome you want"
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
        aria-label="Goal setup conversation"
        className="flex flex-col gap-3"
      >
        <article className="border-l-2 border-brass pl-3">
          <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-brass">Margvia</p>
          <p className="mt-1 text-sm leading-relaxed text-ink">
            Tell Margvia what success looks like for your business. A short phrase is enough;
            Margvia will help turn it into a clear outcome with safe boundaries.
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
              {messages.length === 0 ? "Describe the outcome you want" : "Your answer"}
            </span>
            <textarea
              value={messageText}
              onChange={(event) => setMessageText(event.target.value)}
              rows={2}
              disabled={busy}
              placeholder={
                messages.length === 0
                  ? "For example: Increase revenue this week without risking margin or availability"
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
                  ? "Continue"
                  : "Send answer"}
            </button>
            <span className="text-[11px] text-moss">
              Margvia asks only for the business choices it still needs.
            </span>
          </div>
        </form>
      )}

      {form && (
        <div className="mt-5 border-t border-line pt-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="font-display text-base font-medium text-ink">Review goal</h3>
              <p className="mt-0.5 text-[11px] text-moss">
                {ready
                  ? "Confirm the outcome, boundaries and changes Margvia may make."
                  : "This review updates as Margvia confirms each business choice."}
              </p>
            </div>
            {draft ? (
              <Badge toneClass={GOAL_STATUS_TONE.draft}>draft — not active</Badge>
            ) : (
              <Badge toneClass="border-line bg-linen text-moss">editable preview</Badge>
            )}
          </div>
          <GoalBoundaries goal={form} />

          <details className="group mt-5 border-t border-line pt-4">
            <summary className="cursor-pointer select-none font-mono text-[10px] uppercase tracking-[0.16em] text-brass hover:text-ink">
              Technical details
            </summary>
            <div className="mt-3 rounded-sm border border-line bg-linen p-3">
              <p className="mb-3 text-[12px] leading-relaxed text-moss">
                Edit the exact contract values and action identifiers if your operating policy
                requires a technical override.
              </p>
              <ContractEditor form={form} onChange={updateForm} disabled={busy} />
            </div>
          </details>

          {ready ? (
            <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-line pt-3">
              {!draft ? (
                <button className={PRIMARY_BUTTON} onClick={createDraft} disabled={busy}>
                  {busy ? "Saving…" : "Save goal for activation"}
                </button>
              ) : !confirming ? (
                <>
                  <button className={SECONDARY_BUTTON} onClick={createDraft} disabled={busy}>
                    Save technical edits
                  </button>
                  <button
                    className={PRIMARY_BUTTON}
                    onClick={() => setConfirming(true)}
                    disabled={busy}
                  >
                    Activate Margvia
                  </button>
                </>
              ) : (
                <>
                  <span className="text-[12px] text-ink">
                    Margvia will begin operating toward this outcome within the boundaries shown
                    above. No business change happens before this confirmation.
                  </span>
                  <button className={PRIMARY_BUTTON} onClick={activate} disabled={busy}>
                    {busy ? "Activating…" : "Confirm and activate"}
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
              Continue the conversation above. Nothing can be activated until the outcome and its
              boundaries are complete.
            </p>
          )}
        </div>
      )}
      <ErrorLines
        lines={errors}
        message="Margvia could not complete this goal setup step. Try again or open Technical details."
      />
    </Panel>
  );
}

// ------------------------------------------------------- morning briefs (audit)

/**
 * Every morning brief Margvia wrote for this goal (design extension over
 * PRD 9.3). The dashboard slot shows one brief for one morning and then hands
 * the slot back; this is where the merchant can read all of them, which is
 * what makes the daily review auditable rather than a line that scrolls away.
 */
function MorningBriefsPanel({ goalId }: { goalId: string }) {
  const { data, error, isLoading } = useMorningBriefs(goalId);
  const briefs = data?.briefs ?? [];

  return (
    <Panel title="Morning briefs">
      {isLoading && !data ? (
        <LoadingState label="Loading the morning briefs…" />
      ) : error ? (
        <EmptyState>Could not load the morning briefs. Margvia will keep trying…</EmptyState>
      ) : briefs.length === 0 ? (
        <EmptyState>
          No morning brief yet — Margvia writes one at the end of each daily review.
        </EmptyState>
      ) : (
        <div className="flex flex-col gap-3">
          {briefs.map((brief) => (
            <article
              key={brief.brief_id}
              className="rounded-sm border border-line bg-linen px-4 py-3"
            >
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-brass">
                  {brief.day_index === null ? "Daily review" : `Day ${brief.day_index}`} ·{" "}
                  {brief.business_date}
                </p>
                <p className="text-[11px] text-moss">
                  Written {formatDateTime(brief.generated_business_at, "UTC")}
                </p>
              </div>
              {brief.headline ? (
                <h3 className="mt-1 font-display text-base font-medium leading-snug text-ink">
                  {brief.headline}
                </h3>
              ) : (
                <p className="mt-1 text-[12px] text-[#8a3b2e]">
                  Margvia could not write this brief ({brief.status}); the day&rsquo;s decisions
                  were unaffected.
                </p>
              )}
              {brief.paragraphs.map((paragraph, index) => (
                <p key={index} className="mt-2 text-[13px] leading-relaxed text-ink">
                  {paragraph}
                </p>
              ))}
              <div className="mt-2">
                <MonoId id={brief.workflow_run_id} label="run" />
              </div>
            </article>
          ))}
        </div>
      )}
    </Panel>
  );
}

// ----------------------------------------------------------------------- page

export default function GoalWorkbench() {
  const { data: goal, error, isLoading, mutate } = useCurrentGoal();
  const summary = useGoalSummary(goal?.goal_id);

  return (
    <div className="flex flex-col gap-5 pb-4">
      {goal && <GoalSummaryStrip summary={summary.data} />}
      {isLoading && !goal ? (
        <LoadingState label="Loading the current goal…" />
      ) : goal ? (
        <CurrentGoalCard goal={goal} onChanged={() => void mutate()} />
      ) : error ? (
        <EmptyState>Could not load the current goal. Margvia will keep trying…</EmptyState>
      ) : (
        <EmptyState>No goal is active. Describe the business outcome you want below.</EmptyState>
      )}

      {goal && <MorningBriefsPanel goalId={goal.goal_id} />}

      {(!goal || goal.status === "completed" || goal.status === "cancelled") && (
        <GoalComposer onActivated={() => void mutate()} />
      )}
    </div>
  );
}
