"""Run every gate this repository requires, with one command.

This is the single verification entrypoint behind CONSTITUTION.md section 4
(definition of done), and the exact battery CI runs on every pull request
(``.github/workflows/ci.yml``). If the two ever disagree, this file wins — fix
the workflow.

Usage::

    uv run python scripts/check.py               # everything (~1.5 min)
    uv run python scripts/check.py --py-only     # ruff + pytest
    uv run python scripts/check.py --web-only    # web lint + test + build
    uv run python scripts/check.py --skip-build  # everything except the web build

How it runs:

- The gates form two independent lanes — Python (ruff, then pytest) and web
  (lint, then test, then build). Within a lane the steps run in order and
  stop at the first failure; the summary with per-step durations and the wall
  time is printed either way.
- Parallelism is sized to the machine (``sizing``): pytest runs on xdist
  workers, and the two lanes run concurrently only when there are cores to
  spare. Both knobs can be pinned with ``MARGVIA_CHECK_PYTEST_WORKERS`` and
  ``MARGVIA_CHECK_CONCURRENT_LANES`` (``1``/``0``); the chosen values are
  printed first so a CI log shows what ran.
- When lanes run concurrently the first one streams to the terminal; every
  other lane is buffered and printed in full once all lanes finish, so two
  processes never interleave on one screen. A buffered failure is therefore
  reported at the end, not the moment it happens.
- Plain ``uv run pytest`` stays serial on purpose: worker start-up costs more
  than a single test.
- ``uv run pytest`` already executes the agent evals end to end
  (``tests/test_evals_runner.py`` invokes ``evals/runner.py`` as a subprocess),
  so there is no separate evals step here.
- Requires ``uv`` and ``pnpm`` on PATH — the same two tools the README
  quickstart installs. Plain ``python scripts/check.py`` works as well as
  ``uv run``.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

REPO_ROOT = Path(__file__).resolve().parents[1]

Step = tuple[str, list[str]]
Lane = list[Step]


@dataclass(frozen=True)
class Sizing:
    cpu_count: int
    pytest_workers: int
    concurrent_lanes: bool

    def describe(self) -> str:
        pytest = f"pytest -n {self.pytest_workers}" if self.pytest_workers > 1 else "pytest serial"
        lanes = "concurrent" if self.concurrent_lanes else "serial"
        return f"{self.cpu_count} cpus -> {pytest}, lanes {lanes}"


def sizing(cpu_count: int, env: dict[str, str]) -> Sizing:
    """Size the parallelism to the machine, unless the environment pins it.

    Every xdist worker pays the workspace import and redrives the
    session-scoped scenario fixtures its tests need, so workers stop paying
    for themselves well before one-per-core. Measured, full gate:

    - 22 cores (Windows): pytest alone 129 s serial, 84 s on 8 workers, 115 s
      on 22; the whole gate 232 s serial, 95 s with 8 workers and concurrent
      lanes.
    - GitHub's ubuntu runner (reports 2 cpus): 156 s serial, 163 s with 2
      workers + concurrent lanes, 149 s with 4 + concurrent, 261 s with 8 +
      concurrent. Nothing beats serial there beyond run-to-run noise, so a
      starved machine gets the plain serial battery — one worker means no
      ``-n`` at all.
    """
    workers = max(1, min(8, cpu_count // 2))
    concurrent = cpu_count >= 8
    if (pinned := env.get("MARGVIA_CHECK_PYTEST_WORKERS")) is not None:
        workers = max(1, int(pinned))
    if (pinned := env.get("MARGVIA_CHECK_CONCURRENT_LANES")) is not None:
        concurrent = pinned.strip() == "1"
    return Sizing(cpu_count=cpu_count, pytest_workers=workers, concurrent_lanes=concurrent)


@dataclass(frozen=True)
class StepResult:
    name: str
    seconds: float
    code: int
    output: str | None  # captured stdout+stderr of a buffered step; None when streamed


def write_output(stream: TextIO, value: str) -> None:
    """Write buffered tool output even when the console cannot encode Unicode."""
    writer = stream.write
    try:
        writer(value)
    except UnicodeEncodeError:
        encoding = getattr(stream, "encoding", None) or "utf-8"
        writer(value.encode(encoding, errors="replace").decode(encoding))


def build_lanes(py: bool, web: bool, web_build: bool, *, pytest_workers: int) -> list[Lane] | None:
    uv = shutil.which("uv")
    pnpm = shutil.which("pnpm")
    if py and uv is None:
        print("check: `uv` is not on PATH (https://docs.astral.sh/uv/).", file=sys.stderr)
        return None
    if web and pnpm is None:
        print("check: `pnpm` is not on PATH (https://pnpm.io/).", file=sys.stderr)
        return None

    lanes: list[Lane] = []
    if py:
        pytest = [uv, "run", "pytest"]
        if pytest_workers > 1:
            pytest += ["-n", str(pytest_workers)]
        lanes.append(
            [
                ("ruff", [uv, "run", "ruff", "check", "."]),
                ("pytest (incl. evals)", pytest),
            ]
        )
    if web:
        lane: Lane = [
            ("web lint", [pnpm, "--dir", "apps/web", "lint"]),
            ("web test", [pnpm, "--dir", "apps/web", "test"]),
        ]
        if web_build:
            lane.append(("web build", [pnpm, "--dir", "apps/web", "build"]))
        lanes.append(lane)
    return lanes


def run_lane(lane: Lane, *, live: bool) -> list[StepResult]:
    """Run one lane's steps in order, stopping at the first failure."""
    results: list[StepResult] = []
    for name, cmd in lane:
        started = time.monotonic()
        if live:
            print(f"\n=== {name}", flush=True)
            proc = subprocess.run(cmd, cwd=REPO_ROOT, check=False)
            output = None
        else:
            proc = subprocess.run(
                cmd,
                cwd=REPO_ROOT,
                check=False,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            output = proc.stdout
        results.append(StepResult(name, time.monotonic() - started, proc.returncode, output))
        if proc.returncode != 0:
            break
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--py-only", action="store_true", help="Only ruff + pytest.")
    scope.add_argument("--web-only", action="store_true", help="Only web lint + test + build.")
    parser.add_argument("--skip-build", action="store_true", help="Skip the web production build.")
    args = parser.parse_args(argv)

    size = sizing(os.cpu_count() or 1, dict(os.environ))
    lanes = build_lanes(
        py=not args.web_only,
        web=not args.py_only,
        web_build=not args.skip_build,
        pytest_workers=size.pytest_workers,
    )
    if lanes is None:
        return 1
    print(f"check: {size.describe()}", flush=True)

    started = time.monotonic()
    if size.concurrent_lanes and len(lanes) > 1:
        with ThreadPoolExecutor(max_workers=len(lanes)) as pool:
            futures = [
                pool.submit(run_lane, lane, live=index == 0) for index, lane in enumerate(lanes)
            ]
            lane_results = [future.result() for future in futures]
    else:
        lane_results = [run_lane(lane, live=True) for lane in lanes]
    wall = time.monotonic() - started

    for results in lane_results:
        for result in results:
            if result.output is not None:
                print(f"\n=== {result.name}", flush=True)
                write_output(sys.stdout, result.output)
                sys.stdout.flush()

    print("\n--- check summary ---")
    exit_code = 0
    for lane, results in zip(lanes, lane_results, strict=True):
        for result in results:
            status = "ok" if result.code == 0 else f"FAILED (exit {result.code})"
            print(f"  {result.name:<22} {result.seconds:6.1f}s  {status}")
            if result.code != 0 and exit_code == 0:
                exit_code = result.code
        for name, _ in lane[len(results) :]:
            print(f"  {name:<22}      -  skipped (earlier failure in this lane)")
    total = sum(result.seconds for results in lane_results for result in results)
    print(f"  {'wall':<22} {wall:6.1f}s  (steps summed: {total:.1f}s)")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
