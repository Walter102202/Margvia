"use client";

/**
 * GSAP FLIP-animated live list (build plan Task 4.2).
 *
 * After every commit a layout effect snapshots the `[data-flip-id]` children
 * (Flip records document-relative positions, so scrolling between commits
 * cannot skew it). When a commit changes the item order, the previous commit's
 * snapshot is the FLIP "first" state and the fresh DOM is the "last" — the
 * shelf visibly re-sorts itself when the agent reorders it. Items must render
 * stable `data-flip-id` attributes and stable React keys so DOM nodes are
 * moved, not recreated. Under `prefers-reduced-motion` changes apply instantly.
 */

import type { RefObject } from "react";
import { useRef } from "react";

import {
  Flip,
  gsap,
  ScrollTrigger,
  useIsomorphicLayoutEffect,
  usePrefersReducedMotion,
} from "./motion";

type FlipState = ReturnType<typeof Flip.getState>;

interface LayoutMemo {
  order: string;
  signature: string;
  flip: FlipState;
}

export function useFlipList<T>(
  items: T[],
  containerRef: RefObject<HTMLElement | null>,
  keyOf: (item: T) => string,
  signatureOf: (item: T) => string,
): T[] {
  const reducedMotion = usePrefersReducedMotion();
  const memo = useRef<LayoutMemo | null>(null);

  // No dependency array on purpose: the snapshot must track every commit.
  useIsomorphicLayoutEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const targets = container.querySelectorAll("[data-flip-id]");
    const order = items.map(keyOf).join("|");
    const signature = items.map(signatureOf).join("|");
    const previous = memo.current;
    // Capture the clean incoming layout BEFORE any Flip transforms are applied;
    // it becomes the "first" state of the next reorder animation.
    memo.current = { order, signature, flip: Flip.getState(targets) };
    if (!previous || previous.signature === signature) return;

    if (!reducedMotion && previous.order !== order) {
      Flip.from(previous.flip, {
        targets,
        duration: 0.75,
        ease: "power3.inOut",
        stagger: 0.02,
        onEnter: (elements) =>
          gsap.fromTo(
            elements,
            { opacity: 0, scale: 0.96 },
            { opacity: 1, scale: 1, duration: 0.5, ease: "power2.out" },
          ),
      });
    }
    // Data-driven layout heights changed; ScrollTrigger positions must follow.
    ScrollTrigger.refresh();
  });

  return items;
}
