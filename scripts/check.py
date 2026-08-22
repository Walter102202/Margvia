"""Run every gate this repository requires, in order, with one command.

This is the single verification entrypoint behind CONSTITUTION.md section 4
(definition of done), and the exact battery CI runs on every pull request
(``.github/workflows/ci.yml``). If the two ever disagree, this file wins — fix
the workflow.

Usage::

    uv run python scripts/check.py               # everything (~4 min)
    uv run python scripts/check.py --py-only     # ruff + pytest
    uv run python scripts/check.py --web-only    # web lint + test + build
    uv run python scripts/check.py --skip-build  # everything except the web build

Notes:

- ``uv run pytest`` already executes the agent evals end to end
  (``tests/test_evals_runner.py`` invokes ``evals/runner.py`` as a subprocess),
  so there is no separate evals step here.
- Steps run sequentially and stop at the first failure; the summary with
  per-step durations is printed either way.
- Requires ``uv`` and ``pnpm`` on PATH — the same two tools the README
  quickstart installs. Plain ``python scripts/check.py`` works as well as
  ``uv run``.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

Step = tuple[str, list[str]]


def build_steps(py: bool, web: bool, web_build: bool) -> list[Step] | None:
    uv = shutil.which("uv")
    pnpm = shutil.which("pnpm")
    if py and uv is None:
        print("check: `uv` is not on PATH (https://docs.astral.sh/uv/).", file=sys.stderr)
        return None
    if web and pnpm is None:
        print("check: `pnpm` is not on PATH (https://pnpm.io/).", file=sys.stderr)
        return None

    steps: list[Step] = []
    if py:
        steps.append(("ruff", [uv, "run", "ruff", "check", "."]))
        steps.append(("pytest (incl. evals)", [uv, "run", "pytest"]))
    if web:
        steps.append(("web lint", [pnpm, "--dir", "apps/web", "lint"]))
        steps.append(("web test", [pnpm, "--dir", "apps/web", "test"]))
        if web_build:
            steps.append(("web build", [pnpm, "--dir", "apps/web", "build"]))
    return steps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--py-only", action="store_true", help="Only ruff + pytest.")
    scope.add_argument("--web-only", action="store_true", help="Only web lint + test + build.")
    parser.add_argument("--skip-build", action="store_true", help="Skip the web production build.")
    args = parser.parse_args(argv)

    steps = build_steps(
        py=not args.web_only,
        web=not args.py_only,
        web_build=not args.skip_build,
    )
    if steps is None:
        return 1

    results: list[tuple[str, float, int]] = []
    for name, cmd in steps:
        print(f"\n=== {name}", flush=True)
        started = time.monotonic()
        code = subprocess.run(cmd, cwd=REPO_ROOT, check=False).returncode
        results.append((name, time.monotonic() - started, code))
        if code != 0:
            break

    print("\n--- check summary ---")
    for name, seconds, code in results:
        status = "ok" if code == 0 else f"FAILED (exit {code})"
        print(f"  {name:<22} {seconds:6.1f}s  {status}")
    ran = {name for name, _, _ in results}
    for name, _ in steps:
        if name not in ran:
            print(f"  {name:<22}      -  skipped (earlier failure)")
    return results[-1][2] if results else 0


if __name__ == "__main__":
    raise SystemExit(main())
