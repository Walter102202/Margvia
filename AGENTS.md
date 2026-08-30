# Repository Guidelines

## Project Structure & Module Organization

Margvia is a Python 3.13 `uv` workspace with a Next.js 16 frontend. Reusable domain and infrastructure code lives in `packages/`; deployable FastAPI services live in `services/commerce_api`, `services/signal_worker`, and `services/agent_runtime`. The web application is in `apps/web`. Keep package and service tests beside their owners under `*/tests`; reserve root `tests/` for cross-service integration and end-to-end coverage. Scenario fixtures belong in `scenarios/`, agent cases in `evals/`, deployment code in `infra/`, and design/runbooks in `docs/`. Treat `Margvia_PRD_v3.1.md` as the product authority.

## Build, Test, and Development Commands

```bash
uv sync --all-packages                 # install the Python workspace
pnpm --dir apps/web install            # install frontend dependencies
uv run python scripts/dev_all.py       # run APIs on ports 8001-8003
pnpm --dir apps/web dev                # run the UI on port 3000
uv run pytest                          # run all Python tests
uv run ruff check .                    # lint Python
pnpm --dir apps/web lint && pnpm --dir apps/web test && pnpm --dir apps/web build
uv run python evals/runner.py           # run deterministic agent evals
uv run python scripts/check.py         # every gate in one command (what CI runs)
```

Use `uv run python scripts/seed.py` after changing seed or scenario data.

## Coding Style & Naming Conventions

Use four spaces in Python, `snake_case` for functions/modules, and `PascalCase` for classes. Ruff targets Python 3.13 with rules `E`, `F`, `I`, `UP`, and `B`; keep lines near 100 characters. TypeScript is strict and uses two spaces, `PascalCase` React components, and `useX` hook names. Follow the generated guidance in `apps/web/AGENTS.md` before changing Next.js code.

## Testing Guidelines

Name Python tests `test_*.py`; pytest uses importlib mode and automatic asyncio handling. Name web tests `*.test.ts` or `*.test.tsx`. Every behavior change or bug fix needs a focused regression test. Agent graph, policy, simulator, prompt, or eval changes must also leave `evals/runner.py` 100% green.

## Commit & Pull Request Guidelines

Never work directly on `main`. Create `.worktrees/<name>` with `uv run python scripts/new_worktree.py <type>/<kebab-name>`; use `feat/`, `fix/`, `docs/`, or `chore/`. Follow Conventional Commits, for example `fix(agent-runtime): reject invalid plans`. PRs should explain what and why, link the issue or PRD section, list commands actually run, and include screenshots for UI changes. Never commit `.env`, credentials, or generated local state.

## Architecture Guardrails

Preserve “the LLM proposes; code controls”: forecasting, detection, policy, execution, idempotency, and rollback remain deterministic. No raw event may invoke the model. Keep local and GCP modes on the same business path, and retain causal IDs on persisted artifacts.
