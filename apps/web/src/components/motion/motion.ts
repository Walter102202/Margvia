"use client";

/**
 * Central GSAP setup shared by all motion components.
 *
 * Registers ScrollTrigger + Flip + useGSAP once, and exposes the reduced-motion
 * hook every animated component must respect (build plan Task 4.2 motion rules).
 */

import { useGSAP } from "@gsap/react";
import gsap from "gsap";
import { Flip } from "gsap/Flip";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { useEffect, useLayoutEffect, useState } from "react";

if (typeof window !== "undefined") {
  gsap.registerPlugin(ScrollTrigger, Flip, useGSAP);
}

export { Flip, gsap, ScrollTrigger, useGSAP };

/** `useLayoutEffect` in the browser, `useEffect` during SSR (no hydration warning). */
export const useIsomorphicLayoutEffect =
  typeof window !== "undefined" ? useLayoutEffect : useEffect;

const REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";

/**
 * Live `prefers-reduced-motion` flag. Initialized synchronously in the browser
 * so first-paint animations are skipped for reduced-motion users, and kept in
 * sync when the OS setting changes.
 */
export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState<boolean>(() =>
    typeof window === "undefined" ? false : window.matchMedia(REDUCED_MOTION_QUERY).matches,
  );

  useEffect(() => {
    const query = window.matchMedia(REDUCED_MOTION_QUERY);
    const apply = () => setReduced(query.matches);
    apply();
    query.addEventListener("change", apply);
    return () => query.removeEventListener("change", apply);
  }, []);

  return reduced;
}
