import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";

import ShopifyLiveActivity from "./ShopifyLiveActivity";

afterEach(cleanup);

const activity = {
  enabled: true,
  shop_domain: "margvia-dev.myshopify.com",
  count: 1,
  items: [
    {
      event_id: "evt_shop_order-91",
      event_type: "order.created",
      occurred_at: "2026-08-30T15:00:00+00:00",
      entity_ids: ["ord_shop_91", "RS-SHAMPOO-SOLID"],
      topic: "orders/paid",
      provenance: "SHOPIFY_REAL" as const,
      payload: {
        order_id: "ord_shop_91",
        net_revenue: 33,
        items: [{ sku: "RS-SHAMPOO-SOLID", quantity: 2 }],
      },
      detector_evaluations: [
        {
          detector_name: "inventory_plan_at_risk",
          decision: "TRIGGERED",
          reason_code: "THRESHOLD_EXCEEDED",
          observed_value: 0.82,
          threshold_value: 0.65,
          estimated_impact: 140,
        },
        {
          detector_name: "margin_floor_at_risk",
          decision: "NO_MATERIAL_CHANGE",
          reason_code: "BELOW_THRESHOLD",
          observed_value: 0.82,
          threshold_value: 0.65,
          estimated_impact: 140,
        },
      ],
    },
  ],
};

test("shows a real Shopify event and every deterministic evaluation", () => {
  render(<ShopifyLiveActivity activity={activity} />);

  expect(screen.getByRole("heading", { name: "Live Shopify activity" })).toBeDefined();
  expect(screen.getByText("Live from Shopify")).toBeDefined();
  expect(screen.getByText("RS-SHAMPOO-SOLID × 2")).toBeDefined();
  expect(screen.getByText("Inventory plan at risk")).toBeDefined();
  expect(screen.getByText("Triggered")).toBeDefined();
  expect(screen.getByText("No material change")).toBeDefined();
});

test("renders nothing when Shopify is not connected", () => {
  const { container } = render(
    <ShopifyLiveActivity
      activity={{ enabled: false, shop_domain: null, count: 0, items: [] }}
    />,
  );

  expect(container.innerHTML).toBe("");
});
