"use client";

/**
 * Tool calls and state mutations (PRD 23 "Inspect tool calls and state
 * mutations"): the immutable action ledger with parameters, before/after
 * state, rollback payload and the causally generated events. Rows link to the
 * Console action detail and to the technical Cloud Trace.
 */

import Link from "next/link";

import type { ActionRecord } from "@/lib/types";
import { actionStatusTone, cloudTraceUrl, formatInt, formatStamp, shortId } from "@/lib/lab";

import JsonViewer from "./JsonViewer";
import { Chip, EmptyState, TABLE, TBODY, TD, TD_WRAP, TH } from "./ui";

export default function ToolCallsPanel({ actions }: { actions: ActionRecord[] }) {
  if (actions.length === 0) {
    return <EmptyState>no tool calls executed yet</EmptyState>;
  }
  return (
    <table className={TABLE}>
      <thead>
        <tr className="border-b border-line">
          <th className={TH}>started</th>
          <th className={TH}>tool</th>
          <th className={TH}>status</th>
          <th className={TH}>action</th>
          <th className={TH}>incident</th>
          <th className={TH}>latency</th>
          <th className={TH}>error</th>
          <th className={TH}>generated events</th>
          <th className={TH}>cloud trace</th>
          <th className={TH}>mutation</th>
        </tr>
      </thead>
      <tbody className={TBODY}>
        {actions.map((action) => (
          <tr key={action.action_id}>
            <td className={TD}>{formatStamp(action.started_at)}</td>
            <td className={TD}>{action.tool}</td>
            <td className={TD}>
              <Chip tone={actionStatusTone(action.status)}>{action.status}</Chip>
            </td>
            <td className={TD}>
              <Link
                href={`/console/actions/${encodeURIComponent(action.action_id)}`}
                className="text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
                title={action.action_id}
              >
                {shortId(action.action_id)}
              </Link>
            </td>
            <td className={TD}>
              {action.incident_id ? (
                <Link
                  href={`/console/decisions/${encodeURIComponent(action.incident_id)}`}
                  className="text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
                  title={action.incident_id}
                >
                  {shortId(action.incident_id)}
                </Link>
              ) : (
                "—"
              )}
            </td>
            <td className={TD}>
              {action.latency_ms !== undefined ? `${formatInt(action.latency_ms)} ms` : "—"}
            </td>
            <td className={`${TD} ${action.error_code ? "text-red-700" : ""}`}>
              {action.error_code ?? "—"}
            </td>
            <td className={TD_WRAP}>
              {action.generated_event_ids && action.generated_event_ids.length > 0 ? (
                <span className="text-moss/80" title={action.generated_event_ids.join(", ")}>
                  {action.generated_event_ids.length} event(s)
                </span>
              ) : (
                "—"
              )}
            </td>
            <td className={TD}>
              {action.trace_id ? (
                <a
                  href={cloudTraceUrl(action.trace_id)}
                  target="_blank"
                  rel="noreferrer"
                  className="text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
                  title={`Cloud Trace ${action.trace_id}`}
                >
                  {shortId(action.trace_id, 12)}
                </a>
              ) : (
                "—"
              )}
            </td>
            <td className={TD_WRAP}>
              <div className="flex flex-col gap-1">
                <JsonViewer value={action.parameters ?? {}} label="params" />
                <JsonViewer
                  value={{
                    before_state: action.before_state ?? {},
                    after_state: action.after_state ?? {},
                    rollback_payload: action.rollback_payload ?? {},
                  }}
                  label="before / after"
                />
                <JsonViewer value={action} label="full ledger" />
              </div>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
