# Repository Guidelines

## Start Here

Margvia is a Python 3.13 `uv` workspace with three FastAPI services and a Next.js 16
frontend. Treat `Margvia_PRD_v4.0.md` as the product authority. Find the relevant PRD
section through `docs/prd-index.md`; do not read or duplicate the whole PRD when the index
or `docs/reference.md` answers the question. `CONSTITUTION.md` governs working rules, and
`docs/architecture.md` governs the implemented topology.

Preserve the product's load-bearing invariant: **the LLM proposes; code controls**.
Forecasting, materiality, simulation, policy, ranking, execution, idempotency, verification
metrics/outcome decisions, and rollback remain deterministic. No raw event may invoke a model.

## Repository Workflow

Never edit on `main`. Before touching files, run `git branch --show-current`. From `main`,
create a dedicated branch and worktree:

```bash
uv run python scripts/new_worktree.py <type>/<kebab-name>
```

Use `feat/`, `fix/`, `docs/`, or `chore/`. The script starts from `origin/main`, copies
`.env`, and installs Python and web dependencies. Use `--no-provision` only when setup is
intentionally unnecessary. Work only inside the new `.worktrees/<name>` directory; preserve
unrelated user changes in every checkout. Configure the local push safeguard once per clone:

```bash
git config core.hooksPath .githooks
```

Commit and push the worktree branch, then open a PR against `main`. Never bypass hooks or
push directly to `main`. Follow `CONTRIBUTING.md` for mechanics and `CONSTITUTION.md` for the
Definition of Done.

## Read Before Changing

| Area | Read first |
| --- | --- |
| Domain behavior or product claims | `docs/prd-index.md`, then the cited PRD section |
| Registries, routes, detectors, policies, names | `docs/reference.md` |
| Service topology, causality, ADK graph | `docs/architecture.md` |
| `apps/web` | `apps/web/AGENTS.md`; relevant `apps/web/node_modules/next/dist/docs/` guide |
| ADK schemas and workflows | `docs/reference.md`: orchestration, stages, providers |
| Shopify | `docs/shopify-connection.md` and `docs/shopify-tools.md` |
| Telegram | `docs/telegram-channel.md` |
| GCP, Terraform, Cloud Run, secrets | `docs/gcp-connection.md` and `infra/deploy/deploy.md` |
| Seed, scenarios, agent evals | `evals/README.md`; determinism in `docs/reference.md` |

Reusable code lives in `packages/`; deployable services in `services/commerce_api`,
`services/signal_worker`, and `services/agent_runtime`; the frontend in `apps/web`. Keep
owner tests under each package or service. Reserve root `tests/` for cross-service and E2E
coverage. Directory names are not always import names; use the mapping in
`docs/reference.md` before adding imports or Docker package selectors.

## Runtime and Development

```bash
uv sync --all-packages
pnpm --dir apps/web install
uv run python scripts/dev_all.py       # backends on :8001, :8002, :8003
pnpm --dir apps/web dev                # web on :3000
```

The local store starts empty. With the stack running, reset the demo through
`POST localhost:8001/v1/scenarios/weekly_autopilot/reset`.

Local executable runtimes use a real LiteLLM provider by default and need a valid provider
credential such as `OPENAI_API_KEY`. `vertex` is the GCP target. `FakeGeminiLlm` is only a
deterministic test/eval double; runtime settings must continue to reject `fake`.
`MARGVIA_AGENT_ORCHESTRATOR=legacy` is the local rollback path; Terraform pins `workflow`
for the native ADK 2 Graph-based Workflow deployment.

Optional integrations are default-off and must be fully configured when enabled. Tests load
`.env`; an incomplete enabled integration can fail during collection. Override it off for a
test command or supply a valid complete configuration. Never edit or print credentials to
make a test pass.

## Verification

Use narrow checks while iterating, then run the required final gate and report only commands
whose output you actually saw:

```bash
uv run pytest -m "not slow"            # quick Python loop
uv run pytest                           # full Python battery; includes offline gauntlet tests
uv run ruff check .
pnpm --dir apps/web lint
pnpm --dir apps/web test
pnpm --dir apps/web build               # TypeScript typecheck happens here
uv run python evals/runner.py           # deterministic fake backend; must be 100% green
uv run python scripts/seed.py           # changed seed/scenario data
uv run python scripts/check.py          # Python + web gates
```

`scripts/check.py` supports `--py-only`, `--web-only`, and `--skip-build`; it already runs
evals through pytest. It does not cover CI's infrastructure job. Reproduce the relevant steps
from `.github/workflows/ci.yml` when changing Terraform, deploy files, Docker build inputs, or
the web runtime image: Terraform format/init/validate/test, Dockerfile checks, and the web
image build/boot check. For a documentation-only change, still run the
repository-mandated final gate; also use `git diff --check` and verify every referenced path.

Real-store certification is separate and never part of ordinary pytest:

```bash
uv run python -m gauntlet.runner --prepare
uv run python -m gauntlet.runner [--scenario <name>]
```

It requires Shopify mode, a running stack, and a tunnel; follow `gauntlet/README.md`. Do not
commit live-store reports.

## High-Risk Fan-Out

Before changing a gateway tool, detector, incident status/directive, amendable goal field,
decision kind, or ADK stage, read its checklist in `docs/reference.md` and run
`uv run pytest tests/test_registry_sync.py` as a baseline. Run it again afterward. These
changes fan out across domain enums, simulation/policy, runtime registries, the fake model,
Shopify reversal maps, evals, and web labels; a missed registration can become a silent no-op
or an unreverted store mutation.

For any ADK stage or structured-output change, preserve all four layers:

1. the strict Pydantic domain contract and `StageSpec`;
2. the runner and applicable `margvia_agents/workflows/*.py` root;
3. the deterministic fake generator, token tables, registry sync, and eval coverage;
4. the Vertex native `response_schema` transport in `llm/vertex_gemini.py`.

Do not weaken a domain schema to accommodate Vertex. The adapter narrows transport syntax;
Pydantic remains the strict validator. Every structured stage gets one repair attempt. A
second planning-stage failure is `FAILED_SCHEMA` with no tool execution; auxiliary roots keep
their documented status semantics. A failed morning brief never changes the completed decision,
its status, or its executed tools. Relevant changes should exercise
`services/agent_runtime/tests/test_vertex_gemini.py`, the applicable workflow tests,
registry sync, and `evals/runner.py`.

## Architecture and Security Guardrails

- Local and GCP modes use the same business path; environment-selected adapters change.
  Keep `google.cloud` and disabled Shopify, Telegram, Vertex, and LiteLLM imports lazy.
- Native workflow mode builds one bounded ADK root per operation. ADK sessions and checkpoints
  are not the durability authority; persisted run identities, leases, named tasks, and gateway
  idempotency keys are.
- Persist `correlation_id`, `root_trigger_id`, and `causation_ref` on causal artifacts.
  Business audit writes are mandatory; telemetry export is best-effort and must never alter a
  decision.
- Keep internal service authentication and Cloud Run OIDC separate from public authorization.
  In GCP, ordinary public mutations require an exact `X-Margvia-Operator` match; local mode is
  header-free. Shopify webhooks are the exception and require raw-body HMAC validation instead.
- Shopify writes and rollbacks must reach the Admin API before their local record. Telegram is
  outbound-only. Both integrations remain flag-gated.
- Deploy only a reviewed immutable image tag with explicitly pinned secret versions through
  the Terraform/runbook path; do not patch a live service ad hoc.
- Never persist hidden chain-of-thought or full prompt/response bodies by default. Model cost
  comes from response usage metadata and the versioned pricing catalog, never another model call.

## Determinism and Style

Use `business_now(...)` for business-facing timestamps and goal horizons. Keep LoadContext,
verifier metric reads, and deterministic agent calculations on the injected platform clock;
the time-scaled virtual clock varies with scheduling jitter. Eval expectations derive from case
inputs, never wall-clock time or random IDs. Simulation seeds represent business identity, not
minted run/signal/incident IDs. Scenario timelines may use documented action observers to emit
later raw facts from persisted actions, but they must never invent a model decision.

Python uses four spaces, `snake_case`, Python 3.13 typing, and Ruff rules `E/F/I/UP/B` with
lines near 100 characters. TypeScript is strict, two-space indented, and uses `PascalCase`
components and `useX` hooks. UI, docs, fixtures, comments, and commits are English. New behavior
or a bug fix needs one focused high-signal regression test; avoid tests for incidental prompt
wording or presentation details already covered elsewhere.

## Commits and Pull Requests

Use Conventional Commits, for example `fix(agent-runtime): reject invalid plans`. AI-authored
commits include the `Co-Authored-By` trailer required by `CONSTITUTION.md`. PRs explain what and
why, cite the issue or PRD section when relevant, list commands actually run, and include
screenshots for UI changes. Never commit `.env`, credentials, generated local state, real-store
reports, or unrelated artifacts.
