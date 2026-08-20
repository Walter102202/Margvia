"use client";

/**
 * Incident list (PRD 21, 22.3 entry point): live table with status filter
 * (server-side query) plus severity and priority filters (client-side), each
 * row linking to the incident's timeline and plan detail.
 */

import Link from "next/link";
import { useMemo, useState } from "react";

import { useIncidents } from "@/lib/api";
import {
  INCIDENT_STATUSES,
  SEVERITIES,
  formatDateTime,
  priorityLabel,
  severityToneClass,
  statusToneClass,
} from "@/lib/console";
import { EmptyState, ErrorState, LiveBadge, LoadingState, Panel } from "./primitives";

const SELECT_CLASS =
  "rounded-sm border border-line bg-paper px-2 py-1 font-mono text-[11px] text-ink";

const PRIORITIES = [1, 2, 3, 4, 5, 6, 7];

export default function IncidentsBoard() {
  const [status, setStatus] = useState<string>("");
  const [severity, setSeverity] = useState<string>("");
  const [priority, setPriority] = useState<string>("");
  const { data, error } = useIncidents(status || undefined);

  const incidents = useMemo(() => {
    let rows = data?.incidents ?? [];
    if (severity) rows = rows.filter((incident) => incident.severity === severity);
    if (priority) rows = rows.filter((incident) => String(incident.priority) === priority);
    return rows;
  }, [data, severity, priority]);

  return (
    <Panel
      title="Incidents"
      aside={
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1.5">
            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
              status
            </span>
            <select
              value={status}
              onChange={(event) => setStatus(event.target.value)}
              className={SELECT_CLASS}
            >
              <option value="">all</option>
              {INCIDENT_STATUSES.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1.5">
            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
              severity
            </span>
            <select
              value={severity}
              onChange={(event) => setSeverity(event.target.value)}
              className={SELECT_CLASS}
            >
              <option value="">all</option>
              {SEVERITIES.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1.5">
            <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
              priority
            </span>
            <select
              value={priority}
              onChange={(event) => setPriority(event.target.value)}
              className={SELECT_CLASS}
            >
              <option value="">all</option>
              {PRIORITIES.map((value) => (
                <option key={value} value={String(value)}>
                  P{value}
                </option>
              ))}
            </select>
          </label>
        </div>
      }
    >
      {!data ? (
        error ? (
          <ErrorState error={error} />
        ) : (
          <LoadingState label="Loading incidents…" />
        )
      ) : incidents.length === 0 ? (
        <EmptyState>
          No incidents match the current filters ({data.count} loaded). Run a scenario in the Lab to
          produce one.
        </EmptyState>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-line font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
                <th className="py-2 pr-3 font-normal">Incident</th>
                <th className="py-2 pr-3 font-normal">Signal</th>
                <th className="py-2 pr-3 font-normal">Severity</th>
                <th className="py-2 pr-3 font-normal">Status</th>
                <th className="py-2 pr-3 font-normal">Priority</th>
                <th className="py-2 pr-3 font-normal">Replans</th>
                <th className="py-2 pr-3 font-normal">Opened</th>
                <th className="py-2 font-normal">Resolved</th>
              </tr>
            </thead>
            <tbody>
              {incidents.map((incident) => (
                <tr
                  key={incident.incident_id}
                  className="border-b border-line/60 align-baseline last:border-0 hover:bg-linen/60"
                >
                  <td className="py-2 pr-3">
                    <Link
                      href={`/console/incidents/${incident.incident_id}`}
                      className="font-mono text-[11px] text-brass underline decoration-brass/40 underline-offset-4 hover:text-ink"
                    >
                      {incident.incident_id}
                    </Link>
                  </td>
                  <td className="py-2 pr-3 text-ink">{incident.signal_type}</td>
                  <td className="py-2 pr-3">
                    <LiveBadge
                      value={incident.severity}
                      toneClass={severityToneClass(incident.severity)}
                    />
                  </td>
                  <td className="py-2 pr-3">
                    <LiveBadge
                      value={incident.status}
                      toneClass={statusToneClass(incident.status)}
                    />
                  </td>
                  <td
                    className="py-2 pr-3 font-mono text-[11px] text-ink"
                    title={priorityLabel(incident.priority)}
                  >
                    P{incident.priority}
                  </td>
                  <td className="py-2 pr-3 font-mono text-[11px] text-ink">
                    {incident.replan_count}
                  </td>
                  <td className="py-2 pr-3 font-mono text-[11px] text-moss">
                    {formatDateTime(incident.opened_at)}
                  </td>
                  <td className="py-2 font-mono text-[11px] text-moss">
                    {formatDateTime(incident.resolved_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
