# Real-model agent runtime boundary — design

**Date:** 2026-08-30 · **Status:** approved in chat, pending user review of this doc
**Scope:** architectural change to make every executable Margvia agent runtime use a real
model while preserving the deterministic fake model exclusively for CI and evals.

## Motivation

Margvia currently exposes `fake` as a normal `MARGVIA_MODEL_BACKEND` value and makes it the
default. Consequently `scripts/dev_all.py` runs the complete ADK graph through
`FakeGeminiLlm` unless a developer edits configuration. This is especially misleading in the
decision thread: broad merchant guidance is compiled into typed preferences, but the fake
planner can ignore positive preference order and produce the same decision, making a valid
instruction look inert.

The product runtime must never silently substitute a deterministic parser for a model. Local
development should use a real model through LiteLLM; GCP should continue using Gemini through
Vertex. CI and committed evals must remain deterministic and network-free. Scenario and seed
data are explicitly unaffected.

## Goals

1. An executable local agent runtime uses LiteLLM and a real provider model.
2. The deployed agent runtime continues to use the existing Vertex model.
3. `fake` cannot be selected accidentally through settings, `.env`, `scripts/dev_all.py`,
   Uvicorn, Docker, Terraform, or any public runtime entry point.
4. Tests and `evals/runner.py --backend fake` keep their current deterministic behavior and
   require no provider credentials.
5. The ADK graph, schemas, repair retry, simulation, policy, ranking, tools, verification,
   traceability, and seed/scenario data remain unchanged.
6. The decision thread closes the loop visibly: after an operational merchant comment finishes,
   it states what Margvia decided, why it could or could not act, and links to the updated
   decision.

## Non-goals

- Removing deterministic test doubles from the repository.
- Rewriting eval cases or replacing CI with paid, nondeterministic model calls.
- Changing the selected LiteLLM or Vertex model identifiers.
- Changing prompts, stage schemas, business policy, ranking, or tool behavior.
- Making a preferred tool override simulation, policy, audit, or deterministic ranking.
- Deploying the branch. Deployment still requires explicit human approval.

## Chosen architecture

### 1. Runtime settings admit real providers only

`Settings.model_backend` becomes:

```python
model_backend: Literal["vertex", "litellm"] = "litellm"
```

The default reflects local development. Terraform already pins `vertex` for the deployed
agent runtime, so the GCP path does not change. A stale
`MARGVIA_MODEL_BACKEND=fake` fails settings validation immediately; there is no alias,
compatibility fallback, or hidden test flag in production settings.

The shared `Settings` object remains usable by commerce-api and signal-worker. Those services
do not construct a model, so they do not require an OpenAI key merely because the default
backend is `litellm`.

### 2. The production model factory has no fake branch

`margvia_agents.llm.factory.get_model` supports exactly two paths:

- `litellm` → the existing `MargviaLiteLlm`, with the existing API-key preflight and schema
  transport behavior;
- `vertex` → the existing primary Gemini model string.

The factory no longer imports `FakeGeminiLlm`. `margvia_agents.llm.__init__` and the
top-level `margvia_agents` package no longer export it. Thus importing or calling any public
runtime factory cannot reach the fake implementation.

The existing fake module may remain co-located for deterministic test and eval imports. It is
not part of the executable dependency graph: no production module imports it, no runtime
setting names it, and no public server entry point can construct it. Python cannot prevent a
developer from deliberately importing a private test double and a private helper; the enforced
guarantee is that every supported runtime/configuration path is real. Physically relocating the
fake to a separate testkit is intentionally deferred because it adds packaging work without
strengthening that guarantee.

### 3. Tests inject their model through a private assembly seam

The public `create_app` signature remains runtime-only and accepts no model override. It resolves
the configured real model, then delegates assembly to a private helper:

```python
def create_app(
    platform: Platform | None = None,
    *,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> FastAPI:
    resolved_platform = platform or build_platform(Settings(), ...)
    return _assemble_app(resolved_platform, get_model(resolved_platform.settings), ...)


def _assemble_app(
    platform: Platform,
    model: BaseLlm | str,
    *,
    http_client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> FastAPI:
    ...
```

Runtime callers can only call the public factory and therefore always use the real-provider
factory. Unit, integration, and end-to-end fixtures construct `FakeGeminiLlm()` explicitly and
call the private assembly seam. Tests therefore declare that they are using a double instead of
disguising it as environment configuration. The private helper is not exported from
`margvia_agents`; it exists solely because app-level tests must exercise the production routes,
middleware, graph and audit code around a deterministic external-model boundary.

The injected object still traverses the production `StageInvoker`, graph, recorder, simulator,
gate, auditor, executor, and verifier. Only the external model boundary is replaced.

### 4. Agent-runtime import becomes side-effect free

The module-level `app = create_app()` is removed from `margvia_agents.app`. The Cloud Run
container starts Uvicorn with the application factory:

```text
uvicorn margvia_agents.app:create_app --factory
```

This prevents a model or credential preflight from running merely because a test imports
`create_app`. `scripts/dev_all.py` already calls the factory explicitly and needs no structural
change. Commerce-api and signal-worker keep their current entry points.

### 5. CI and evals keep their deterministic backend

`evals/runner.py --backend fake` remains the default and continues producing the committed
report. Its model builder constructs `FakeGeminiLlm()` directly instead of routing through
`Settings` and `get_model`. `--backend litellm` and `--backend vertex` continue using the
production factory.

The e2e and integration harnesses likewise use real runtime settings plus explicit model
injection. No CI command needs `OPENAI_API_KEY` or Google credentials, and no test may make a
network model call accidentally.

### 6. The decision thread projects the result of the comment

`MerchantInstruction.result_refs` already persists the operation run, selected plan, considered
plans, and policy reason codes. The thread read model will join those references to the persisted
plan documents it already loads and add an optional deterministic `decision_outcome` field to
each item in `IncidentThread.instructions[]`. This is a read-only projection; it is never written
back to `merchant_instructions`, creates no second decision record and makes no model call.

The closed presentation contract is:

```text
decision_outcome:
  status: ACTED | NO_ACTION | BLOCKED_POLICY | BLOCKED_AUDIT | REJECTED_STATE | STALE | FAILED
  summary: deterministic merchant-facing sentence
  workflow_run_id: string | null
  selected_plan_id: string | null
  selected_tools: ToolName[]
  reason_codes: string[]
  decision_id: incident_id
```

Examples:

- selected plan → “Margvia reconsidered this decision using your instruction and selected a
  price update.”;
- valid run with no selected plan → “Margvia reconsidered this decision and decided that no
  safe, worthwhile change should run now.”;
- policy rejection → “Margvia considered your instruction, but your goal rules stopped the
  proposed change.” plus the existing reason-code explanation;
- failed run → “Margvia read your instruction, but the new decision could not finish.”

The backend owns these meanings and copy. React only renders the projected outcome below the
instruction status and provides `View updated decision`, linking to a stable result anchor on the
same decision page: `/console/decisions/{incident_id}#decision-result`. `DecisionsWorkspace`
owns that single `decision-result` anchor around the selected `BusinessStoryView`, avoiding a
global anchor inside the same component when the Lab reuses it. The existing two-second thread
polling surfaces asynchronous completion; no WebSocket, toast system, or new persistence is
introduced.

The server mapping is closed and evidence-based:

- operational `APPLIED` + selected persisted plan → `ACTED` with its step tools;
- operational `APPLIED` + no selected plan → `NO_ACTION`;
- `REJECTED_POLICY` / `REJECTED_AUDIT` → the corresponding blocked status and persisted reasons;
- `REJECTED_STATE` / `STALE_VERSION` → `REJECTED_STATE` / `STALE`;
- operational `FAILED`, or a selected-plan reference whose plan is missing → `FAILED`.

Only `EXECUTE_ACTION` and `REQUEST_REPLAN` instructions with an operation run receive this
field. `REQUEST_EXPLANATION`, `ACCEPT_AND_CLOSE`, and `AMEND_GOAL_CONTRACT` keep their existing
deterministic response paths; the migration must not mislabel them as decisions.

`NEEDS_CLARIFICATION` and `UNSUPPORTED` remain compilation outcomes, not fake decisions. They
keep the existing reply path and do not receive a `decision_outcome` until a later instruction
actually causes an operational run.

## Runtime data flow

```text
local dev
  Settings(model_backend=litellm)
    → production get_model
    → MargviaLiteLlm
    → unchanged ADK stages

GCP
  Terraform pins model_backend=vertex
    → production get_model
    → Gemini model string
    → unchanged ADK stages

tests / fake evals
  fixture or eval runner constructs FakeGeminiLlm explicitly
    → private _assemble_app(..., fake) or BoundedRunEngine(..., fake)
    → unchanged ADK stages

merchant comment
  POST /v1/incidents/{id}/messages
    → real IncidentDirectiveCompiler
    → typed directive / preferences
    → bounded operational run (real ActionPlanner for replans)
    → persisted result_refs + plans
    → deterministic thread decision_outcome
    → visible result + updated-decision link
```

There is no arrow from runtime settings to `FakeGeminiLlm`.

## Error handling

- Local agent-runtime startup without `OPENAI_API_KEY` fails with the existing actionable
  LiteLLM configuration error. It never falls back to fake or Vertex.
- `MARGVIA_MODEL_BACKEND=fake` fails Pydantic settings validation before the service starts.
- A real model returning malformed structured output follows the unchanged contract: one repair
  attempt, then `FAILED_SCHEMA`, with no tool execution.
- Provider/network failures remain recorded model/run failures; they never fabricate a fake
  answer and never bypass deterministic controls.
- Test and eval model injection is explicit Python construction, not an environment escape hatch.
- A completed operational instruction never ends as a bare “Instruction applied”: the thread
  projects an acted, no-action, blocked, rejected, stale, or failed result from persisted
  artifacts.

## Configuration migration

Local developers must use:

```text
MARGVIA_MODEL_BACKEND=litellm
MARGVIA_LITELLM_MODEL=<existing configured model>
OPENAI_API_KEY=<secret>
```

Any local `.env` that still says `fake` becomes deliberately invalid. The migration changes
documentation and examples but never reads, rewrites, or commits a developer's `.env`.

GCP needs no functional migration: `infra/terraform/run.tf` already sets `vertex`. The deploy
runbook is updated to describe the two real runtime providers and the independent fake eval
backend.

## Product and documentation contract

The implementation updates the model-backend contract in PRD v4.0 and its index:

- §8 locked decisions: executable runtime backends are LiteLLM and Vertex;
- §15.3 model configuration: fake is a deterministic test/eval double, not a runtime backend;
- §19.5 environment matrix: local runtime is LiteLLM and GCP runtime is Vertex;
- §22.3.1 decision channel: every operational instruction receives a visible decision outcome;
- §25 and §27 acceptance/evals: committed deterministic proof remains fake-backed;
- §30 delivery ledger and Appendix A: record the runtime-boundary migration.

`.env.example`, `README.md`, `docs/reference.md`, `docs/architecture.md`,
`docs/gcp-connection.md`, `evals/README.md`, `infra/deploy/deploy.md`, module docstrings, and
relevant tests must use the same terminology. Historical plans/specifications and archived PRDs
remain unchanged as historical records. Seed/scenario documentation remains untouched.

The fake-model pricing alias in `recorder.py` also remains: deterministic evals still persist
truthful `model="fake-gemini"` calls and price them against the primary-model catalog so the cost
pipeline stays exercised. It is test/eval accounting, not a runtime selection path.

## Verification

### Focused contract tests

1. `Settings()` defaults to `litellm`; `vertex` is accepted; `fake` is rejected.
2. The production factory constructs LiteLLM or returns the Vertex model and contains no fake
   import or branch.
3. Importing `margvia_agents.app` does not construct a model or require credentials.
4. Public `create_app` has no model argument; the private assembly seam runs existing in-process
   tests with `FakeGeminiLlm()` without reading provider credentials.
5. The agent-runtime Docker command uses the Uvicorn factory entry point.
6. `evals/runner.py --backend fake` constructs the fake explicitly and preserves report shape,
   deterministic replay, and 100% pass rate.
7. Registry-sync guards distinguish the seven production ADK stages from their test-double
   coverage without treating fake as a runtime provider.
8. The thread projection embeds optional `decision_outcome` on each operational instruction,
   joins `result_refs` to the selected persisted plan and emits every closed status—including
   stale and missing-plan failure—without inventing missing facts.
9. The web thread renders acted, no-action, policy-blocked, audit-blocked, rejected-state, stale,
   and failed outcomes and links to the updated decision; clarification remains replyable.
10. One end-to-end regression submits broad guidance, drains compile/dispatch, and proves the
    same instruction has an operation run, a persisted result, and a visible thread outcome.

### Full acceptance

- `uv run python scripts/check.py` passes with no model-provider credentials.
- `uv run python evals/runner.py` remains 100% green and keeps the committed fake report.
- A manual local smoke with LiteLLM starts the full stack, runs one scenario, submits merchant
  guidance on an eligible incident, and records real model calls plus the resulting bounded run
  and visible decision outcome.
- A configuration smoke proves `MARGVIA_MODEL_BACKEND=fake` cannot start agent-runtime.
- Seed files and generated scenario data have no diff.

## Rollout

This is a single repository migration but should land through small implementation commits:

1. add the private app-assembly seam and move tests/evals to explicit fake construction;
2. remove fake from runtime settings, factory, and public exports;
3. switch the agent-runtime container to the app factory;
4. add the deterministic instruction-result projection and render it in the decision thread;
5. update PRD/reference/runbooks and run the full battery;
6. perform the real-model local smoke without committing credentials or generated reports.

Rollback is a normal Git revert. There is deliberately no runtime feature flag that restores
fake behavior.

## Risks and mitigations

- **Large test fan-out.** Thirteen Python files currently encode `model_backend="fake"`, and the
  integration `build_apps` helper is shared by e2e. Migrate them mechanically to real-valued
  settings plus explicit injection and keep assertions on behavior, not configuration labels.
- **Accidental provider calls in CI.** Every app-level test must inject the fake; add a guard that
  fails if the production model factory is called during the deterministic battery.
- **Import-time credential failures.** Removing the module-level app and using Uvicorn's factory
  mode keeps imports side-effect free.
- **Developer startup breakage.** This is intentional and documented: missing real credentials
  must be visible rather than silently replaced by fake behavior.
- **Real-model variance.** CI remains deterministic; model quality belongs to the existing
  real-backend eval and smoke paths, not brittle pytest assertions over prose.
- **Misleading UI inference.** The commerce API, not React, maps persisted run/plan outcomes to
  the closed merchant-facing result vocabulary; missing artifacts produce `FAILED`, never a
  fabricated success sentence.

## Adversarial review resolutions

The pre-implementation adversarial pass closed these blockers:

1. **Public fake escape hatch:** a public `create_app(model=...)` contradicted the runtime-only
   guarantee. Replaced with a runtime-only public factory and private test assembly seam.
2. **Ambiguous API location:** `decision_outcome` now lives explicitly on each projected
   `instructions[]` item and is never persisted.
3. **Incomplete terminal vocabulary:** stale-version and missing-selected-plan outcomes now have
   truthful closed mappings instead of falling through to success copy.
4. **Anchor collision:** the updated-result anchor belongs to `DecisionsWorkspace`, not the
   reusable `BusinessStoryView` used by the Lab.
5. **Documentation and accounting drift:** the required fan-out now includes every current
   runtime/backend guide and explicitly preserves historical docs and fake eval cost accounting.
