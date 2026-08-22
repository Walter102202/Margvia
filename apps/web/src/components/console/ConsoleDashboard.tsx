"use client";

/**
 * Merchant dashboard (PRD 22.2) — all twelve required items, straight from
 * GET /v1/dashboard: revenue realized, no-action baseline forecast, current
 * forecast, revenue lift, current/projected gross margin, marketing spend and
 * remaining budget, stockout risk summary, autonomy status, next daily review,
 * active incidents, and the active goal's model-call count and estimated model
 * cost. Values tick with a GSAP counter animation on change (reduced-motion
 * aware).
 */

import Link from "next/link";

import { useDashboard } from "@/lib/api";
import {
  formatDateTime,
  formatFloat,
  formatInt,
  formatModelCost,
  formatPct,
  formatUsd,
  severityToneClass,
  statusToneClass,
  toNumber,
} from "@/lib/console";
import {
  EmptyState,
  ErrorState,
  LiveBadge,
  LoadingState,
  Panel,
} from "./primitives";
import TickerValue from "./TickerValue";
import SalesByCategory from "./SalesByCategory";

function StatCard({
  label,
  value,
  format,
  hint,
}: {
  label: string;
  value: number | null;
  format: (v: number) => string;
  hint?: string;
}) {
  return (
    <div className="rounded-md border border-line bg-paper px-4 py-3">
      <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">{label}</p>
      <p className="mt-1 font-display text-2xl font-medium text-ink">
        <TickerValue value={value} format={format} />
      </p>
      {hint && <p className="mt-0.5 text-[11px] text-moss">{hint}</p>}
    </div>
  );
}

export default function ConsoleDashboard() {
  const { data, error } = useDashboard();

  if (!data) {
    return error ? <ErrorState error={error} /> : <LoadingState />;
  }

  const lift = data.revenue_lift;

  return (
    <div className="flex flex-col gap-5 pb-4">
      {/* Live strip: snapshot identity + active goal reference */}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[10px] uppercase tracking-[0.2em] text-moss">
        <span className="flex items-center gap-2 text-ink">
          <span className="live-dot" aria-hidden="true" />
          live snapshot
        </span>
        <span key={data.state_version} className="value-tick">
          state v{data.state_version}
        </span>
        <span>as of {formatDateTime(data.as_of, "UTC")}</span>
        {error && (
          <span className="text-amber-700" title={`refresh failing: ${error.message}`}>
            stale — showing last good data
          </span>
        )}
        {data.goal ? (
          <Link href="/console/goal" className="text-brass underline underline-offset-4 hover:text-ink">
            goal {data.goal.goal_id}
          </Link>
        ) : (
          <Link href="/console/goal" className="text-brass underline underline-offset-4 hover:text-ink">
            no goal — create one
          </Link>
        )}
        {data.lab && (
          <span className="text-moss">
            lab: {data.lab.scenario_id} {data.lab.status} · entry {data.lab.current_index}/
            {data.lab.total_entries} · day {data.lab.virtual_day}
          </span>
        )}
      </div>

      {/* A scenario playing into a goal-less store only records suppressed
          detector runs (PRD 13.2) — say so instead of silently showing zeros. */}
      {data.lab?.status === "running" && !data.goal && (
        <div
          role="alert"
          className="rounded-md border border-amber-700/40 bg-amber-500/10 px-4 py-3 font-mono text-[12px] text-amber-800"
        >
          A Scenario Lab run ({data.lab.scenario_id}) is playing without an active goal:
          every detector run is being suppressed (GOAL_NOT_AFFECTED) and no incident or
          agent action will occur. Activate a goal on the{" "}
          <Link href="/console/goal" className="underline underline-offset-4">
            Goal page
          </Link>{" "}
          or from the scenario card in the Lab.
        </div>
      )}

      {/* Items 1-4: revenue block */}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard label="Revenue realized" value={data.revenue_realized} format={formatUsd} />
        <StatCard
          label="No-action baseline forecast"
          value={data.baseline_forecast}
          format={formatUsd}
        />
        <StatCard label="Current forecast" value={data.current_forecast} format={formatUsd} />
        <StatCard
          label="Revenue lift vs baseline"
          value={lift}
          format={(v) => `${v >= 0 ? "+" : ""}${formatUsd(v)}`}
        />
      </div>

      {/* Items 5-6 + 11-12: margin, budget and model spend */}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label="Gross margin · current"
          value={data.gross_margin_current}
          format={(v) => formatPct(v)}
          hint={`projected ${formatPct(data.gross_margin_projected)}`}
        />
        <StatCard
          label="Marketing spend"
          value={data.marketing_spend}
          format={formatUsd}
          hint={
            data.remaining_budget !== null
              ? `remaining budget ${formatUsd(data.remaining_budget)}`
              : "no active budget"
          }
        />
        <StatCard
          label="Model calls · active goal"
          value={data.model_call_count}
          format={formatInt}
        />
        <StatCard
          label="Estimated model cost"
          value={toNumber(data.estimated_model_cost_usd)}
          format={formatModelCost}
          hint="usage_metadata × pricing catalog"
        />
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        {/* Item 7: stockout risk summary */}
        <Panel
          title="Stockout risk"
          aside={
            <LiveBadge
              value={`${data.stockout_risk.at_risk_count} at risk`}
              toneClass={
                data.stockout_risk.at_risk_count > 0
                  ? "border-[#8a3b2e]/50 bg-[#8a3b2e]/10 text-[#8a3b2e]"
                  : "border-moss/50 bg-moss/10 text-moss"
              }
            />
          }
        >
          {data.stockout_risk.skus.length === 0 ? (
            <EmptyState>No SKU is currently projected to stock out.</EmptyState>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-line font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
                    <th className="py-1.5 pr-3 font-normal">SKU</th>
                    <th className="py-1.5 pr-3 font-normal">Available</th>
                    <th className="py-1.5 pr-3 font-normal">Safety stock</th>
                    <th className="py-1.5 font-normal">Days of supply</th>
                  </tr>
                </thead>
                <tbody>
                  {data.stockout_risk.skus.map((sku) => (
                    <tr key={sku.sku} className="border-b border-line/60 last:border-0">
                      <td className="py-1.5 pr-3 font-mono text-[11px] text-ink">{sku.sku}</td>
                      <td className="py-1.5 pr-3">{formatInt(sku.available)}</td>
                      <td className="py-1.5 pr-3">{formatInt(sku.safety_stock)}</td>
                      <td className="py-1.5">{formatFloat(sku.days_of_supply, 1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        {/* Items 8-9: autonomy + next daily review */}
        <Panel
          title="Autonomy"
          aside={
            data.autonomy && (
              <LiveBadge
                value={`${data.autonomy.goal_status}`}
                toneClass="border-moss/50 bg-moss/10 text-moss"
              />
            )
          }
        >
          {data.autonomy ? (
            <div className="flex flex-col gap-2 text-sm text-ink">
              <p>
                Mode: <span className="font-mono text-[12px]">{data.autonomy.mode}</span>
              </p>
              <p>
                Next daily review:{" "}
                <span className="font-mono text-[12px]">
                  {formatDateTime(data.next_daily_review)}
                </span>
              </p>
              {data.goal && (
                <p className="border-t border-line pt-2 text-[13px] leading-relaxed text-moss">
                  “{data.goal.source_text}”
                </p>
              )}
            </div>
          ) : (
            <EmptyState>
              The agent is idle — activate a goal on the{" "}
              <Link href="/console/goal" className="text-brass underline underline-offset-4">
                Goal page
              </Link>{" "}
              to start autonomous operation.
            </EmptyState>
          )}
        </Panel>
      </div>

      {/* Item 10: active incidents */}
      <Panel
        title="Active incidents"
        aside={
          <Link
            href="/console/incidents"
            className="font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline underline-offset-4 hover:text-ink"
          >
            all incidents
          </Link>
        }
      >
        {data.active_incidents.length === 0 ? (
          <EmptyState>No active incidents ({data.active_incident_count} open in total).</EmptyState>
        ) : (
          <ul className="flex flex-col divide-y divide-line/60">
            {data.active_incidents.map((incident) => (
              <li key={incident.incident_id}>
                <Link
                  href={`/console/incidents/${incident.incident_id}`}
                  className="group flex flex-wrap items-center gap-x-3 gap-y-1 py-2"
                >
                  <span className="font-mono text-[11px] text-ink group-hover:text-brass">
                    {incident.incident_id}
                  </span>
                  <span className="text-sm text-ink">{incident.signal_type}</span>
                  <LiveBadge
                    value={incident.severity}
                    toneClass={severityToneClass(incident.severity)}
                  />
                  <LiveBadge
                    value={incident.status}
                    toneClass={statusToneClass(incident.status)}
                  />
                  <span className="ml-auto font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
                    P{incident.priority} · {formatDateTime(incident.opened_at)}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <SalesByCategory />
    </div>
  );
}
