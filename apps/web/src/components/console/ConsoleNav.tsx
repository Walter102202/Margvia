"use client";

/**
 * Merchant Console sub-navigation: Overview / Goal / Incidents (PRD 22.1-22.4).
 * Native scroll only on these routes — no Lenis (build plan Task 4.3).
 */

import Link from "next/link";
import { usePathname } from "next/navigation";

const TABS = [
  { href: "/console", label: "Overview", exact: true },
  { href: "/console/goal", label: "Goal", exact: false },
  { href: "/console/incidents", label: "Incidents", exact: false },
] as const;

export default function ConsoleNav() {
  const pathname = usePathname() ?? "/console";

  return (
    <div className="mb-6 flex flex-wrap items-baseline justify-between gap-3 border-b border-line pb-3">
      <div className="flex items-baseline gap-3">
        <h1 className="font-display text-2xl font-medium tracking-tight text-ink">Console</h1>
        <span className="hidden font-mono text-[10px] uppercase tracking-[0.22em] text-moss sm:inline">
          operate · audit · verify
        </span>
      </div>
      <nav aria-label="Console sections" className="flex items-baseline gap-4 sm:gap-6">
        {TABS.map((tab) => {
          const active = tab.exact
            ? pathname === tab.href
            : pathname === tab.href || pathname.startsWith(`${tab.href}/`);
          return (
            <Link
              key={tab.href}
              href={tab.href}
              aria-current={active ? "page" : undefined}
              className={`whitespace-nowrap text-sm transition-colors ${
                active
                  ? "font-medium text-ink underline decoration-brass decoration-2 underline-offset-8"
                  : "text-moss hover:text-ink"
              }`}
            >
              {tab.label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
