"use client";

/**
 * Shared top navigation: Storefront / Console / Scenario Lab (build plan
 * Task 4.2). Console and Lab routes are delivered by Tasks 4.3 / 4.4.
 */

import Link from "next/link";
import { usePathname } from "next/navigation";

import MargviaMark from "@/components/brand/MargviaMark";

const LINKS = [
  { href: "/", label: "Storefront" },
  { href: "/console", label: "Console" },
  { href: "/lab", label: "Scenario Lab" },
] as const;

function isActive(pathname: string, href: string): boolean {
  if (href === "/") {
    return pathname === "/" || pathname.startsWith("/product");
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

export default function SiteNav() {
  const pathname = usePathname() ?? "/";

  return (
    <header className="sticky top-0 z-50 border-b border-line bg-paper/95 backdrop-blur-sm">
      {/* The mark has no baseline, so the row centres instead. The wordmark and
          its kicker keep their own baseline relationship in the inner span. */}
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-6 px-5 py-4 sm:px-8">
        <Link href="/" className="group flex items-center gap-2.5">
          <MargviaMark size={24} className="shrink-0" />
          <span className="flex items-baseline gap-2">
            <span className="font-display text-xl font-medium tracking-tight text-ink">
              Margvia
            </span>
            <span className="hidden font-mono text-[10px] uppercase tracking-[0.22em] text-moss sm:inline">
              autonomous commerce
            </span>
          </span>
        </Link>
        <nav aria-label="Primary" className="flex items-baseline gap-5 sm:gap-8">
          {LINKS.map((link) => {
            const active = isActive(pathname, link.href);
            return (
              <Link
                key={link.href}
                href={link.href}
                aria-current={active ? "page" : undefined}
                className={`whitespace-nowrap text-sm transition-colors ${
                  active
                    ? "font-medium text-ink underline decoration-brass decoration-2 underline-offset-8"
                    : "text-moss hover:text-ink"
                }`}
              >
                {link.label}
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
