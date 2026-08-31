"""Tests for the agent eval runner (build plan Task 5.3).

The contract under test is twofold: the CLI itself (``uv run python
evals/runner.py --backend fake`` must exit 0 with every curated case passing
and write the JSON report to ``evals/out/report.json``), and the strict case
loader — a typo'd key in a case file must fail loudly at load time, never
degrade into a silently-dropped check (a false PASS).
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
RUNNER = REPO_ROOT / "evals" / "runner.py"
REPORT = REPO_ROOT / "evals" / "out" / "report.json"

#: Minimum curated coverage per suite. Six for the decision suites; the
#: morning brief is one short prose stage whose whole contract is three
#: situations — on pace, behind pace, budget nearly exhausted.
MINIMUM_CASES = {
    "diagnosis": 6,
    "planning": 6,
    "policy_compliance": 6,
    "tool_trajectories": 6,
    "incident_directives": 6,
    "morning_brief": 3,
}
SUITES = tuple(MINIMUM_CASES)


@pytest.fixture(scope="module")
def runner():
    """The runner imported as a module (it is a script, not a workspace package)."""
    spec = importlib.util.spec_from_file_location("margvia_eval_runner", RUNNER)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # dataclasses resolves the defining module through sys.modules at class
    # creation time, so the module must be registered before exec.
    sys.modules["margvia_eval_runner"] = module
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.modules.pop("margvia_eval_runner", None)


BASE_CASE = {
    "suite": "planning",
    "case_id": "pl_900_fixture",
    "title": "loader fixture",
    "input": {"context": {}},
    "expected": {"schema": "PlanSet"},
}

DIRECTIVE_CASE = {
    "suite": "incident_directives",
    "case_id": "id_900_fixture",
    "title": "directive loader fixture",
    "input": {"source_text": "Why was this blocked?", "context": {}},
    "expected": {"schema": "DirectiveCompilation", "status": "READY"},
}


def _write_case(root: Path, data: dict) -> None:
    cases_dir = root / str(data["suite"]) / "cases"
    cases_dir.mkdir(parents=True)
    (cases_dir / "case.json").write_text(json.dumps(data), encoding="utf-8")


def test_load_cases_rejects_a_typoed_expected_key(tmp_path: Path, runner) -> None:
    _write_case(
        tmp_path,
        {**BASE_CASE, "expected": {"schema": "PlanSet", "selected_tool": ["create_bundle"]}},
    )
    with pytest.raises(ValueError, match="selected_tool"):
        runner.load_cases("planning", root=tmp_path)


def test_load_cases_rejects_a_typoed_context_key(tmp_path: Path, runner) -> None:
    _write_case(tmp_path, {**BASE_CASE, "input": {"context": {"trigger_typo": "signal"}}})
    with pytest.raises(ValueError, match="trigger_typo"):
        runner.load_cases("planning", root=tmp_path)


def test_directive_cases_reject_unknown_context_keys(tmp_path: Path, runner) -> None:
    _write_case(
        tmp_path,
        {**DIRECTIVE_CASE, "input": {"source_text": "Explain it", "context": {"waiver": True}}},
    )
    with pytest.raises(ValueError, match="waiver"):
        runner.load_cases("incident_directives", root=tmp_path)


def test_planning_cases_accept_excluded_tools_and_prior_outcomes(tmp_path: Path, runner) -> None:
    """The PRD 15.4 outcome-memory keys are planning-suite vocabulary."""
    _write_case(
        tmp_path,
        {
            **BASE_CASE,
            "input": {"context": {"prior_outcomes": []}},
            "expected": {"schema": "PlanSet", "excluded_tools": ["update_product_price"]},
        },
    )
    assert runner.load_cases("planning", root=tmp_path)


def test_excluded_tools_stays_a_planning_only_key(tmp_path: Path, runner) -> None:
    _write_case(
        tmp_path,
        {
            **BASE_CASE,
            "suite": "tool_trajectories",
            "expected": {"schema": "PlanSet", "excluded_tools": ["update_product_price"]},
        },
    )
    with pytest.raises(ValueError, match="excluded_tools"):
        runner.load_cases("tool_trajectories", root=tmp_path)


def test_proposed_steps_stays_a_planning_only_key(tmp_path: Path, runner) -> None:
    """Parameter-level presence is a proposal check; trajectories pin the
    selected plan's exact ordered tools instead."""
    wanted = [{"tool": "update_product_status", "parameters": {"active": False}}]
    _write_case(
        tmp_path,
        {**BASE_CASE, "expected": {"schema": "PlanSet", "proposed_steps": wanted}},
    )
    assert runner.load_cases("planning", root=tmp_path)
    _write_case(
        tmp_path / "trajectories",
        {
            **BASE_CASE,
            "suite": "tool_trajectories",
            "expected": {"schema": "PlanSet", "proposed_steps": wanted},
        },
    )
    with pytest.raises(ValueError, match="proposed_steps"):
        runner.load_cases("tool_trajectories", root=tmp_path / "trajectories")


def test_load_cases_rejects_an_empty_expected_block(tmp_path: Path, runner) -> None:
    _write_case(tmp_path, {**BASE_CASE, "expected": {}})
    with pytest.raises(ValueError, match="must check something"):
        runner.load_cases("planning", root=tmp_path)


def test_all_committed_cases_pass_strict_validation(runner) -> None:
    for suite in SUITES:
        assert runner.load_cases(suite), f"suite {suite} loaded no cases"


def test_vertex_eval_uses_its_own_global_model_location(monkeypatch, runner) -> None:
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "margvia-demo")
    monkeypatch.delenv("GOOGLE_CLOUD_LOCATION", raising=False)

    with patch("google.auth.default", return_value=(object(), "margvia-demo")):
        model = runner.build_model("vertex")

    assert model.client_kwargs["location"] == "global"
    assert "GOOGLE_CLOUD_LOCATION" not in os.environ


def test_build_sim_config_keeps_the_catalog_as_the_authority_on_active(runner) -> None:
    """The case's ``sim_config`` is the seed config and the catalog rows are the
    product documents, merged the way LoadContext merges them
    (``merge_product_economics``): the authored economics win, ``active`` is the
    document's live state — a seed entry must not put a paused product back on
    sale in the eval while production keeps it parked."""
    row = {**runner.DEFAULT_CATALOG[0], "active": False}
    sku = row["sku"]
    config = runner.build_sim_config(
        [row], {"sku_economics": {sku: {"unit_price": 40.0, "unit_cost": 12.0}}}
    )
    assert config.sku_economics[sku].unit_price == 40.0
    assert config.sku_economics[sku].active is False
    assert config.product_id_to_sku[row["product_id"]] == sku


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
    # Every suite ran with its minimum curated coverage.
    for suite, minimum in MINIMUM_CASES.items():
        assert report["suites"][suite]["total"] >= minimum, suite
        assert report["suites"][suite]["passed"] == report["suites"][suite]["total"]
