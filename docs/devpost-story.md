# Devpost story — verified draft

> Claims in this draft match behavior observed on the deployed build. Add the repository and
> video URLs only after independently opening them as a judge would.

## Submission fields

- **Project name:** Margvia — The Autonomous Commerce OS
- **Category:** Taskmaster
- **Tagline (≤120 chars):** An agentic commerce operator that pursues a revenue goal and proves every decision.
- **Hosted URL:** https://margvia-web-308392207203.us-central1.run.app/
- **Repository:** `[ADD PUBLIC REPOSITORY URL, or grant testing@devpost.com and cloudhackathons@google.com access]`
- **Video:** `[ADD PUBLIC YOUTUBE/VIMEO URL; verify duration is at most 4:00]`
- **Google technologies used:** Gemini 3.7 Flash through Vertex AI; Google ADK; Cloud Run;
  Firestore; Pub/Sub; Cloud Tasks; Cloud Scheduler; Cloud Trace; Cloud Logging; Cloud
  Monitoring; Secret Manager; Artifact Registry; Cloud Build.
- **Other data sources:** a connected Shopify development store through Admin GraphQL and
  HMAC-verified webhooks, plus deterministic synthetic scenarios for reproducible local demos.

## Inspiration

Running a small online store is a continuous coordination loop across inventory, margin,
conversion, campaigns and checkout. Dashboards expose fragments of that loop, but the merchant
still has to notice a change, decide what to do, apply it safely and return later to verify the
result. Margvia explores what changes when an agent owns that bounded operating loop while every
decision remains inspectable.

## What it does

- A merchant states one goal in natural language, such as maximizing weekly revenue while keeping
  gross margin above 30%, marketing spend below $300 and avoiding stockouts. Gemini compiles it
  into an editable `GoalContract`; deterministic code validates every boundary.
- Seven deterministic detectors watch commerce events. Raw events never invoke the model. A
  material, goal-relevant change creates a signal and incident; suppressions are recorded too.
- A Google ADK graph diagnoses the incident and proposes two to four candidate plans, including a
  `NO_ACTION` alternative. Code then simulates each plan, enforces policy, audits risk and ranks
  the survivors. The LLM cannot bypass that gate.
- The Tool Gateway exposes 14 typed, bounded and idempotent actions with an action ledger and
  compensation paths. Verification can maintain, replan or roll back an action after its
  observation window.
- The Console reconstructs the causal chain from source event through detector evidence, model
  calls, rejected alternatives, policy reasons, action state and estimated model cost. It never
  stores or displays hidden chain-of-thought.
- A local Scenario Lab replays eight deterministic scenarios, including an autonomous week. The
  judged cloud deployment is Shopify-authoritative, so the hosted storefront and Console use the
  connected development store while scenario mutations remain local.

The deployed topology is four scale-to-zero Cloud Run services backed by Firestore. Pub/Sub
delivers commerce signals, Cloud Tasks delivers durable callbacks, Cloud Scheduler starts the
daily review, Gemini runs on Vertex AI, and OpenTelemetry spans reach Cloud Trace. The public Web
and Commerce services are separated from the private Signal Worker and Agent Runtime.

## How we built it

Margvia uses a hexagonal ports-and-adapters architecture. Firestore, Pub/Sub, Cloud Tasks, the
model backend and telemetry each sit behind a typed port with both local and GCP adapters. Local
and cloud modes therefore execute the same business path; environment configuration selects the
adapters. The backend is Python 3.13 with FastAPI and Pydantic, the agent graph uses Google ADK,
and the UI is Next.js and TypeScript. Terraform owns the GCP topology and IAM, while Cloud Build
produces four immutable images in Artifact Registry.

Business state and audit records live in Firestore. Every artifact carries correlation and causal
references. OpenTelemetry is best-effort observability only: telemetry failure cannot change a
business decision. Model usage metadata is persisted per call and priced through a versioned
catalog so the Console can show an auditable estimate rather than a fabricated exact cloud bill.

## Challenges we ran into

- Cloud Tasks could create an OIDC task only after its Google-managed service agent received
  `Service Account User` on the callback identity. We encoded that relationship in Terraform.
- Firestore transactions cannot apply writes the same way as the in-memory adapter. Transaction
  mutations now remain deferred until commit, preserving the shared store contract.
- Vertex accepts a subset of OpenAPI schema and applies a complexity budget to nested structured
  output. A planner schema with `plans[] → steps[] → typed parameters` was rejected when the
  provider also received a redundant `maxItems` hint. We removed that hint only from the provider
  schema; the Pydantic model and prompt still enforce the authoritative three-step maximum.
- Secrets first uploaded through a Windows pipeline contained line endings. We created clean
  second versions and pin Cloud Run to version `2`; secret values never enter Terraform state.

## Accomplishments that we're proud of

- Four Cloud Run revisions run the same immutable commit and scale to zero. Terraform reports no
  drift after deployment.
- The deployed Shopify bridge synchronized 36 variants and imported 177 paid orders over a
  60-day window. A reversible inventory probe produced two real webhooks, triggered the detector
  pipeline and restored the original quantity.
- A scheduled cloud review completed through Scheduler, Cloud Run, Firestore and Vertex. A second
  incident run produced typed plans in Gemini and was correctly blocked by deterministic policy:
  a 250-unit restock arriving in two days still left immediate stockout probability at 1.0 against
  a 0.1 limit, so no tool call was executed.
- The final runtime battery has 365 focused tests green, all 57 deterministic agent evaluations
  pass, and the repository-wide gate previously completed with 2,360 Python tests and 228 web
  tests green.

## What we learned

Structured generation is most reliable when the provider schema is treated as guidance and a
strict domain model remains the final correctness boundary. Durable delivery also requires more
than queue creation: the service agent, token identity, audience, invoker policy and idempotent
lease all have to agree. Finally, local-first adapters paid off—the hard GCP bugs were integration
details, while the decision path and deterministic safety logic stayed unchanged.

## What's next for Margvia

Next steps are production hardening for the Shopify bridge, multi-store isolation, cold-start
operation with sparse history, richer verification and attribution, and a merchant-facing way to
compare a policy-blocked proposal with the smallest safe alternative. WooCommerce and additional
commerce channels remain future integrations.

## Built with (Devpost tags)

`python` `fastapi` `pydantic` `google-adk` `gemini` `vertex-ai` `cloud-run`
`firestore` `pub-sub` `cloud-tasks` `cloud-scheduler` `cloud-trace` `opentelemetry`
`next-js` `typescript` `tailwindcss` `terraform` `shopify` `cloud-build`

## Pre-publish checklist

- [x] GCP-dependent claims above were verified on the deployed build.
- [x] Hosted URL was opened without an authenticated Google session and rendered live store data.
- [x] Architecture diagrams and local/cloud spin-up instructions are committed.
- [ ] Add and verify the repository URL or private-repository judge access.
- [ ] Record a public video of at most four minutes using `docs/demo-script.md`.
- [ ] Show the hosted app plus Cloud Run, a matching Vertex/model run, Firestore and Cloud Trace.
- [ ] Confirm the submission will remain unchanged during judging.
