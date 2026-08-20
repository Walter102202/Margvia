"use client";

/**
 * Dashboard counter tick (build plan Task 4.3 motion note): when a live value
 * changes between SWR polls, the number tweens from the previous value to the
 * new one with a brief brass flash. Collapses to an instant swap under
 * `prefers-reduced-motion`.
 */

import { useRef } from "react";

import {
  gsap,
  useIsomorphicLayoutEffect,
  usePrefersReducedMotion,
} from "@/components/motion/motion";

interface TickerValueProps {
  /** Current numeric value; null renders an em dash without animating. */
  value: number | null;
  format: (value: number) => string;
  className?: string;
}

export default function TickerValue({ value, format, className }: TickerValueProps) {
  const ref = useRef<HTMLSpanElement>(null);
  const shown = useRef<number | null>(null);
  const reducedMotion = usePrefersReducedMotion();

  useIsomorphicLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const from = shown.current;
    shown.current = value;
    if (value === null || from === null || from === value || reducedMotion) return;

    const proxy = { v: from };
    gsap.to(proxy, {
      v: value,
      duration: 0.7,
      ease: "power2.out",
      onUpdate: () => {
        el.textContent = format(proxy.v);
      },
      onComplete: () => {
        el.textContent = format(value);
      },
    });
    // Restart the brass flash defined in globals.css.
    el.classList.remove("value-tick");
    void el.offsetWidth;
    el.classList.add("value-tick");
    // The tween is left to finish (0.7s) — SWR polls every 2s, so tweens never overlap.
  }, [value, reducedMotion]);

  return (
    <span ref={ref} className={className}>
      {value === null ? "—" : format(value)}
    </span>
  );
}
