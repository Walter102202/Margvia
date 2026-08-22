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

function ActivityList({ items }: { items: BusinessActivityItem[] }) {
  return (
    <ol className="divide-y divide-line/70">
      {items.map((item) => (
        <li key={item.activityId} className="flex gap-3 py-3 first:pt-0 last:pb-0">
          <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-brass" aria-hidden="true" />
          <p className="text-sm leading-relaxed text-ink">{item.text}</p>
        </li>
      ))}
    </ol>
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
    const day = activityDay(item.occurredAt, virtualStart);
    byDay.set(day, [...(byDay.get(day) ?? []), item]);
  }
  const storiesByDay = new Map<number, BusinessStory[]>();
  for (const story of stories) {
    const day = activityDay(story.opened_at, virtualStart);
    storiesByDay.set(day, [...(storiesByDay.get(day) ?? []), story]);
  }
  return (
    <div className="flex flex-col gap-5">
      {Array.from({ length: totalDays }, (_, index) => index + 1).map((day) => (
        <section key={day}>
          <h3 className="mb-2 font-display text-base font-medium text-ink">Day {day}</h3>
          {(storiesByDay.get(day) ?? []).map((story) => (
            <Link
              key={story.decision_id}
              href={`/console/decisions/${encodeURIComponent(story.decision_id)}`}
              className="mb-2 block rounded-sm border border-brass/40 bg-brass/5 p-3 hover:bg-brass/10"
            >
              <DecisionStatus status={story.status} />
              <p className="mt-2 text-sm font-medium leading-relaxed text-ink">{story.headline}</p>
            </Link>
          ))}
          {(byDay.get(day) ?? []).length > 0 ? (
            <ActivityList items={byDay.get(day) ?? []} />
          ) : (storiesByDay.get(day) ?? []).length === 0 ? (
            <p className="border-l-2 border-line pl-3 text-[12px] text-moss">
              No material business change was recorded this day.
            </p>
          ) : null}
        </section>
      ))}
    </div>
  );
}
