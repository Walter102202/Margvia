# Contributing to Margvia

One rule above all others: **`main` is never written to directly.** Every change
— code, docs, seed data, a one-line typo fix — is developed on its own branch,
in its own worktree, and reaches `main` through a pull request.

The principles behind that rule live in [CONSTITUTION.md](CONSTITUTION.md); this
file is the mechanics.

---

## One-time setup, per clone

```bash
git clone https://github.com/Walter102202/Margvia.git
cd Margvia

git config core.hooksPath .githooks   # <- do not skip this

uv sync --all-packages
pnpm --dir apps/web install
```

`core.hooksPath` is a **local** setting: it is stored in `.git/config`, which is
never cloned, pushed or pulled. Git will not enable the repository's hooks on its
own, so this command has to be run once in every clone, by every person, on
every machine.

Verify it took effect:

```bash
git config --get core.hooksPath      # -> .githooks
```

## What the hook does

`.githooks/pre-push` rejects any push whose destination ref is `refs/heads/main`
— including `git push origin HEAD:main` and a deletion (`git push origin :main`).
Committing locally is untouched; only the push is refused.

**Escape hatch:** `git push --no-verify` skips it. That is for the cases where
`main` legitimately has to move directly — restoring `main` after an accident, or
a repository-administration push agreed with the other maintainers. It is not a
shortcut for landing a change.

## Be honest about the guardrail

- **A collaborator who skips the `core.hooksPath` step is still stopped.** The
  hook lives in the repository and nothing forces a clone to use it, but the
  door it stands in front of is locked server-side. Skipping it costs you the
  early warning, not the guarantee.
- **Server-side enforcement is on.** The account was upgraded to GitHub Pro, so
  branch protection applies to this private repository: `main` takes pull
  requests only, each needs an approving review from a code owner
  (`.github/CODEOWNERS`), and force-pushes and branch deletion are refused.
  "Please don't push to `main`" is now something GitHub itself declines.
- **The hook still earns its place.** It fails locally and instantly, so you
  learn about the mistake before a round trip to GitHub rejects it.
- **Read-only access does not exist here.** A repository owned by a personal
  account cannot grant it — the REST API's `permission` parameter is "only valid
  on organization-owned repositories" — so anyone invited, hackathon judges
  included, arrives with write. The code-owner requirement is what keeps merge
  rights with the maintainers.

## The workflow

### 1. Create a branch and its worktree

```bash
uv run python scripts/new_worktree.py feat/brand-mark
```

That cuts `feat/brand-mark` from `origin/main` (fetching it first), checks it
out into `.worktrees/brand-mark`, and **provisions it**: `.env` is copied from
the main checkout and `uv sync --all-packages` + `pnpm --dir apps/web install`
run inside the new worktree (`.venv`, `node_modules` and `.env` are git-ignored,
so a fresh worktree has none of them until this happens). The last segment of
the branch name is the directory name; `--dir` overrides it, `--base` changes
the start point, `--no-fetch` skips the fetch when offline and `--no-provision`
skips the provisioning and prints the steps instead.

The equivalent by hand:

```bash
git fetch origin main
git worktree add --no-track -b feat/brand-mark .worktrees/brand-mark origin/main
# a hand-made worktree still needs provisioning before any gate can run:
uv sync --all-packages && pnpm --dir apps/web install   # inside the worktree
```

Conventions the script follows:

| | |
| --- | --- |
| Location | `.worktrees/<name>` inside the main checkout (git-ignored) |
| Branch prefixes | `feat/`, `fix/`, `chore/`, `docs/` — matching the commit types |
| Start point | `origin/main` |
| Upstream | none until the first `git push -u origin <branch>` |

The branch is deliberately created with `--no-track`. A branch that tracks
`origin/main` reports itself as "ahead of origin/main" forever and invites a bare
`git push` to aim at `main`; setting the upstream on the first push points it at
its own remote branch instead.

### 2. Work in the worktree

```bash
cd .worktrees/brand-mark
```

A worktree is a full checkout of the repository sharing one `.git`, so all the
usual commands work there and `main` in the main checkout stays untouched while
you work. Everything in [CLAUDE.md](CLAUDE.md) — commands, architecture,
determinism conventions — applies inside it unchanged.

### 3. Commit

Conventional commits, matching the existing history:

```
feat(sim+policy): honest placement economics and a strict-for-target rule 4
fix(wf9): close every confirmed defect from the adversarial re-review of WF8
chore: add project logo
docs(spec): LiteLLM (OpenAI) model backend design
```

Before committing, run the gate battery — one command, the same list CI runs
on every pull request (`.github/workflows/ci.yml`):

```bash
uv run python scripts/check.py   # ruff + pytest (incl. evals) + web lint/test/build, ~1.5 min
```

Narrow loops while iterating are fine (`--py-only`, `--web-only`, `--skip-build`,
or a single `uv run pytest packages/<x>/tests`); the full command runs before
the branch is called finished. The per-area map of what a change requires is
the table in [CONSTITUTION.md](CONSTITUTION.md) §4.

### 4. Push and open a pull request

```bash
git push -u origin feat/brand-mark
gh pr create --base main --fill
```

Review, then merge through GitHub. Never merge locally into `main` and push the
result — that is exactly the push the hook rejects.

### 5. Clean up

```bash
cd ../..                                   # back to the main checkout
git worktree remove .worktrees/brand-mark
git branch -d feat/brand-mark
git worktree prune                         # if a directory was deleted by hand
```

`git worktree list` shows what is currently checked out where.

## Notes for agent sessions

Claude Code sessions read [CLAUDE.md](CLAUDE.md), which states the same rule.
When several agents work in parallel, one worktree per agent is what keeps them
from colliding: they share `.git` (and therefore all refs and objects) but have
independent working trees and independent `HEAD`s.
