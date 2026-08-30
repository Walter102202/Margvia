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
| 2 | Owner told when a product sells out + restock "your call" card (feat/stock-exhausted-notice) | `STOCK_EXHAUSTED` notice fired by code from the exhausting `order.created`; only sent when an open incident already exists for the SKU (no store-level notification store); only storefront purchases carry `inventory_available_after` | Every line of the notice is a persisted field (order id, incident `opened_at`/status, restock action parameters/lot); no new collection, no new metric | `signal_worker/ingest.py`, `agent_runtime/notices.py`, `agent_runtime/app.py`, `narrative_service.py`, `narrative/RestockFollowUp.tsx` | Store-level notifications collection so a stockout with no incident (zero-velocity SKU) and scenario-driven orders are notified too | After submission, with the notification read-model |
| 3 | Overview says why each active situation matters (feat/overview-business-impact) | `business_impact` from `/v1/decisions` rendered under each headline in the two situation lists | Same persisted sentence the decision page shows as "Why it matters"; nothing computed in the browser | `console/ConsoleDashboard.tsx` | none — no debt taken | n/a |
