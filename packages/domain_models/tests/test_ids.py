"""Tests for margvia_domain.ids (locked ID contract)."""

import re

import pytest
from margvia_domain.ids import ID_PREFIXES, VALID_PREFIXES, new_id, prefix_for

EXPECTED_REGISTRY = {
    "event": "evt",
    "goal": "goal",
    "detector_run": "detector",
    "signal": "sig",
    "incident": "inc",
    "plan": "plan",
    "action": "act",
    "verification": "ver",
    "workflow_run": "run",
    "model_call": "llm",
    "correlation": "corr",
    "scenario_run": "scn",
    "tool_call": "tc",
    "order": "ord",
    "session": "ses",
    "checkout": "chk",
    "campaign": "cmp",
    "bundle": "bnd",
    "business_snapshot": "snap",
    "intervention_request": "ireq",
    "merchant_instruction": "minst",
    "goal_amendment": "gamend",
}


def test_registry_matches_locked_contract():
    assert ID_PREFIXES == EXPECTED_REGISTRY
    assert VALID_PREFIXES == frozenset(EXPECTED_REGISTRY.values())


@pytest.mark.parametrize("prefix", sorted(VALID_PREFIXES))
def test_new_id_shape(prefix: str):
    generated = new_id(prefix)
    assert re.fullmatch(rf"{prefix}_[0-9a-f]{{12}}", generated), generated


def test_new_id_uniqueness():
    ids = {new_id("inc") for _ in range(200)}
    assert len(ids) == 200


def test_new_id_rejects_unknown_prefix():
    with pytest.raises(ValueError, match="Unknown ID prefix"):
        new_id("widget")


def test_prefix_for_lookup():
    assert prefix_for("incident") == "inc"
    assert prefix_for("detector_run") == "detector"
    with pytest.raises(ValueError, match="Unknown ID concept"):
        prefix_for("nonexistent")
