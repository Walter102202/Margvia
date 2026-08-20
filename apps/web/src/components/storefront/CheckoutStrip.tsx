/**
 * Checkout message strip (PRD 22.5): the agent-written checkout copy from the
 * store config, shown the way a shopper would meet it at checkout.
 */

import { formatUsdWhole } from "@/lib/storefront";

interface CheckoutStripProps {
  message: string;
  threshold: number | null;
}

export default function CheckoutStrip({ message, threshold }: CheckoutStripProps) {
  if (!message && threshold === null) return null;

  return (
    <section aria-label="At checkout" className="mx-auto w-full max-w-6xl px-5 pb-20 sm:px-8">
      <div className="border border-line bg-linen px-8 py-10 text-center sm:px-14">
        <p className="font-mono text-[11px] uppercase tracking-[0.24em] text-brass">
          At checkout
        </p>
        {message && (
          <p
            key={message}
            className="value-tick mx-auto mt-4 max-w-2xl font-display text-2xl leading-snug text-ink sm:text-3xl"
          >
            {message}
          </p>
        )}
        {threshold !== null && (
          <p className="mt-4 text-sm text-moss">
            Orders over {formatUsdWhole(threshold)} ship free.
          </p>
        )}
      </div>
    </section>
  );
}
