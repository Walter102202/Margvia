"use client";

/**
 * The audit behind the budget card: where the goal's marketing money went.
 *
 * The card shows one number ("$42.00 used so far"); this panel says which
 * campaign spent it, whether that campaign was already running when the goal
 * started or was opened by Margvia, and which decision put it there. A
 * decision that came from an incident links to that decision's page.
 */

import Link from "next/link";

import { useMarketingLedger } from "@/lib/api";
import {
  MARKETING_LEDGER_LABELS,
  MARKETING_ORIGIN_LABELS,
  formatUsd,
  marketingDecisionLabel,
} from "@/lib/console";
import type { MarketingLedgerLine } from "@/lib/types";
import { Badge, EmptyState, ErrorState, LoadingState, Panel } from "./primitives";

function originToneClass(origin: MarketingLedgerLine["origin"]): string {
  return origin === "created_by_margvia"
    ? "border-brass/50 bg-brass/10 text-brass"
    : "border-moss/50 bg-moss/10 text-moss";
}

/**
 * Only lines that spent since activation are rendered, so the no-decision case
 * is money already charged to this goal that no Margvia decision explains —
 * never spend from before the goal started. `marketingDecisionLabel` owns that
 * wording for every surface.
 *
 * Every decision that has a page links to it. An incident id wins when both
 * are present — a merchant asking "why is this campaign paused" wants the
 * situation, not the run that happened to execute it — and otherwise the
 * `workflow_run_id` is itself a decision id: a goal activation and a daily
 * review are incident-less strategic runs the Decisions inbox lists, which is
 * what makes "Kept running by Margvia at activation" checkable rather than a
 * claim.
 */
function decisionHref(decision: MarketingLedgerLine["decision"]): string | null {
  const id = decision?.incident_id || decision?.workflow_run_id;
  return id ? `/console/decisions/${encodeURIComponent(id)}` : null;
}

function DecisionText({ line }: { line: MarketingLedgerLine }) {
  const label = marketingDecisionLabel(line.decision);
  const href = decisionHref(line.decision);
  if (href) {
    return (
      <Link
        href={href}
        className="text-[11px] text-brass underline underline-offset-4 hover:text-ink"
      >
        {label}
      </Link>
    );
  }
  return <span className="text-[11px] text-moss">{label}</span>;
}

export default function MarketingLedgerPanel({ goalId }: { goalId: string | null | undefined }) {
  const ledger = useMarketingLedger(goalId);

  if (ledger.error) return <ErrorState error={ledger.error} />;
  if (!ledger.data) return <LoadingState label="Reading the marketing ledger…" />;

  const data = ledger.data;
  const spentLines = data.lines.filter((line) => line.spend_since_activation > 0);

  return (
    <Panel
      title={MARKETING_LEDGER_LABELS.title}
      aside={
        <span className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
          {formatUsd(data.spent)} of{" "}
          {data.maximum_marketing_spend === null
            ? "no cap"
            : formatUsd(data.maximum_marketing_spend)}
        </span>
      }
    >
      {data.baseline_missing && (
        <p className="mb-3 rounded-sm border border-brass/50 bg-brass/10 px-3 py-2 text-[11px] text-ink">
          {MARKETING_LEDGER_LABELS.legacy}
        </p>
      )}
      {spentLines.length === 0 ? (
        <EmptyState>{MARKETING_LEDGER_LABELS.empty}</EmptyState>
      ) : (
        <ul className="flex flex-col gap-2">
          {spentLines.map((line) => (
            <li
              key={line.campaign_id}
              className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 rounded-sm border border-line bg-linen px-4 py-3"
            >
              <span className="flex min-w-0 flex-col gap-1">
                <span className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium text-ink">{line.name}</span>
                  <Badge toneClass={originToneClass(line.origin)}>
                    {MARKETING_ORIGIN_LABELS[line.origin]}
                  </Badge>
                  <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
                    {line.status}
                  </span>
                </span>
                <DecisionText line={line} />
              </span>
              <span className="font-display text-lg font-medium text-ink">
                {formatUsd(line.spend_since_activation)}
              </span>
            </li>
          ))}
        </ul>
      )}
      {data.lines.length > spentLines.length && (
        <p className="mt-3 text-[11px] text-moss">
          {data.lines.length - spentLines.length}{" "}
          {data.lines.length - spentLines.length === 1 ? "campaign" : "campaigns"} spent nothing
          since the goal started and are not charged to this budget.
        </p>
      )}
    </Panel>
  );
}
