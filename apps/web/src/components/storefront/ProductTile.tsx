/**
 * CSS-only product "packaging": the synthetic catalog ships no imagery, so
 * each product renders as an apothecary-label tile — category-tinted panel,
 * oversized serif initial, SKU set in mono like a batch stamp.
 */

import type { Product } from "@/lib/types";
import { categoryTint } from "@/lib/storefront";

interface ProductTileProps {
  product: Product;
  /** Hero tiles get a larger label treatment. */
  size?: "card" | "hero";
  className?: string;
}

export default function ProductTile({ product, size = "card", className = "" }: ProductTileProps) {
  const initial = product.name.charAt(0).toUpperCase();
  const hero = size === "hero";

  return (
    <div
      aria-hidden="true"
      className={`relative overflow-hidden rounded-sm ${hero ? "aspect-4/5" : "aspect-4/5"} ${className}`}
      style={{ background: categoryTint(product.category) }}
    >
      {/* Soft light across the panel, like glass catching a window. */}
      <div
        className="absolute inset-0"
        style={{
          background:
            "radial-gradient(120% 90% at 20% 0%, rgba(255,255,255,0.55) 0%, rgba(255,255,255,0) 55%)",
        }}
      />
      {/* Oversized serif initial — the packaging monogram. */}
      <span
        className={`absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-[56%] font-display font-light text-ink/[0.14] ${
          hero ? "text-[11rem] sm:text-[15rem]" : "text-[7.5rem]"
        } leading-none select-none`}
      >
        {initial}
      </span>
      {/* Batch stamp. */}
      <div className="absolute inset-x-0 bottom-0 flex items-center justify-between px-4 py-3">
        <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-ink/60">
          {product.sku}
        </span>
        <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-ink/60">
          {product.category}
        </span>
      </div>
      {/* Inner hairline, like a label edge. */}
      <div className="pointer-events-none absolute inset-3 rounded-[1px] border border-ink/10" />
    </div>
  );
}
