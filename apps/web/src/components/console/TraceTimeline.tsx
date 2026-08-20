"use client";

/**
 * Incident business-trace timeline (PRD 22.3): renders the exact stage
 * sequence assembled by GET /v1/incidents/{id}/trace, one entry per persisted
 * artifact. New entries reveal sequentially with a GSAP stagger (build plan
 * Task 4.3 motion note), collapsed to instant under `prefers-reduced-motion`.
 */

import { useRef } from "react";

import {
  gsap,
  useIsomorphicLayoutEffect,
  usePrefersReducedMotion,
} from "@/components/motion/motion";
import { TRACE_STAGE_META, formatDateTime, traceEntrySummary } from "@/lib/console";
import type { TraceEntry } from "@/lib/types";
import { CloudTraceLink, EmptyState, JsonDetails } from "./primitives";

export default function TraceTimeline({ timeline }: { timeline: TraceEntry[] }) {
  const listRef = useRef<HTMLOListElement>(null);
  const revealedCount = useRef(0);
  const reducedMotion = usePrefersReducedMotion();

  useIsomorphicLayoutEffect(() => {
    const listEl = listRef.current;
    if (!listEl) return;
    const items = Array.from(listEl.querySelectorAll<HTMLElement>("[data-trace-entry]"));
    const fresh = items.slice(revealedCount.current);
    revealedCount.current = items.length;
    if (reducedMotion || fresh.length === 0) return;
    // Sequential stage reveal; fromTo pins the end state so a re-render during
    // the tween cannot leave entries half-hidden.
    gsap.fromTo(
      fresh,
      { opacity: 0, y: 12 },
      { opacity: 1, y: 0, duration: 0.4, ease: "power2.out", stagger: 0.07 },
    );
  }, [timeline.length, reducedMotion]);

  if (timeline.length === 0) {
    return <EmptyState>No trace entries yet — the pipeline has not produced artifacts.</EmptyState>;
  }

  return (
    <ol ref={listRef} className="relative flex flex-col">
      {timeline.map((entry, index) => {
        const meta = TRACE_STAGE_META[entry.stage] ?? {
          label: entry.stage,
          blurb: "",
        };
        const summary = traceEntrySummary(entry);
        return (
          <li
            key={`${entry.stage}-${entry.artifact_type}-${entry.artifact_id ?? "none"}-${index}`}
            data-trace-entry
            className="relative flex gap-3 pb-4 last:pb-0"
          >
            {/* rail */}
            <div className="flex flex-col items-center">
              <span
                aria-hidden="true"
                className="mt-1.5 h-2 w-2 shrink-0 rounded-full border border-moss bg-paper"
              />
              {index < timeline.length - 1 && (
                <span aria-hidden="true" className="mt-1 w-px flex-1 bg-line" />
              )}
            </div>

            <div className="min-w-0 flex-1 pb-1">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                <span className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
                  {meta.label}
                </span>
                <span className="font-mono text-[10px] text-moss/80">
                  {formatDateTime(entry.occurred_at)}
                </span>
                {entry.artifact_id && (
                  <span className="break-all font-mono text-[10px] text-brass">
                    {entry.artifact_type} {entry.artifact_id}
                  </span>
                )}
                {entry.trace_id && <CloudTraceLink traceId={entry.trace_id} compact />}
              </div>
              {summary && <p className="mt-0.5 text-sm leading-relaxed text-ink">{summary}</p>}
              <JsonDetails label="artifact data" value={entry.data} />
            </div>
          </li>
        );
      })}
    </ol>
  );
}
