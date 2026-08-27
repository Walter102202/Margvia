"use client";

/**
 * End-of-horizon goal summary strip (PRD 9.6): one fixed headline plus a line
 * of numbers, every figure read from the persisted `goal_summaries/{goal_id}`
 * projection (`GET /v1/goals/{id}/summary`). Purely presentational: the
 * caller fetches the summary, so the same strip closes the Goal page and the
 * Scenario Lab run. While the horizon is open the summary is `partial`
 * ("day k of n"), never extrapolated. Nothing here is estimated — there is no
 * "hours saved" figure because nothing measures it (PRD 24.10).
 */

import {
  GOAL_SUMMARY_LABELS,
  formatInt,
  formatSignedPct,
  formatUsd,
  goalSummaryHeadline,
} from "@/lib/console";
import type { GoalSummary } from "@/lib/types";

import { Badge } from "./primitives";

function Tile({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail?: string;
}) {
  return (
    <div className="min-w-0 border-l border-line pl-3 first:border-l-0 first:pl-0">
      <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">{label}</p>
      <p className="mt-0.5 font-display text-lg font-medium leading-tight text-ink">{value}</p>
      {detail && <p className="mt-0.5 text-[11px] text-moss">{detail}</p>}
    </div>
  );
}

export default function GoalSummaryStrip({
  summary,
}: {
  summary: GoalSummary | null | undefined;
}) {
  if (!summary) return null;
  const { counts, financials, autonomy, model_usage: usage } = summary;
  const humanCount = autonomy.human_interventions.total;
  const stockedOut = financials.stockout?.stocked_out_count ?? null;

  return (
    <section
      aria-label={GOAL_SUMMARY_LABELS.title}
      className="rounded-md border border-moss/40 bg-moss/5 px-5 py-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
          {GOAL_SUMMARY_LABELS.title}
        </p>
        <Badge
          toneClass={
            summary.partial
              ? "border-brass/50 bg-linen text-brass"
              : "border-moss/50 bg-moss/10 text-moss"
          }
        >
          {summary.partial ? GOAL_SUMMARY_LABELS.partial : GOAL_SUMMARY_LABELS.complete}
        </Badge>
      </div>
      <h2 className="mt-2 font-display text-2xl font-medium leading-tight text-ink">
        {goalSummaryHeadline(summary)}
      </h2>
      <div className="mt-4 grid grid-cols-2 gap-x-3 gap-y-4 sm:grid-cols-4 lg:grid-cols-8">
        <Tile
          label={GOAL_SUMMARY_LABELS.events}
          value={formatInt(counts.events.total)}
          detail={`${formatInt(counts.detector_runs.total)} detector runs`}
        />
        <Tile
          label={GOAL_SUMMARY_LABELS.signals}
          value={formatInt(counts.signals)}
          detail={`${formatInt(counts.detector_runs.suppressed)} suppressed`}
        />
        <Tile
          label={GOAL_SUMMARY_LABELS.plansExecuted}
          value={formatInt(counts.plans.executed)}
          detail={`${formatInt(counts.plans.maintained)} maintained · ${formatInt(counts.incidents.replans)} revised · ${formatInt(counts.rollbacks.total)} rolled back`}
        />
        <Tile
          label={GOAL_SUMMARY_LABELS.approvals}
          value={String(autonomy.approvals_required)}
          detail={
            humanCount === 0
              ? "no human intervention"
              : `${formatInt(humanCount)} human ${humanCount === 1 ? "intervention" : "interventions"}`
          }
        />
        <Tile
          label={GOAL_SUMMARY_LABELS.reviewRequests}
          value={formatInt(autonomy.review_requests_opened.total)}
          detail={Object.entries(autonomy.review_requests_opened.by_status)
            .map(([status, n]) => `${n} ${status.toLowerCase().replace(/_/g, " ")}`)
            .join(" · ")}
        />
        <Tile
          label={GOAL_SUMMARY_LABELS.revenueVsBaseline}
          value={formatSignedPct(financials.revenue_vs_baseline_pct)}
          detail={
            financials.revenue_realized !== null && financials.baseline_forecast !== null
              ? `${formatUsd(financials.revenue_realized)} vs ${formatUsd(financials.baseline_forecast)}`
              : undefined
          }
        />
        <Tile
          label={GOAL_SUMMARY_LABELS.marketingSpend}
          value={`${formatUsd(financials.marketing_spend)} / ${formatUsd(financials.maximum_marketing_spend)}`}
          detail={
            stockedOut === null
              ? undefined
              : `${GOAL_SUMMARY_LABELS.stockouts}: ${formatInt(stockedOut)}`
          }
        />
        <Tile
          label={GOAL_SUMMARY_LABELS.llmRuns}
          value={`${formatInt(usage.agent_run_count)} ${usage.agent_run_count === 1 ? "run" : "runs"} / ${formatInt(usage.event_count)} ${usage.event_count === 1 ? "event" : "events"}`}
          detail={[
            usage.llm_runs_per_1000_events === null
              ? null
              : `${usage.llm_runs_per_1000_events.toFixed(2)} ${GOAL_SUMMARY_LABELS.perThousandEvents}`,
            `${formatInt(usage.model_call_count)} model calls`,
          ]
            .filter(Boolean)
            .join(" · ")}
        />
      </div>
    </section>
  );
}
