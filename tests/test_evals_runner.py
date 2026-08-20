"""Smoke test for the agent eval runner (build plan Task 5.3).

The contract under test is the CLI itself: ``uv run python evals/runner.py
--backend fake`` must exit 0 with every curated case passing and write the
JSON report to ``evals/out/report.json``. The suites' semantics are exercised
by the cases; this test only pins the green-on-fake guarantee.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNNER = REPO_ROOT / "evals" / "runner.py"
REPORT = REPO_ROOT / "evals" / "out" / "report.json"

SUITES = ("diagnosis", "planning", "policy_compliance", "tool_trajectories")


def test_eval_runner_exits_zero_on_fake_backend():
    result = subprocess.run(
        [sys.executable, str(RUNNER), "--backend", "fake"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"

    report = json.loads(REPORT.read_text(encoding="utf-8"))
    assert report["backend"] == "fake"
    assert report["total"] > 0
    assert report["passed"] == report["total"]
    # Every suite ran with its minimum curated coverage (>= 6 cases each).
    for suite in SUITES:
        assert report["suites"][suite]["total"] >= 6, suite
        assert report["suites"][suite]["passed"] == report["suites"][suite]["total"]
