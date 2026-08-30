import Link from "next/link";

import type { OperatingSummary as OperatingSummaryData } from "@/lib/types";

const HEALTH_TONE: Record<OperatingSummaryData["goal_health"], string> = {
  no_goal: "bg-brass",
  on_track: "bg-moss",
  at_risk: "bg-[#8a3b2e]",
};

export default function OperatingSummary({
  summary,
  goalSource,
}: {
  summary: OperatingSummaryData;
  goalSource?: string | null;
}) {
  return (
    <section className="relative overflow-hidden rounded-md border border-line bg-paper px-5 py-5 sm:px-6">
      <div
        className={`absolute inset-y-0 left-0 w-1 ${HEALTH_TONE[summary.goal_health]}`}
        aria-hidden="true"
      />
      <p className="font-mono text-[10px] uppercase tracking-[0.2em] text-moss">
        Operating brief
      </p>
      <h2 className="mt-2 max-w-4xl font-display text-2xl font-medium leading-tight text-ink sm:text-3xl">
        {summary.sentence}
      </h2>
      {summary.changes_sentence && (
        <p className="mt-2 max-w-4xl text-sm leading-relaxed text-moss">
          {summary.changes_sentence}
        </p>
      )}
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
