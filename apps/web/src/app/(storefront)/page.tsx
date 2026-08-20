import type { Metadata } from "next";

import StorefrontHome from "@/components/storefront/StorefrontHome";

export const metadata: Metadata = {
  title: "Margvia — Personal care, kept in balance",
  description:
    "Live demo storefront: prices, discounts, bundles, featured products and layout are merchandised in real time by the Margvia agent.",
};

export default function StorefrontPage() {
  return <StorefrontHome />;
}
