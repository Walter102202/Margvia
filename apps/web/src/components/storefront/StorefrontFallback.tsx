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
  let body: React.ReactNode = "Loading the live catalog from the commerce API.";

  if (error && error.status === 0) {
    headline = "The shop is offline";
    body = (
      <>
        The commerce API is not reachable. Start the local stack with{" "}
        <code className="rounded-[1px] bg-linen px-1.5 py-0.5 font-mono text-[0.85em] text-ink">
          uv run python scripts/dev_all.py
        </code>{" "}
        and this page will pick it up on its own.
      </>
    );
  } else if (error && (error.status === 404 || error.status === 405)) {
    headline = "Storefront read not available";
    body = (
      <>
        The commerce API answered, but{" "}
        <code className="rounded-[1px] bg-linen px-1.5 py-0.5 font-mono text-[0.85em] text-ink">
          GET /v1/storefront
        </code>{" "}
        is not served yet. The endpoint should return the products, bundles and
        storefront config documents. Polling continues automatically.
      </>
    );
  } else if (error) {
    headline = "The shelf hit an error";
    body = `The commerce API answered with status ${error.status}. Retrying every two seconds.`;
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
