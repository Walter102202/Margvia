/**
 * "Needs you": the decisions waiting on the merchant — restock follow-ups and
 * stories that need review — newest first. Pure leaf: the integrator builds
 * the items from the decision list; each card deep-links into the decision.
 */

import Link from "next/link";

import { Badge, EmptyState } from "./primitives";

export interface NeedsYouItem {
  decisionId: string;
  title: string;
  detail: string;
  when: string;
}

export interface NeedsYouPanelProps {
  /** Already ordered newest first. */
  items: NeedsYouItem[];
}

const CARD_LIMIT = 2;
const BRASS_BADGE = "border-brass/50 bg-brass/10 text-brass";

function AttentionIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true" className="shrink-0">
      <circle cx="10" cy="10" r="9" fill="#8a3b2e" fillOpacity="0.14" stroke="#8a3b2e" strokeOpacity="0.55" />
      <path d="M10 5.5v5.5" stroke="#8a3b2e" strokeWidth="2" strokeLinecap="round" />
      <circle cx="10" cy="14.25" r="1.1" fill="#8a3b2e" />
    </svg>
  );
}

export default function NeedsYouPanel({ items }: NeedsYouPanelProps) {
  const visible = items.slice(0, CARD_LIMIT);
  const more = items.length - visible.length;

  return (
    <section className="flex h-full flex-col rounded-md border border-line bg-paper">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
        <h2 className="flex items-center gap-2 font-display text-base font-medium text-ink">
          <AttentionIcon />
          Needs you
        </h2>
        {items.length > 0 && <Badge toneClass={BRASS_BADGE}>{items.length}</Badge>}
      </header>
      <div className="flex flex-1 flex-col px-4 py-3">
        {visible.length === 0 ? (
          <EmptyState>Nothing waits on you.</EmptyState>
        ) : (
          <ul className="flex flex-col gap-2">
            {visible.map((item) => (
              <li key={item.decisionId}>
                <Link
                  href={`/console/decisions/${encodeURIComponent(item.decisionId)}`}
                  data-testid="needs-you-card"
                  className="flex items-start justify-between gap-4 rounded-sm border border-brass/50 bg-brass/10 px-4 py-3 transition-colors hover:border-brass"
                >
                  <span className="min-w-0">
                    <span className="block text-[14px] font-medium text-ink">{item.title}</span>
                    <span className="mt-0.5 block text-[12px] text-moss">{item.detail}</span>
                  </span>
                  <span className="shrink-0 text-brass" aria-hidden="true">
                    →
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
        {more > 0 && (
          <div className="mt-auto flex items-center justify-between gap-3 border-t border-line pt-2">
            <span className="text-[12px] text-moss">{more} more waiting on you</span>
            <Link
              href="/console/decisions"
              className="whitespace-nowrap font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline underline-offset-4 hover:text-ink"
            >
              All {items.length}
            </Link>
          </div>
        )}
      </div>
    </section>
  );
}
