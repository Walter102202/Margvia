"use client";

/**
 * GSAP slide-in for rows that newly appeared in a live feed (build plan Task
 * 4.4 motion rule: no Lenis on Lab routes, GSAP micro-animations only, gated
 * by prefers-reduced-motion).
 *
 * Rows tag themselves with `data-feed-key`. The first non-empty render is
 * treated as the baseline (no entrance animation for pre-existing history);
 * afterwards only keys never seen before animate in.
 */

import type { RefObject } from "react";
import { useRef } from "react";

import { gsap, useGSAP, usePrefersReducedMotion } from "@/components/motion/motion";

export function useFeedSlideIn<T extends HTMLElement>(
  containerRef: RefObject<T | null>,
  /** Change signature (e.g. joined row keys) that re-runs the scan. */
  signature: string,
): void {
  const seenRef = useRef<Set<string> | null>(null);
  const reduced = usePrefersReducedMotion();

  useGSAP(
    () => {
      const container = containerRef.current;
      if (!container) return;
      const rows = Array.from(container.querySelectorAll<HTMLElement>("[data-feed-key]"));
      if (rows.length === 0) return;

      if (seenRef.current === null) {
        // Baseline render: existing history should not cascade in.
        seenRef.current = new Set(rows.map((row) => row.dataset.feedKey ?? ""));
        return;
      }

      const seen = seenRef.current;
      const fresh = rows.filter((row) => !seen.has(row.dataset.feedKey ?? ""));
      for (const row of fresh) seen.add(row.dataset.feedKey ?? "");
      if (fresh.length === 0 || reduced) return;

      gsap.from(fresh, {
        autoAlpha: 0,
        x: -14,
        duration: 0.4,
        ease: "power2.out",
        stagger: 0.05,
        clearProps: "opacity,visibility,transform",
      });
    },
    { scope: containerRef, dependencies: [signature, reduced] },
  );
}
