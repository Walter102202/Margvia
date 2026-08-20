# Devpost story — skeleton (facts-only)

> **Rule (PRD §7.10):** *Claims must match implementation. Devpost, README and video may only describe behavior that runs end-to-end.* Every `[FILL: …]` placeholder below may only be filled with something that has actually been executed and observed — on GCP where the claim implies GCP. If a sentence cannot be demonstrated in the unedited video or reproduced from the repo, it does not go in.

---

## Submission fields

- **Project name:** Margvia — The Autonomous Commerce OS
- **Track:** Taskmaster
- **Tagline (≤120 chars):** `[FILL: e.g. "An agentic commerce operator that owns your revenue goal 24/7 — and can prove every decision it made." — confirm ≤120 chars]`
- **Hosted URL:** `[FILL AFTER GCP CONNECTION: Cloud Run web URL]`
- **Repository:** `[FILL: public repo URL, or note which judge accounts were granted access]`
- **Video:** `[FILL AFTER RECORDING: YouTube/Vimeo URL, verified ≤ 4:00 and public]`
- **Google technologies used (verified):** Gemini 3.7 Flash via Vertex AI · Google ADK · Cloud Run · Firestore · Pub/Sub · Cloud Tasks · Cloud Scheduler · Cloud Trace · Cloud Logging · Cloud Monitoring · Secret Manager `[VERIFY each one is actually exercised in the deployed demo before listing it]`

## Inspiration

`[FILL: 2–3 sentences. Factual framing available: running a small store is a continuous coordination loop (inventory, margin, conversion, campaigns, checkout) that merchants run by hand; dashboards surface the loop but nobody executes it. Keep personal motivation honest.]`

## What it does

Facts available today (all demonstrated end-to-end locally; re-verify on GCP before publishing):

- A merchant states one goal in natural language ("Maximize revenue this week while maintaining gross margin above 30%, spending no more than $300 on marketing, and avoiding stockouts"); the Objective Compiler turns it into an editable, hard-boundary `GoalContract`; after one confirmation, no further approvals are required.
- Seven deterministic detectors watch raw commerce events (no event ever invokes Gemini) and open incidents only for material, goal-relevant changes — suppressions are recorded with reason codes too.
- A Google ADK agent graph diagnoses, generates 2–4 candidate plans (NO_ACTION included), simulates each deterministically, rejects constraint violations in a code-level policy gate the LLM cannot override, audits, and executes the best plan through 12 typed, idempotent, reversible tools — max 3 steps per plan.
- Every action is verified after an observation window and then maintained, replanned (max 2) or rolled back automatically.
- Every material decision is causally reconstructable — root event → detector evidence → rejected alternatives with reason codes → tool before/after states → verification — with per-call token usage and estimated model cost from a versioned pricing catalog. No hidden chain-of-thought is persisted or displayed.
- A Scenario Lab replays 8 deterministic scenarios (7 reactive + one integrated autonomous week) by injecting raw events only.

`[FILL AFTER GCP CONNECTION: one sentence on the deployed topology — four Cloud Run services, Firestore audit ledger, Pub/Sub/Cloud Tasks/Scheduler, Cloud Trace. Only after it is live.]`

## How we built it

- `[FILL: brief architecture narrative. Facts available: hexagonal ports-and-adapters; every GCP dependency behind a typed port with a local adapter, so the full product ran end-to-end on a laptop before any credentials existed; GCP connection was configuration (env flip + terraform), not development. Python 3.13/FastAPI/Pydantic + Next.js; google-adk graph is the real execution path locally with a deterministic BaseLlm fake standing in for Vertex.]`
- `[FILL: the traceability/cost design if space allows: bounded per-run OpenTelemetry traces linked by causal IDs; Firestore as business source of truth; telemetry strictly best-effort.]`

## Challenges we ran into

`[FILL: honest items only — e.g. designing the local Pub/Sub-push-compatible bus, keeping the ADK path identical across fake and Vertex backends, deterministic seed data that actually triggers all seven detectors, <add real ones encountered>. Do not invent struggle.]`

## Accomplishments that we're proud of

`[FILL: only measured facts. Candidates once verified: the integrated week runs with zero human approvals after activation (≥3 material changes, ≥1 replan, ≥1 rollback, margin ≥30%, ≤$300 spend, no stockout, on seeded synthetic data); every decision auditable down to tokens and estimated cost; the full pytest battery green. Label all performance numbers as results on the reproducible synthetic demo scenario — never real-world claims.]`

## What we learned

`[FILL: honest lessons — e.g. about ADK, deterministic agent testing, cost accounting from usage_metadata, local-first GCP design.]`

## What's next for Margvia

`[FILL: keep speculative items clearly framed as future work (per PRD §6 non-goals): real storefront integrations (Shopify/WooCommerce), multi-store, cold-start mode, richer verification/attribution. Do not imply any of it exists.]`

## Built with (Devpost tags)

`python` `fastapi` `pydantic` `google-adk` `gemini` `vertex-ai` `cloud-run` `firestore` `pub-sub` `cloud-tasks` `cloud-scheduler` `cloud-trace` `opentelemetry` `next-js` `typescript` `tailwindcss` `terraform` `numpy` `uv` `[TRIM to what is actually in the final submission]`

---

## Pre-publish checklist (gate — all boxes before submitting)

- [ ] Every sentence above describes behavior that ran end-to-end (§7.10); GCP-dependent claims verified **on GCP**, not just locally.
- [ ] All demo numbers labeled as synthetic-scenario results.
- [ ] Video ≤ 4:00, public, shows unedited execution + Google Cloud proof; links live.
- [ ] Hosted URL and repo access verified from a logged-out browser.
- [ ] Description matches the final deployed build; no edits planned during judging (§32).
