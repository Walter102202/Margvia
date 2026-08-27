"use client";

/**
 * The storefront page (PRD 22.5): every section renders the persisted state
 * the agent's tools mutate — product order, featured hero, discounts, bundles,
 * shipping threshold and checkout message — polled live via SWR.
 */

import { useStorefront } from "@/lib/api";
import { featuredProduct, orderProducts } from "@/lib/storefront";
import Reveal from "@/components/motion/Reveal";
import BundleShelf from "./BundleShelf";
import CheckoutStrip from "./CheckoutStrip";
import FeaturedHero from "./FeaturedHero";
import ProductGrid from "./ProductGrid";
import ShippingBanner from "./ShippingBanner";
import StorefrontFallback from "./StorefrontFallback";

export default function StorefrontHome() {
  const { data, error } = useStorefront();

  if (!data) {
    return <StorefrontFallback error={error} />;
  }

  const config = data.storefront;
  const products = orderProducts(data.products, config);
  const hero = featuredProduct(data.products, config);
  const activeBundles = data.bundles.filter((b) => b.status === "active");

  return (
    <div className="flex flex-1 flex-col">
      <ShippingBanner threshold={config.free_shipping_threshold} />
      {hero && (
        <FeaturedHero product={hero} inventoryBySku={data.inventory_by_sku} />
      )}
      <ProductGrid
        products={products}
        config={config}
        inventoryBySku={data.inventory_by_sku}
      />
      <Reveal className="mt-16">
        <BundleShelf bundles={activeBundles} products={data.products} />
      </Reveal>
      <Reveal>
        <CheckoutStrip
          message={config.checkout_message}
          threshold={config.free_shipping_threshold}
        />
      </Reveal>
      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-6xl flex-wrap items-baseline justify-between gap-3 px-5 py-8 font-mono text-[10px] uppercase tracking-[0.2em] text-moss sm:px-8">
          <span>Margvia demo storefront · synthetic catalog · USD</span>
          <span>Personal care, kept in balance</span>
        </div>
      </footer>
    </div>
  );
}
