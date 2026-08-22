"use client";

/**
 * Small shared Console building blocks: panels, badges, key-value grids,
 * collapsible artifact payloads, Cloud Trace deep links and state fallbacks.
 * Status badges flash briefly on value change (CSS `value-tick`, already gated
 * by prefers-reduced-motion in globals.css).
 */

import type { ReactNode } from "react";

import type { ApiError } from "@/lib/api";
import { cloudTraceUrl, compactValue } from "@/lib/console";
import type { LooseDoc } from "@/lib/console";

// ---------------------------------------------------------------- structure

export function Panel({
  title,
  aside,
  children,
  className,
}: {
  title?: ReactNode;
  aside?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-md border border-line bg-paper ${className ?? ""}`}>
      {(title !== undefined || aside !== undefined) && (
        <header className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line px-4 py-2.5">
          <h2 className="font-display text-base font-medium text-ink">{title}</h2>
          {aside && <div className="flex items-center gap-2">{aside}</div>}
        </header>
      )}
      <div className="px-4 py-3">{children}</div>
    </section>
  );
}

export function SectionLabel({ children }: { children: ReactNode }) {
  return (
    <h3 className="mb-2 font-mono text-[10px] uppercase tracking-[0.22em] text-moss">
      {children}
    </h3>
  );
}

// ------------------------------------------------------------------- badges

export function Badge({
  toneClass,
  children,
  title,
}: {
  toneClass: string;
  children: ReactNode;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={`inline-flex items-center whitespace-nowrap rounded-sm border px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-[0.14em] transition-colors duration-500 ${toneClass}`}
    >
      {children}
    </span>
  );
}

/** Badge that flashes when its value changes (key remount triggers `value-tick`). */
export function LiveBadge({
  value,
  toneClass,
  title,
}: {
  value: string;
  toneClass: string;
  title?: string;
}) {
  return (
    <span key={value} className="value-tick inline-flex">
      <Badge toneClass={toneClass} title={title}>
        {value}
      </Badge>
    </span>
  );
}

export function MonoId({ id, label }: { id: string | null | undefined; label?: string }) {
  if (!id) return <span className="text-moss">—</span>;
  return (
    <span className="break-all font-mono text-[11px] text-ink" title={label ? `${label}: ${id}` : id}>
      {id}
    </span>
  );
}

// -------------------------------------------------------------- cloud trace

/** PRD 22.4: technical-trace deep link, rendered whenever a trace id exists. */
export function CloudTraceLink({
  traceId,
  compact = false,
}: {
  traceId: string | null | undefined;
  compact?: boolean;
}) {
  if (!traceId) return null;
  return (
    <a
      href={cloudTraceUrl(traceId)}
      target="_blank"
      rel="noreferrer"
      className="inline-flex items-center gap-1 whitespace-nowrap font-mono text-[10px] uppercase tracking-[0.14em] text-brass underline decoration-brass/50 underline-offset-4 hover:text-ink"
      title={`Open Cloud Trace ${traceId}`}
    >
      {compact ? "trace" : "Cloud Trace"}
      <span aria-hidden="true">↗</span>
    </a>
  );
}

// ---------------------------------------------------------------- key/value

export function KeyValueGrid({
  entries,
  columns = 2,
}: {
  entries: Array<[string, ReactNode]>;
  columns?: 1 | 2 | 3;
}) {
  const gridClass =
    columns === 1
      ? "grid-cols-1"
      : columns === 3
        ? "grid-cols-1 sm:grid-cols-2 lg:grid-cols-3"
        : "grid-cols-1 sm:grid-cols-2";
  return (
    <dl className={`grid gap-x-6 gap-y-2 ${gridClass}`}>
      {entries.map(([key, value]) => (
        <div key={key} className="min-w-0">
          <dt className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">{key}</dt>
          <dd className="break-words text-sm text-ink">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Evidence and other flat artifact records as a key-value grid. */
export function RecordGrid({ record, columns = 3 }: { record: LooseDoc; columns?: 1 | 2 | 3 }) {
  const entries = Object.entries(record)
    .filter(([key]) => !key.startsWith("_"))
    .map(([key, value]) => [key, compactValue(value)] as [string, ReactNode]);
  if (entries.length === 0) return <p className="text-sm text-moss">No fields recorded.</p>;
  return <KeyValueGrid entries={entries} columns={columns} />;
}

// ------------------------------------------------------------ raw payloads

/** Collapsed raw artifact JSON — merchant view stays concise (PRD 22.4). */
export function JsonDetails({
  label,
  value,
}: {
  label: string;
  value: unknown;
}) {
  return (
    <details className="group mt-2">
      <summary className="cursor-pointer select-none font-mono text-[10px] uppercase tracking-[0.16em] text-moss hover:text-ink">
        {label}
      </summary>
      <div className="mt-1 overflow-x-auto rounded-sm border border-line bg-linen p-2">
        <pre className="font-mono text-[11px] leading-relaxed text-ink">
          {JSON.stringify(value, null, 2)}
        </pre>
      </div>
    </details>
  );
}

// ------------------------------------------------------------------- states

export function LoadingState({ label = "Loading the latest business information…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 rounded-md border border-line bg-linen px-4 py-6 text-sm text-moss">
      <span className="live-dot" aria-hidden="true" />
      {label}
    </div>
  );
}

export function ErrorState({ error, label }: { error: ApiError; label?: string }) {
  return (
    <div className="rounded-md border border-[#8a3b2e]/50 bg-[#8a3b2e]/10 px-4 py-4 text-sm text-[#8a3b2e]">
      <p className="font-medium">{label ?? "Margvia cannot load this information right now."}</p>
      <p className="mt-1 text-[12px] text-moss">The page will keep trying automatically.</p>
      <details className="mt-3 border-t border-[#8a3b2e]/20 pt-2">
        <summary className="cursor-pointer font-mono text-[10px] uppercase tracking-[0.14em]">
          Technical details
        </summary>
        <p className="mt-2 font-mono text-[11px] leading-relaxed text-ink">
          {error.status > 0 ? `HTTP ${error.status} · ` : ""}
          {compactValue(error.detail)}
        </p>
      </details>
    </div>
  );
}

export function EmptyState({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-sm border border-dashed border-line px-3 py-4 text-center text-sm text-moss">
      {children}
    </p>
  );
}
