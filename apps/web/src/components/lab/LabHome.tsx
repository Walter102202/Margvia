"use client";

import Link from "next/link";
import { useCallback } from "react";

import { useCurrentGoal, useDashboard, useScenarios, useShopifyActivity } from "@/lib/api";
import { businessErrorMessage } from "@/lib/lab";

import ScenarioCard from "./ScenarioCard";
import ShopifyConnectionPreview from "./ShopifyConnectionPreview";
import ShopifyLiveActivity from "./ShopifyLiveActivity";
import { Chip, ErrorNote } from "./ui";

export default function LabHome() {
  const scenarios = useScenarios();
  const { data: goal, mutate: mutateGoal } = useCurrentGoal();
  // Which run the SERVER has going. There is only ever one, and the business
  // clock is derived from it — its virtual "now" is that run's start plus real
  // elapsed time times its speed — so the clock necessarily carries its
  // identity. Read once here rather than per card: the cards ask the same
  // single question, and only the matching one ends up fetching a run.
  const { data: dashboard } = useDashboard();
  const { data: shopifyActivity, error: shopifyActivityError } = useShopifyActivity();
  const commerceAuthority = shopifyActivityError
    ? "unavailable"
    : !shopifyActivity
      ? "checking"
      : shopifyActivity.enabled
        ? "shopify"
        : "simulated";
  const clock = dashboard?.business_clock;
  const refreshGoal = useCallback(async () => {
    await mutateGoal();
  }, [mutateGoal]);

  return (
    <div className="mx-auto w-full max-w-6xl px-5 py-8 sm:px-8">
      <header>
        <p className="font-mono text-[10px] uppercase tracking-[0.2em] text-moss">
          Explore how Margvia operates
        </p>
        <h1 className="mt-1 font-display text-3xl font-medium text-ink">Scenario Lab</h1>
        <p className="mt-2 max-w-3xl text-sm leading-relaxed text-ink/80">
          Choose a business situation, prepare it in one click, then watch what happened,
          why it matters, what Margvia decided, what changed and whether it worked.
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-2 rounded-sm border border-line bg-linen px-3 py-2.5">
          {goal ? (
            <>
              <Chip tone={goal.status === "active" ? "moss" : "amber"}>
                {goal.status === "active" ? "Goal active" : "Goal paused"}
              </Chip>
              <span className="text-sm text-ink">{goal.source_text}</span>
              <Link
                href="/console/goal"
                className="ml-auto font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline underline-offset-4 hover:text-ink"
              >
                Review goal
              </Link>
            </>
          ) : (
            <p className="text-sm text-moss">
              No goal is active. Preparing a scenario will create and activate the right goal
              automatically.
            </p>
          )}
        </div>
      </header>

      {shopifyActivity?.enabled && <ShopifyLiveActivity activity={shopifyActivity} />}
      {shopifyActivity && !shopifyActivity.enabled && !shopifyActivityError && (
        <ShopifyConnectionPreview />
      )}

      <div className="mt-6 flex flex-col gap-4">
        {scenarios.error && <ErrorNote message={businessErrorMessage(scenarios.error)} />}
        {!scenarios.data && !scenarios.error && (
          <p className="text-sm text-moss">Loading business situations…</p>
        )}
        {scenarios.data?.scenarios.map((scenario) => (
          <ScenarioCard
            key={scenario.scenario_id}
            scenario={scenario}
            goal={goal}
            refreshGoal={refreshGoal}
            liveRunId={
              clock?.scenario_id === scenario.scenario_id ? clock.scenario_run_id : null
            }
            commerceAuthority={commerceAuthority}
          />
        ))}
        {scenarios.data && scenarios.data.count === 0 && (
          <p className="rounded-sm border border-dashed border-line px-4 py-6 text-center text-sm text-moss">
            No business situations are available yet.
          </p>
        )}
      </div>
    </div>
  );
}
