/**
 * Pure derivations over the storefront view (PRD section 22.5).
 *
 * The grid order, hero pick, discount math and bundle pricing all come from
 * the persisted documents the agent's tools mutate — nothing is invented here.
 */

import type {
  Bundle,
  Product,
  StockLevelView,
  StorefrontConfig,
} from "./types";

export const OUT_OF_STOCK: StockLevelView = {
  available: 0,
  status: "out_of_stock",
};

export function stockForProduct(
  product: Product,
  inventoryBySku: Record<string, StockLevelView>,
): StockLevelView {
  return inventoryBySku[product.sku] ?? OUT_OF_STOCK;
}

/** Active products in `storefront.product_order`; unlisted actives keep their seed order after. */
export function orderProducts(products: Product[], config: StorefrontConfig): Product[] {
  const active = products.filter((p) => p.active);
  const byId = new Map(active.map((p) => [p.product_id, p]));
  const ordered: Product[] = [];
  for (const id of config.product_order) {
    const product = byId.get(id);
    if (product) {
      ordered.push(product);
      byId.delete(id);
    }
  }
  for (const product of active) {
    if (byId.has(product.product_id)) ordered.push(product);
  }
  return ordered;
}

/** Hero product: the configured featured id, else the first promoted id, else the top of the shelf. */
export function featuredProduct(products: Product[], config: StorefrontConfig): Product | null {
  const ordered = orderProducts(products, config);
  const pick = (id: string | null | undefined) =>
    id ? (ordered.find((p) => p.product_id === id) ?? null) : null;
  return pick(config.featured_product_id) ?? pick(config.featured_ids[0]) ?? ordered[0] ?? null;
}

export function isPromoted(product: Product, config: StorefrontConfig): boolean {
  return config.featured_ids.includes(product.product_id);
}

/** Price after the product's live discount. */
export function effectivePrice(product: Product): number {
  return product.price * (1 - product.discount_pct);
}

export function hasDiscount(product: Product): boolean {
  return product.discount_pct > 0;
}

/** Whole-percent label for the discount badge, e.g. "15% off". */
export function discountLabel(product: Product): string {
  return `${Math.round(product.discount_pct * 100)}% off`;
}

/** Products composing a bundle, resolved by SKU (missing SKUs are skipped). */
export function bundleComponents(bundle: Bundle, products: Product[]): Product[] {
  const bySku = new Map(products.map((p) => [p.sku, p]));
  return bundle.product_skus
    .map((sku) => bySku.get(sku))
    .filter((p): p is Product => p !== undefined);
}

export interface BundlePricing {
  /** Sum of the components' current effective prices. */
  combined: number;
  /** combined - bundle_price; never negative for display. */
  savings: number;
}

/** Bundle pricing vs buying the pieces; null when no component is resolvable. */
export function bundlePricing(bundle: Bundle, products: Product[]): BundlePricing | null {
  const components = bundleComponents(bundle, products);
  if (components.length === 0) return null;
  const combined = components.reduce((sum, p) => sum + effectivePrice(p), 0);
  return { combined, savings: Math.max(0, combined - bundle.bundle_price) };
}

/** Bundles a product belongs to (active bundles only). */
export function bundlesWithProduct(product: Product, bundles: Bundle[]): Bundle[] {
  return bundles.filter(
    (b) => b.status === "active" && b.product_skus.includes(product.sku),
  );
}

// --------------------------------------------------------------------------
// Formatting (USD, PRD section 8)
// --------------------------------------------------------------------------

const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

const usdWhole = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

export function formatUsd(value: number): string {
  return usd.format(value);
}

/** Compact USD for thresholds and banners ("$75", not "$75.00"). */
export function formatUsdWhole(value: number): string {
  return Number.isInteger(value) ? usdWhole.format(value) : usd.format(value);
}

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleTimeString("en-US", { hour12: false });
}

// --------------------------------------------------------------------------
// Category presentation (hair / skin / body — PRD section 4)
// --------------------------------------------------------------------------

const CATEGORY_TINTS: Record<string, string> = {
  hair: "var(--tint-hair)",
  skin: "var(--tint-skin)",
  body: "var(--tint-body)",
};

export function categoryTint(category: string): string {
  return CATEGORY_TINTS[category.toLowerCase()] ?? "var(--linen)";
}

const CATEGORY_LINES: Record<string, string> = {
  hair: "The hair ritual",
  skin: "The skin ritual",
  body: "The body ritual",
};

export function categoryLine(category: string): string {
  return CATEGORY_LINES[category.toLowerCase()] ?? "The daily ritual";
}
