"use client";

/**
 * Featured hero (PRD 22.5): the product the agent currently puts in focus.
 * When `set_featured_product` lands, SWR delivers a new hero and the whole
 * block crossfades to it. Includes the live telemetry rail — the signature
 * proof that this shop is merchandised in real time.
 */

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import {
  gsap,
  useGSAP,
  useIsomorphicLayoutEffect,
  usePrefersReducedMotion,
} from "@/components/motion/motion";
import MargviaGraph from "@/components/brand/MargviaGraph";
import type { Product, StockLevelView } from "@/lib/types";
import {
  categoryLine,
  hasDiscount,
  discountLabel,
  stockForProduct,
} from "@/lib/storefront";
import LiveRail from "./LiveRail";
import PriceTag from "./PriceTag";
import ProductTile from "./ProductTile";
import StockLevel from "./StockLevel";

function heroSignature(product: Product): string {
  return `${product.product_id}:${product.price}:${product.discount_pct}:${product.name}`;
}

export default function FeaturedHero({
  product,
  inventoryBySku,
}: {
  product: Product;
  inventoryBySku: Record<string, StockLevelView>;
}) {
  const reducedMotion = usePrefersReducedMotion();
  const [current, setCurrent] = useState(product);
  const sectionRef = useRef<HTMLElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const swapping = useRef(false);
  const mounted = useRef(false);
  const currentStock = stockForProduct(current, inventoryBySku);

  // Reduced motion: adopt the new hero instantly (render-phase adjustment).
  if (reducedMotion && heroSignature(product) !== heroSignature(current)) {
    setCurrent(product);
  }

  // Featured swap: fade the outgoing hero down, commit, fade the incoming in.
  useEffect(() => {
    if (reducedMotion) return;
    if (heroSignature(product) === heroSignature(current)) return;
    if (swapping.current || !contentRef.current) return;
    swapping.current = true;
    gsap.to(contentRef.current, {
      opacity: 0,
      y: -14,
      duration: 0.28,
      ease: "power2.in",
      onComplete: () => {
        swapping.current = false;
        setCurrent(product);
      },
    });
  }, [product, current, reducedMotion]);

  useIsomorphicLayoutEffect(() => {
    if (reducedMotion || !contentRef.current) return;
    if (!mounted.current) {
      // First paint is handled by the load-in timeline below.
      mounted.current = true;
      return;
    }
    gsap.fromTo(
      contentRef.current,
      { opacity: 0, y: 16 },
      { opacity: 1, y: 0, duration: 0.5, ease: "power3.out" },
    );
  }, [current]);

  // Load-in: eyebrow, name, price and tile arrive as one orchestrated moment.
  useGSAP(
    () => {
      if (reducedMotion || !sectionRef.current) return;
      gsap.from(sectionRef.current.querySelectorAll("[data-hero-reveal]"), {
        opacity: 0,
        y: 28,
        duration: 0.9,
        ease: "power3.out",
        stagger: 0.09,
      });
    },
    { scope: sectionRef, dependencies: [reducedMotion] },
  );

  return (
    <section
      ref={sectionRef}
      aria-labelledby="hero-heading"
      className="relative isolate mx-auto w-full max-w-6xl px-5 sm:px-8"
    >
      {/* The mark at full detail, bleeding off the left edge behind the hero.
          Deliberately oversized and pushed far enough left that the hub — its
          densest, brightest part — falls outside the frame: what reads is the
          right arm of the graph, which never competes with the headline. Sits
          outside `contentRef` so a featured swap crossfades the product, not
          the watermark; `overflow-hidden` keeps the bleed from widening the
          page, and `isolate` contains the negative z-index. */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 -z-10 overflow-hidden"
      >
        {/* Offset and presence are tuned against this hero's measurements, not
            drawn from the spacing scale — hence inline rather than utilities. */}
        <div
          className="absolute top-1/2 hidden -translate-y-1/2 md:block"
          style={{ left: "-600px", opacity: 0.17 }}
        >
          <MargviaGraph width={900} />
        </div>
      </div>
      <div data-hero-reveal>
        <LiveRail />
      </div>
      <div ref={contentRef} className="grid gap-10 pb-16 pt-10 md:grid-cols-[1.2fr_1fr] md:gap-16">
        <div className="flex flex-col justify-center">
          <p
            data-hero-reveal
            className="font-mono text-[11px] uppercase tracking-[0.24em] text-brass"
          >
            In focus today
          </p>
          <h1
            data-hero-reveal
            id="hero-heading"
            className="mt-4 font-display text-5xl leading-[1.04] tracking-tight text-ink sm:text-6xl lg:text-7xl"
          >
            {current.name}
          </h1>
          <p data-hero-reveal className="mt-5 max-w-md text-base leading-relaxed text-moss">
            {categoryLine(current.category)}, selected for the front of the shop.
            Small-batch, quietly made, priced in balance.
          </p>
          <div data-hero-reveal className="mt-8 flex flex-wrap items-center gap-5">
            <PriceTag product={current} className="text-2xl" />
            <StockLevel stock={currentStock} />
            {hasDiscount(current) && (
              <span className="rounded-[1px] bg-brass px-2.5 py-1 font-mono text-[11px] uppercase tracking-[0.16em] text-paper">
                {discountLabel(current)}
              </span>
            )}
            <Link
              href={`/product/${current.product_id}`}
              className="border border-ink px-6 py-3 text-sm font-medium text-ink transition-colors hover:bg-ink hover:text-paper"
            >
              View product
            </Link>
          </div>
        </div>
        <div data-hero-reveal className="mx-auto w-full max-w-sm md:max-w-none">
          <ProductTile product={current} size="hero" />
        </div>
      </div>
    </section>
  );
}
