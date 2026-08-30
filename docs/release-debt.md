# Release debt — hackathon submission (2026-08-31)

Every entry is a deliberate trade made during the submission window: **what we shipped now,
and what we fix later**. One coupon per product slice; added in the same PR as the slice.
Nothing here compromises the truth shown to the merchant — if it would, it was not shipped.

Rules for an entry: it names a definitive fix and a deletion trigger; it never covers invented
metrics/states, economic rules recomputed in the browser, business state copied elsewhere,
thresholds tuned "until it works", skipped detector/policy/idempotency, silenced delivery
failures, demo-only data changes, or red tests.

| # | Slice (PR) | Shipped now | Why the truth is intact | Files | Definitive fix | Remove when |
|---|---|---|---|---|---|---|
| 1 | Business-time stamp on every decision card (feat/decision-opened-stamp) | Rail cards + story header show `incidents.opened_at` in the clock strip format | Renders the persisted `opened_at` (virtual scenario time) verbatim; no new state | `apps/web/src/lib/console.ts`, `console/DecisionsWorkspace.tsx`, `narrative/BusinessStoryView.tsx` | none — no debt taken | n/a |
