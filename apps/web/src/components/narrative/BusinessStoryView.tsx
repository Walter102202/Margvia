import Link from "next/link";
import type { ReactNode } from "react";

import { formatBusinessStamp } from "@/lib/console";
import type { BusinessStory } from "@/lib/types";

import DecisionStatus from "./DecisionStatus";
import GoalContext from "./GoalContext";
import RestockFollowUp from "./RestockFollowUp";
import TechnicalDetails from "./TechnicalDetails";

function StorySection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid gap-2 border-t border-line py-4 md:grid-cols-[8rem_1fr] md:gap-5">
      <h2 className="font-mono text-[10px] uppercase tracking-[0.18em] text-brass">{title}</h2>
      <div className="text-sm leading-relaxed text-ink">{children}</div>
    </section>
  );
}

export default function BusinessStoryView({
  story,
  showGoalContext = true,
  showTechnicalDetails = true,
  headingLevel = 1,
  interventionSlot,
}: {
  story: BusinessStory;
  showGoalContext?: boolean;
  showTechnicalDetails?: boolean;
  headingLevel?: 1 | 2;
  interventionSlot?: ReactNode;
}) {
  const decision = story.decision;
  const Heading = headingLevel === 1 ? "h1" : "h2";
  const openedAt = formatBusinessStamp(story.opened_at);
  return (
    <article aria-labelledby={`story-${story.story_id}`}>
      <header>
        <div className="flex flex-wrap items-center gap-2">
          <DecisionStatus status={story.status} />
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
            {story.category}
          </span>
          {openedAt && (
            <time
              dateTime={story.opened_at}
              className="font-mono text-[10px] uppercase tracking-[0.14em] text-ink/60"
            >
              Opened {openedAt}
            </time>
          )}
        </div>
        <Heading
          id={`story-${story.story_id}`}
          className="mt-3 max-w-3xl font-display text-3xl font-medium leading-tight text-ink"
        >
          {story.headline}
        </Heading>
        {showGoalContext && (
          <div className="mt-4 max-w-3xl">
            <GoalContext relevance={story.goal_relevance} metrics={story.supporting_metrics} />
          </div>
        )}
      </header>

      <div className="mt-6">
        <StorySection title="What happened">
          <p>{story.what_happened}</p>
        </StorySection>

        <StorySection title="Why it matters">
          <p>{story.business_impact}</p>
        </StorySection>

        <StorySection title="Decision">
          {decision.selected_action ? (
            <div className="flex flex-col gap-3">
              <p className="font-medium">{decision.selected_action}</p>
              {decision.expected_effect && <p>{decision.expected_effect}</p>}
              {decision.why_selected && (
                <div>
                  <h3 className="font-medium">Why this decision?</h3>
                  <p className="mt-1 text-moss">{decision.why_selected}</p>
                </div>
              )}
              {decision.alternatives_considered.length > 0 && (
                <div>
                  <h3 className="font-medium">Alternatives considered</h3>
                  <ul className="mt-1 flex flex-col gap-1 text-moss">
                    {decision.alternatives_considered.map((alternative, index) => (
                      <li key={`${alternative.summary}-${index}`}>
                        {alternative.summary} {alternative.reason_not_selected}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {decision.fallback && (
                <p>
                  <span className="font-medium">Fallback:</span> {decision.fallback}
                </p>
              )}
            </div>
          ) : (
            <p>Margvia is still evaluating the available options.</p>
          )}
        </StorySection>

        <StorySection title="What changed">
          {story.actions.length > 0 ? (
            <ul className="flex flex-col gap-2">
              {story.actions.map((action, index) => (
                <li key={`${action.started_at ?? "action"}-${index}`}>
                  {action.what_changed}
                  {action.storefront_url && (
                    <Link
                      href={action.storefront_url}
                      className="ml-2 text-brass underline decoration-brass/50 underline-offset-4 hover:text-ink"
                    >
                      View the change on the storefront
                    </Link>
                  )}
                  {action.merchant_follow_up && (
                    <RestockFollowUp followUp={action.merchant_follow_up} />
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <p>No business change has been made yet.</p>
          )}
        </StorySection>

        <StorySection title="Did it work?">
          <p>{story.outcome ?? story.next_check ?? "There is not enough evidence yet."}</p>
        </StorySection>
      </div>

      {interventionSlot}

      {showTechnicalDetails && story.technical_evidence && (
        <TechnicalDetails evidence={story.technical_evidence} />
      )}
    </article>
  );
}
