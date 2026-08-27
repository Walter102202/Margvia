"use client";

/**
 * The shelf: active products in exactly the persisted `storefront.product_order`.
 * Reorders arriving through SWR animate with GSAP FLIP (build plan Task 4.2).
 */

import { useCallback, useRef } from "react";

import { useFlipList } from "@/components/motion/useFlipList";
import type { Product, StockLevelView, StorefrontConfig } from "@/lib/types";
import { isPromoted, stockForProduct } from "@/lib/storefront";
import ProductCard from "./ProductCard";

interface ProductGridProps {
  products: Product[];
  config: StorefrontConfig;
  inventoryBySku: Record<string, StockLevelView>;
}

export default function ProductGrid({ products, config, inventoryBySku }: ProductGridProps) {
  const gridRef = useRef<HTMLDivElement>(null);

  const keyOf = useCallback((p: Product) => p.product_id, []);
  const signatureOf = useCallback(
    (p: Product) =>
      `${p.product_id}:${p.price}:${p.discount_pct}:${p.name}:${p.active}:${stockForProduct(p, inventoryBySku).available}`,
    [inventoryBySku],
  );

  const rendered = useFlipList(products, gridRef, keyOf, signatureOf);

  return (
    <section aria-labelledby="shelf-heading" className="mx-auto w-full max-w-6xl px-5 sm:px-8">
      <div className="flex items-baseline justify-between gap-4 border-t border-line pt-10">
        <h2 id="shelf-heading" className="font-display text-3xl text-ink">
          The shelf
        </h2>
        <p className="font-mono text-[11px] uppercase tracking-[0.18em] text-moss">
          {rendered.length} products · the complete collection
        </p>
      </div>
      <div
        ref={gridRef}
        className="mt-8 grid grid-cols-2 gap-x-6 gap-y-10 pb-4 sm:grid-cols-3 lg:grid-cols-4"
      >
        {rendered.map((product, index) => (
          <ProductCard
            key={product.product_id}
            product={product}
            promoted={isPromoted(product, config)}
            position={index + 1}
            stock={stockForProduct(product, inventoryBySku)}
          />
        ))}
      </div>
    </section>
  );
}
