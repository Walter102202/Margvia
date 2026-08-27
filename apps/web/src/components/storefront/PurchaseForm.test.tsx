import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { ApiError } from "@/lib/api";
import type { Product, StockLevelView } from "@/lib/types";

import PurchaseForm from "./PurchaseForm";

const mocks = vi.hoisted(() => ({
  purchaseProduct: vi.fn(),
  stockChanged: vi.fn(),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  Object.assign(actual.api, { purchaseProduct: mocks.purchaseProduct });
  return actual;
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

beforeEach(() => {
  mocks.purchaseProduct.mockResolvedValue({
    purchase_id: "9664b9e4-2a85-4c66-a1eb-3427146b0564",
    order_id: "ord_9e6ccf7cb616",
    event_id: "evt_9e6ccf7cb616",
    product_id: product.product_id,
    sku: product.sku,
    quantity: 5,
    unit_price: 5.4,
    total: 27,
    available_after: 2,
    deduplicated: false,
  });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("PurchaseForm", () => {
  test("buys one to five units with server-owned input and announces remaining stock", async () => {
    const user = userEvent.setup();
    render(
      <PurchaseForm
        product={product}
        stock={stock}
        enabled
        onStockChanged={mocks.stockChanged}
      />,
    );

    expect(screen.getByText("7 in stock")).toBeDefined();
    expect(screen.getByText("$5.40")).toBeDefined();
    for (let step = 1; step < 5; step += 1) {
      await user.click(screen.getByRole("button", { name: "Increase quantity" }));
    }
    expect(screen.getByRole("spinbutton", { name: "Quantity" })).toHaveProperty("value", "5");
    expect(screen.getByRole("button", { name: "Increase quantity" })).toHaveProperty(
      "disabled",
      true,
    );
    expect(screen.getByRole("button", { name: "Buy now · $27.00" })).toBeDefined();

    await user.click(screen.getByRole("button", { name: /Buy now/ }));

    await waitFor(() => expect(mocks.purchaseProduct).toHaveBeenCalledTimes(1));
    const request = mocks.purchaseProduct.mock.calls[0][0];
    expect(request).toEqual({
      purchase_id: expect.stringMatching(
        /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
      ),
      product_id: "p_soap",
      quantity: 5,
    });
    expect(Object.keys(request).sort()).toEqual(["product_id", "purchase_id", "quantity"]);
    expect((await screen.findByRole("status")).textContent).toContain(
      "Order confirmed · 2 left in stock",
    );
    expect(mocks.stockChanged).toHaveBeenCalledTimes(1);
  });

  test("clamps a stock conflict and reuses the purchase id for the retry", async () => {
    const user = userEvent.setup();
    mocks.purchaseProduct
      .mockRejectedValueOnce(
        new ApiError(
          409,
          {
            code: "INSUFFICIENT_STOCK",
            message: "Only 2 units are available.",
            available: 2,
          },
          "/v1/storefront/purchases",
        ),
      )
      .mockResolvedValueOnce({
        purchase_id: "9664b9e4-2a85-4c66-a1eb-3427146b0564",
        order_id: "ord_9e6ccf7cb616",
        event_id: "evt_9e6ccf7cb616",
        product_id: product.product_id,
        sku: product.sku,
        quantity: 2,
        unit_price: 5.4,
        total: 10.8,
        available_after: 0,
        deduplicated: false,
      });
    render(
      <PurchaseForm
        product={product}
        stock={stock}
        enabled
        onStockChanged={mocks.stockChanged}
      />,
    );
    for (let step = 1; step < 5; step += 1) {
      await user.click(screen.getByRole("button", { name: "Increase quantity" }));
    }

    await user.click(screen.getByRole("button", { name: /Buy now/ }));

    expect((await screen.findByRole("alert")).textContent).toContain(
      "Only 2 units are available",
    );
    expect(screen.getByRole("spinbutton", { name: "Quantity" })).toHaveProperty("value", "2");
    await user.click(screen.getByRole("button", { name: /Buy now/ }));
    await waitFor(() => expect(mocks.purchaseProduct).toHaveBeenCalledTimes(2));
    expect(mocks.purchaseProduct.mock.calls[1][0].purchase_id).toBe(
      mocks.purchaseProduct.mock.calls[0][0].purchase_id,
    );
    expect(mocks.stockChanged).toHaveBeenCalledTimes(2);
  });

  test("adopts server stock changes while business time is frozen", async () => {
    const user = userEvent.setup();
    const { rerender } = render(
      <PurchaseForm
        product={product}
        stock={stock}
        enabled
        onStockChanged={mocks.stockChanged}
      />,
    );
    await user.click(screen.getByRole("button", { name: /Buy now/ }));
    expect(await screen.findByText("2 in stock")).toBeDefined();

    rerender(
      <PurchaseForm
        product={product}
        stock={{ available: 1, status: "in_stock" }}
        enabled
        onStockChanged={mocks.stockChanged}
      />,
    );
    expect(screen.getByText("1 in stock")).toBeDefined();

    rerender(
      <PurchaseForm
        product={product}
        stock={stock}
        enabled
        onStockChanged={mocks.stockChanged}
      />,
    );
    expect(screen.getByText("7 in stock")).toBeDefined();
  });

  test("renders no purchase control when the server capability is disabled", () => {
    render(
      <PurchaseForm
        product={product}
        stock={stock}
        enabled={false}
        onStockChanged={mocks.stockChanged}
      />,
    );

    expect(screen.getByText("7 in stock")).toBeDefined();
    expect(screen.queryByRole("button", { name: /Buy now/ })).toBeNull();
  });
});
