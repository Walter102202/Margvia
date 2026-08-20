"""Shared helpers for domain-model tests."""

import json
from typing import Any

import pytest


def _exact_round_trip(model_cls: Any, raw_json: str) -> Any:
    """Parse verbatim PRD JSON and assert model_dump(mode="json") equals it exactly."""
    raw = json.loads(raw_json)
    obj = model_cls.model_validate(raw)
    dumped = obj.model_dump(mode="json")
    assert dumped == raw, f"round-trip mismatch for {model_cls.__name__}: {dumped} != {raw}"
    return obj


def _preserving_round_trip(model_cls: Any, raw_json: str, allowed_extra: set[str]) -> Any:
    """Assert every verbatim field survives the round trip; extras limited to defaults."""
    raw = json.loads(raw_json)
    obj = model_cls.model_validate(raw)
    dumped = obj.model_dump(mode="json")
    for key, value in raw.items():
        assert key in dumped, f"{model_cls.__name__} dropped field {key!r}"
        assert dumped[key] == value, (
            f"{model_cls.__name__} altered field {key!r}: {dumped[key]!r} != {value!r}"
        )
    extras = set(dumped) - set(raw)
    assert extras <= allowed_extra, f"unexpected extra fields in dump: {extras - allowed_extra}"
    return obj


@pytest.fixture
def exact_round_trip():
    return _exact_round_trip


@pytest.fixture
def preserving_round_trip():
    return _preserving_round_trip
