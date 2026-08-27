"use client";

/**
 * Verification runs (PRD 9.5 / 24.4): scheduled windows, deterministic
 * outcomes (SUCCESS / UNDERPERFORMING / HARMFUL / INCONCLUSIVE /
 * POLICY_BREACH) and the maintain / replan / rollback decision that followed.
 * A ``post_rollback`` read (the natural experiment after a HARMFUL rollback)
 * shows its attribution where an outcome would be: it carries none.
 */

import type { VerificationDoc } from "@/lib/lab";
import {
  attributionTone,
  cloudTraceUrl,
  formatNumber,
  formatStamp,
  shortId,
  verificationTone,
} from "@/lib/lab";

import JsonViewer from "./JsonViewer";
import { Chip, EmptyState, TABLE, TBODY, TD, TD_WRAP, TH } from "./ui";

export default function VerificationsPanel({
  verifications,
}: {
  verifications: VerificationDoc[];
}) {
  if (verifications.length === 0) {
    return <EmptyState>no verifications scheduled yet</EmptyState>;
  }
  return (
    <table className={TABLE}>
      <thead>
        <tr className="border-b border-line">
          <th className={TH}>scheduled for</th>
          <th className={TH}>verification</th>
          <th className={TH}>metric</th>
          <th className={TH}>outcome</th>
          <th className={TH}>observed</th>
          <th className={TH}>baseline</th>
          <th className={TH}>next decision</th>
          <th className={TH}>evaluated</th>
          <th className={TH}>cloud trace</th>
          <th className={TH}>doc</th>
        </tr>
      </thead>
      <tbody className={TBODY}>
        {verifications.map((verification) => (
          <tr key={verification.verification_run_id}>
            <td className={TD}>{formatStamp(verification.scheduled_for)}</td>
            <td className={TD} title={verification.verification_run_id}>
              {shortId(verification.verification_run_id)}
            </td>
            <td className={TD}>{verification.metric ?? "—"}</td>
            <td className={TD}>
              {verification.kind === "post_rollback" ? (
                <Chip tone={attributionTone(verification.attribution)}>
                  {`after rollback · ${verification.attribution ?? "pending"}`}
                </Chip>
              ) : (
                <Chip tone={verificationTone(verification.outcome)}>
                  {verification.outcome ?? "PENDING"}
                </Chip>
              )}
            </td>
            <td className={TD}>{formatNumber(verification.observed_value)}</td>
            <td className={TD}>{formatNumber(verification.baseline_value)}</td>
            <td className={TD}>{verification.next_decision ?? "—"}</td>
            <td className={TD}>{formatStamp(verification.evaluated_at)}</td>
            <td className={TD}>
              {verification.trace_id ? (
                <a
                  href={cloudTraceUrl(verification.trace_id)}
                  target="_blank"
                  rel="noreferrer"
                  className="text-brass underline decoration-brass/50 underline-offset-2 hover:text-ink"
                  title={`Cloud Trace ${verification.trace_id}`}
                >
                  {shortId(verification.trace_id, 12)}
                </a>
              ) : (
                "—"
              )}
            </td>
            <td className={TD_WRAP}>
              <JsonViewer value={verification} label="json" />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
