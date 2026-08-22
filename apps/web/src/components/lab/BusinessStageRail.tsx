import { BUSINESS_STAGES } from "@/lib/lab";
import type { BusinessStage } from "@/lib/lab";

/**
 * Progress rail for ONE story's causal chain. Never renders store-wide
 * progress: incidents run concurrently, so each story reports its own stage.
 */
export default function BusinessStageRail({
  current,
  headline,
}: {
  current: BusinessStage;
  headline: string;
}) {
  const currentIndex = BUSINESS_STAGES.indexOf(current);
  return (
    <nav
      aria-label={`Progress of “${headline}”`}
      className="rounded-md border border-line bg-linen p-3"
    >
      <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-moss">
        Story progress
      </p>
      <p className="mt-1 mb-2 text-sm font-medium leading-snug text-ink">{headline}</p>
      <ol className="grid gap-2 sm:grid-cols-5">
        {BUSINESS_STAGES.map((stage, index) => {
          const completed = index < currentIndex;
          const active = index === currentIndex;
          return (
            <li
              key={stage}
              aria-current={active ? "step" : undefined}
              className={`relative rounded-sm border px-3 py-2 text-sm ${
                active
                  ? "border-brass bg-paper text-ink shadow-[inset_0_-2px_0_var(--brass)]"
                  : completed
                    ? "border-moss/40 bg-moss/5 text-moss"
                    : "border-line bg-paper/50 text-moss/70"
              }`}
            >
              <span className="block font-mono text-[10px] uppercase tracking-[0.14em]">
                {completed ? "Complete" : active ? "Now" : "Next"}
              </span>
              <span className="mt-1 block font-medium">{stage}</span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
