"use client";

/**
 * Product page: live price, discount and bundle membership for one SKU,
 * polled from the same storefront view as the shelf (PRD 22.5).
 */

import Link from "next/link";

import Reveal from "@/components/motion/Reveal";
import { useStorefront } from "@/lib/api";
import type { Product } from "@/lib/types";
import {
  bundlePricing,
  bundlesWithProduct,
  categoryLine,
  discountLabel,
  formatUsd,
  formatUsdWhole,
  hasDiscount,
  isPromoted,
  stockForProduct,
} from "@/lib/storefront";
import PriceTag from "./PriceTag";
import ProductTile from "./ProductTile";
import PurchaseForm from "./PurchaseForm";
import StorefrontFallback from "./StorefrontFallback";

function NotOnShelf() {
  return (
    <div className="flex flex-1 items-center justify-center px-5 py-24">
      <div className="max-w-lg text-center">
        <p className="font-mono text-[11px] uppercase tracking-[0.24em] text-brass">
          Margvia storefront
        </p>
        <h1 className="mt-5 font-display text-4xl text-ink">Not on the shelf</h1>
        <p className="mt-4 text-base leading-relaxed text-moss">
          No product with this id is in the live catalog right now.
        </p>
        <Link
          href="/"
          className="mt-8 inline-block border border-ink px-6 py-3 text-sm font-medium text-ink transition-colors hover:bg-ink hover:text-paper"
        >
          Back to the shop
        </Link>
      </div>
    </div>
  );
}

export default function ProductDetail({ productId }: { productId: string }) {
  const { data, error, mutate } = useStorefront();

  if (!data) {
    return <StorefrontFallback error={error} />;
  }

  const product: Product | undefined = data.products.find(
    (p) => p.product_id === productId && p.active,
  );
  if (!product) {
    return <NotOnShelf />;
  }

  const config = data.storefront;
  const bundles = bundlesWithProduct(product, data.bundles);
  const featuredHere =
    config.featured_product_id === product.product_id || isPromoted(product, config);
  const stock = stockForProduct(product, data.inventory_by_sku);

  return (
    <div className="mx-auto w-full max-w-6xl flex-1 px-5 pb-20 sm:px-8">
      <nav className="border-b border-line py-4">
        <Link
          href="/"
          className="font-mono text-[11px] uppercase tracking-[0.2em] text-moss transition-colors hover:text-ink"
        >
          ← The shelf
        </Link>
      </nav>
      <div className="grid gap-10 pt-10 md:grid-cols-2 md:gap-16">
        <Reveal>
          <ProductTile product={product} size="hero" className="mx-auto w-full max-w-md" />
        </Reveal>
        <Reveal delay={0.08} className="flex flex-col justify-center">
          <p className="font-mono text-[11px] uppercase tracking-[0.24em] text-brass">
            {categoryLine(product.category)}
          </p>
          <h1 className="mt-3 font-display text-4xl leading-tight tracking-tight text-ink sm:text-5xl">
            {product.name}
          </h1>
          <div className="mt-6 flex flex-wrap items-center gap-4">
            <PriceTag product={product} className="text-2xl" />
            {hasDiscount(product) && (
              <span className="rounded-[1px] bg-brass px-2.5 py-1 font-mono text-[11px] uppercase tracking-[0.16em] text-paper">
                {discountLabel(product)}
              </span>
            )}
            {featuredHere && (
              <span className="rounded-[1px] bg-ink px-2.5 py-1 font-mono text-[11px] uppercase tracking-[0.16em] text-paper">
                Featured
              </span>
            )}
          </div>
          {config.free_shipping_threshold !== null && (
            <p className="mt-5 text-sm text-moss">
              Ships free on orders over {formatUsdWhole(config.free_shipping_threshold)}.
            </p>
          )}
          <PurchaseForm
            product={product}
            stock={stock}
            enabled={data.purchases_enabled}
            onStockChanged={() => mutate()}
          />
          <dl className="mt-8 grid grid-cols-2 gap-x-6 gap-y-4 border-t border-line pt-6 font-mono text-[11px] uppercase tracking-[0.16em]">
            <div>
              <dt className="text-moss">SKU</dt>
              <dd className="mt-1 text-ink">{product.sku}</dd>
            </div>
            <div>
              <dt className="text-moss">Category</dt>
              <dd className="mt-1 text-ink">{product.category}</dd>
            </div>
          </dl>
          {bundles.length > 0 && (
            <div className="mt-8 border-t border-line pt-6">
              <h2 className="font-mono text-[11px] uppercase tracking-[0.2em] text-moss">
                Pairs well in
              </h2>
              <ul className="mt-3 space-y-2">
                {bundles.map((bundle) => {
                  const pricing = bundlePricing(bundle, data.products);
                  return (
                    <li key={bundle.bundle_id} className="flex items-baseline justify-between gap-4">
                      <span className="font-display text-lg text-ink">{bundle.name}</span>
                      <span className="text-sm text-moss">
                        {formatUsd(bundle.bundle_price)}
                        {pricing && pricing.savings > 0.005 && (
                          <span className="ml-2 text-brass">
                            save {formatUsd(pricing.savings)}
                          </span>
                        )}
                      </span>
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
          {config.checkout_message && (
            <p className="mt-8 border-l-2 border-brass pl-4 font-display text-lg italic leading-snug text-ink/80">
              {config.checkout_message}
            </p>
          )}
        </Reveal>
      </div>
    </div>
  );
}
