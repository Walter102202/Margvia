import { afterAll } from "vitest";

Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  }),
});

const { ScrollTrigger } = await import("@/components/motion/motion");

afterAll(() => {
  // Registering ScrollTrigger starts a sync interval and a RAF keepalive.
  // Stop both before Vitest removes JSDOM's browser globals; otherwise a
  // delayed callback can call requestAnimationFrame after environment teardown.
  ScrollTrigger.disable(true, true);
});
