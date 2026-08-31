import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";

import ShopifyConnectionPreview from "./ShopifyConnectionPreview";

afterEach(cleanup);

test("shows the secondary demo-data card without implying a live connection", () => {
  render(<ShopifyConnectionPreview />);

  expect(screen.getByText("STORE CONNECTION")).toBeDefined();
  expect(screen.getByRole("heading", { name: "Running with demo data" })).toBeDefined();
  expect(
    screen.getByText(
      "Margvia can connect to Shopify to synchronize your catalog, orders and inventory. One-click merchant setup is coming next.",
    ),
  ).toBeDefined();
  expect(screen.getByText("Coming soon")).toBeDefined();
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("opens an accessible modal with the setup preview and closes on Escape", () => {
  render(<ShopifyConnectionPreview />);

  const trigger = screen.getByRole("button", { name: "Preview Shopify connection" });
  fireEvent.click(trigger);

  const dialog = screen.getByRole("dialog", { name: "Connect your Shopify store" });
  expect(dialog.getAttribute("aria-modal")).toBe("true");
  expect(screen.getByText("Authorize Margvia")).toBeDefined();
  expect(screen.getByText("Sync products, orders and inventory")).toBeDefined();
  expect(screen.getByText("Start autonomous monitoring")).toBeDefined();
  expect(
    screen.getByText(
      "Merchant self-service OAuth is coming soon. The current integration has already been validated with a development store.",
    ),
  ).toBeDefined();

  fireEvent.keyDown(dialog, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(trigger).toBe(document.activeElement);
});

test("closes on the Close button and returns focus to the trigger", () => {
  render(<ShopifyConnectionPreview />);

  const trigger = screen.getByRole("button", { name: "Preview Shopify connection" });
  fireEvent.click(trigger);
  fireEvent.click(screen.getByRole("button", { name: "Close" }));

  expect(screen.queryByRole("dialog")).toBeNull();
  expect(trigger).toBe(document.activeElement);
});

test("traps Tab inside the modal instead of leaking focus to the page behind it", () => {
  render(<ShopifyConnectionPreview />);

  fireEvent.click(screen.getByRole("button", { name: "Preview Shopify connection" }));
  const closeButton = screen.getByRole("button", { name: "Close" });
  closeButton.focus();

  fireEvent.keyDown(closeButton, { key: "Tab" });
  expect(document.activeElement).toBe(closeButton);

  fireEvent.keyDown(closeButton, { key: "Tab", shiftKey: true });
  expect(document.activeElement).toBe(closeButton);
});

test("Escape closes even when it fires from outside the dialog's own key handler scope", () => {
  render(<ShopifyConnectionPreview />);

  fireEvent.click(screen.getByRole("button", { name: "Preview Shopify connection" }));
  const closeButton = screen.getByRole("button", { name: "Close" });
  closeButton.focus();

  fireEvent.keyDown(closeButton, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
});
