import { goalRelationLabel } from "@/lib/narrative";
import type { GoalRelevance, SupportingMetric } from "@/lib/types";

export default function GoalContext({
  relevance,
  metrics,
}: {
  relevance: GoalRelevance;
  metrics: SupportingMetric[];
}) {
  return (
    <aside className="border-l-2 border-brass pl-3">
      <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-moss">
        Why this belongs here
      </p>
      <p className="mt-1 text-sm leading-relaxed text-ink">{goalRelationLabel(relevance)}</p>
      {metrics.length > 0 && (
        <dl className="mt-3 grid gap-2 sm:grid-cols-2">
          {metrics.map((metric) => (
            <div key={metric.label}>
              <dt className="font-mono text-[10px] uppercase tracking-[0.12em] text-moss">
                {metric.label}
              </dt>
              <dd className="font-display text-lg font-medium text-ink">{metric.value}</dd>
            </div>
          ))}
        </dl>
      )}
    </aside>
  );
}
