"use client";

/**
 * Lenis smooth scroll for the storefront route group ONLY (locked decision,
 * build plan Task 4.2). Console and Scenario Lab routes keep native scroll.
 *
 * Lenis drives from GSAP's ticker so ScrollTrigger and smooth scroll share one
 * clock: `gsap.ticker.add(t => lenis.raf(t * 1000))`,
 * `lenis.on("scroll", ScrollTrigger.update)`, `gsap.ticker.lagSmoothing(0)`.
 * Under `prefers-reduced-motion` Lenis is disabled entirely (native scroll).
 * Inner scroll containers must carry `data-lenis-prevent`.
 */

import "lenis/dist/lenis.css";
import { ReactLenis, useLenis } from "lenis/react";
import type { ReactNode } from "react";
import { useEffect } from "react";

import { gsap, ScrollTrigger, usePrefersReducedMotion } from "./motion";

/** Bridges the mounted Lenis instance onto GSAP's ticker (must live inside ReactLenis). */
function LenisGsapSync() {
  const lenis = useLenis();

  useEffect(() => {
    if (!lenis) return;
    const update = (time: number) => {
      lenis.raf(time * 1000);
    };
    lenis.on("scroll", ScrollTrigger.update);
    gsap.ticker.add(update);
    gsap.ticker.lagSmoothing(0);
    return () => {
      lenis.off("scroll", ScrollTrigger.update);
      gsap.ticker.remove(update);
      // Restore GSAP's default lag smoothing once Lenis lets go of the ticker.
      gsap.ticker.lagSmoothing(500, 33);
    };
  }, [lenis]);

  return null;
}

export default function SmoothScrollProvider({ children }: { children: ReactNode }) {
  const reducedMotion = usePrefersReducedMotion();

  if (reducedMotion) {
    return <>{children}</>;
  }

  return (
    <ReactLenis root options={{ autoRaf: false }}>
      <LenisGsapSync />
      {children}
    </ReactLenis>
  );
}
