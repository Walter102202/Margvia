import { useState } from "react";

import { useDailySales } from "@/lib/api";
import {
  formatUsd,
  salesAxisMax,
  salesDateLabelAnchor,
  salesRequestParams,
  type SalesPeriod,
  usdFromCents,
} from "@/lib/console";
import type { DailySalesDay, DailySalesQuery } from "@/lib/types";
import { EmptyState, ErrorState, LoadingState, Panel } from "./primitives";

const PERIODS: Array<{ value: SalesPeriod; label: string }> = [
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "custom", label: "Custom" },
];

const CATEGORY_CLASS: Record<string, string> = {
  hair: "sales-category-hair",
  skin: "sales-category-skin",
  body: "sales-category-body",
};

const axisCurrency = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  notation: "compact",
  maximumFractionDigits: 0,
});

const shortDate = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

const fullDate = new Intl.DateTimeFormat("en-US", {
  month: "long",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});

function parseDay(value: string): Date {
  return new Date(`${value}T00:00:00Z`);
}

function categoryLabel(category: string): string {
  return category.charAt(0).toUpperCase() + category.slice(1);
}

function formatRange(startDate: string, endDate: string): string {
  const start = parseDay(startDate);
  const end = parseDay(endDate);
  const startLabel = shortDate.format(start);
  const endLabel = shortDate.format(end);
  return `${startLabel}–${endLabel}, ${end.getUTCFullYear()}`;
}

function barLabel(day: DailySalesDay, categories: string[]): string {
  const parts = categories.map(
    (category) =>
      `${categoryLabel(category)} ${formatUsd(usdFromCents(day.by_category_cents[category] ?? 0))}`,
  );
  return `${fullDate.format(parseDay(day.date))} · total ${formatUsd(usdFromCents(day.total_cents))} · ${parts.join(" · ")}`;
}

function PeriodFilters({
  period,
  onChange,
}: {
  period: SalesPeriod;
  onChange: (period: SalesPeriod) => void;
}) {
  return (
    <div
      className="flex flex-wrap items-center gap-1"
      role="group"
      aria-label="Sales period"
    >
      {PERIODS.map((option) => {
        const active = period === option.value;
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(option.value)}
            className={`rounded-sm border px-2 py-1 font-mono text-[10px] uppercase tracking-[0.12em] transition-colors ${
              active
                ? "border-ink bg-ink text-paper"
                : "border-line bg-paper text-moss hover:border-moss hover:text-ink"
            }`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

function SalesChart({
  days,
  categories,
  selectedDate,
  onSelect,
}: {
  days: DailySalesDay[];
  categories: string[];
  selectedDate: string;
  onSelect: (date: string) => void;
}) {
  const axisMax = salesAxisMax(days.map((day) => usdFromCents(day.total_cents)));
  const selected = days.find((day) => day.date === selectedDate) ?? days.at(-1);
  const labelStep = days.length <= 10 ? 1 : Math.ceil(days.length / 7);
  const chartWidth = Math.max(270, 54 + days.length * (days.length <= 10 ? 30 : 15));
  const ticks = [1, 0.75, 0.5, 0.25, 0];

  return (
    <>
      <div className="overflow-x-auto pb-1">
        <div className="relative h-72 w-full" style={{ minWidth: `${chartWidth}px` }}>
          <div className="absolute inset-y-7 left-0 w-12 font-mono text-[10px] text-moss">
            {ticks.map((tick) => (
              <span
                key={tick}
                className="absolute right-2 -translate-y-1/2"
                style={{ top: `${(1 - tick) * 100}%` }}
              >
                {axisCurrency.format(axisMax * tick)}
              </span>
            ))}
          </div>

          <div className="absolute inset-y-7 left-12 right-0" aria-hidden="true">
            {ticks.map((tick) => (
              <span
                key={tick}
                className="absolute inset-x-0 border-t border-line/70"
                style={{ top: `${(1 - tick) * 100}%` }}
              />
            ))}
          </div>

          <div className="absolute inset-y-7 left-12 right-0 flex items-end gap-1">
            {days.map((day, index) => {
              const total = usdFromCents(day.total_cents);
              const isSelected = day.date === selected?.date;
              const isLatest = index === days.length - 1;
              const labelAnchor = salesDateLabelAnchor(index, days.length);
              return (
                <button
                  key={day.date}
                  type="button"
                  aria-label={barLabel(day, categories)}
                  aria-pressed={isSelected}
                  onPointerEnter={() => onSelect(day.date)}
                  onFocus={() => onSelect(day.date)}
                  onClick={() => onSelect(day.date)}
                  className="group relative h-full min-w-3 flex-1 rounded-sm focus-visible:outline-offset-1"
                >
                  <span
                    key={`${day.date}-${day.total_cents}`}
                    aria-hidden="true"
                    className={`absolute inset-x-[14%] bottom-0 flex flex-col-reverse overflow-hidden rounded-t-[2px] transition-[height,filter] duration-500 ${
                      isSelected ? "ring-1 ring-brass ring-offset-1 ring-offset-paper" : ""
                    } ${isLatest ? "sales-live-bar" : ""}`}
                    style={{ height: `${(total / axisMax) * 100}%` }}
                  >
                    {categories.map((category) => {
                      const value = usdFromCents(day.by_category_cents[category] ?? 0);
                      return (
                        <span
                          key={category}
                          className={CATEGORY_CLASS[category] ?? "sales-category-other"}
                          style={{ height: `${total > 0 ? (value / total) * 100 : 0}%` }}
                        />
                      );
                    })}
                  </span>
                  {isLatest ? (
                    <span
                      aria-hidden="true"
                      className="absolute inset-x-[14%] bottom-0 h-0.5 bg-brass"
                    />
                  ) : null}
                  {index % labelStep === 0 || index === days.length - 1 ? (
                    <span
                      className={`absolute top-[calc(100%+0.4rem)] whitespace-nowrap font-mono text-[10px] text-moss ${
                        labelAnchor === "start"
                          ? "left-0"
                          : labelAnchor === "end"
                            ? "right-0"
                            : "left-1/2 -translate-x-1/2"
                      }`}
                    >
                      {shortDate.format(parseDay(day.date))}
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>
        </div>
      </div>

      <div className="mt-1 flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-t border-line pt-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          {categories.map((category) => (
            <span key={category} className="inline-flex items-center gap-1.5 text-[12px] text-ink">
              <span
                aria-hidden="true"
                className={`h-2.5 w-2.5 rounded-[2px] ${CATEGORY_CLASS[category] ?? "sales-category-other"}`}
              />
              {categoryLabel(category)}
            </span>
          ))}
        </div>
        {selected ? (
          <p className="font-mono text-[11px] text-moss" aria-live="polite">
            {shortDate.format(parseDay(selected.date))} · {formatUsd(usdFromCents(selected.total_cents))} total · {categories
              .map(
                (category) =>
                  `${categoryLabel(category)} ${formatUsd(
                    usdFromCents(selected.by_category_cents[category] ?? 0),
                  )}`,
              )
              .join(" · ")}
          </p>
        ) : null}
      </div>
    </>
  );
}

export default function SalesByCategory() {
  const [period, setPeriod] = useState<SalesPeriod>("7d");
  const [customStart, setCustomStart] = useState("");
  const [customEnd, setCustomEnd] = useState("");
  const [appliedCustom, setAppliedCustom] = useState<DailySalesQuery | null>(null);
  const [selectedDate, setSelectedDate] = useState("");

  const request =
    period === "custom" ? appliedCustom : salesRequestParams(period);
  const { data, error } = useDailySales(request);
  const customRequest = salesRequestParams("custom", customStart, customEnd);
  const activeSelectedDate =
    data?.days.some((day) => day.date === selectedDate) === true
      ? selectedDate
      : (data?.days.at(-1)?.date ?? "");

  function selectPeriod(next: SalesPeriod) {
    if (next === "custom") {
      const endDate = customEnd || data?.end_date || new Date().toISOString().slice(0, 10);
      const startDate = customStart || data?.start_date || endDate;
      setCustomStart(startDate);
      setCustomEnd(endDate);
      setAppliedCustom({ startDate, endDate });
    }
    setPeriod(next);
  }

  function applyCustomRange() {
    if (customRequest && "startDate" in customRequest) setAppliedCustom(customRequest);
  }

  const hasSales = data?.days.some((day) => day.total_cents > 0) === true;

  return (
    <Panel
      title="Sales by category"
      aside={<PeriodFilters period={period} onChange={selectPeriod} />}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="flex items-center gap-2 font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
          <span className="live-dot" aria-hidden="true" />
          Live order revenue · UTC
        </p>
        {data ? (
          <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
            {formatRange(data.start_date, data.end_date)}
          </p>
        ) : null}
      </div>

      {period === "custom" ? (
        <div className="mt-3 flex flex-wrap items-end gap-2 border-y border-line bg-linen/50 px-3 py-2">
          <label className="flex flex-col gap-1">
            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
              Start date
            </span>
            <input
              type="date"
              value={customStart}
              onChange={(event) => setCustomStart(event.target.value)}
              className="rounded-sm border border-line bg-paper px-2 py-1 font-mono text-[11px] text-ink"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
              End date
            </span>
            <input
              type="date"
              value={customEnd}
              onChange={(event) => setCustomEnd(event.target.value)}
              className="rounded-sm border border-line bg-paper px-2 py-1 font-mono text-[11px] text-ink"
            />
          </label>
          <button
            type="button"
            onClick={applyCustomRange}
            disabled={!customRequest}
            className="rounded-sm border border-ink bg-ink px-3 py-1 font-mono text-[10px] uppercase tracking-[0.14em] text-paper hover:border-moss hover:bg-moss disabled:cursor-not-allowed disabled:opacity-40"
          >
            Apply range
          </button>
          {!customRequest ? (
            <p className="text-[11px] text-[#8a3b2e]">Custom ranges can include up to 366 days.</p>
          ) : null}
        </div>
      ) : null}

      <div className="mt-2">
        {error ? (
          <ErrorState error={error} label="Sales history is unavailable." />
        ) : !data ? (
          <LoadingState label="Loading sales history…" />
        ) : !hasSales ? (
          <EmptyState>No sales were recorded in this range. New orders will appear here automatically.</EmptyState>
        ) : (
          <SalesChart
            days={data.days}
            categories={data.categories}
            selectedDate={activeSelectedDate}
            onSelect={setSelectedDate}
          />
        )}
      </div>
    </Panel>
  );
}
