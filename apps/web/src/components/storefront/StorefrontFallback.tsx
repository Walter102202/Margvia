/**
 * Loading / unavailable states for the storefront. SWR keeps polling every 2s,
 * so the shop assembles itself the moment the commerce API answers.
 */

import type { ApiError } from "@/lib/api";

export default function StorefrontFallback({
  error,
}: {
  error: ApiError | undefined;
}) {
  let headline = "Setting the shelf";
  let body: React.ReactNode = "Preparing the live catalog.";

  if (error && error.status === 0) {
    headline = "The shop is temporarily unavailable";
    body = "Product information is unavailable right now. The storefront will reconnect automatically.";
  } else if (error && (error.status === 404 || error.status === 405)) {
    headline = "The storefront is being prepared";
    body = "Product information is not available yet. This page will keep trying automatically.";
  } else if (error) {
    headline = "The shop needs a moment";
    body = "We could not refresh the products. This page will keep trying automatically.";
  }

  return (
    <div className="flex flex-1 items-center justify-center px-5 py-24">
      <div className="max-w-lg text-center">
        <p className="font-mono text-[11px] uppercase tracking-[0.24em] text-brass">
          <span className="live-dot mr-2 align-middle" aria-hidden="true" />
          Margvia storefront
        </p>
        <h1 className="mt-5 font-display text-4xl text-ink">{headline}</h1>
        <p className="mt-4 text-base leading-relaxed text-moss">{body}</p>
      </div>
    </div>
  );
}
