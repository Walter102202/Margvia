/**
 * Live price display: strikes the list price when a discount is active and
 * flashes brass (`.value-tick`) whenever the effective price changes, so agent
 * pricing actions are visible the moment they land (PRD 22.5).
 */

import type { Product } from "@/lib/types";
import { effectivePrice, formatUsd, hasDiscount } from "@/lib/storefront";

interface PriceTagProps {
  product: Product;
  className?: string;
}

export default function PriceTag({ product, className = "" }: PriceTagProps) {
  const current = effectivePrice(product);
  const discounted = hasDiscount(product);

  return (
    <span className={`inline-flex items-baseline gap-2 ${className}`}>
      {discounted && (
        <s className="text-sm text-moss/70">{formatUsd(product.price)}</s>
      )}
      <span
        key={`${product.price}-${product.discount_pct}`}
        className={`value-tick font-medium ${discounted ? "text-brass" : "text-ink"}`}
      >
        {formatUsd(current)}
      </span>
    </span>
  );
}
