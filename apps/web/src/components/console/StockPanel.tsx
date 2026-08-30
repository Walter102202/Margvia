/**
 * "Stock": the products projected to run out before the week ends, soonest
 * first, with the restock the merchant already asked for. Pure leaf — the
 * integrator passes `Dashboard.stockout_risk` and the product-name map. The
 * section is the `#stock` anchor the goal hero's "see Stock" link targets.
 */

import Link from "next/link";

import { Badge } from "./primitives";

export interface StockPanelProps {
  /** `Dashboard.stockout_risk.skus`. */
  atRisk: Array<{ sku: string; available: number; days_of_supply: number }>;
  /** `Dashboard.stockout_risk.tracked_count`. */
  trackedCount: number;
  productNames: Record<string, string>;
  restockRequestedSkus: ReadonlySet<string>;
}

const ROW_LIMIT = 3;
const ALERT_BADGE = "border-[#8a3b2e]/50 bg-[#8a3b2e]/10 text-[#8a3b2e]";
const MOSS_BADGE = "border-moss/50 bg-moss/10 text-moss";

function daysLabel(days: number): string {
  const rounded = Math.max(1, Math.round(days));
  return `~${rounded} ${rounded === 1 ? "day" : "days"}`;
}

export default function StockPanel({ atRisk, trackedCount, productNames, restockRequestedSkus }: StockPanelProps) {
  const sorted = [...atRisk].sort((a, b) => a.days_of_supply - b.days_of_supply);
  const atRiskCount = sorted.length;
  const visible = sorted.slice(0, ROW_LIMIT);
  const more = Math.max(0, atRiskCount - ROW_LIMIT);
  const covered = Math.max(0, trackedCount - atRiskCount);

  return (
    <section id="stock" className="flex h-full flex-col rounded-md border border-line bg-paper">
      <header className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line px-4 py-2.5">
        <h2 className="font-display text-base font-medium text-ink">Stock</h2>
        {atRiskCount > 0 ? (
          <Badge toneClass={ALERT_BADGE}>
            {atRiskCount} {atRiskCount === 1 ? "product" : "products"} at risk
          </Badge>
        ) : (
          <Badge toneClass={MOSS_BADGE}>All products covered</Badge>
        )}
      </header>
      <div className="flex flex-1 flex-col px-4 py-3">
        {visible.length === 0 ? (
          <p className="text-sm text-moss">Every product covers the week.</p>
        ) : (
          <ul className="flex flex-col gap-2.5">
            {visible.map((row) => (
              <li key={row.sku} data-testid="stock-row" className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-[13px] text-ink">{productNames[row.sku] ?? row.sku}</p>
                  {restockRequestedSkus.has(row.sku) && (
                    <p className="text-[11px] text-moss">restock requested</p>
                  )}
                </div>
                <span className="whitespace-nowrap font-mono text-[12px] tabular-nums text-[#8a3b2e]">
                  {row.available} left · {daysLabel(row.days_of_supply)}
                </span>
              </li>
            ))}
          </ul>
        )}
        <div className="mt-auto flex items-center justify-between gap-3 border-t border-line pt-2">
          <span className="text-[12px] text-moss">
            {more > 0 ? `${more} more at risk · ${covered} cover the week` : `${covered} cover the week`}
          </span>
          <Link
            href="/"
            className="whitespace-nowrap font-mono text-[10px] uppercase tracking-[0.16em] text-brass underline underline-offset-4 hover:text-ink"
          >
            All {trackedCount} products
          </Link>
        </div>
      </div>
    </section>
  );
}
