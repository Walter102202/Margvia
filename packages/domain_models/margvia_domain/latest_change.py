"""The one definition of "the latest change Margvia made" (design extension).

Two merchant-facing surfaces answer the same question and must never disagree
about it: the Console's operating summary ("Since activation Margvia made three
changes; latest: …", ``narrative_service.compose_operating_summary``) and the
morning brief the model writes at the end of every daily review
(``margvia_agents.context.morning_brief_context``). They read different
documents — projected decision stories on one side, the goal's action ledger on
the other — so the rule that turns those documents into a count and a "latest"
belongs in exactly one place.

The unit is the **decision**, not the ledger row: one plan that repriced a
product and featured it is one change the merchant made a decision about, an
incident that replanned once is still that one decision, and a
``rollback_action`` row is the undoing of a change rather than a new one. A
decision that executed nothing is not a change at all, whatever its run status
says. That unit is exactly what the Console lists — one row per incident, one
per strategic run — so both sentences count the same things.

Pure: no I/O, no clock, no minted ids, no second copy of the entity-parameter
registry (:mod:`margvia_agents.memory` owns that; the caller may hand this
module a projection through ``entity_ids_for``).
"""

from collections.abc import Callable, Iterable, Mapping
from typing import Any, Final

from pydantic import Field

from ._base import DomainModel

#: Ledger tool whose row reverses a change instead of being one.
ROLLBACK_TOOL: Final[str] = "rollback_action"

#: Spelled-out counts for a merchant sentence; larger numbers read as digits.
#: The goal horizon is a week, so seven is where a count stops being a word a
#: sentence wants spelled out.
COUNT_WORDS: Final[dict[int, str]] = {
    1: "one",
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
}

#: What the sentence falls back to when the caller has no merchant phrase.
DEFAULT_LABEL: Final[str] = "a business change"


def count_word(count: int) -> str:
    """``3 -> "three"``; anything the table does not spell stays a numeral."""
    return COUNT_WORDS.get(count, str(count))


class ExecutedChange(DomainModel):
    """One decision Margvia executed, reduced to what a merchant sentence needs."""

    #: The decision the change belongs to, and the page that explains it: an
    #: incident id, or the ``workflow_run_id`` of an incident-less strategic
    #: run. Two ledger rows sharing it are one change.
    decision_id: str
    #: Business instant the change landed. Empty means it never did — such a
    #: row is carried so callers can project uniformly, and dropped on read.
    at: str = ""
    #: Merchant-facing phrase for the change, supplied by the caller.
    label: str = ""
    tools: list[str] = Field(default_factory=list)
    entity_ids: list[str] = Field(default_factory=list)


def _stamp(doc: Mapping[str, Any]) -> str:
    """When the row landed in business time, falling back to the real clock."""
    for field in ("business_started_at", "started_at"):
        value = doc.get(field)
        if value:
            return str(value)
    return ""


def action_decision_id(doc: Mapping[str, Any]) -> str:
    """Which decision a ledger row belongs to, by the Console's own rule.

    An incident id when the call came out of a detected situation, otherwise
    the ``workflow_run_id`` — the decision id of an incident-less strategic run
    (PRD 9.2 point 5). ``plan_id`` and ``action_id`` are last resorts so the
    projection stays total for a legacy or directed row, and never collapses
    two unrelated calls into one change.

    Grouping by ``plan_id`` instead would count an incident that replanned once
    as two changes while the Console lists it as one decision.
    """
    return (
        str(doc.get("incident_id") or "")
        or str(doc.get("workflow_run_id") or "")
        or str(doc.get("plan_id") or "")
        or str(doc.get("action_id") or "")
    )


def executed_changes_from_actions(
    actions: Iterable[Mapping[str, Any]],
    *,
    entity_ids_for: Callable[[Mapping[str, Any]], Iterable[str]] | None = None,
) -> list[ExecutedChange]:
    """Group the goal's action ledger into one :class:`ExecutedChange` per decision.

    Only ``SUCCESS`` rows count — a decision whose every call failed changed
    nothing — and ``rollback_action`` rows are skipped: the change they reverse
    is already counted, and a rollback is not a second decision.
    """
    grouped: dict[str, ExecutedChange] = {}
    for doc in actions:
        tool = str(doc.get("tool") or "")
        if tool == ROLLBACK_TOOL:
            continue
        if str(doc.get("status") or "") != "SUCCESS":
            continue
        decision_id = action_decision_id(doc)
        if not decision_id:
            continue
        change = grouped.get(decision_id)
        if change is None:
            change = ExecutedChange(decision_id=decision_id)
            grouped[decision_id] = change
        change.at = max(change.at, _stamp(doc))
        if tool and tool not in change.tools:
            change.tools.append(tool)
        for entity_id in entity_ids_for(doc) if entity_ids_for else ():
            text = str(entity_id)
            if text and text not in change.entity_ids:
                change.entity_ids.append(text)
    for change in grouped.values():
        change.tools.sort()
    return sorted(grouped.values(), key=lambda change: (change.at, change.decision_id))


def _landed(changes: Iterable[ExecutedChange]) -> list[ExecutedChange]:
    return [change for change in changes if change.at]


def latest_change(changes: Iterable[ExecutedChange]) -> ExecutedChange | None:
    """The change that landed last, or ``None`` when none ever did."""
    landed = _landed(changes)
    if not landed:
        return None
    return max(landed, key=lambda change: (change.at, change.decision_id))


def changes_made(changes: Iterable[ExecutedChange]) -> tuple[str | None, int]:
    """``(sentence, count)`` over every change that actually reached the store.

    The sentence is the Console's exact wording; ``None`` before the first
    change, so no surface has to phrase "no changes yet" a second way.
    """
    landed = _landed(changes)
    if not landed:
        return None, 0
    count = len(landed)
    latest = max(landed, key=lambda change: (change.at, change.decision_id))
    noun = "change" if count == 1 else "changes"
    label = (latest.label or DEFAULT_LABEL).rstrip(".")
    return f"Since activation Margvia made {count_word(count)} {noun}; latest: {label}.", count
