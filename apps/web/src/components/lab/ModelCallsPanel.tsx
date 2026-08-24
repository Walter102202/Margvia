"use client";

/**
 * Model calls, tokens and estimated cost (PRD 23 "Inspect model calls, tokens
 * and estimated cost"; PRD 24.5-24.7). Totals aggregate the traced incident
 * model calls; the active-goal roll-up from the dashboard (which also covers
 * non-incident runs such as goal compilation and daily reviews) is shown next
 * to it so both cost lenses stay visible.
 */

import { useDashboard } from "@/lib/api";
import type { AgentRunDoc, LabTotals, ModelCallDoc } from "@/lib/lab";
import { cloudTraceUrl, formatCost, formatInt, formatStamp, shortId } from "@/lib/lab";

import JsonViewer from "./JsonViewer";
import { Chip, EmptyState, TABLE, TBODY, TD, TD_WRAP, TH } from "./ui";

function TraceLink({ traceId }: { traceId: string | null | undefined }) {
  if (!traceId) return <span>—</span>;
  return (
    <a
      href={cloudTraceUrl(traceId)}
      target="_blank"
      rel="noreferrer"
      className="text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
      title={`Cloud Trace ${traceId}`}
    >
      {shortId(traceId, 12)}
    </a>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-sm border border-line bg-linen/50 px-3 py-2">
      <div className="font-mono text-[9px] uppercase tracking-[0.18em] text-moss">{label}</div>
      <div key={value} className="value-tick mt-0.5 font-mono text-sm text-ink">
        {value}
      </div>
    </div>
  );
}

function runStatusChipTone(status: string) {
  if (status === "COMPLETED" || status === "SUCCESS") return "moss" as const;
  if (status.startsWith("FAILED")) return "red" as const;
  if (status === "RUNNING") return "brass" as const;
  return "neutral" as const;
}

export default function ModelCallsPanel({
  totals,
  agentRuns,
  modelCalls,
}: {
  totals: LabTotals;
  agentRuns: AgentRunDoc[];
  modelCalls: ModelCallDoc[];
}) {
  const { data: dashboard } = useDashboard();

  return (
    <div>
      <div className="grid grid-cols-2 gap-2 border-b border-line p-3 sm:grid-cols-3 lg:grid-cols-6">
        <Stat label="model calls (traced)" value={formatInt(totals.modelCallCount)} />
        <Stat label="est. cost (traced)" value={formatCost(totals.estimatedCostUsd)} />
        <Stat label="total tokens" value={formatInt(totals.tokens.total_tokens)} />
        <Stat label="prompt tokens" value={formatInt(totals.tokens.prompt_tokens)} />
        <Stat label="candidate tokens" value={formatInt(totals.tokens.candidate_tokens)} />
        <Stat label="thought tokens" value={formatInt(totals.tokens.thought_tokens)} />
      </div>
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 border-b border-line px-3 py-2 font-mono text-[10px] text-moss/80">
        <span>
          active goal roll-up:{" "}
          {dashboard
            ? `${formatInt(dashboard.model_call_count)} calls · ${formatCost(
                dashboard.estimated_model_cost_usd,
              )}`
            : "—"}
        </span>
        <span>
          cached {formatInt(totals.tokens.cached_content_tokens)} · tool-use{" "}
          {formatInt(totals.tokens.tool_use_prompt_tokens)}
        </span>
        {totals.callsWithoutUsage > 0 && (
          <span className="text-amber-700">
            {formatInt(totals.callsWithoutUsage)} call(s) without usage metadata
            (USAGE_UNAVAILABLE)
          </span>
        )}
        {totals.callsWithoutPricing > 0 && (
          <span className="text-amber-700">
            {formatInt(totals.callsWithoutPricing)} call(s) with no catalog price
            (NO_PRICING)
          </span>
        )}
      </div>

      <h3 className="border-b border-line bg-linen/40 px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
        workflow runs
      </h3>
      {agentRuns.length === 0 ? (
        <EmptyState>no agent workflow runs traced yet</EmptyState>
      ) : (
        <table className={TABLE}>
          <thead>
            <tr className="border-b border-line">
              <th className={TH}>started</th>
              <th className={TH}>run</th>
              <th className={TH}>trigger</th>
              <th className={TH}>status</th>
              <th className={TH}>agents</th>
              <th className={TH}>calls</th>
              <th className={TH}>tools</th>
              <th className={TH}>repairs</th>
              <th className={TH}>tokens</th>
              <th className={TH}>cost</th>
              <th className={TH}>plan</th>
              <th className={TH}>cloud trace</th>
              <th className={TH}>doc</th>
            </tr>
          </thead>
          <tbody className={TBODY}>
            {agentRuns.map((run) => (
              <tr key={run.workflow_run_id}>
                <td className={TD}>{formatStamp(run.started_at)}</td>
                <td className={TD} title={run.workflow_run_id}>
                  {shortId(run.workflow_run_id)}
                </td>
                <td className={TD}>{run.trigger_type}</td>
                <td className={TD}>
                  <Chip tone={runStatusChipTone(run.status)}>{run.status}</Chip>
                </td>
                <td className={TD}>{run.agents_visited?.length ?? 0}</td>
                <td className={TD}>{formatInt(run.model_call_count)}</td>
                <td className={TD}>{formatInt(run.tool_call_count)}</td>
                <td className={TD}>{formatInt(run.schema_repair_count)}</td>
                <td className={TD}>{formatInt(run.token_totals?.total_tokens)}</td>
                <td className={TD}>{formatCost(run.estimated_model_cost_usd)}</td>
                <td className={TD} title={run.selected_plan_id ?? undefined}>
                  {run.selected_plan_id ? shortId(run.selected_plan_id) : "NO_ACTION"}
                </td>
                <td className={TD}>
                  <TraceLink traceId={run.trace_id} />
                </td>
                <td className={TD_WRAP}>
                  <JsonViewer value={run} label="json" />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h3 className="border-y border-line bg-linen/40 px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
        model calls
      </h3>
      {modelCalls.length === 0 ? (
        <EmptyState>no model calls traced yet</EmptyState>
      ) : (
        <table className={TABLE}>
          <thead>
            <tr className="border-b border-line">
              <th className={TH}>started</th>
              <th className={TH}>stage</th>
              <th className={TH}>model</th>
              <th className={TH}>template</th>
              <th className={TH}>status</th>
              <th className={TH}>latency</th>
              <th className={TH}>prompt</th>
              <th className={TH}>cand</th>
              <th className={TH}>thought</th>
              <th className={TH}>total</th>
              <th className={TH}>cost</th>
              <th className={TH}>catalog</th>
              <th className={TH}>cloud trace</th>
              <th className={TH}>doc</th>
            </tr>
          </thead>
          <tbody className={TBODY}>
            {modelCalls.map((call) => (
              <tr key={call.model_call_id}>
                <td className={TD}>{formatStamp(call.started_at)}</td>
                <td className={TD} title={call.model_call_id}>
                  {call.agent_stage}
                </td>
                <td className={TD}>{call.model}</td>
                <td className={TD} title={call.prompt_template_id}>
                  {call.prompt_template_version ?? "—"}
                </td>
                <td className={TD}>
                  <Chip tone={call.status === "SUCCESS" ? "moss" : "red"}>{call.status}</Chip>
                </td>
                <td className={TD}>{formatInt(call.latency_ms)} ms</td>
                <td className={TD}>{formatInt(call.usage?.prompt_tokens)}</td>
                <td className={TD}>{formatInt(call.usage?.candidate_tokens)}</td>
                <td className={TD}>{formatInt(call.usage?.thought_tokens)}</td>
                <td className={TD}>{formatInt(call.usage?.total_tokens)}</td>
                <td className={TD}>{formatCost(call.estimated_cost_usd)}</td>
                <td className={TD}>{call.pricing_catalog_version ?? "—"}</td>
                <td className={TD}>
                  <TraceLink traceId={call.trace_id} />
                </td>
                <td className={TD_WRAP}>
                  <JsonViewer value={call} label="json" />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
