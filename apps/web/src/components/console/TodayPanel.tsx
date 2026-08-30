/**
 * "Today": the business day so far — orders, units, revenue — over a
 * seven-day strip and a same-weekday-last-week comparison. Pure leaf: the
 * integrator passes `GET /v1/dashboard/today` and the last seven business days
 * from the sales read; a null pulse renders the unavailable copy and never
 * invents a number.
 */

import type { ReactNode } from "react";

import { formatUsd } from "@/lib/console";

export interface TodayPulse {
  business_date: string;
  window_start: string;
  as_of: string;
  orders: number;
  units: number;
  revenue_cents: number;
  top_sellers: Array<{ sku: string; name: string; units: number }>;
  same_weekday_last_week: {
    business_date: string;
    orders: number;
    units: number;
    revenue_cents: number;
  } | null;
}

export interface TodayPanelProps {
  pulse: TodayPulse | null;
  /** Last 7 business days including today, oldest first; null → no bars. */
  days: Array<{ date: string; total_cents: number }> | null;
}

// Same Intl settings as `formatBusinessStamp` (en-GB, UTC), date only.
const BUSINESS_DAY = new Intl.DateTimeFormat("en-GB", {
  weekday: "short",
  day: "2-digit",
  month: "short",
  timeZone: "UTC",
});
const WEEKDAY = new Intl.DateTimeFormat("en-GB", { weekday: "long", timeZone: "UTC" });

function parseDate(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : date;
}

function formatBusinessDay(iso: string | null | undefined): string | null {
  const date = parseDate(iso);
  return date ? BUSINESS_DAY.format(date) : null;
}

function formatWeekday(iso: string): string | null {
  const date = parseDate(iso);
  return date ? WEEKDAY.format(date) : null;
}

function signed(value: number, format: (abs: number) => string): string {
  return `${value < 0 ? "-" : "+"}${format(Math.abs(value))}`;
}

function Stat({ testId, label, value }: { testId: string; label: string; value: ReactNode }) {
  return (
    <div data-testid={testId} className="min-w-0">
      <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">{label}</p>
      <p className="mt-1 font-display text-2xl font-medium tabular-nums text-ink">{value}</p>
    </div>
  );
}

function DayStrip({ days }: { days: NonNullable<TodayPanelProps["days"]> }) {
  const max = Math.max(0, ...days.map((day) => day.total_cents));
  return (
    <div className="mt-4 flex flex-1 flex-col justify-end">
      <div className="flex min-h-14 flex-1 items-end gap-1" aria-hidden="true">
        {days.map((day, index) => {
          const today = index === days.length - 1;
          const share = max > 0 && day.total_cents > 0 ? day.total_cents / max : 0;
          return (
            <span
              key={day.date}
              data-testid="today-bar"
              className={`flex-1 rounded-t-sm ${today ? "bg-moss" : "bg-[#dde6e8]"}`}
              style={{ height: share > 0 ? `${Math.round(share * 100)}%` : "2px" }}
            />
          );
        })}
      </div>
      <p className="mt-1.5 text-[11px] text-moss">Last 7 days · today so far in green</p>
    </div>
  );
}

export default function TodayPanel({ pulse, days }: TodayPanelProps) {
  const dateLabel = formatBusinessDay(pulse?.business_date);
  const weekAgo = pulse?.same_weekday_last_week ?? null;
  const weekday = weekAgo ? formatWeekday(weekAgo.business_date) : null;
  const orderDelta = pulse && weekAgo ? pulse.orders - weekAgo.orders : 0;
  const revenueDelta = pulse && weekAgo ? (pulse.revenue_cents - weekAgo.revenue_cents) / 100 : 0;
  const worse = orderDelta < 0 || revenueDelta < 0;

  return (
    <section className="flex h-full flex-col rounded-md border border-line bg-paper">
      <header className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line px-4 py-2.5">
        <h2 className="font-display text-base font-medium text-ink">Today</h2>
        {dateLabel && <span className="font-mono text-[11px] text-moss">{dateLabel}</span>}
      </header>
      <div className="flex flex-1 flex-col px-4 py-3">
        {pulse === null ? (
          <p className="text-sm text-moss">Today&apos;s orders are not available yet.</p>
        ) : (
          <div className="grid grid-cols-3 gap-3">
            <Stat testId="today-stat-orders" label="Orders" value={pulse.orders} />
            <Stat testId="today-stat-units" label="Units" value={pulse.units} />
            <Stat testId="today-stat-revenue" label="Revenue" value={formatUsd(pulse.revenue_cents / 100)} />
          </div>
        )}
        {days && days.length > 0 && <DayStrip days={days} />}
        <div className="mt-auto flex items-center justify-between gap-3 border-t border-line pt-2">
          {pulse && weekAgo ? (
            <>
              <span className="text-[12px] text-moss">vs last {weekday ?? "week"}</span>
              <span
                data-testid="today-delta"
                className={`font-mono text-[12px] tabular-nums ${worse ? "text-[#8a3b2e]" : "text-moss"}`}
              >
                {signed(orderDelta, (abs) => `${abs} orders`)} · {signed(revenueDelta, formatUsd)}
              </span>
            </>
          ) : (
            <span className="text-[12px] text-moss">No week-ago comparison yet.</span>
          )}
        </div>
      </div>
    </section>
  );
}
