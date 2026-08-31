# Margvia — Project Constitution

The charter for how work is done in this repository. Read it before your first commit.

It complements, and does not repeat:

- **`Margvia_PRD_v4.0.md`** — what the product must do (the authority).
- **`README.md`** — what Margvia is and how to run it.
- **`docs/architecture.md`** — how it is built.
- **`CLAUDE.md`** — instructions for AI agents working in this repo.

Where this document and one of those disagree about a *fact*, the fact wins and this document is wrong — fix it. Where they disagree about a *rule of work*, this document wins.

---

## 1. What Margvia is

Margvia is a 24/7 autonomous commerce operator for small and medium online stores. The merchant confirms **one** commercial objective with hard boundaries; Margvia then monitors raw commerce events, detects material risk and opportunity with seven deterministic detectors, plans with a Google ADK agent graph, simulates and policy-gates every candidate plan, executes the best feasible plan through fourteen bounded tools, verifies the outcome after an observation window, and maintains, replans or rolls back — recording the full causal history from root trigger to terminal outcome, including model calls, tokens and estimated cost.

**The core invariant: the LLM proposes; code controls.** Forecasts, detector decisions, policy checks, tool execution, idempotency and rollback are deterministic code. **No raw event ever invokes the model** — raw events update state deterministically, and the model is reached only after a detector's materiality gate passes.

Every change to this repo must leave that invariant intact. If a change makes the model responsible for something that is currently deterministic, it is wrong regardless of how well it works.

---

## 2. Non-negotiables

1. **The PRD is the authority.** `Margvia_PRD_v4.0.md` at the repo root. Cite it as "PRD section N" in code, docs, tests and commit messages — the dominant form in the repo (an older minority writes "PRD §N" or bare "PRD N"; all are findable by grepping for `PRD`). `docs/prd-index.md` maps every section number to what it covers.
2. **Deviations from the PRD are documented, never silent.** If the implementation knowingly departs from the spec, the deviation and its reasoning are written down next to the thing that deviates (see the ranking deviation from PRD §16.4, documented in `docs/architecture.md` §3).
3. **The LLM proposes; code controls.** Do not move a deterministic decision — forecast, detector, policy rule, tool execution, idempotency, rollback, ranking — behind a model call.
4. **No raw event invokes the model.** Ever.
5. **`NO_ACTION` is a valid plan.** Doing nothing when nothing creates positive risk-adjusted value is a correct outcome, not a bug.
6. **Every artifact carries its causal envelope** — `correlation_id`, `root_trigger_id`, `causation_ref` (defined in `packages/event_schemas`). A new persisted artifact without them is incomplete.
7. **Every detector evaluation is persisted**, including suppressed ones, with deterministic evidence and a reason code.
8. **Business audit writes are mandatory. Telemetry export is best-effort.** A telemetry failure must never block, delay or alter a business decision; exporters stay wrapped in never-raise guards.
9. **Model cost is computed, not asked.** Cost = response `usage_metadata` × the versioned pricing catalog (`packages/pricing_catalog`). Never an extra LLM call. When usage metadata is missing, record the explicit `USAGE_UNAVAILABLE` status.
10. **Invalid model output gets exactly one repair retry**, then the run is `FAILED_SCHEMA` and **no tools execute**.
11. **Every executed material action carries a rollback payload**, and execution is not completion — the loop closes only at verification.
12. **Determinism of data is load-bearing.** Seed and scenario data are deterministic-seeded. Eval cases derive expectations from case inputs — never wall-clock time, never random ids. If a test or eval can produce two different results on two runs, it is broken.
13. **Local mode and GCP mode run the same code path.** Only adapters swap, selected purely by environment variables. Never branch business logic on the mode, and keep GCP client libraries lazily imported (a test enforces that local mode never imports `google.cloud`).
14. **Nothing leaks.** No hidden chain-of-thought and no full prompt/response body is persisted or displayed by default.
15. **Claims must match implementation** (PRD §7.10). README, docs, the Devpost description and the video may only describe behavior that runs end-to-end. "Pending" is an acceptable status; an overstatement is not.
16. **English.** UI, docs, data and submission materials are English (PRD §8, §33.11). Code, comments and commit messages follow.

---

## 3. Working agreement

### 3.1 Nobody commits to `main`

Every change lands on its own branch. `main` only ever moves by merging a branch.

### 3.2 All work happens in a git worktree

One worktree per unit of work, one branch per worktree, under `.worktrees/<name>`:

```bash
uv run python scripts/new_worktree.py <type>/<name>   # start: branch from origin/main + provision
git worktree remove .worktrees/<name>                 # when merged
```

(The script cuts the branch from `origin/main` with `--no-track` and provisions the
worktree — `.env`, `uv sync`, `pnpm install`. The by-hand equivalent and the reasoning
are in `CONTRIBUTING.md`.)

- `.worktrees/` is **never committed** — keep it excluded (`.gitignore` or `.git/info/exclude`).
- Work only inside your own worktree. Read from the main worktree if you need to; do not write to it.
- Parallel work is normal here: several worktrees are usually checked out at once. `git worktree list` tells you who is where.

### 3.3 Branch naming

`<type>/<short-kebab-description>` — the types in use:

| Prefix | For |
| --- | --- |
| `feat/` | new capability |
| `fix/` | defect repair |
| `chore/` | tooling, deps, repo plumbing |
| `docs/` | documentation only |

One existing branch carries a `codex/` prefix (a tool-generated name, not a fifth type). Use one of the four types above for new work.

### 3.4 Commit messages

Conventional Commits, in the style `git log` already shows:

```
type(scope): imperative, lower-case subject

Body: what changed and why, and the verification actually run.

Co-Authored-By: <agent or person> <email>
```

- Types in use: `feat`, `fix`, `docs`, `chore`, `style`.
- Scope is optional and names the area — e.g. `wf9`, `llm`, `agent-runtime`, `sim+policy`, `web`, `spec`.
- The body is where PRD citations and test evidence go. A commit that says only "fixes" is not acceptable.
- Commits written by an AI agent carry a `Co-Authored-By:` trailer naming the model.

### 3.5 Never

- Never push to `main` directly.
- Never force-push a branch someone else is working from.
- Never `--no-verify`. If a hook fails, fix the cause.

### 3.6 How this is enforced (honestly)

This is now enforced server-side. The account holds GitHub Pro, so branch protection works on this private repository: `main` requires a pull request and an approving review from a code owner (`.github/CODEOWNERS`), and refuses force-pushes and deletion. GitHub itself declines a direct push to `main` — it is no longer a matter of everyone remembering.

The `.githooks/pre-push` hook stays as the first line of defence: it fails locally and instantly, before a rejected push wastes a round trip.

Git does not enable it automatically. **Once per clone:**

```bash
git config core.hooksPath .githooks
```

A clone that skips that step still cannot reach `main` — GitHub refuses the push either way. What it loses is the fast failure: the mistake surfaces after a round trip instead of before it. Run it before your first push.

---

## 4. Definition of done

**Nothing is done because someone says it is.** The command must be run and its output seen. If you did not run it, say so; do not describe it as passing.

The whole battery is one command — the same list CI runs on every PR
(`.github/workflows/ci.yml`):

```bash
uv run python scripts/check.py
```

Per area, that is:

| Your change touches | Run before the branch is done |
| --- | --- |
| any Python | `uv run pytest` and `uv run ruff check .` |
| agent graph, prompts, policy, simulator, eval cases | `uv run python evals/runner.py` — **must be 100% green** |
| `apps/web` | `pnpm --dir apps/web test`, `pnpm --dir apps/web lint` and `pnpm --dir apps/web build` |
| seed or scenario data | `uv run python scripts/seed.py` |

Narrow loops are fine while working (`uv run pytest packages/platform/tests`, or a single test), but the full battery runs before the branch is called finished.

**Keep web tests narrow.** `apps/web` uses Vitest for behavior that benefits from a stable regression check; do not multiply cases around presentation details. A web change is verified by: the relevant tests, lint, production build, and *looking at the running app* (`uv run python scripts/dev_all.py` plus `pnpm --dir apps/web dev`, then `/`, `/console`, `/lab` on :3000).

Other rules:

- A failing test is a blocker, not a footnote. Do not commit on top of a known red test without saying in the commit message exactly which test and why.
- A new behavior arrives with a test. A fixed defect arrives with the test that would have caught it.
- Report outcomes faithfully. "Full battery passed, evals green" is a claim about output you have read.

---

## 5. Conventions that bite

- **Directory name ≠ import name.** `packages/domain_models` imports as `margvia_domain`, `services/commerce_api` as `margvia_commerce`, and so on. The full mapping is the table in `CLAUDE.md` — check it before writing an import.
- **pytest** runs with `asyncio_mode = auto` (async tests need no decorator) and `--import-mode=importlib`; `testpaths` are `packages services tests gauntlet`. `apps` and `infra` are excluded.
- **ruff** targets py313, line length 100 with `E501` ignored, rules `E/F/I/UP/B`, excluding `apps/` and `infra/`. Import order (`I`) is the rule that trips people most often.
- **The seed anchor lives in four places.** The committed 60-day history is anchored at `2026-08-19T00:00:00Z`, repeated as a constant in `scenarios/seed_store/generate.py`, `tests/conftest.py`, `tests/integration/_harness.py` and `evals/runner.py`. Regenerating the seed for a later demo date (`uv run python scenarios/seed_store/generate.py --anchor <ISO-8601>`) means updating all four, or the suite goes red with diffuse arithmetic failures rather than a clear error.
- **`apps/web` is Next.js 16 / React 19**, which has breaking changes. Consult `apps/web/node_modules/next/dist/docs/` before writing app code. The web app has its own `CLAUDE.md` → `AGENTS.md`, regenerated by `next dev`.
- **Scenarios contain raw events only** — one per detector, plus `weekly_autopilot`. Do not encode expected outcomes into a scenario; the pipeline produces them.
