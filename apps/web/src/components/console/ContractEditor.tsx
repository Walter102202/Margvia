"use client";

/**
 * Editable parsed GoalContract fields (PRD 22.1): objective, horizon, hard and
 * risk constraints, allowed actions and autonomy mode. The merchant edits the
 * compiled draft before creating it; the server-side deterministic validator
 * (PRD 10.3) is the authority and its errors are surfaced by the workbench.
 */

import type { ToolName } from "@/lib/types";
import { ALL_TOOLS } from "@/lib/console";
import type { ContractFormState } from "@/lib/console";
import { SectionLabel } from "./primitives";

const INPUT_CLASS =
  "w-full rounded-sm border border-line bg-paper px-2 py-1.5 text-sm text-ink placeholder:text-moss/60 disabled:opacity-60";

function Field({
  label,
  value,
  onChange,
  disabled,
  placeholder,
  mono = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
  placeholder?: string;
  mono?: boolean;
}) {
  return (
    <label className="flex min-w-0 flex-col gap-1">
      <span className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">{label}</span>
      <input
        type="text"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        disabled={disabled}
        placeholder={placeholder}
        className={`${INPUT_CLASS} ${mono ? "font-mono text-[12px]" : ""}`}
      />
    </label>
  );
}

export default function ContractEditor({
  form,
  onChange,
  disabled,
}: {
  form: ContractFormState;
  onChange: (next: ContractFormState) => void;
  disabled: boolean;
}) {
  const set = (patch: Partial<ContractFormState>) => onChange({ ...form, ...patch });

  const toggleTool = (tool: ToolName) => {
    const active = form.allowed_actions.includes(tool);
    set({
      allowed_actions: active
        ? form.allowed_actions.filter((t) => t !== tool)
        : [...form.allowed_actions, tool],
    });
  };

  return (
    <div className="flex flex-col gap-5">
      <div>
        <SectionLabel>Objective</SectionLabel>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Field
            label="Metric"
            value={form.metric}
            onChange={(v) => set({ metric: v })}
            disabled={disabled}
            placeholder="net_revenue"
          />
          <Field
            label="Direction"
            value={form.direction}
            onChange={(v) => set({ direction: v })}
            disabled={disabled}
            placeholder="maximize"
          />
          <Field
            label="Target value (optional)"
            value={form.target_value}
            onChange={(v) => set({ target_value: v })}
            disabled={disabled}
            placeholder="—"
          />
          <Field
            label="Comparison baseline"
            value={form.comparison_baseline}
            onChange={(v) => set({ comparison_baseline: v })}
            disabled={disabled}
            placeholder="trailing_7_days"
          />
        </div>
      </div>

      <div>
        <SectionLabel>Horizon</SectionLabel>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <Field
            label="Start (ISO-8601)"
            value={form.start_at}
            onChange={(v) => set({ start_at: v })}
            disabled={disabled}
            mono
          />
          <Field
            label="End (ISO-8601)"
            value={form.end_at}
            onChange={(v) => set({ end_at: v })}
            disabled={disabled}
            mono
          />
          <Field
            label="Timezone"
            value={form.timezone}
            onChange={(v) => set({ timezone: v })}
            disabled={disabled}
            mono
          />
        </div>
      </div>

      <div>
        <SectionLabel>Hard constraints</SectionLabel>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field
            label="Minimum gross margin (fraction)"
            value={form.minimum_gross_margin_pct}
            onChange={(v) => set({ minimum_gross_margin_pct: v })}
            disabled={disabled}
            placeholder="0.30"
            mono
          />
          <Field
            label="Maximum marketing spend (USD)"
            value={form.maximum_marketing_spend}
            onChange={(v) => set({ maximum_marketing_spend: v })}
            disabled={disabled}
            placeholder="300"
            mono
          />
        </div>
      </div>

      <div>
        <SectionLabel>Risk constraints</SectionLabel>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <Field
            label="Max price change per action (fraction)"
            value={form.maximum_price_change_pct_per_action}
            onChange={(v) => set({ maximum_price_change_pct_per_action: v })}
            disabled={disabled}
            mono
          />
          <Field
            label="Max discount (fraction)"
            value={form.maximum_discount_pct}
            onChange={(v) => set({ maximum_discount_pct: v })}
            disabled={disabled}
            mono
          />
          <Field
            label="Max stockout probability after action"
            value={form.maximum_stockout_probability_after_action}
            onChange={(v) => set({ maximum_stockout_probability_after_action: v })}
            disabled={disabled}
            mono
          />
          <Field
            label="Max expected downside (USD)"
            value={form.maximum_expected_downside}
            onChange={(v) => set({ maximum_expected_downside: v })}
            disabled={disabled}
            mono
          />
          <Field
            label="Minimum plan confidence"
            value={form.minimum_plan_confidence}
            onChange={(v) => set({ minimum_plan_confidence: v })}
            disabled={disabled}
            mono
          />
        </div>
      </div>

      <div>
        <SectionLabel>Allowed actions</SectionLabel>
        <div className="grid gap-x-4 gap-y-1.5 sm:grid-cols-2 lg:grid-cols-3">
          {ALL_TOOLS.map((tool) => (
            <label
              key={tool}
              className="flex cursor-pointer items-center gap-2 text-sm text-ink"
            >
              <input
                type="checkbox"
                checked={form.allowed_actions.includes(tool)}
                onChange={() => toggleTool(tool)}
                disabled={disabled}
                className="accent-[color:var(--moss)]"
              />
              <span className="font-mono text-[12px]">{tool}</span>
            </label>
          ))}
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <Field
          label="Autonomy mode"
          value={form.autonomy_mode}
          onChange={(v) => set({ autonomy_mode: v })}
          disabled={disabled}
          mono
        />
      </div>
    </div>
  );
}
