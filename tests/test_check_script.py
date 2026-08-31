"""``scripts/check.py`` — the gate runner's lane semantics.

The script runs the gates as concurrent lanes; what must hold is that a lane
stops at its first failure, a buffered lane keeps its output for the end, and
the exit code is the first failure's, never a later step's success.
"""

from __future__ import annotations

import importlib.util
import io
import sys
from pathlib import Path

import pytest

CHECK = Path(__file__).resolve().parents[1] / "scripts" / "check.py"


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("margvia_check_script", CHECK)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # dataclasses resolves the defining module through sys.modules at class
    # creation time, so the module must be registered before exec.
    sys.modules["margvia_check_script"] = module
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        sys.modules.pop("margvia_check_script", None)


def _py(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def test_sizing_scales_with_the_machine_and_caps_at_eight(check) -> None:
    big = check.sizing(22, {})
    assert (big.pytest_workers, big.concurrent_lanes) == (8, True)
    small = check.sizing(4, {})
    assert (small.pytest_workers, small.concurrent_lanes) == (2, False)
    starved = check.sizing(2, {})  # what GitHub's ubuntu runner reports
    assert (starved.pytest_workers, starved.concurrent_lanes) == (1, False)
    assert check.sizing(1, {}).pytest_workers == 1


def test_one_worker_means_plain_serial_pytest(check) -> None:
    def pytest_cmd(workers: int) -> list[str]:
        lanes = check.build_lanes(py=True, web=False, web_build=False, pytest_workers=workers)
        assert lanes is not None
        return lanes[0][1][1]

    assert "-n" not in pytest_cmd(1)
    assert pytest_cmd(8)[-2:] == ["-n", "8"]
    assert "pytest serial" in check.sizing(2, {}).describe()
    assert "pytest -n 8" in check.sizing(22, {}).describe()


def test_sizing_can_be_pinned_by_the_environment(check) -> None:
    pinned = check.sizing(
        4, {"MARGVIA_CHECK_PYTEST_WORKERS": "6", "MARGVIA_CHECK_CONCURRENT_LANES": "1"}
    )
    assert (pinned.pytest_workers, pinned.concurrent_lanes) == (6, True)
    assert check.sizing(22, {"MARGVIA_CHECK_CONCURRENT_LANES": "0"}).concurrent_lanes is False


def test_a_lane_stops_at_its_first_failure_and_keeps_the_output(check) -> None:
    lane = [
        ("one", _py("print('first')")),
        ("two", _py("import sys; print('boom'); sys.exit(3)")),
        ("three", _py("print('never')")),
    ]
    results = check.run_lane(lane, live=False)
    assert [result.name for result in results] == ["one", "two"]
    assert results[0].code == 0 and "first" in results[0].output
    assert results[1].code == 3 and "boom" in results[1].output


def test_main_reports_the_first_failure_across_lanes(check, monkeypatch, capfd) -> None:
    lanes = [
        [("py ok", _py("print('python lane')"))],
        [
            ("web fail", _py("import sys; print('web broke'); sys.exit(7)")),
            ("web build", _py("print('never built')")),
        ],
    ]
    monkeypatch.setattr(check, "build_lanes", lambda **_: lanes)
    monkeypatch.setenv("MARGVIA_CHECK_CONCURRENT_LANES", "1")

    code = check.main([])

    out = capfd.readouterr().out
    assert code == 7
    assert "web broke" in out  # the buffered lane's output is printed at the end
    assert "never built" not in out
    assert "web build" in out and "skipped (earlier failure in this lane)" in out
    assert "wall" in out


@pytest.mark.parametrize("concurrent", ["1", "0"])
def test_main_is_green_when_every_lane_is_green(check, monkeypatch, capfd, concurrent) -> None:
    lanes = [[("a", _py("print('a')"))], [("b", _py("print('b')"))]]
    monkeypatch.setattr(check, "build_lanes", lambda **_: lanes)
    monkeypatch.setenv("MARGVIA_CHECK_CONCURRENT_LANES", concurrent)

    assert check.main([]) == 0
    out = capfd.readouterr().out
    assert out.count("  ok") == 2
    assert "lanes " + ("concurrent" if concurrent == "1" else "serial") in out


def test_buffered_output_does_not_crash_on_a_windows_console_encoding(check) -> None:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252", newline="")

    check.write_output(stream, "vitest passed ✓\n")
    stream.flush()

    assert raw.getvalue().decode("cp1252") == "vitest passed ?\n"
