import type { ReactNode } from "react";

import SmoothScrollProvider from "@/components/motion/SmoothScrollProvider";

/**
 * Storefront route group: Lenis smooth scroll applies here ONLY (locked
 * decision, build plan Task 4.2). Console and Lab keep native scrolling.
 */
export default function StorefrontLayout({ children }: { children: ReactNode }) {
  return <SmoothScrollProvider>{children}</SmoothScrollProvider>;
}
