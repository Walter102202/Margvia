---
name: merging-prs
description: Use when Walter explicitly asks to merge one or more open PRs in this repo (github.com/Walter102202/Margvia) — "mergea los PR", "merge #N". Also when a PR merge hits conflicts, a DIRTY/UNKNOWN merge state, missing CI checks, or the local main checkout must be updated after merges.
---

# Merging PRs (Margvia)

## Overview

Merges to `main` happen **only when Walter explicitly asks**, in a defined order, with
verified gates, squash merges, self-service conflict resolution on the PR branch, and no
branch deletion. The agent resolves everything itself except decisions that destroy work.

**Violating the letter of this process is violating the spirit of this process.**

## Hard rules

| Rule | No exceptions for |
| --- | --- |
| Merge ONLY on Walter's explicit request in this conversation | "the PR is obviously ready", "I just opened it and CI is green", "he asked yesterday" |
| Active gh account must be `Walter102202` | "it's probably right" — run `gh auth status` |
| Squash merge (`gh pr merge N --squash`) | "this PR feels like a merge commit" |
| NEVER delete branches (no `--delete-branch`, no `git push --delete`) | "it's merged anyway" — deletion requires Walter's separate authorization |
| NEVER `--admin`, never bypass a failing check | "the failure looks unrelated" |
| NEVER resolve conflicts on `main` or force-push `main` | any situation |
| NEVER discard local modifications; stash with a descriptive message | "it looks like stale generated output" |

## Process

### 1. Preflight

```bash
gh auth status                 # active account MUST be Walter102202
gh pr list --state open        # confirm the set
```

Order: **ascending PR number** (order of opening) unless Walter specified one.
If Walter named specific PRs, touch only those.

### 2. Per PR, in order

```bash
gh pr view N --json mergeable,mergeStateStatus,statusCheckRollup,baseRefName,headRefName
```

- **CI green** (`statusCheckRollup` SUCCESS) → merge.
- **CI absent or skipped** (branch predates `.github/workflows/ci.yml`, empty rollup) →
  run the gates locally on the PR head before merging: worktree on the branch, then
  `uv run python scripts/check.py`. Green → merge. Red → stop, report, do not merge.
- **CI failed or pending** → do not merge; report and wait for Walter.
- Merge: `gh pr merge N --squash`. Then re-check the NEXT PR — after each merge GitHub
  recomputes mergeability; `UNKNOWN` means recomputing: wait ~15s and re-view before
  concluding anything. If still `UNKNOWN` after 3 attempts (~1 min), stop and report —
  don't keep polling.

### 3. Conflicts (`CONFLICTING` / `DIRTY`)

Resolve them yourself, on the PR branch, never on main:

```bash
git worktree add .worktrees/<branch-tail> <branch>   # existing branch: plain worktree add
cd .worktrees/<branch-tail>
git merge origin/main            # resolve conflicts here
uv run python scripts/check.py   # full gates on the resolution
git push                         # updates the PR
```

Then return to step 2 for that PR.

**Generated-file conflicts — never hand-pick hunks:**

| File | Resolution |
| --- | --- |
| `evals/out/report.json` | Regenerate: full `uv run python evals/runner.py` (NEVER `--suite`, it rewrites the report with only that suite) |
| `AGENTS.md` / `apps/web/AGENTS.md` | Take either side, then let `next dev` regenerate; commit what it writes |
| `pnpm-lock.yaml` / `uv.lock` | Take `origin/main`'s side, re-run the install, commit the result |

Judgment conflicts (two real code changes colliding): resolve to preserve BOTH intents,
prove it with `scripts/check.py`, and describe the resolution in the final report. If both
intents genuinely cannot coexist, stop and ask Walter — that is a product decision.

### 4. Update the local main checkout

```bash
git status --short         # look BEFORE touching anything
# dirty tracked file that the incoming commits also touch:
git stash push -m "<file> pre-merge #N" -- <file>
git pull --ff-only origin main
```

`--ff-only` always: local main must never diverge. If it refuses, something is wrong —
investigate, don't `git reset`.

### 5. Report (required, every time)

- PRs merged, in order, with resulting commit SHAs.
- Gate evidence per PR: CI run, or local `scripts/check.py` output.
- Conflicts resolved and how (which files, which rule applied).
- Stashes created (name + how to recover/drop) and branches kept.
- Anything NOT merged and why.

## Red flags — STOP

- About to merge and Walter didn't ask in this conversation.
- About to pass `--delete-branch` or delete anything.
- About to merge with an empty status rollup without having run `scripts/check.py`.
- About to fix a conflict by editing files on `main`.
- About to `git checkout --` / `reset --hard` over a local modification instead of stashing.
- Treating `mergeable: UNKNOWN` as a verdict instead of waiting for recompute.

**All of these mean: stop, re-read the hard rules, report to Walter if blocked.**
