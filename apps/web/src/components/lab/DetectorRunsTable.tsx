"use client";

/**
 * DetectorRuns table (PRD 13.3 / 23 "Inspect DetectorRuns"): every persisted
 * evaluation, including SUPPRESSED and NO_MATERIAL_CHANGE rows, with reason
 * code, observed vs threshold values, estimated impact, eligible actions and
 * cooldown status. New rows slide in like the event feed.
 */

import Link from "next/link";
import { useRef } from "react";

import type { DetectorRunDoc } from "@/lib/lab";
import { decisionTone, formatNumber, formatStamp, shortId } from "@/lib/lab";

import JsonViewer from "./JsonViewer";
import { Chip, EmptyState, TABLE, TBODY, TD, TD_WRAP, TH } from "./ui";
import { useFeedSlideIn } from "./useFeedSlideIn";

export default function DetectorRunsTable({
  runs,
  incidentByCorrelation,
}: {
  runs: DetectorRunDoc[];
  incidentByCorrelation: Record<string, string>;
}) {
  const bodyRef = useRef<HTMLTableSectionElement>(null);
  useFeedSlideIn(bodyRef, runs.map((run) => run.detector_run_id).join("|"));

  if (runs.length === 0) {
    return (
      <EmptyState>
        no detector evaluations traced yet — they appear once a signal opens an incident
      </EmptyState>
    );
  }

  return (
    <table className={TABLE}>
      <thead>
        <tr className="border-b border-line">
          <th className={TH}>evaluated</th>
          <th className={TH}>detector</th>
          <th className={TH}>decision</th>
          <th className={TH}>reason code</th>
          <th className={TH}>observed</th>
          <th className={TH}>threshold</th>
          <th className={TH}>impact $</th>
          <th className={TH}>eligible</th>
          <th className={TH}>cooldown</th>
          <th className={TH}>state v</th>
          <th className={TH}>incident</th>
          <th className={TH}>doc</th>
        </tr>
      </thead>
      <tbody ref={bodyRef} className={TBODY}>
        {runs.map((run) => {
          const incidentId = incidentByCorrelation[run.correlation_id];
          return (
            <tr key={run.detector_run_id} data-feed-key={run.detector_run_id}>
              <td className={TD}>{formatStamp(run.evaluated_at)}</td>
              <td className={TD} title={run.detector_run_id}>
                {run.detector_name}
              </td>
              <td className={TD}>
                <Chip tone={decisionTone(run.decision)}>{run.decision}</Chip>
              </td>
              <td className={`${TD} text-moss`}>{run.reason_code}</td>
              <td className={TD}>{formatNumber(run.observed_value)}</td>
              <td className={TD}>{formatNumber(run.threshold_value)}</td>
              <td className={TD}>{formatNumber(run.estimated_impact)}</td>
              <td className={TD}>{run.eligible_actions_count}</td>
              <td className={TD}>{run.cooldown_status}</td>
              <td className={TD}>{run.input_state_version}</td>
              <td className={TD}>
                {incidentId ? (
                  <Link
                    href={`/console/decisions/${encodeURIComponent(incidentId)}`}
                    className="text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
                    title={incidentId}
                  >
                    {shortId(incidentId)}
                  </Link>
                ) : (
                  "—"
                )}
              </td>
              <td className={TD_WRAP}>
                <JsonViewer value={run} label="json" />
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
