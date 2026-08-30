/**
 * The goal rendered as a four-clause contract: revenue, margin floor,
 * marketing cap and stockouts. Pure leaf — props in, markup out. The marketing
 * clause keeps the exact behaviour of the previous budget card: it IS the
 * button that opens the marketing ledger (`aria-controls="marketing-ledger"`).
 */

import type { ReactNode } from "react";

import { ALERT, MARKETING_LEDGER_LABELS, formatPct, formatUsd } from "@/lib/console";
import { LiveBadge } from "./primitives";

export type GoalContractHealth = "on_track" | "at_risk" | "week_complete";

export interface GoalContractHeroProps {
  goalText: string;
  dayIndex: number | null;
  totalDays: number | null;
  health: GoalContractHealth;
  revenue: { realized: number; forecast: number; baseline: number };
  margin: { current: number | null; projected: number | null; floor: number };
  marketing: {
    spent: number;
    cap: number;
    remaining: number | null;
    ledgerOpen: boolean;
    onToggleLedger: () => void;
  };
  stockouts: {
    atRisk: Array<{ sku: string; available: number; days_of_supply: number }>;
    trackedCount: number;
    productNames: Record<string, string>;
    restockRequestedSkus: ReadonlySet<string>;
  };
}

const HEALTH_LABEL: Record<GoalContractHealth, string> = {
  on_track: "On track",
  at_risk: "Needs attention",
  week_complete: "Week complete",
};

const ALERT_BADGE = "border-[#8a3b2e]/50 bg-[#8a3b2e]/10 text-[#8a3b2e]";
const MOSS_BADGE = "border-moss/50 bg-moss/10 text-moss";

/** Most segments the stockout strip will draw; larger catalogs are scaled down. */
const MAX_STRIP_SEGMENTS = 40;

function clamp01(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.min(1, Math.max(0, value));
}

function ratio(numerator: number, denominator: number): number {
  return denominator > 0 ? clamp01(numerator / denominator) : 0;
}

function ClauseBar({ fill, tick, alert = false }: { fill: number; tick: number | null; alert?: boolean }) {
  return (
    <div className="relative mt-2 h-1.5 w-full rounded-full bg-linen" aria-hidden="true">
      <div
        className={`h-full rounded-full ${alert ? "bg-[#8a3b2e]" : "bg-moss"}`}
        style={{ width: `${Math.round(fill * 100)}%` }}
      />
      {tick !== null && (
        <span
          className="absolute top-1/2 h-3 w-0.5 -translate-y-1/2 bg-brass"
          style={{ left: `calc(${Math.round(tick * 100)}% - 1px)` }}
        />
      )}
    </div>
  );
}

function Clause({
  testId,
  label,
  value,
  bar,
  hint,
}: {
  testId: string;
  label: string;
  value: ReactNode;
  bar: ReactNode;
  hint: ReactNode;
}) {
  return (
    <div data-testid={testId} className="min-w-0">
      <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">{label}</p>
      <p className="mt-1 font-display text-2xl font-medium tabular-nums text-ink">{value}</p>
      {bar}
      <p className="mt-1.5 text-[11px] leading-relaxed text-moss">{hint}</p>
    </div>
  );
}

function StockoutClause({ stockouts }: { stockouts: GoalContractHeroProps["stockouts"] }) {
  const tracked = stockouts.trackedCount ?? 0;
  const sorted = [...stockouts.atRisk].sort((a, b) => a.days_of_supply - b.days_of_supply);
  const atRiskCount = sorted.length;
  const requested = sorted.filter((row) => stockouts.restockRequestedSkus.has(row.sku)).length;

  // One segment per tracked product, capped at MAX_STRIP_SEGMENTS: beyond the
  // cap, the strip keeps the at-risk share proportional (Math.round) instead
  // of growing past the clause width.
  const segments = Math.min(tracked, MAX_STRIP_SEGMENTS);
  const redSegments =
    tracked > MAX_STRIP_SEGMENTS
      ? Math.round((atRiskCount / tracked) * MAX_STRIP_SEGMENTS)
      : atRiskCount;

  const named = sorted.slice(0, 2).map((row) => stockouts.productNames[row.sku] ?? row.sku);
  const more = atRiskCount - named.length;

  const hint =
    tracked === 0 || atRiskCount === 0 ? (
      <>
        No products are projected to run out.
        {tracked > 0 && (
          <>
            {" "}
            <a href="#stock" className="text-brass underline underline-offset-4 hover:text-ink">
              see Stock
            </a>
          </>
        )}
      </>
    ) : (
      <>
        <span className="text-[#8a3b2e]">{named.join(", ")}</span>
        {more > 0 && ` and ${more} more`}
        {requested > 0 && ` · ${requested} restock${requested === 1 ? "" : "s"} requested`}{" "}
        <a href="#stock" className="text-brass underline underline-offset-4 hover:text-ink">
          see Stock
        </a>
      </>
    );

  return (
    <Clause
      testId="goal-clause-stockouts"
      label="Stockouts: none"
      value={
        tracked === 0 ? (
          <span className="text-moss">0</span>
        ) : atRiskCount === 0 ? (
          <span className="text-moss">0 of {tracked}</span>
        ) : (
          <>
            <span className="text-[#8a3b2e]">{atRiskCount}</span>{" "}
            <span className="text-sm font-normal text-moss">
              of {tracked} products at risk of stockout
            </span>
          </>
        )
      }
      bar={
        segments > 0 ? (
          <div className="mt-2 flex w-full gap-[3px]" aria-hidden="true">
            {Array.from({ length: segments }, (_, index) => {
              const risk = index < redSegments;
              return (
                <span
                  key={index}
                  data-testid="stockout-segment"
                  data-risk={risk ? "true" : "false"}
                  className={`h-1.5 flex-1 rounded-sm ${risk ? "bg-[#8a3b2e]" : "bg-moss"}`}
                />
              );
            })}
          </div>
        ) : null
      }
      hint={hint}
    />
  );
}

export default function GoalContractHero({
  goalText,
  dayIndex,
  totalDays,
  health,
  revenue,
  margin,
  marketing,
  stockouts,
}: GoalContractHeroProps) {
  const weekLabel =
    dayIndex !== null && totalDays !== null ? `This week, day ${dayIndex} of ${totalDays}` : "This week";
  const marginValue = margin.projected ?? margin.current;
  const remaining = marketing.remaining ?? Math.max(0, marketing.cap - marketing.spent);
  const marginBelowFloor = marginValue !== null && marginValue < margin.floor;
  const overBudget = marketing.cap > 0 && marketing.spent > marketing.cap;

  return (
    <section className="relative overflow-hidden rounded-md border border-line bg-paper px-5 py-5 sm:px-6">
      <div
        className={`absolute inset-y-0 left-0 w-1 ${health === "at_risk" ? "bg-[#8a3b2e]" : "bg-moss"}`}
        aria-hidden="true"
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-mono text-[10px] uppercase tracking-[0.2em] text-moss">{weekLabel}</p>
        <LiveBadge value={HEALTH_LABEL[health]} toneClass={health === "at_risk" ? ALERT_BADGE : MOSS_BADGE} />
      </div>
      <h2 className="mt-2 max-w-4xl font-display text-2xl font-medium leading-tight text-ink sm:text-3xl">
        {goalText}
      </h2>

      <div className="mt-5 grid gap-5 md:grid-cols-4">
        <Clause
          testId="goal-clause-revenue"
          label="Revenue"
          value={formatUsd(revenue.realized)}
          bar={
            <ClauseBar
              fill={ratio(revenue.realized, revenue.forecast)}
              tick={revenue.forecast > 0 ? ratio(revenue.baseline, revenue.forecast) : null}
            />
          }
          hint={`On pace for ${formatUsd(revenue.forecast)} · baseline ${formatUsd(revenue.baseline)}`}
        />
        <Clause
          testId="goal-clause-margin"
          label={`Gross margin ≥ ${formatPct(margin.floor)}`}
          value={
            marginValue === null ? (
              <span className="text-moss">—</span>
            ) : (
              <span style={marginBelowFloor ? { color: ALERT } : undefined}>{formatPct(marginValue)}</span>
            )
          }
          bar={
            <ClauseBar
              fill={marginValue === null ? 0 : clamp01(marginValue)}
              tick={clamp01(margin.floor)}
              alert={marginBelowFloor}
            />
          }
          hint={margin.current === null ? "Current margin is not available" : `${formatPct(margin.current)} currently`}
        />
        <button
          type="button"
          onClick={marketing.onToggleLedger}
          aria-expanded={marketing.ledgerOpen}
          aria-controls="marketing-ledger"
          className="-m-2 rounded-md p-2 text-left transition-colors hover:bg-linen"
        >
          <Clause
            testId="goal-clause-marketing"
            label={`Marketing ≤ ${formatUsd(marketing.cap)}`}
            value={<span style={overBudget ? { color: ALERT } : undefined}>{formatUsd(marketing.spent)}</span>}
            bar={<ClauseBar fill={ratio(marketing.spent, marketing.cap)} tick={null} alert={overBudget} />}
            hint={`${formatUsd(remaining)} left`}
          />
          <span className="mt-2 block font-mono text-[10px] uppercase tracking-[0.16em] text-brass">
            {MARKETING_LEDGER_LABELS.toggle} <span aria-hidden="true">{marketing.ledgerOpen ? "↑" : "→"}</span>
          </span>
        </button>
        <StockoutClause stockouts={stockouts} />
      </div>
    </section>
  );
}
