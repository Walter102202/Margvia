"use client";

/**
 * Emitted business signals (PRD 13.1 / 23 "View current state and emitted
 * signals"): severity, materiality, dedup key, eligible actions and the link
 * into the incident that owns the follow-up.
 */

import Link from "next/link";

import type { SignalDoc } from "@/lib/lab";
import { formatNumber, formatStamp, severityTone, shortId } from "@/lib/lab";

import JsonViewer from "./JsonViewer";
import { Chip, EmptyState, TABLE, TBODY, TD, TD_WRAP, TH } from "./ui";

export default function SignalsPanel({ signals }: { signals: SignalDoc[] }) {
  if (signals.length === 0) {
    return <EmptyState>no signals emitted yet</EmptyState>;
  }
  return (
    <table className={TABLE}>
      <thead>
        <tr className="border-b border-line">
          <th className={TH}>detected</th>
          <th className={TH}>type</th>
          <th className={TH}>severity</th>
          <th className={TH}>materiality</th>
          <th className={TH}>entities</th>
          <th className={TH}>eligible actions</th>
          <th className={TH}>dedup key</th>
          <th className={TH}>incident</th>
          <th className={TH}>doc</th>
        </tr>
      </thead>
      <tbody className={TBODY}>
        {signals.map((signal) => (
          <tr key={signal.signal_id}>
            <td className={TD}>{formatStamp(signal.detected_at)}</td>
            <td className={TD} title={signal.signal_id}>
              {signal.type}
            </td>
            <td className={TD}>
              <Chip tone={severityTone(signal.severity)}>{signal.severity}</Chip>
            </td>
            <td className={TD}>{formatNumber(signal.materiality_score)}</td>
            <td className={TD}>{signal.entity_ids.join(" · ") || "—"}</td>
            <td className={TD_WRAP}>
              <span className="text-moss">{signal.eligible_actions.join(", ") || "—"}</span>
            </td>
            <td className={`${TD} text-moss/70`} title={signal.deduplication_key}>
              {shortId(signal.deduplication_key, 26)}
            </td>
            <td className={TD}>
              {signal.incident_id ? (
                <Link
                  href={`/console/incidents/${encodeURIComponent(signal.incident_id)}`}
                  className="text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
                  title={signal.incident_id}
                >
                  {shortId(signal.incident_id)}
                </Link>
              ) : (
                "—"
              )}
            </td>
            <td className={TD_WRAP}>
              <JsonViewer value={signal} label="json" />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
