"use client";

/**
 * Business + technical trace references (PRD 23 "Open the business trace" /
 * "Open the technical Cloud Trace"; PRD 24.2 three-layer observability).
 *
 * Business layer: incident timelines in the Merchant Console.
 * Technical layer: OpenTelemetry trace ids collected from every artifact,
 * deep-linked into Cloud Trace (populated once telemetry runs in GCP mode;
 * local OTLP spans carry the same ids).
 */

import Link from "next/link";
import { useMemo } from "react";

import type { Incident, TraceRef } from "@/lib/types";
import { cloudTraceUrl, incidentStatusTone, shortId } from "@/lib/lab";

import { Chip, EmptyState } from "./ui";

export default function TraceRefsPanel({
  incidents,
  traceRefs,
}: {
  incidents: Incident[];
  traceRefs: TraceRef[];
}) {
  const byTraceId = useMemo(() => {
    const grouped = new Map<string, string[]>();
    for (const ref of traceRefs) {
      const artifacts = grouped.get(ref.trace_id) ?? [];
      if (ref.artifact_id) artifacts.push(ref.artifact_id);
      grouped.set(ref.trace_id, artifacts);
    }
    return [...grouped.entries()];
  }, [traceRefs]);

  return (
    <div className="grid gap-0 sm:grid-cols-2 sm:divide-x sm:divide-line">
      <div>
        <h3 className="border-b border-line bg-linen/40 px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
          business traces (console)
        </h3>
        {incidents.length === 0 ? (
          <EmptyState>no incidents to trace yet</EmptyState>
        ) : (
          <ul className="divide-y divide-line">
            {incidents.map((incident) => (
              <li
                key={incident.incident_id}
                className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-3 py-2"
              >
                <Chip tone={incidentStatusTone(incident.status)}>{incident.status}</Chip>
                <Link
                  href={`/console/incidents/${encodeURIComponent(incident.incident_id)}`}
                  className="font-mono text-[11px] text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
                >
                  {incident.incident_id}
                </Link>
                <span className="font-mono text-[10px] text-moss/70" title="correlation id">
                  corr {shortId(incident.correlation_id, 18)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div>
        <h3 className="border-b border-line bg-linen/40 px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
          technical traces (cloud trace)
        </h3>
        {byTraceId.length === 0 ? (
          <EmptyState>
            no technical trace ids recorded — enable telemetry (MARGVIA_TELEMETRY) to
            populate them
          </EmptyState>
        ) : (
          <ul className="divide-y divide-line">
            {byTraceId.map(([traceId, artifacts]) => (
              <li
                key={traceId}
                className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-3 py-2"
              >
                <a
                  href={cloudTraceUrl(traceId)}
                  target="_blank"
                  rel="noreferrer"
                  className="font-mono text-[11px] text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
                  title={traceId}
                >
                  {traceId}
                </a>
                <span className="font-mono text-[10px] text-moss/70">
                  {artifacts.length} artifact(s)
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
