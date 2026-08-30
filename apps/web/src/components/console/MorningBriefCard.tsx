import Link from "next/link";

import type { MorningBriefSlot } from "@/lib/types";

/**
 * The morning brief in the Operating Brief slot (design extension over
 * PRD 9.3). It owns the slot only for the store's morning window; the
 * deterministic operating summary takes it back afterwards, which is why the
 * card says which business day it is speaking about.
 */
export default function MorningBriefCard({
  brief,
  goalSource,
}: {
  brief: MorningBriefSlot;
  goalSource?: string | null;
}) {
  const dayLabel =
    brief.day_index === null ? "Morning brief" : `Morning brief · Day ${brief.day_index}`;
  return (
    <section
      aria-label="Morning brief"
      className="relative overflow-hidden rounded-md border border-brass/50 bg-paper px-5 py-5 sm:px-6"
    >
      <div className="absolute inset-y-0 left-0 w-1 bg-brass" aria-hidden="true" />
      <p className="font-mono text-[10px] uppercase tracking-[0.2em] text-brass">
        {dayLabel}
      </p>
      <h2 className="mt-2 max-w-4xl font-display text-2xl font-medium leading-tight text-ink sm:text-3xl">
        {brief.headline}
      </h2>
      <div className="mt-4 flex max-w-3xl flex-col gap-2 text-sm leading-relaxed text-ink">
        {brief.paragraphs.map((paragraph, index) => (
          <p key={index}>{paragraph}</p>
        ))}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
        {goalSource ? (
          <Link
            href="/console/goal"
            className="text-moss underline decoration-line underline-offset-4 hover:text-ink"
          >
            Active goal: {goalSource}
          </Link>
        ) : (
          <Link
            href="/console/goal"
            className="text-brass underline underline-offset-4 hover:text-ink"
          >
            Set an active goal
          </Link>
        )}
      </div>
    </section>
  );
}
