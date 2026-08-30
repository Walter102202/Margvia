/**
 * "How Margvia got here": every change the agent made, newest first, with the
 * business reason and where it stands. Pure leaf — the integrator passes the
 * decision list (every kind, strategic runs included) and the suppressed
 * detector-run count from the goal summary.
 */

import Link from "next/link";

import { formatBusinessStamp, isStrategicDecision } from "@/lib/console";
import { isStoryInFlight } from "@/lib/narrative";
import type { BusinessStory, MerchantDecisionStatus, MerchantFollowUp } from "@/lib/types";
import DecisionStatus from "../narrative/DecisionStatus";
import { Badge, EmptyState, Panel } from "./primitives";

export interface HowMargviaGotHereProps {
  decisions: BusinessStory[];
  suppressedCount: number | null;
  limit?: number;
}

/**
 * `narrative_service._action_narratives` emits the tool-execution status
 * verbatim: SUCCESS applied the change, SKIPPED_IDEMPOTENT found it already in
 * place (the store is in the decided state either way); anything else — FAILED,
 * ROLLED_BACK, null — never changed the store.
 */
export const EXECUTED_ACTION_STATUSES: ReadonlySet<string> = new Set(["SUCCESS", "SKIPPED_IDEMPOTENT"]);

export interface ChangeRow {
  key: string;
  when: string;
  change: string;
  why: string;
  decisionId: string;
  status: MerchantDecisionStatus;
  followUp: MerchantFollowUp | null;
  /** The decision's outcome, carried by its first row only. */
  outcome: string | null;
}

export function buildChangeRows(decisions: BusinessStory[]): ChangeRow[] {
  const rows: ChangeRow[] = [];
  for (const story of decisions) {
    const executed = story.actions.filter(
      (action) => action.status !== null && EXECUTED_ACTION_STATUSES.has(action.status),
    );
    const outcome = story.outcome && story.outcome.trim() ? story.outcome : null;
    if (executed.length > 0) {
      executed.forEach((action, index) => {
        rows.push({
          key: `${story.decision_id}:${index}`,
          when: action.started_at ?? story.opened_at,
          change: action.what_changed,
          why: story.business_impact,
          decisionId: story.decision_id,
          status: story.status,
          followUp: action.merchant_follow_up ?? null,
          outcome: index === 0 ? outcome : null,
        });
      });
      continue;
    }
    // No change made: a strategic run (activation, daily review) or a settled
    // incident still explains itself; an in-flight incident with no action yet
    // belongs to "What Margvia is handling", not to the history.
    if (!isStrategicDecision(story.kind) && isStoryInFlight(story.status)) continue;
    rows.push({
      key: story.decision_id,
      when: story.opened_at,
      change: story.headline,
      why: story.business_impact || story.what_happened,
      decisionId: story.decision_id,
      status: story.status,
      followUp: null,
      outcome,
    });
  }
  return rows.sort((a, b) => new Date(b.when).getTime() - new Date(a.when).getTime());
}

const TH = "pb-2 text-left font-mono text-[10px] font-normal uppercase tracking-[0.16em] text-moss";
const ALL_DECISIONS_CLASS =
  "font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline underline-offset-4 hover:text-ink";

export default function HowMargviaGotHere({ decisions, suppressedCount, limit = 6 }: HowMargviaGotHereProps) {
  const rows = buildChangeRows(decisions);
  const visible = rows.slice(0, limit);
  const earlier = rows.length - visible.length;

  return (
    <Panel
      title="How Margvia got here"
      aside={
        <Link href="/console/decisions" className={ALL_DECISIONS_CLASS}>
          All decisions
        </Link>
      }
    >
      {visible.length === 0 ? (
        <EmptyState>Margvia has not changed anything yet.</EmptyState>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-line">
                <th scope="col" className={`${TH} pr-4`}>
                  When
                </th>
                <th scope="col" className={`${TH} pr-4`}>
                  Change
                </th>
                <th scope="col" className={`${TH} pr-4`}>
                  Why
                </th>
                <th scope="col" className={TH}>
                  Result
                </th>
              </tr>
            </thead>
            <tbody>
              {visible.map((row) => (
                <tr key={row.key} className="border-b border-line align-top last:border-b-0">
                  <td className="whitespace-nowrap py-2.5 pr-4 font-mono text-[11px] text-moss">
                    {formatBusinessStamp(row.when) ?? "—"}
                  </td>
                  <td className="py-2.5 pr-4 font-medium text-ink">
                    <Link
                      href={`/console/decisions/${encodeURIComponent(row.decisionId)}`}
                      className="hover:text-brass"
                    >
                      {row.change}
                    </Link>
                  </td>
                  <td className="py-2.5 pr-4 text-moss">{row.why}</td>
                  <td className="py-2.5">
                    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      {row.followUp ? (
                        <>
                          <Badge toneClass="border-brass/50 bg-brass/10 text-brass">Your call</Badge>
                          <span className="text-[11px] text-moss">place the order</span>
                        </>
                      ) : (
                        <DecisionStatus status={row.status} />
                      )}
                      {row.outcome && <span className="text-[11px] text-moss">{row.outcome}</span>}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {earlier > 0 && (
            <p className="mt-2 text-[11px] text-moss">
              {earlier} earlier {earlier === 1 ? "change" : "changes"} ·{" "}
              <Link href="/console/decisions" className="text-brass underline underline-offset-4 hover:text-ink">
                All decisions
              </Link>
            </p>
          )}
        </div>
      )}
      {typeof suppressedCount === "number" && suppressedCount > 0 && (
        <p className="mt-2 text-[11px] text-moss">
          {suppressedCount} other store changes were evaluated and left alone.
        </p>
      )}
    </Panel>
  );
}
