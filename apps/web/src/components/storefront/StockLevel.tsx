import type { StockLevelView } from "@/lib/types";

export default function StockLevel({
  stock,
  className = "",
}: {
  stock: StockLevelView;
  className?: string;
}) {
  const inStock = stock.status === "in_stock" && stock.available > 0;
  return (
    <p
      className={`font-mono text-[10px] uppercase tracking-[0.17em] ${
        inStock ? "text-moss" : "text-brass"
      } ${className}`}
      data-stock-status={inStock ? "in_stock" : "out_of_stock"}
    >
      {inStock ? `${stock.available} in stock` : "Out of stock"}
    </p>
  );
}
