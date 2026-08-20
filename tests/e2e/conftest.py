"""Session-scoped scenario executions for the e2e suite (build plan Task 5.2).

Each committed scenario is driven exactly once per test session through the
real ScenarioEngine on the in-process service trio (see ``_runner``); the
parametrized ``outcome`` fixture fans the seven individual scenarios out over
every PRD section 25 definition-of-done test, and ``weekly`` drives the
integrated seven-day autopilot for the PRD section 5 demo-goal assertions.
"""

from __future__ import annotations

import asyncio

import pytest

from ._runner import ScenarioResult, drive_scenario

#: The seven individual signal scenarios (PRD section 14 / build plan Task 4.1).
SCENARIO_IDS = [
    "inventory_risk",
    "conversion_drop",
    "margin_risk",
    "campaign_failure",
    "bundle_opportunity",
    "overstock",
    "checkout_friction",
]

WEEKLY_ID = "weekly_autopilot"

_CACHE: dict[str, ScenarioResult] = {}


def _run(scenario_id: str) -> ScenarioResult:
    if scenario_id not in _CACHE:
        _CACHE[scenario_id] = asyncio.run(drive_scenario(scenario_id))
    return _CACHE[scenario_id]


@pytest.fixture(scope="session", params=SCENARIO_IDS)
def outcome(request: pytest.FixtureRequest) -> ScenarioResult:
    """One fully executed individual scenario (reset -> activate -> play -> drain)."""
    return _run(request.param)


@pytest.fixture(scope="session")
def weekly() -> ScenarioResult:
    """The fully executed integrated seven-day autopilot scenario."""
    return _run(WEEKLY_ID)
