"use client";

/**
 * Shared Scenario Lab UI primitives: status chips, section panels, dense-table
 * cell classes and small buttons (build plan Task 4.4 developer-density UI).
 */

import type { ReactNode } from "react";

import type { ChipTone } from "@/lib/lab";

const CHIP_TONES: Record<ChipTone, string> = {
  moss: "border-moss/40 bg-moss/10 text-moss",
  brass: "border-brass/50 bg-brass/10 text-brass",
  amber: "border-amber-600/40 bg-amber-500/10 text-amber-700",
  red: "border-red-700/40 bg-red-600/10 text-red-700",
  neutral: "border-line bg-linen text-ink/70",
  ink: "border-ink/40 bg-ink text-paper",
};

export function Chip({
  tone = "neutral",
  live = false,
  title,
  children,
}: {
  tone?: ChipTone;
  /** Adds the pulsing live dot (auto-disabled under prefers-reduced-motion). */
  live?: boolean;
  title?: string;
  children: ReactNode;
}) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-sm border px-1.5 py-0.5 font-mono text-[10px] uppercase tracking-[0.14em] ${CHIP_TONES[tone]}`}
    >
      {live && <span className="live-dot" aria-hidden="true" />}
      {children}
    </span>
  );
}

export function Section({
  id,
  title,
  meta,
  children,
}: {
  id?: string;
  title: string;
  meta?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section id={id} className="rounded-md border border-line bg-paper">
      <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b border-line bg-linen/60 px-3 py-2">
        <h2 className="font-mono text-[11px] font-medium uppercase tracking-[0.2em] text-ink">
          {title}
        </h2>
        {meta !== undefined && (
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
            {meta}
          </span>
        )}
      </header>
      <div className="overflow-x-auto">{children}</div>
    </section>
  );
}

/** Dense-table cell classes shared by every Lab table. */
export const TH =
  "whitespace-nowrap px-3 py-2 text-left font-mono text-[10px] font-medium uppercase tracking-[0.16em] text-moss";
export const TD = "whitespace-nowrap px-3 py-2 align-top font-mono text-[11px] text-ink";
export const TD_WRAP = "px-3 py-2 align-top font-mono text-[11px] text-ink";
export const TABLE = "w-full min-w-max border-collapse text-left";
export const TBODY = "divide-y divide-line";

export function EmptyState({ children }: { children: ReactNode }) {
  return (
    <p className="px-3 py-6 text-center font-mono text-[11px] text-moss/70">{children}</p>
  );
}

export function LabButton({
  label,
  onClick,
  disabled = false,
  busy = false,
  primary = false,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  busy?: boolean;
  primary?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled || busy}
      className={`rounded-sm border px-2.5 py-1 font-mono text-[10px] uppercase tracking-[0.16em] transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
        primary
          ? "border-ink bg-ink text-paper hover:bg-moss"
          : "border-line bg-paper text-ink hover:border-moss hover:text-moss"
      }`}
    >
      {busy ? "…" : label}
    </button>
  );
}

export function ErrorNote({ message }: { message: string }) {
  return (
    <p
      role="alert"
      className="rounded-sm border border-red-700/40 bg-red-600/10 px-2.5 py-1.5 font-mono text-[11px] text-red-700"
    >
      {message}
    </p>
  );
}
