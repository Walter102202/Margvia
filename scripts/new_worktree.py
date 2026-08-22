"""Create a branch and its worktree under ``.worktrees/`` in one command.

Margvia is developed one branch per change, each in its own worktree, and
nothing is committed on ``main`` (see CONTRIBUTING.md). This script encodes that
convention: the branch is cut from ``origin/main`` and checked out into
``.worktrees/<last segment of the branch name>``.

Usage (from anywhere inside the repository)::

    uv run python scripts/new_worktree.py feat/brand-mark
    #  branch feat/brand-mark  ->  .worktrees/brand-mark

    uv run python scripts/new_worktree.py chore/repo-workflow --dir workflow
    uv run python scripts/new_worktree.py fix/stockout --base main --no-fetch

Options::

    --dir NAME      Directory under .worktrees/ (default: last branch segment).
    --base REF      Start point for the new branch (default: origin/main).
    --no-fetch      Skip the `git fetch` that refreshes the base ref first.
    --no-provision  Create the worktree only; print the provisioning steps.

The new branch is created with ``--no-track``: its upstream is set by the first
``git push -u origin <branch>``, so ``git push`` can never resolve to ``main``
and ``git status`` does not report the branch as "ahead of origin/main".

A fresh worktree starts without ``.venv``, ``apps/web/node_modules`` and
``.env`` (all three are git-ignored), so by default this script provisions it
to be immediately usable: it copies ``.env`` from the main checkout (if one
exists) and runs ``uv sync --all-packages`` and ``pnpm --dir apps/web install``
inside the new worktree. ``--no-provision`` skips that and prints the steps
instead; a provisioning failure is a warning, never a lost worktree.

Creating the worktree only calls ``git``; provisioning shells out to ``uv`` and
``pnpm`` when they are on PATH. Nothing is imported from the Python workspace,
so plain ``python scripts/new_worktree.py`` works as well as ``uv run``.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

WORKTREES_DIR = ".worktrees"
DEFAULT_BASE = "origin/main"


def _git(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def _fail(message: str) -> int:
    print(f"new_worktree: {message}", file=sys.stderr)
    return 1


def main_worktree_root() -> Path | None:
    """Root of the MAIN worktree, even when called from inside another worktree.

    ``--git-common-dir`` is the shared ``.git`` directory of the whole
    repository, so its parent is the main checkout — which is where
    ``.worktrees/`` lives.
    """
    result = _git("rev-parse", "--path-format=absolute", "--git-common-dir")
    if result.returncode != 0:
        return None
    return Path(result.stdout.strip()).parent


def provision(root: Path, target: Path) -> list[str]:
    """Make the fresh worktree usable; return any steps that still need a human.

    ``.venv``, ``apps/web/node_modules`` and ``.env`` are git-ignored, so a new
    worktree has none of them. Copy the env file and run the two installs here
    so the first ``pytest``/``pnpm`` inside the worktree just works.
    """
    pending: list[str] = []

    env_file = root / ".env"
    if env_file.is_file():
        shutil.copy2(env_file, target / ".env")
        print("  copied .env from the main checkout")

    for tool, args in (
        ("uv", ["sync", "--all-packages"]),
        ("pnpm", ["--dir", "apps/web", "install"]),
    ):
        command = f"{tool} {' '.join(args)}"
        exe = shutil.which(tool)
        if exe is None:
            print(f"new_worktree: warning: {tool} is not on PATH.", file=sys.stderr)
            pending.append(command)
            continue
        print(f"  {command} ...", flush=True)
        if subprocess.run([exe, *args], cwd=target, check=False).returncode != 0:
            print(f"new_worktree: warning: {command!r} failed.", file=sys.stderr)
            pending.append(command)
    return pending


def create(branch: str, directory: str, base: str, fetch: bool, do_provision: bool) -> int:
    root = main_worktree_root()
    if root is None:
        return _fail("not inside a git repository.")

    if _git("check-ref-format", f"refs/heads/{branch}").returncode != 0:
        return _fail(f"{branch!r} is not a valid branch name.")

    target = root / WORKTREES_DIR / directory
    if target.exists():
        return _fail(f"{target} already exists — pick another name, or work in that one.")

    if _git("show-ref", "--verify", "--quiet", f"refs/heads/{branch}", cwd=root).returncode == 0:
        return _fail(
            f"branch {branch!r} already exists. Check it out into a worktree with:\n"
            f"  git worktree add {WORKTREES_DIR}/{directory} {branch}"
        )

    if fetch and base.startswith("origin/"):
        fetched = _git("fetch", "origin", base.removeprefix("origin/"), cwd=root)
        if fetched.returncode != 0:
            print(
                f"new_worktree: warning: could not fetch {base} "
                f"({fetched.stderr.strip() or 'no detail'}); using the local copy.",
                file=sys.stderr,
            )

    if _git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}", cwd=root).returncode != 0:
        return _fail(f"base ref {base!r} does not exist.")

    added = _git(
        "worktree",
        "add",
        "--no-track",
        "-b",
        branch,
        str(target),
        base,
        cwd=root,
    )
    if added.returncode != 0:
        return _fail(added.stderr.strip() or "git worktree add failed.")

    print(f"Worktree {target} on branch {branch} (from {base}).")
    pending = (
        provision(root, target)
        if do_provision
        else ["copy .env from the main checkout (if you use one)", "uv sync --all-packages",
              "pnpm --dir apps/web install"]
    )
    print(f"  cd {target}")
    for step in pending:
        print(f"  {step}")
    print(f"  git push -u origin {branch}    # first push; then open a PR against main")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("branch", help="Branch name, e.g. feat/brand-mark.")
    parser.add_argument(
        "--dir",
        dest="directory",
        default=None,
        help="Directory under .worktrees/ (default: last segment of the branch name).",
    )
    parser.add_argument(
        "--base",
        default=DEFAULT_BASE,
        help=f"Start point for the new branch (default: {DEFAULT_BASE}).",
    )
    parser.add_argument(
        "--no-fetch",
        dest="fetch",
        action="store_false",
        help="Skip refreshing the base ref from origin first.",
    )
    parser.add_argument(
        "--no-provision",
        dest="provision",
        action="store_false",
        help="Skip copying .env and installing dependencies; print the steps instead.",
    )
    args = parser.parse_args(argv)

    branch = args.branch.strip().strip("/")
    if not branch:
        return _fail("branch name is empty.")
    directory = args.directory or branch.rsplit("/", 1)[-1]
    return create(branch, directory, args.base, args.fetch, args.provision)


if __name__ == "__main__":
    raise SystemExit(main())
