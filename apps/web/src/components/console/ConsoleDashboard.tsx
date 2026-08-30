"use client";

import Link from "next/link";
import { useState } from "react";

import {
  useCurrentGoal,
  useDailySales,
  useDashboard,
  useDecisions,
  useDetectorRuns,
  useGoalSummary,
  useOperatingSummary,
  useStorefront,
  useTodayPulse,
} from "@/lib/api";
import { formatDateTime, isStrategicDecision } from "@/lib/console";
import { dailyReviewOutcome } from "@/lib/daily-review";
import { isStoryInFlight, storyNeedsReview } from "@/lib/narrative";
import type { NeedsYouItem } from "./NeedsYouPanel";
import BusinessClockStrip from "../BusinessClockStrip";
import DecisionStatus from "../narrative/DecisionStatus";
import { formatRestockEta } from "../narrative/RestockFollowUp";
import { EmptyState, ErrorState, LiveBadge, LoadingState, Panel } from "./primitives";
import GoalContractHero from "./GoalContractHero";
import HowMargviaGotHere from "./HowMargviaGotHere";
import MarketingLedgerPanel from "./MarketingLedgerPanel";
import NeedsYouPanel from "./NeedsYouPanel";
import StockPanel from "./StockPanel";
import TodayPanel from "./TodayPanel";
import WatchingPanel from "./WatchingPanel";
import MorningBriefCard from "./MorningBriefCard";
import OperatingSummary from "./OperatingSummary";
import SalesByCategory from "./SalesByCategory";
import TelegramSentBubble from "./TelegramSentBubble";

export default function ConsoleDashboard() {
  const dashboard = useDashboard();
  const operating = useOperatingSummary();
  const [ledgerOpen, setLedgerOpen] = useState(false);
  const decisions = useDecisions();
  // The contract's floor and cap live on the compiled goal, the counters on its
  // summary and the product names on the storefront catalog: read models the
  // Console already polls elsewhere, never a second computation.
  const currentGoal = useCurrentGoal();
  const goalSummary = useGoalSummary(dashboard.data?.goal?.goal_id);
  const storefront = useStorefront();
  // Today's pulse and the seven-day strip are the same reads the sales chart
  // and the API already serve, cut at the run's business day.
  const todayPulse = useTodayPulse();
  // Every detector evaluation is persisted, suppressed ones included: the
  // "Watching" panel shows what Margvia looked at and chose to leave alone.
  const detectorRuns = useDetectorRuns();
  const weekSales = useDailySales({ days: 7 });

  if (!dashboard.data || !operating.data) {
    const error = dashboard.error ?? operating.error;
    return error ? (
      <ErrorState error={error} />
    ) : (
      <LoadingState label="Preparing your operating brief…" />
    );
  }

  const data = dashboard.data;
  const summary = operating.data;
  const liveUpdatesInterrupted = Boolean(dashboard.error ?? operating.error);
  // "What Margvia is handling" lists live work only: closed stories are done,
  // and blocked/failed stories wait on the merchant instead of being handled —
  // those get their own explicit "Waiting on your review" presentation below.
  // Situations only: a strategic decision (goal activation, daily review) is
  // Margvia acting on the goal itself, never a situation being "handled".
  const situations = (decisions.data?.decisions ?? []).filter(
    (story) => !isStrategicDecision(story.kind),
  );
  const activeStories = situations.filter((story) => isStoryInFlight(story.status));
  const handledStories = activeStories.slice(0, 3);
  const reviewStories = situations.filter((story) => storyNeedsReview(story.status));
  const headlineByIncident = Object.fromEntries(
    situations.map((story) => [story.decision_id, story.headline]),
  );
  const allDecisions = decisions.data?.decisions ?? [];
  const productNames = Object.fromEntries(
    (storefront.data?.products ?? []).map((product) => [product.sku, product.name]),
  );
  // A SKU is "restock requested" when a decision executed request_restock for it
  // and left the owner the supplier order to place (merchant_follow_up).
  const restockRequestedSkus = new Set(
    allDecisions.flatMap((story) =>
      story.actions.flatMap((action) =>
        action.merchant_follow_up?.kind === "restock_confirmation"
          ? [action.merchant_follow_up.sku]
          : [],
      ),
    ),
  );
  const hardConstraints = currentGoal.data?.hard_constraints ?? null;
  // "Needs you": every hand-off the owner must close — a supplier order Margvia
  // requested, or a decision blocked/failed that waits on their review.
  const needsYou: NeedsYouItem[] = [
    ...allDecisions.flatMap((story) =>
      story.actions.flatMap((action) => {
        const followUp = action.merchant_follow_up;
        if (followUp?.kind !== "restock_confirmation") return [];
        const eta = formatRestockEta(followUp.eta);
        const detail = [
          followUp.lead_time_days !== null ? `${followUp.lead_time_days}-day lead time` : null,
          eta ? `expected ${eta}` : null,
        ]
          .filter(Boolean)
          .join(" · ");
        return [
          {
            decisionId: story.decision_id,
            title: `Place the supplier order: ${followUp.units} units of ${followUp.product_name}`,
            detail: detail || "Margvia is already counting these units in its forecast.",
            when: action.started_at ?? story.opened_at,
          },
        ];
      }),
    ),
    ...reviewStories.map((story) => ({
      decisionId: story.decision_id,
      title: story.headline,
      detail: story.business_impact || story.status,
      when: story.opened_at,
    })),
  ].sort((a, b) => new Date(b.when).getTime() - new Date(a.when).getTime());
  const clock = data.business_clock;
  const goalEndAt = data.goal?.horizon?.end_at;
  // The gate's evaluated_at IS the review's business-time instant: the signal
  // worker stamps it with the goal.daily_review_due event's occurred_at. The
  // API serves it queried by detector name, so it no longer disappears once the
  // gate rows fall out of the 500-row /v1/detector-runs window.
  const lastReview = data.last_daily_review;
  const goalWeekComplete = Boolean(
    clock &&
      goalEndAt &&
      (clock.mode === "completed" || clock.mode === "extended") &&
      new Date(clock.now).getTime() >= new Date(goalEndAt).getTime(),
  );

  return (
    <div className="flex flex-col gap-5 pb-4">
      <TelegramSentBubble
        notifications={data.outbound_notifications}
        headlineByIncident={headlineByIncident}
      />
      <BusinessClockStrip
        clock={clock}
        onChanged={() => {
          void dashboard.mutate();
          void operating.mutate();
          void decisions.mutate();
        }}
      />

      {liveUpdatesInterrupted && (
        <div
          role="status"
          className="rounded-md border border-brass/50 bg-brass/10 px-4 py-2 text-[11px] text-ink"
        >
          Live updates are interrupted — showing the last good view. Reconnecting…
        </div>
      )}

      {data.morning_brief && (
        <MorningBriefCard brief={data.morning_brief} goalSource={data.goal?.source_text} />
      )}

      {data.goal && hardConstraints ? (
        <GoalContractHero
          goalText={data.goal.source_text}
          dayIndex={clock?.day ?? null}
          totalDays={clock?.total_days ?? null}
          health={
            goalWeekComplete
              ? "week_complete"
              : summary.goal_health === "at_risk"
                ? "at_risk"
                : "on_track"
          }
          revenue={{
            realized: data.revenue_realized,
            forecast: data.current_forecast,
            baseline: data.baseline_forecast,
          }}
          margin={{
            current: data.gross_margin_current,
            projected: data.gross_margin_projected,
            floor: hardConstraints.minimum_gross_margin_pct,
          }}
          marketing={{
            spent: data.marketing_spend,
            cap: hardConstraints.maximum_marketing_spend,
            remaining: data.remaining_budget,
            ledgerOpen,
            onToggleLedger: () => setLedgerOpen((open) => !open),
          }}
          stockouts={{
            atRisk: data.stockout_risk.skus,
            trackedCount: data.stockout_risk.tracked_count ?? 0,
            productNames,
            restockRequestedSkus,
          }}
        />
      ) : (
        <OperatingSummary summary={summary} goalSource={data.goal?.source_text} />
      )}
      {!data.morning_brief && data.todays_brief_id && (
        <p className="-mt-3 text-[11px] text-moss">
          <Link
            href="/console/goal"
            className="text-brass underline underline-offset-4 hover:text-ink"
          >
            Read today&rsquo;s morning brief
          </Link>
        </p>
      )}

      {data.lab?.status === "running" && !data.goal && (
        <div
          role="alert"
          className="rounded-md border border-brass/50 bg-brass/10 px-4 py-3 text-sm text-ink"
        >
          The Scenario Lab is generating business activity, but Margvia cannot make changes until
          you{" "}
          <Link href="/console/goal" className="text-brass underline underline-offset-4">
            activate a goal
          </Link>
          .
        </div>
      )}

      <div id="marketing-ledger" hidden={!ledgerOpen}>
        {ledgerOpen && (
          <MarketingLedgerPanel goalId={data.goal?.goal_id} decisions={allDecisions} />
        )}
      </div>

      {data.goal && (
        <div className="grid items-stretch gap-4 md:grid-cols-3">
          <TodayPanel
            pulse={todayPulse.data ?? null}
            days={
              weekSales.data
                ? weekSales.data.days.map((day) => ({
                    date: day.date,
                    total_cents: day.total_cents,
                  }))
                : null
            }
          />
          <StockPanel
            atRisk={data.stockout_risk.skus}
            trackedCount={data.stockout_risk.tracked_count ?? 0}
            productNames={productNames}
            restockRequestedSkus={restockRequestedSkus}
          />
          <NeedsYouPanel items={needsYou} />
        </div>
      )}

      {data.goal && (
        <HowMargviaGotHere
          decisions={allDecisions}
          suppressedCount={goalSummary.data?.counts.detector_runs.suppressed ?? null}
        />
      )}

      <div className="grid items-stretch gap-4 md:grid-cols-2">
      <Panel
        className="h-full"
        title="What Margvia is handling"
        aside={
          <Link
            href="/console/decisions"
            className="font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline underline-offset-4 hover:text-ink"
          >
            View all decisions
          </Link>
        }
      >
        {handledStories.length > 0 ? (
          <div className="flex flex-col gap-2">
            {handledStories.map((story) => (
              <Link
                key={story.decision_id}
                href={`/console/decisions/${encodeURIComponent(story.decision_id)}`}
                className="group flex items-center justify-between gap-4 rounded-sm border border-line bg-linen px-4 py-3 hover:border-brass/50"
              >
                <span className="min-w-0">
                  <span className="block text-sm font-medium text-ink group-hover:text-brass">
                    {story.headline}
                  </span>
                  {story.business_impact && (
                    <span
                      data-testid="situation-impact"
                      className="mt-1 block text-[12px] leading-snug text-moss"
                    >
                      {story.business_impact}
                    </span>
                  )}
                </span>
                <span className="text-brass" aria-hidden="true">
                  →
                </span>
              </Link>
            ))}
            <p className="mt-1 text-[11px] text-moss">
              {activeStories.length === 1
                ? "This is the only active situation."
                : `${activeStories.length} active situations, ordered by business priority.`}
            </p>
          </div>
        ) : summary.active_story_count > 0 &&
          summary.primary_story_id &&
          summary.primary_headline ? (
          <Link
            href={`/console/decisions/${encodeURIComponent(summary.primary_story_id)}`}
            className="group flex items-center justify-between gap-4 rounded-sm border border-line bg-linen px-4 py-3 hover:border-brass/50"
          >
            <span>
              <span className="block text-sm font-medium text-ink group-hover:text-brass">
                {summary.primary_headline}
              </span>
              <span className="mt-1 block text-[11px] text-moss">
                {summary.active_story_count === 1
                  ? "This is the only active situation."
                  : `${summary.active_story_count} active situations, ordered by business priority.`}
              </span>
            </span>
            <span className="text-brass" aria-hidden="true">
              →
            </span>
          </Link>
        ) : reviewStories.length === 0 ? (
          <EmptyState>No business situation currently requires action.</EmptyState>
        ) : null}
        {reviewStories.length > 0 && (
          <div className={handledStories.length > 0 ? "mt-3 border-t border-line pt-3" : undefined}>
            <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-[#8a3b2e]">
              Waiting on your review
            </p>
            <div className="mt-2 flex flex-col gap-2">
              {reviewStories.slice(0, 3).map((story) => (
                <Link
                  key={story.decision_id}
                  href={`/console/decisions/${encodeURIComponent(story.decision_id)}`}
                  className="group flex items-center justify-between gap-4 rounded-sm border border-[#8a3b2e]/40 bg-[#8a3b2e]/5 px-4 py-3 hover:border-[#8a3b2e]"
                >
                  <span>
                    <DecisionStatus status={story.status} />
                    <span className="mt-1.5 block text-sm font-medium text-ink group-hover:text-[#8a3b2e]">
                      {story.headline}
                    </span>
                    {story.business_impact && (
                      <span
                        data-testid="situation-impact"
                        className="mt-1 block text-[12px] leading-snug text-moss"
                      >
                        {story.business_impact}
                      </span>
                    )}
                  </span>
                  <span className="text-[#8a3b2e]" aria-hidden="true">
                    →
                  </span>
                </Link>
              ))}
            </div>
          </div>
        )}
      </Panel>
        <WatchingPanel
          runs={detectorRuns.data?.detector_runs ?? null}
          productNames={productNames}
          now={clock?.now ?? data.as_of}
        />
      </div>

      <Panel
        title="Goal health"
        aside={
          <LiveBadge
            value={
              goalWeekComplete
                ? "Week complete"
                : summary.goal_health === "at_risk"
                  ? "Needs attention"
                  : summary.goal_health === "on_track"
                    ? "On track"
                    : "No active goal"
            }
            toneClass={
              !goalWeekComplete && summary.goal_health === "at_risk"
                ? "border-[#8a3b2e]/50 bg-[#8a3b2e]/10 text-[#8a3b2e]"
                : "border-moss/50 bg-moss/10 text-moss"
            }
          />
        }
      >
        {data.goal ? (
          <div className="grid gap-4 text-sm text-ink sm:grid-cols-3">
            <div>
              <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
                Active outcome
              </p>
              <p className="mt-1 leading-relaxed">{data.goal.source_text}</p>
            </div>
            <div>
              <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
                Availability
              </p>
              <p className="mt-1">
                {data.stockout_risk.at_risk_count === 0
                  ? "No products are projected to run out."
                  : `${data.stockout_risk.at_risk_count} products may run out.`}
              </p>
            </div>
            <div>
              <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
                Next review
              </p>
              <p className="mt-1">
                {goalWeekComplete
                  ? "The simulated week is complete."
                  : formatDateTime(data.next_daily_review)}
              </p>
              {lastReview && (
                <p className="mt-1 text-[11px] text-moss">
                  Last review {formatDateTime(lastReview.evaluated_at, "UTC")} —{" "}
                  {lastReview.decision_id ? (
                    <Link
                      href={`/console/decisions/${encodeURIComponent(lastReview.decision_id)}`}
                      className="text-brass underline underline-offset-4 hover:text-ink"
                    >
                      {dailyReviewOutcome(lastReview)}
                    </Link>
                  ) : (
                    dailyReviewOutcome(lastReview)
                  )}
                  .
                </p>
              )}
              <p className="mt-1 text-[11px] text-moss">
                Updated {formatDateTime(data.as_of, "UTC")}
              </p>
            </div>
          </div>
        ) : (
          <EmptyState>
            Describe the outcome you want on the{" "}
            <Link href="/console/goal" className="text-brass underline underline-offset-4">
              Goal page
            </Link>
            .
          </EmptyState>
        )}
      </Panel>

      <SalesByCategory />
    </div>
  );
}
