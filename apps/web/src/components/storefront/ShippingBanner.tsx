/**
 * Free-shipping announcement bar (PRD 22.5): rendered only while the store
 * config carries a threshold; the amount flashes when the agent moves it.
 */

import { formatUsdWhole } from "@/lib/storefront";

export default function ShippingBanner({ threshold }: { threshold: number | null }) {
  if (threshold === null) return null;

  return (
    <div className="bg-ink text-paper">
      <p className="mx-auto max-w-6xl px-5 py-2.5 text-center font-mono text-[11px] uppercase tracking-[0.2em] sm:px-8">
        Free shipping on orders over{" "}
        <span key={threshold} className="value-tick font-semibold text-paper">
          {formatUsdWhole(threshold)}
        </span>{" "}
        — applied automatically at checkout
      </p>
    </div>
  );
}
