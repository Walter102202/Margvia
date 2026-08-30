/**
 * The morning brief on the daily review that wrote it.
 *
 * The brief owns the dashboard's Operating Brief slot for one half-hour of
 * business time and is then handed back; the Goal tab keeps every one of them.
 * What was missing is the page in between: a merchant opening "Daily review ·
 * Day 3" to ask what happened that day read the pace numbers and the change
 * Margvia made, and not the sentence Margvia wrote about them.
 *
 * A brief that failed its schema is shown as failed rather than omitted — the
 * decision page is an audit surface, and "Margvia wrote nothing that morning"
 * is a fact the merchant is entitled to, not a gap to hide (PRD 15.3: the
 * brief is prose, so its failure never touched the day's decision).
 */

import type { DecisionMorningBrief as DecisionMorningBriefData } from "@/lib/types";

export default function DecisionMorningBrief({
  brief,
}: {
  brief: DecisionMorningBriefData;
}) {
  const dayLabel =
    brief.day_index === null ? "Morning brief" : `Morning brief · Day ${brief.day_index}`;
  return (
    <section
      aria-label="Morning brief"
      className="mb-6 rounded-sm border border-brass/50 bg-paper px-5 py-4"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-brass">
          {dayLabel}
        </p>
        <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-moss">
          {brief.business_date}
        </p>
      </div>
      {brief.headline ? (
        <h2 className="mt-2 font-display text-xl font-medium leading-snug text-ink">
          {brief.headline}
        </h2>
      ) : (
        <p className="mt-2 text-[13px] text-[#8a3b2e]">
          Margvia could not write this brief ({brief.status}); the day&rsquo;s decision was
          unaffected.
        </p>
      )}
      {brief.paragraphs.map((paragraph, index) => (
        <p key={index} className="mt-2 max-w-3xl text-sm leading-relaxed text-ink">
          {paragraph}
        </p>
      ))}
    </section>
  );
}
