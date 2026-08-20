"use client";

/**
 * Incident page: header with live status, the PRD 22.3 business-trace
 * timeline, and the PRD 22.4 plan detail — everything read from
 * GET /v1/incidents/{id} and GET /v1/incidents/{id}/trace, polling live.
 */

import Link from "next/link";

import { useIncident, useIncidentTrace } from "@/lib/api";
import {
  formatDateTime,
  priorityLabel,
  severityToneClass,
  statusToneClass,
} from "@/lib/console";
import type { LooseDoc } from "@/lib/console";
import { compactValue, str } from "@/lib/console";
import {
  CloudTraceLink,
  EmptyState,
  ErrorState,
  KeyValueGrid,
  LiveBadge,
  LoadingState,
  MonoId,
  Panel,
} from "./primitives";
import PlanDetailPanel from "./PlanDetailPanel";
import TraceTimeline from "./TraceTimeline";

export default function IncidentDetail({ incidentId }: { incidentId: string }) {
  const incidentSwr = useIncident(incidentId);
  const traceSwr = useIncidentTrace(incidentId);
  const incident = incidentSwr.data;
  const trace = traceSwr.data;

  if (!incident) {
    return incidentSwr.error ? (
      <ErrorState
        error={incidentSwr.error}
        label={
          incidentSwr.error.status === 404
            ? `Incident ${incidentId} does not exist.`
            : undefined
        }
      />
    ) : (
      <LoadingState label={`Loading incident ${incidentId}…`} />
    );
  }

  const interventions = (incident.human_interventions ?? []) as LooseDoc[];
  const headerTraceId = trace?.trace_refs?.[0]?.trace_id ?? null;

  return (
    <div className="flex flex-col gap-5 pb-4">
      <nav className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
        <Link href="/console/incidents" className="text-brass underline underline-offset-4 hover:text-ink">
          incidents
        </Link>{" "}
        / {incident.incident_id}
      </nav>

      <Panel
        title={incident.signal_type}
        aside={
          <div className="flex flex-wrap items-center gap-2">
            <LiveBadge value={incident.severity} toneClass={severityToneClass(incident.severity)} />
            <LiveBadge value={incident.status} toneClass={statusToneClass(incident.status)} />
            <CloudTraceLink traceId={headerTraceId} />
          </div>
        }
      >
        <KeyValueGrid
          columns={3}
          entries={[
            ["Incident", <MonoId key="i" id={incident.incident_id} />],
            ["Priority", priorityLabel(incident.priority)],
            ["Deduplication key", <MonoId key="d" id={incident.deduplication_key} />],
            ["Opened", formatDateTime(incident.opened_at)],
            ["Resolved", formatDateTime(incident.resolved_at)],
            ["Replans", String(incident.replan_count)],
            ["Goal", <MonoId key="g" id={incident.goal_id} />],
            ["Signal", <MonoId key="s" id={incident.signal_id} />],
            ["Correlation", <MonoId key="c" id={incident.correlation_id} />],
            [
              "Entities",
              incident.entity_ids.length > 0 ? (
                <span className="font-mono text-[11px]">{incident.entity_ids.join(", ")}</span>
              ) : (
                "—"
              ),
            ],
            [
              "Locked entities",
              incident.locked_entity_ids.length > 0 ? (
                <span className="font-mono text-[11px]">
                  {incident.locked_entity_ids.join(", ")}
                </span>
              ) : (
                "—"
              ),
            ],
            [
              "Workflow runs",
              incident.workflow_run_ids.length > 0 ? (
                <span className="break-all font-mono text-[11px]">
                  {incident.workflow_run_ids.join(", ")}
                </span>
              ) : (
                "—"
              ),
            ],
          ]}
        />
        {interventions.length > 0 && (
          <div className="mt-3 border-t border-line pt-2">
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
              Human interventions
            </p>
            <ul className="mt-1 flex flex-col gap-1">
              {interventions.map((item, index) => (
                <li key={index} className="text-[12px] text-ink">
                  {str(item, "type") ?? "intervention"} · {str(item, "requested_by") ?? "—"} ·{" "}
                  {str(item, "status") ?? "—"} · {formatDateTime(str(item, "at"))}{" "}
                  <span className="font-mono text-[11px] text-moss">
                    {str(item, "action_id") ?? compactValue(item)}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </Panel>

      <Panel title="Business trace (PRD 22.3 sequence)">
        {!trace ? (
          traceSwr.error ? (
            <ErrorState error={traceSwr.error} label="Could not assemble the incident trace." />
          ) : (
            <LoadingState label="Assembling the business trace…" />
          )
        ) : (
          <TraceTimeline timeline={trace.timeline} />
        )}
      </Panel>

      {trace ? (
        <PlanDetailPanel
          trace={trace}
          onMutate={() => {
            void incidentSwr.mutate();
            void traceSwr.mutate();
          }}
        />
      ) : (
        <EmptyState>Plan detail becomes available once the trace loads.</EmptyState>
      )}
    </div>
  );
}
