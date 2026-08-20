"""Rollback payload construction and compensation identity helpers.

Every mutating tool captures the full before-state of the document it changes
and stores an inverse operation in its action-ledger record so the effect can
be undone later — either by :meth:`margvia_tools.executor.ToolGateway.rollback_action`
(manual / verifier-driven rollback) or by plan compensation when a later step
fails (PRD section 17 "Multi-step execution").

Rollback payload shape (persisted on the ``actions`` ledger record)::

    {
        "kind": "restore_state",
        "operations": [
            {"collection": "<collection>", "doc_id": "<doc id>", "restore": {<full doc>}}
        ],
        "note": "<human-readable summary of the inverse operation>"
    }

``restore`` is the document exactly as it should be written back, WITHOUT the
store-managed ``_version`` / ``_updated_at`` fields (the store re-stamps them
on write). Creations (``create_bundle``, ``create_campaign``) are reversed by
restoring the created document with ``status: "paused"`` — the catalog has no
delete operation, and pausing is the PRD section 17 reversal for created resources.
"""

from typing import Any

#: Store-managed metadata fields, never part of a restore document.
META_FIELDS: frozenset[str] = frozenset({"_version", "_updated_at"})

ROLLBACK_KIND = "restore_state"


def strip_meta(doc: dict[str, Any]) -> dict[str, Any]:
    """Return ``doc`` without the store-managed ``_version`` / ``_updated_at`` fields."""
    return {key: value for key, value in doc.items() if key not in META_FIELDS}


def restore_operation(collection: str, doc_id: str, restore: dict[str, Any]) -> dict[str, Any]:
    """Build one restore operation for a rollback payload."""
    return {"collection": collection, "doc_id": doc_id, "restore": strip_meta(restore)}


def build_rollback_payload(*operations: dict[str, Any], note: str = "") -> dict[str, Any]:
    """Build the rollback payload persisted on a successful action-ledger record."""
    return {"kind": ROLLBACK_KIND, "operations": list(operations), "note": note}


def rollback_idempotency_key(action_id: str) -> str:
    """Idempotency key for a manual/verifier rollback of ``action_id``.

    Keyed on the original action so an action can be rolled back at most once.
    """
    return f"rollback:{action_id}"


def compensation_idempotency_key(action_id: str) -> str:
    """Idempotency key for the automatic plan compensation of ``action_id``."""
    return f"compensate:{action_id}"
