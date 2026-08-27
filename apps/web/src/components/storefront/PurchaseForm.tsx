"use client";

import { useState } from "react";

import { ApiError, api } from "@/lib/api";
import { effectivePrice, formatUsd } from "@/lib/storefront";
import type { Product, StockLevelView } from "@/lib/types";
import StockLevel from "./StockLevel";

type StockChanged = () => unknown | Promise<unknown>;

interface PurchaseFormProps {
  product: Product;
  stock: StockLevelView;
  enabled: boolean;
  onStockChanged: StockChanged;
}

interface PurchaseErrorDetail {
  code?: string;
  message?: string;
  available?: number;
}

function newPurchaseId(): string {
  return globalThis.crypto.randomUUID();
}

function errorDetail(error: unknown): PurchaseErrorDetail | null {
  if (!(error instanceof ApiError) || error.detail === null || typeof error.detail !== "object") {
    return null;
  }
  return error.detail as PurchaseErrorDetail;
}

export default function PurchaseForm({
  product,
  stock,
  enabled,
  onStockChanged,
}: PurchaseFormProps) {
  const [quantity, setQuantity] = useState(1);
  const [inventoryState, setInventoryState] = useState<{
    serverAvailable: number;
    available: number;
  }>(() => ({
    serverAvailable: stock.available,
    available: stock.available,
  }));
  const [purchaseId, setPurchaseId] = useState(newPurchaseId);
  const [pending, setPending] = useState(false);
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  if (inventoryState.serverAvailable !== stock.available) {
    setInventoryState({
      serverAvailable: stock.available,
      available: stock.available,
    });
  }
  const available =
    inventoryState.serverAvailable === stock.available
      ? inventoryState.available
      : stock.available;
  const currentStock: StockLevelView = {
    available,
    status: available > 0 ? "in_stock" : "out_of_stock",
  };
  const maximum = Math.min(5, available);
  const displayedQuantity = Math.max(1, Math.min(quantity, maximum));
  const total = effectivePrice(product) * displayedQuantity;

  if (!enabled) {
    return <StockLevel stock={currentStock} className="mt-6" />;
  }

  if (available <= 0) {
    return (
      <div className="mt-7 border-y border-line py-5">
        <StockLevel stock={currentStock} />
        <p className="mt-2 text-sm text-moss">This item cannot be purchased right now.</p>
      </div>
    );
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    setPending(true);
    setConfirmation(null);
    setFailure(null);
    try {
      const result = await api.purchaseProduct({
        purchase_id: purchaseId,
        product_id: product.product_id,
        quantity: displayedQuantity,
      });
      setInventoryState({
        serverAvailable: stock.available,
        available: result.available_after,
      });
      setConfirmation(
        `Order confirmed · ${result.available_after} left in stock`,
      );
      setQuantity(1);
      setPurchaseId(newPurchaseId());
      await onStockChanged();
    } catch (error) {
      const detail = errorDetail(error);
      if (
        error instanceof ApiError &&
        error.status === 409 &&
        detail?.code === "INSUFFICIENT_STOCK" &&
        typeof detail.available === "number"
      ) {
        setInventoryState({
          serverAvailable: stock.available,
          available: detail.available,
        });
        setQuantity((current) => Math.max(1, Math.min(current, detail.available ?? 0, 5)));
        setFailure(detail.message ?? `Only ${detail.available} units are available.`);
        await onStockChanged();
      } else {
        setFailure(
          detail?.message ?? "The purchase could not be completed. Check the shop and try again.",
        );
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={submit} className="mt-7 border-y border-line py-6">
      <div className="flex items-end justify-between gap-5">
        <div>
          <p className="font-mono text-[10px] uppercase tracking-[0.2em] text-brass">
            Purchase simulation
          </p>
          <StockLevel stock={currentStock} className="mt-2" />
        </div>
        <div className="text-right">
          <p className="font-mono text-[9px] uppercase tracking-[0.16em] text-moss">
            Each
          </p>
          <p className="mt-1 font-display text-lg text-ink">
            {formatUsd(effectivePrice(product))}
          </p>
        </div>
      </div>

      <div className="mt-5 grid grid-cols-[auto_1fr] items-end gap-5">
        <div>
          <label
            htmlFor={`purchase-quantity-${product.product_id}`}
            className="font-mono text-[9px] uppercase tracking-[0.16em] text-moss"
          >
            Quantity
          </label>
          <div className="mt-2 flex h-11 border border-ink">
            <button
              type="button"
              aria-label="Decrease quantity"
              disabled={pending || displayedQuantity <= 1}
              onClick={() => setQuantity(Math.max(1, displayedQuantity - 1))}
              className="w-10 text-lg text-ink transition-colors hover:bg-ink hover:text-paper disabled:cursor-not-allowed disabled:opacity-30"
            >
              −
            </button>
            <input
              id={`purchase-quantity-${product.product_id}`}
              aria-label="Quantity"
              type="number"
              min={1}
              max={maximum}
              value={displayedQuantity}
              readOnly
              className="w-12 border-x border-ink bg-transparent text-center font-mono text-sm text-ink [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
            />
            <button
              type="button"
              aria-label="Increase quantity"
              disabled={pending || displayedQuantity >= maximum}
              onClick={() => setQuantity(Math.min(maximum, displayedQuantity + 1))}
              className="w-10 text-lg text-ink transition-colors hover:bg-ink hover:text-paper disabled:cursor-not-allowed disabled:opacity-30"
            >
              +
            </button>
          </div>
        </div>
        <button
          type="submit"
          disabled={pending || available <= 0}
          className="h-11 border border-ink bg-ink px-5 font-mono text-[10px] uppercase tracking-[0.16em] text-paper transition-colors hover:bg-transparent hover:text-ink disabled:cursor-wait disabled:opacity-60"
        >
          {pending ? "Placing order…" : `Buy now · ${formatUsd(total)}`}
        </button>
      </div>

      {confirmation && (
        <p role="status" aria-live="polite" className="mt-4 text-sm text-moss">
          {confirmation}
        </p>
      )}
      {failure && (
        <p role="alert" className="mt-4 text-sm text-brass">
          {failure}
        </p>
      )}
    </form>
  );
}
