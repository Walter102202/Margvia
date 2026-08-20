"use client";

/**
 * Paired rituals: active bundles with live pricing (PRD 22.5). Bundles the
 * agent creates or pauses appear and disappear here within one poll cycle;
 * list changes animate with the shared FLIP hook.
 */

import { useCallback, useRef } from "react";

import { useFlipList } from "@/components/motion/useFlipList";
import type { Bundle, Product } from "@/lib/types";
import {
  bundleComponents,
  bundlePricing,
  categoryTint,
  formatUsd,
} from "@/lib/storefront";

interface BundleShelfProps {
  bundles: Bundle[];
  products: Product[];
}

function BundleCard({ bundle, products }: { bundle: Bundle; products: Product[] }) {
  const components = bundleComponents(bundle, products);
  const pricing = bundlePricing(bundle, products);

  return (
    <article
      data-flip-id={bundle.bundle_id}
      className="flex min-w-0 flex-col gap-5 border border-line bg-paper p-6"
    >
      <div className="flex gap-2" aria-hidden="true">
        {components.map((product) => (
          <div
            key={product.product_id}
            className="flex h-14 w-14 items-center justify-center rounded-[1px]"
            style={{ background: categoryTint(product.category) }}
          >
            <span className="font-display text-2xl text-ink/40">
              {product.name.charAt(0).toUpperCase()}
            </span>
          </div>
        ))}
      </div>
      <div className="flex-1">
        <h3 className="font-display text-2xl leading-snug text-ink">{bundle.name}</h3>
        <p className="mt-2 text-sm leading-relaxed text-moss">
          {components.length > 0
            ? components.map((p) => p.name).join(" + ")
            : bundle.product_skus.join(" + ")}
        </p>
      </div>
      <div className="flex items-baseline justify-between gap-3 border-t border-line pt-4">
        <span className="inline-flex items-baseline gap-2">
          {pricing && pricing.savings > 0.005 && (
            <s className="text-sm text-moss/70">{formatUsd(pricing.combined)}</s>
          )}
          <span
            key={bundle.bundle_price}
            className="value-tick text-lg font-medium text-ink"
          >
            {formatUsd(bundle.bundle_price)}
          </span>
        </span>
        {pricing && pricing.savings > 0.005 && (
          <span className="rounded-[1px] bg-brass px-2 py-1 font-mono text-[10px] uppercase tracking-[0.16em] text-paper">
            Save {formatUsd(pricing.savings)}
          </span>
        )}
      </div>
    </article>
  );
}

export default function BundleShelf({ bundles, products }: BundleShelfProps) {
  const listRef = useRef<HTMLDivElement>(null);

  const keyOf = useCallback((b: Bundle) => b.bundle_id, []);
  const signatureOf = useCallback(
    (b: Bundle) => `${b.bundle_id}:${b.bundle_price}:${b.status}:${b.product_skus.join(",")}`,
    [],
  );

  const rendered = useFlipList(bundles, listRef, keyOf, signatureOf);

  if (rendered.length === 0) return null;

  return (
    <section
      aria-labelledby="bundles-heading"
      className="mx-auto w-full max-w-6xl px-5 pb-16 sm:px-8"
    >
      <div className="flex items-baseline justify-between gap-4 border-t border-line pt-10">
        <h2 id="bundles-heading" className="font-display text-3xl text-ink">
          Paired rituals
        </h2>
        <p className="font-mono text-[11px] uppercase tracking-[0.18em] text-moss">
          bundled pricing, set live
        </p>
      </div>
      <div ref={listRef} className="mt-8 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
        {rendered.map((bundle) => (
          <BundleCard key={bundle.bundle_id} bundle={bundle} products={products} />
        ))}
      </div>
    </section>
  );
}
