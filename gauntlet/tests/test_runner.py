"""The verdict and the selection: nothing can be certified by running nothing."""

import json

import pytest

from gauntlet._api import GauntletError
from gauntlet.evidence import freeze_bundle
from gauntlet.runner import SCENARIO_NAMES, build_parser, run, verdict_for


def _scenario(*checks: bool) -> dict:
    return {
        "name": "scenario",
        "stimulus": "REAL",
        "checks": [(f"check {i}", ok, "") for i, ok in enumerate(checks)],
        "observations": {},
    }


def test_every_registered_scenario_is_an_accepted_name() -> None:
    args = build_parser().parse_args(["--scenario", *SCENARIO_NAMES])

    assert args.scenario == SCENARIO_NAMES


async def test_unknown_scenario_name_is_rejected_before_anything_runs(
    monkeypatch, capsys
) -> None:
    def never(*args, **kwargs):
        raise AssertionError("settings were loaded for a run that must not start")

    monkeypatch.setattr("gauntlet.runner.load_settings", never)

    with pytest.raises(SystemExit) as exit_info:
        await run(["--scenario", "flash_sale_rush", "stockout_clif"])

    assert exit_info.value.code == 2
    stderr = capsys.readouterr().err
    assert "stockout_clif" in stderr
    for name in SCENARIO_NAMES:  # the usage error names what would have been accepted
        assert name in stderr


def test_bare_scenario_flag_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as exit_info:
        build_parser().parse_args(["--scenario"])

    assert exit_info.value.code == 2


def test_verdict_certified_only_when_every_check_of_at_least_one_scenario_passed() -> None:
    assert verdict_for([_scenario(True, True)]) == "CERTIFIED"
    assert verdict_for([_scenario(True), _scenario(True, False)]) == "FINDINGS"


def test_an_empty_run_is_never_certified() -> None:
    # all([]) is True: without this rule a selection that ran nothing was CERTIFIED.
    assert verdict_for([]) == "NO_CHECKS"
    assert verdict_for([{"name": "silent", "stimulus": "REAL", "checks": []}]) == "NO_CHECKS"


def test_evidence_refuses_to_freeze_a_certification_of_nothing(tmp_path) -> None:
    empty_run = {"certification": {"verdict": "CERTIFIED", "scenarios": []}}
    no_report = {"certification": None}

    for bundle in (empty_run, no_report):
        with pytest.raises(GauntletError, match="certifies nothing"):
            freeze_bundle(bundle, tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_evidence_freezes_a_certification_with_checks(tmp_path) -> None:
    bundle = {
        "certification": {"verdict": "CERTIFIED", "scenarios": [_scenario(True)]},
        "incidents": [],
        "decisions": [],
    }

    path = freeze_bundle(bundle, tmp_path)

    assert path.parent == tmp_path
    assert path.name.endswith("-certified.json")
    assert json.loads(path.read_text())["certification"]["verdict"] == "CERTIFIED"
