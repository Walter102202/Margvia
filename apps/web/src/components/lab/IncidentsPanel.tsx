"use client";

/**
 * Incidents produced by the run, each linking into the Merchant Console
 * business trace (`/console/incidents/[id]`, PRD 22.3) — the Lab keeps the
 * developer detail, the Console tells the merchant story.
 */

import Link from "next/link";

import type { Incident } from "@/lib/types";
import { formatStamp, incidentStatusTone, severityTone } from "@/lib/lab";

import { Chip, EmptyState } from "./ui";

export default function IncidentsPanel({ incidents }: { incidents: Incident[] }) {
  if (incidents.length === 0) {
    return <EmptyState>no incidents opened yet</EmptyState>;
  }
  return (
    <ul className="divide-y divide-line">
      {incidents.map((incident) => (
        <li key={incident.incident_id} className="px-3 py-2.5">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <Chip tone={incidentStatusTone(incident.status)}>{incident.status}</Chip>
            <Chip tone={severityTone(incident.severity)}>{incident.severity}</Chip>
            <span className="font-mono text-[11px] text-ink">{incident.signal_type}</span>
            <span className="font-mono text-[10px] text-moss/70">
              p{incident.priority} · replans {incident.replan_count} · opened{" "}
              {formatStamp(incident.opened_at)}
            </span>
          </div>
          <div className="mt-1 flex flex-wrap items-baseline gap-x-4 gap-y-1 font-mono text-[10px] text-moss/70">
            <span title="incident id">{incident.incident_id}</span>
            <span title="correlation id">corr {incident.correlation_id}</span>
            <span title="root trigger id">root {incident.root_trigger_id}</span>
            <Link
              href={`/console/incidents/${encodeURIComponent(incident.incident_id)}`}
              className="text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
            >
              open business trace →
            </Link>
          </div>
        </li>
      ))}
    </ul>
  );
}
