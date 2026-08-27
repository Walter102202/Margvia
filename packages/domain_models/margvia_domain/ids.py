"""Canonical artifact ID generation.

Implements the locked cross-cutting contract from the build plan:
``new_id(prefix)`` returns ``f"{prefix}_{uuid4().hex[:12]}"`` and the prefix must
belong to the shared prefix registry so every service mints identically-shaped IDs.
"""

from typing import Final
from uuid import uuid4

#: Concept name -> ID prefix (locked contract, build plan "ID conventions").
ID_PREFIXES: Final[dict[str, str]] = {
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

VALID_PREFIXES: Final[frozenset[str]] = frozenset(ID_PREFIXES.values())


def new_id(prefix: str) -> str:
    """Return a new artifact ID ``{prefix}_{12 hex chars}`` for a registered prefix.

    Raises:
        ValueError: if ``prefix`` is not part of the shared prefix registry.
    """
    if prefix not in VALID_PREFIXES:
        raise ValueError(
            f"Unknown ID prefix {prefix!r}; registered prefixes: {sorted(VALID_PREFIXES)}"
        )
    return f"{prefix}_{uuid4().hex[:12]}"


def prefix_for(concept: str) -> str:
    """Return the registered prefix for a concept name (e.g. ``"incident" -> "inc"``)."""
    try:
        return ID_PREFIXES[concept]
    except KeyError as exc:
        raise ValueError(
            f"Unknown ID concept {concept!r}; registered concepts: {sorted(ID_PREFIXES)}"
        ) from exc
