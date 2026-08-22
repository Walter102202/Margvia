import Link from "next/link";

import type { BusinessActivityItem } from "@/lib/lab";
import type { BusinessStory } from "@/lib/types";

import DecisionStatus from "../narrative/DecisionStatus";

function activityDay(occurredAt: string, virtualStart: string): number {
  const start = new Date(virtualStart).getTime();
  const occurred = new Date(occurredAt).getTime();
  if (!Number.isFinite(start) || !Number.isFinite(occurred)) return 1;
  return Math.max(1, Math.floor((occurred - start) / 86_400_000) + 1);
}

// Times render in UTC on purpose: the whole console treats the business day
// as UTC (see the sales chart), and virtual scenario timestamps are seeded in UTC.
function timeOfDay(occurredAt: string): string | null {
  const occurred = new Date(occurredAt);
  if (Number.isNaN(occurred.getTime())) return null;
  return new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: "UTC",
  }).format(occurred);
}

function ActivityList({ items }: { items: BusinessActivityItem[] }) {
  return (
    <ol className="divide-y divide-line/70">
      {items.map((item) => {
        const review = item.kind === "daily_review";
        return (
          <li key={item.activityId} className="flex gap-3 py-3 first:pt-0 last:pb-0">
            <span
              className={
                review
                  ? "mt-1.5 h-2 w-2 shrink-0 rounded-full border border-brass bg-brass/20"
                  : "mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-brass"
              }
              aria-hidden="true"
            />
            <span className="mt-0.5 shrink-0 font-mono text-[10px] tabular-nums text-moss">
              {timeOfDay(item.occurredAt)}
            </span>
            <p
              className={
                review
                  ? "text-sm font-medium leading-relaxed text-ink"
                  : "text-sm leading-relaxed text-ink"
              }
            >
              {item.text}
            </p>
          </li>
        );
      })}
    </ol>
  );
}

function DayStories({ stories }: { stories: BusinessStory[] }) {
  return (
    <>
      {stories.map((story) => (
        <Link
          key={story.decision_id}
          href={`/console/decisions/${encodeURIComponent(story.decision_id)}`}
          className="mb-2 block rounded-sm border border-brass/40 bg-brass/5 p-3 hover:bg-brass/10"
        >
          <span className="flex items-center gap-2">
            <DecisionStatus status={story.status} />
            <span className="font-mono text-[10px] tabular-nums text-moss">
              {timeOfDay(story.opened_at)}
            </span>
          </span>
          <p className="mt-2 text-sm font-medium leading-relaxed text-ink">{story.headline}</p>
        </Link>
      ))}
    </>
  );
}

export default function BusinessActivity({
  items,
  weekly = false,
  virtualStart,
  stories = [],
  totalDays = 7,
}: {
  items: BusinessActivityItem[];
  weekly?: boolean;
  virtualStart: string;
  stories?: BusinessStory[];
  totalDays?: number;
}) {
  if (items.length === 0 && !weekly) {
    return (
      <p className="rounded-sm border border-dashed border-line px-4 py-6 text-center text-sm text-moss">
        Business activity will appear here as the scenario runs.
      </p>
    );
  }

  if (!weekly) return <ActivityList items={items} />;

  const byDay = new Map<number, BusinessActivityItem[]>();
  for (const item of items) {
    const day = item.day ?? activityDay(item.occurredAt, virtualStart);
    byDay.set(day, [...(byDay.get(day) ?? []), item]);
  }
  const storiesByDay = new Map<number, BusinessStory[]>();
  for (const story of stories) {
    const day = activityDay(story.opened_at, virtualStart);
    storiesByDay.set(day, [...(storiesByDay.get(day) ?? []), story]);
  }
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {Array.from({ length: totalDays }, (_, index) => index + 1).map((day) => {
        const dayItems = byDay.get(day) ?? [];
        const dayStories = storiesByDay.get(day) ?? [];
        return (
          <section
            key={day}
            className="flex h-72 min-w-0 flex-col overflow-hidden rounded-md border border-line bg-paper"
          >
            <h3 className="shrink-0 border-b border-line px-4 py-2.5 font-display text-base font-medium text-ink">
              Day {day}
            </h3>
            <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
              <DayStories stories={dayStories} />
              {dayItems.length > 0 ? (
                <ActivityList items={dayItems} />
              ) : dayStories.length === 0 ? (
                <p className="border-l-2 border-line pl-3 text-[12px] text-moss">
                  No material business change was recorded this day.
                </p>
              ) : null}
            </div>
          </section>
        );
      })}
    </div>
  );
}
