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
  formatPct,
  formatUsd,
  marketingDecisionLabel,
} from "@/lib/console";
import type { BusinessStory, MarketingLedgerLine } from "@/lib/types";
import { Badge, EmptyState, ErrorState, LoadingState, Panel } from "./primitives";

const CHANNEL_LABELS: Record<string, string> = {
  meta_ads: "Meta Ads",
  google_ads: "Google Ads",
  email: "Email",
};

const STORE_PROMOTION_TOOLS = new Set([
  "update_product_discount",
  "create_bundle",
  "pause_bundle",
  "replace_bundle_product",
]);

function channelLabel(channel: string | null): string {
  if (!channel) return "Channel not recorded";
  return CHANNEL_LABELS[channel] ?? channel.replaceAll("_", " ");
}

function paidMediaDetail(line: MarketingLedgerLine): string {
  const detail = [channelLabel(line.channel)];
  if (line.offer_pct !== null && line.target_name) {
    detail.push(`${formatPct(line.offer_pct, 0)} off ${line.target_name}`);
  } else if (line.target_name) {
    detail.push(line.target_name);
  }
  if (line.segment_name) detail.push(line.segment_name);
  return detail.join(" · ");
}

function storePromotions(decisions: BusinessStory[]) {
  return decisions
    .flatMap((story) =>
      story.actions.map((action, index) => ({
        ...action,
        decisionId: story.decision_id,
        key: `${story.decision_id}:${index}`,
      })),
    )
    .filter(
      (action) =>
        action.status === "SUCCESS" &&
        Boolean(action.tool && STORE_PROMOTION_TOOLS.has(action.tool)),
    )
    .sort((left, right) =>
      String(right.started_at ?? "").localeCompare(String(left.started_at ?? "")),
    )
    .slice(0, 4);
}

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

export default function MarketingLedgerPanel({
  goalId,
  decisions = [],
}: {
  goalId: string | null | undefined;
  decisions?: BusinessStory[];
}) {
  const ledger = useMarketingLedger(goalId);

  if (ledger.error) return <ErrorState error={ledger.error} />;
  if (!ledger.data) return <LoadingState label="Reading the marketing ledger…" />;

  const data = ledger.data;
  const spentLines = data.lines.filter((line) => line.spend_since_activation > 0);
  const promotions = storePromotions(decisions);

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
      <div className="grid gap-5 lg:grid-cols-2">
        <section aria-labelledby="paid-advertising-heading">
          <h3
            id="paid-advertising-heading"
            className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss"
          >
            Paid advertising
          </h3>
          {spentLines.length === 0 ? (
            <div className="mt-2">
              <EmptyState>{MARKETING_LEDGER_LABELS.empty}</EmptyState>
            </div>
          ) : (
            <ul className="mt-2 flex flex-col gap-2">
              {spentLines.map((line) => (
                <li
                  key={line.campaign_id}
                  className="rounded-sm border border-line bg-linen px-4 py-3"
                >
                  <span className="flex flex-wrap items-start justify-between gap-3">
                    <span className="min-w-0">
                      <span className="block text-sm font-medium text-ink">{line.name}</span>
                      <span className="mt-1 block text-[12px] leading-snug text-moss">
                        {paidMediaDetail(line)}
                      </span>
                    </span>
                    <span className="font-display text-lg font-medium text-ink">
                      {formatUsd(line.spend_since_activation)}
                    </span>
                  </span>
                  <span className="mt-2 flex flex-wrap items-center gap-2">
                    {line.simulated && (
                      <Badge toneClass="border-brass/50 bg-brass/10 text-brass">
                        Simulated
                      </Badge>
                    )}
                    <Badge toneClass={originToneClass(line.origin)}>
                      {MARKETING_ORIGIN_LABELS[line.origin]}
                    </Badge>
                    <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
                      {line.status}
                    </span>
                  </span>
                  <span className="mt-1 block">
                    <DecisionText line={line} />
                  </span>
                </li>
              ))}
            </ul>
          )}
          {data.lines.length > spentLines.length && (
            <p className="mt-3 text-[11px] text-moss">
              {data.lines.length - spentLines.length}{" "}
              {data.lines.length - spentLines.length === 1 ? "campaign" : "campaigns"} spent
              nothing since the goal started and are not charged to this budget.
            </p>
          )}
        </section>

        <section
          aria-labelledby="store-promotions-heading"
          className="border-t border-line pt-4 lg:border-l lg:border-t-0 lg:pl-5 lg:pt-0"
        >
          <h3
            id="store-promotions-heading"
            className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss"
          >
            Store promotions
          </h3>
          {promotions.length === 0 ? (
            <p className="mt-2 text-[12px] text-moss">
              No discounts or bundles have been applied since the goal started.
            </p>
          ) : (
            <ul className="mt-2 flex flex-col divide-y divide-line border-y border-line">
              {promotions.map((promotion) => (
                <li key={promotion.key}>
                  <Link
                    href={`/console/decisions/${encodeURIComponent(promotion.decisionId)}`}
                    className="group flex items-center justify-between gap-3 py-2.5 text-[12px] leading-snug text-ink hover:text-brass"
                  >
                    <span>{promotion.what_changed}</span>
                    <span aria-hidden="true" className="text-brass">
                      →
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-[11px] leading-snug text-moss">
            Discounts and bundles affect price and margin; they do not use the marketing budget.
          </p>
        </section>
      </div>
    </Panel>
  );
}
