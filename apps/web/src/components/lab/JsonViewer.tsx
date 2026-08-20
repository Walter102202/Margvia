"use client";

/**
 * Expandable monospace JSON payload viewer (PRD 23 "View raw event payloads").
 * Native <details> keeps the dense tables scannable while every artifact stays
 * one click from its full persisted document.
 */

export default function JsonViewer({
  value,
  label = "json",
  defaultOpen = false,
}: {
  value: unknown;
  label?: string;
  defaultOpen?: boolean;
}) {
  let text: string;
  try {
    text = JSON.stringify(value, null, 2) ?? "null";
  } catch {
    text = String(value);
  }
  return (
    <details open={defaultOpen} className="min-w-0">
      <summary className="cursor-pointer select-none font-mono text-[10px] uppercase tracking-[0.16em] text-brass hover:text-ink">
        {label}
      </summary>
      <pre className="mt-1 max-h-72 max-w-3xl overflow-auto rounded-sm border border-line bg-ink p-3 font-mono text-[11px] leading-relaxed text-linen">
        {text}
      </pre>
    </details>
  );
}
