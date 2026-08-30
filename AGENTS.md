# Repository Guidelines

## Product Authority and Repository Layout

Margvia is a Python 3.13 `uv` workspace with a Next.js 16 frontend. Treat
`Margvia_PRD_v4.0.md` as the product authority. Resolve PRD citations through
`docs/prd-index.md` before opening the full document. Use `docs/reference.md` as the compact
lookup for registries, policy rules, detectors, HTTP routes, and name mappings.

Reusable domain and infrastructure code lives in `packages/`; deployable FastAPI services live in
`services/commerce_api`, `services/signal_worker`, and `services/agent_runtime`. The web application
is in `apps/web`. Keep package and service tests beside their owners under `*/tests`; reserve root
`tests/` for cross-service integration and end-to-end coverage. Scenario fixtures belong in
`scenarios/`, agent cases in `evals/`, deployment code in `infra/`, and design/runbooks in `docs/`.

## Repository Workflow

Never edit on `main`. Before touching files, run `git branch --show-current`. From `main`, create a
dedicated worktree with:

```bash
uv run python scripts/new_worktree.py <type>/<kebab-name>
```

Use `feat/`, `fix/`, `docs/`, or `chore/`. The script creates `.worktrees/<kebab-name>` from
`origin/main`, copies `.env`, and installs Python and web dependencies; use `--no-provision` only
when provisioning is intentionally unnecessary. Commit and push from that worktree, then open a PR
against `main`. Follow `CONTRIBUTING.md` and `CONSTITUTION.md`; configure the local push safeguard
once per clone with `git config core.hooksPath .githooks`.

## Build, Test, and Development Commands

```bash
uv sync --all-packages                 # install the Python workspace
pnpm --dir apps/web install            # install frontend dependencies
uv run python scripts/dev_all.py       # run APIs on ports 8001-8003 in one process
pnpm --dir apps/web dev                # run the UI on port 3000
uv run pytest -m "not slow"            # quick Python loop
uv run pytest                          # full Python battery, including offline gauntlet tests
uv run ruff check .                    # lint Python
pnpm --dir apps/web lint && pnpm --dir apps/web test && pnpm --dir apps/web build
uv run python evals/runner.py           # deterministic agent evals; must be 100% green
uv run python scripts/check.py         # all CI gates; supports --py-only/--web-only/--skip-build
uv run python scripts/seed.py          # validate changed seed or scenario data
```

The local store starts empty. Once the stack is running, seed it with
`POST localhost:8001/v1/scenarios/weekly_autopilot/reset`. For real-store certification, run
`uv run python -m gauntlet.runner --prepare` before
`uv run python -m gauntlet.runner [--scenario <name>]`. Follow `gauntlet/README.md` because this
requires Shopify mode, the running stack, and a tunnel. Ordinary pytest runs never touch a live
store.

## Coding Style and Web Guidance

Use four spaces in Python, `snake_case` for functions/modules, and `PascalCase` for classes. Ruff
targets Python 3.13 with rules `E`, `F`, `I`, `UP`, and `B`; keep lines near 100 characters.
TypeScript is strict and uses two spaces, `PascalCase` React components, and `useX` hook names.

Before changing `apps/web`, read the generated `apps/web/AGENTS.md` and the bundled Next.js
documentation in `apps/web/node_modules/next/dist/docs/`. The app uses Next.js 16, React 19,
Tailwind 4, Lenis, and GSAP. Pytest and Ruff exclude it; `pnpm --dir apps/web build` is its
TypeScript typecheck.

## Testing and Change Fan-Out

Name Python tests `test_*.py`; pytest uses importlib mode and automatic asyncio handling. Name web
tests `*.test.ts` or `*.test.tsx`. Every behavior change or bug fix needs a focused regression test.
Agent graph, policy, simulator, prompt, or eval changes must also leave `evals/runner.py` 100% green.

Before adding or changing a gateway tool, detector, incident status/directive, or amendable goal
field, read its checklist in `docs/reference.md` and run
`uv run pytest tests/test_registry_sync.py` as a baseline. Run it again after the change. These
changes cross domain enums, runtime registries, deterministic simulation or policy, the fake model,
and web labels. Missing a registration can silently create a no-op, skip local coverage, report a
false merchant status, or leave a connected store unreverted; test volume does not replace checking
every fan-out point.

## Architecture Guardrails

Preserve “the LLM proposes; code controls”: forecasting, detection, policy, execution, idempotency,
and rollback remain deterministic. No raw event may invoke the model. Invalid structured model
output gets one repair attempt; after that the run fails without executing tools.

Keep the hexagonal ports-and-adapters boundary: local and GCP modes use the same business path and
only environment-selected adapters change. Local mode must not import optional GCP or integration
SDKs. Retain `correlation_id`, `root_trigger_id`, and `causation_ref` on persisted artifacts.
Business audit writes are mandatory; telemetry export is best-effort and must never change a
decision.

## Determinism and Integrations

Derive eval expectations from case inputs, never wall-clock time or random IDs. Simulation seeds
represent business identity, not minted run, signal, or incident IDs. Use the business clock for
business-facing timestamps and goal horizons; keep deterministic agent calculations on the injected
platform clock. See `evals/README.md` and the determinism section of the PRD for details.

Shopify and Telegram integrations are default-off, flag-gated deviations. For Shopify, read
`docs/shopify-connection.md` and `docs/shopify-tools.md`; every store write and rollback must reach
the Admin API before its local record. For Telegram, read `docs/telegram-channel.md`; it is outbound
only. Do not assume `.env.example` lists these optional settings—their declarations live in
`packages/platform/margvia_platform/settings.py`.

## Commit and Pull Request Guidelines

Follow Conventional Commits, for example `fix(agent-runtime): reject invalid plans`. PRs should
explain what and why, link the issue or PRD section, list commands actually run, and include
screenshots for UI changes. Never commit `.env`, credentials, generated local state, or real-store
gauntlet reports.
