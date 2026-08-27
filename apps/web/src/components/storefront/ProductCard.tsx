/**
 * One shelf position. Carries `data-flip-id` so agent-driven reorders animate
 * with GSAP FLIP, plus live discount and featured badges (PRD 22.5).
 */

import Link from "next/link";

import type { Product, StockLevelView } from "@/lib/types";
import { discountLabel, hasDiscount } from "@/lib/storefront";
import PriceTag from "./PriceTag";
import ProductTile from "./ProductTile";
import StockLevel from "./StockLevel";

interface ProductCardProps {
  product: Product;
  promoted: boolean;
  /** 1-based shelf position, straight from storefront.product_order. */
  position: number;
  stock: StockLevelView;
}

export default function ProductCard({ product, promoted, position, stock }: ProductCardProps) {
  return (
    <div data-flip-id={product.product_id} className="min-w-0">
      <Link
        href={`/product/${product.product_id}`}
        className="group flex flex-col gap-3"
        aria-label={`${product.name}, view product`}
      >
        <div className="relative">
          <ProductTile
            product={product}
            className="transition-transform duration-500 ease-out group-hover:-translate-y-1"
          />
          <div className="absolute left-3 top-3 flex flex-col items-start gap-1.5">
            {hasDiscount(product) && (
              <span className="rounded-[1px] bg-brass px-2 py-1 font-mono text-[10px] uppercase tracking-[0.16em] text-paper">
                {discountLabel(product)}
              </span>
            )}
            {promoted && (
              <span className="rounded-[1px] bg-ink px-2 py-1 font-mono text-[10px] uppercase tracking-[0.16em] text-paper">
                Featured
              </span>
            )}
          </div>
          <span className="absolute right-3 top-3 font-mono text-[10px] tracking-[0.16em] text-ink/40">
            {String(position).padStart(2, "0")}
          </span>
        </div>
        <div className="flex items-baseline justify-between gap-3">
          <h3 className="font-display text-lg leading-snug text-ink group-hover:underline group-hover:decoration-brass group-hover:underline-offset-4">
            {product.name}
          </h3>
          <PriceTag product={product} className="shrink-0" />
        </div>
        <StockLevel stock={stock} />
      </Link>
    </div>
  );
}
