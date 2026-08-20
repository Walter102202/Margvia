import type { Metadata } from "next";

import ProductDetail from "@/components/storefront/ProductDetail";

export const metadata: Metadata = {
  title: "Product",
};

export default async function ProductPage({ params }: PageProps<"/product/[id]">) {
  const { id } = await params;
  return <ProductDetail productId={id} />;
}
