import type { ReactNode } from "react";

import ConsoleNav from "@/components/console/ConsoleNav";

/**
 * Merchant Console shell (PRD section 22). Native scroll only — Lenis smooth
 * scrolling is deliberately NOT mounted on Console routes (build plan Task
 * 4.3): this is a data-dense operational surface.
 */
export default function ConsoleLayout({ children }: { children: ReactNode }) {
  return (
    <div className="mx-auto w-full max-w-6xl flex-1 px-5 pb-16 pt-6 sm:px-8">
      <ConsoleNav />
      {children}
    </div>
  );
}
