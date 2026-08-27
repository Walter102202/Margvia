import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import type { Product, StockLevelView, StorefrontView } from "@/lib/types";

import FeaturedHero from "./FeaturedHero";
import ProductCard from "./ProductCard";
import ProductDetail from "./ProductDetail";

const mocks = vi.hoisted(() => ({
  mutate: vi.fn(),
  data: null as StorefrontView | null,
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    useStorefront: () => ({ data: mocks.data, error: undefined, mutate: mocks.mutate }),
  };
});

const product: Product = {
  product_id: "p_soap",
  store_id: "demo_store",
  sku: "SKU-2",
  name: "Charcoal Soap",
  category: "body",
  unit_cost: 2,
  price: 6,
  discount_pct: 0.1,
  elasticity: -1.8,
  active: true,
  schema_version: 1,
};

const stock: StockLevelView = { available: 7, status: "in_stock" };

function storefront(): StorefrontView {
  return {
    store_id: "demo_store",
    storefront: {
      featured_ids: [product.product_id],
      product_order: [product.product_id],
      featured_product_id: product.product_id,
      free_shipping_threshold: 50,
      checkout_message: "Welcome",
      checkout_message_template_id: "default",
    },
    products: [product],
    bundles: [],
    inventory_by_sku: { [product.sku]: stock },
    purchases_enabled: true,
    as_of: "2026-08-23T12:00:00+00:00",
  };
}

afterEach(() => {
  cleanup();
  mocks.data = null;
  vi.clearAllMocks();
});

test("product card shows exact available stock", () => {
  render(<ProductCard product={product} promoted position={1} stock={stock} />);
  expect(screen.getByText("7 in stock")).toBeDefined();
});

test("featured hero shows exact stock for its current product", () => {
  render(<FeaturedHero product={product} inventoryBySku={{ [product.sku]: stock }} />);
  expect(screen.getByText("7 in stock")).toBeDefined();
});

test("product detail shows exact stock and the simulated purchase control", () => {
  mocks.data = storefront();
  render(<ProductDetail productId={product.product_id} />);
  expect(screen.getByText("7 in stock")).toBeDefined();
  expect(screen.getByRole("button", { name: /Buy now/ })).toBeDefined();
});
