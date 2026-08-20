"use client";

/**
 * ScrollTrigger-driven reveal: children rise and fade in once, when scrolled
 * into view. Collapses to an instant render under `prefers-reduced-motion`.
 */

import type { ReactNode } from "react";
import { useRef } from "react";

import { gsap, useGSAP, usePrefersReducedMotion } from "./motion";

interface RevealProps {
  children: ReactNode;
  className?: string;
  /** Seconds added before the tween starts (for small in-section staggers). */
  delay?: number;
  /** Distance in px the block rises from. */
  distance?: number;
}

export default function Reveal({
  children,
  className,
  delay = 0,
  distance = 26,
}: RevealProps) {
  const ref = useRef<HTMLDivElement>(null);
  const reducedMotion = usePrefersReducedMotion();

  useGSAP(
    () => {
      if (reducedMotion || !ref.current) return;
      gsap.from(ref.current, {
        opacity: 0,
        y: distance,
        duration: 0.8,
        ease: "power3.out",
        delay,
        scrollTrigger: {
          trigger: ref.current,
          start: "top 88%",
          once: true,
        },
      });
    },
    { scope: ref, dependencies: [reducedMotion] },
  );

  return (
    <div ref={ref} className={className}>
      {children}
    </div>
  );
}
