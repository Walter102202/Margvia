# Margvia build log

An honest, running record of what was built and when, kept per PRD §31 ("Project story becomes inaccurate → maintain `build-log.md` and update claims only after end-to-end implementation") and §7.10 (claims must match implementation).

> **How this log was seeded:** the entries below were reconstructed from the implementation plan (`docs/superpowers/plans/2026-08-19-margvia-local-first-build.md`) and the repository state at the time of writing, not from a polished retrospective. Later entries are appended as work lands (integration/E2E/evals and the Terraform task are still running in parallel as of the last entry).

---

## 2026-08-18 — Repository start

- New repository created inside the submission period (hackathon requirement). First commits: the initial PRD (`docs: add initial product requirements document`), the repository scaffold (`chore: scaffold repository structure`).

## 2026-08-19 — Spec freeze and plan

- PRD v2.0 committed (`docs: add PRD v2.0 merging v1.0 with traceability and cost observability`): v1.0's full product spec merged with the end-to-end causal traceability, ADK/OpenTelemetry observability and model-cost accounting requirements.
- Implementation plan written and locked: hexagonal architecture with every GCP dependency behind a typed port, so **connecting GCP is a pure configuration step**. Cross-cutting contracts (ID conventions, collections, service ports, `Settings` env matrix, platform ports, event flow, FakeGeminiLlm contract) frozen up front so parallel workflow agents never renegotiate interfaces.

## Phase 0 — Workspace bootstrap

- uv workspace (Python 3.13) with 10 packages + 3 services, each with its own `pyproject.toml` and pre-declared dependencies; `pytest.ini` (asyncio auto), `ruff.toml`, `.env.example`.
- Next.js app scaffolded under `apps/web` (TypeScript, Tailwind, App Router, pnpm) with `swr`; GSAP + Lenis added for motion.

## Phase 1 — Foundation packages (5 parallel tasks)

- `margvia_platform`: Settings, the four ports (DocumentStore/EventBus/TaskQueue/Clock), local adapters (in-memory store with optimistic `_version` concurrency and transactional rollback; local bus that ships real Pub/Sub push envelopes over HTTP; asyncio task queue honoring `time_scale`) and GCP adapters (Firestore, Pub/Sub, Cloud Tasks) unit-tested with mocked clients — no network, lazy imports so local mode never loads `google.cloud`.
- `margvia_domain`: GoalContract (§10.2 with §10.3 validation), Incident state machine (§18), plans/simulation/policy models, action ledger, verification, run summaries.
- `margvia_events`: RawEvent envelope with the causal identity model (correlation/root-trigger/causation, §12).
- `margvia_pricing`: versioned pricing catalog + deterministic Decimal cost estimation from `usage_metadata` (§24.7) — never an extra LLM call.
- `margvia_obs`: OpenTelemetry setup with never-raise exporter guards (telemetry can never block a business decision, §26), business spans (IDs and numbers only), W3C propagation over headers and bus attributes, structured JSON logging.

## Phase 2 — Business logic packages

- `margvia_forecasting`: the §11 formulas as pure functions, including the seeded numpy Monte Carlo stockout probability.
- `margvia_detectors`: the seven detectors with the materiality gate (§13.2), cooldowns, hysteresis and dedup; every evaluation persists a DetectorRun with a reason code — including suppressions.
- `margvia_sim`: deterministic per-tool effect models composing over a copied snapshot; seeded.
- `margvia_policy`: the nine hard-constraint rules with `{rule, limit, observed}` evidence, plus risk-adjusted ranking with an explicit NO_ACTION outcome.
- `margvia_tools`: the 12-tool gateway — typed params, preconditions, optimistic version checks, before/after capture, rollback payloads, idempotency keys, reverse compensation on multi-step failure, immutable action ledger.

## Phase 3 — Services (3 parallel tasks, frozen inter-service contracts)

- `commerce_api` (:8001): the full §21 API (goals lifecycle incl. NL compile proxy, dashboard, incidents + full causal trace endpoint, actions + manual rollback, commerce event ingestion, Scenario Lab engine, internal tool-execution routes with shared-token auth).
- `signal_worker` (:8002): idempotent Pub/Sub-push ingestion, transactional business-snapshot aggregates, detector pipeline, incident open/update with dedup — structurally zero LLM dependency.
- `agent_runtime` (:8003): the Google ADK graph (LoadContext → CommerceDirector → ActionPlanner → simulation → policy gate → RiskAuditor → PlanSelector → ActionExecutor → ScheduleVerification) as the **real execution path locally**, with the deterministic FakeGeminiLlm (a genuine ADK `BaseLlm` subclass) standing in for Vertex; per-call ModelCallSummary + AgentRunSummary recording; schema-repair (1 retry, then FAILED_SCHEMA with zero tool calls); deterministic verifier driving maintain/replan(≤2)/rollback.
- `scripts/dev_all.py`: the whole backend in one process on :8001/:8002/:8003 sharing one in-memory platform.

## Phase 4 — Seeds, scenarios and the web app

- Deterministic seed store (`numpy.random.default_rng(20260819)`): 12 personal-care products across 3 categories, 60 days of orders/sessions/checkouts with weekday seasonality and two documented affinity pairs, anchored at `2026-08-19T00:00:00Z` with an `--anchor` flag for live demos.
- Eight scenario definitions injecting **raw events only** (§23 core rule): the seven individual detector stories plus `weekly_autopilot` (7 accelerated days, forced replan, forced rollback).
- Web app: animated storefront (`/`, Lenis + GSAP, live via SWR polling), Merchant Console (`/console`: goal, dashboard, incident timeline, plan detail with rejected candidates, costs and Cloud Trace deep links), Scenario Lab (`/lab` with live run view down to DetectorRun suppressions and per-run cost totals).
- Gate: the full pytest battery green, `pnpm --dir apps/web build` passing, manual smoke through dev_all + the Lab.

## Phase 5 — Integration, E2E and evals *(in progress, parallel)*

- Cross-service integration harness, §27 traceability/cost roll-up tests, scenario E2E runs asserting the §25 definition of done, and the agent eval suites (`evals/runner.py`, four suites, fake + vertex backends) are being authored in a parallel workflow as this entry is written. Scenario tests for the seed and the eight definitions already run in `tests/`.

## Phase 6 — Infra as code and docs *(this entry)*

- Terraform for the full GCP surface and the four Dockerfiles are being authored in a parallel task (`infra/` — written, deliberately **not applied**; nothing has touched a real GCP project yet).
- This documentation set: README, architecture diagrams, the GCP connection runbook (`docs/gcp-connection.md` — the "just connect GCP" deliverable), the four-minute demo script, this log, and the facts-only Devpost skeleton.

## Deliberately not done yet (honesty section)

- **No GCP project exists.** Nothing has been deployed; no real Gemini call has been made. The Vertex path, Pub/Sub push OIDC, Cloud Tasks callbacks, Cloud Scheduler jobs and Cloud Trace export are implemented and unit-tested with fakes, but their first real run happens on GCP-connection day (tracked in `docs/gcp-connection.md` §9).
- **Exact test counts are intentionally not stated here** while parallel workflows are still adding tests; the gate is "the full pytest battery green at root".
- Video not yet recorded (script ready); Devpost not yet written (skeleton ready).

*(Append new entries below as phases land: Phase 5 completion, Terraform completion, adversarial review/acceptance audit, GCP connection day, video, submission.)*
