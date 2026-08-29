"""Rollback payload construction and compensation identity helpers.

Every mutating tool captures the before-state of the document it changes and
stores an inverse operation in its action-ledger record so the effect can
be undone later — either by :meth:`margvia_tools.executor.ToolGateway.rollback_action`
(manual / verifier-driven rollback) or by plan compensation when a later step
fails (PRD section 17 "Multi-step execution").

Rollback payload shape (persisted on the ``actions`` ledger record)::

    {
        "kind": "restore_state",
        "operations": [
            {"collection": "<collection>", "doc_id": "<doc id>", "restore": {<fields>}}
        ],
        "note": "<human-readable summary of the inverse operation>"
    }

``restore`` holds the fields to merge back, WITHOUT the store-managed
``_version`` / ``_updated_at`` fields (the store re-stamps them on write). A
list field may instead carry a :data:`REMOVE_ITEMS` directive, which drops the
elements the action appended and leaves everything else in the list alone.
:func:`margvia_tools.tools.rollback_action.apply_restore_operations` applies it
with ``patch``, so a payload only needs to name what the action changed and any
field it omits keeps whatever value the document holds at rollback time. Dict
values merge recursively against the current document, so a payload can name a
single key inside a nested section (``stores/{store_id}.storefront``) without
clobbering its siblings. A field valued :data:`AT_ROLLBACK_TIME` is stamped
with the clock at rollback execution time, not payload-build time.
Creations (``create_bundle``, ``create_campaign``) are reversed by pausing the
created resource — the catalog has no delete operation, and pausing is the PRD
section 17 reversal for created resources.
"""

from typing import Any

#: Store-managed metadata fields, never part of a restore document.
META_FIELDS: frozenset[str] = frozenset({"_version", "_updated_at"})

#: Sentinel restore value replaced with the executing clock's ``now()``
#: (ISO-8601) when the rollback is applied. Rollback payloads are built while
#: the original action executes but may run days later (verifier-driven
#: rollbacks wait out the verification window), so a timestamp like
#: ``paused_at`` must not freeze the payload-build instant.
AT_ROLLBACK_TIME = "__at_rollback_time__"

#: Restore directive for a list field: instead of replacing the list, drop ONE
#: element per listed match (a match is a subset of the element's keys). The
#: inverse of an append cannot be a snapshot of the list taken when the action
#: ran — another actor may legitimately append to the same list before the
#: rollback (a second restock of the same SKU), and restoring the old list would
#: silently delete their entries too. Removing one occurrence per recorded item
#: also keeps two identical appends distinguishable by count.
REMOVE_ITEMS = "__remove_items__"

ROLLBACK_KIND = "restore_state"

#: Writer methods a rollback may call in the store. The projection
#: (:mod:`margvia_tools.shopify.reversal`) produces names from this set and
#: nothing else, and a legacy payload's ``store_inverses`` is data read back
#: from the action ledger days after it was written — so the set of things a
#: rollback can ask the store to do is closed here rather than resolved by
#: name at rollback time.
INVERTIBLE_IN_STORE: frozenset[str] = frozenset(
    {
        "set_price",
        "set_product_active",
        "set_inventory",
        "adjust_inventory",
        "set_free_shipping_threshold",
        "set_shop_metafield",
        "upsert_campaign",
        "delete_campaign",
        "reorder_featured",
        "set_discount_active",
        "update_bundle_discount",
        "delete_transfer",
    }
)


def strip_meta(doc: dict[str, Any]) -> dict[str, Any]:
    """Return ``doc`` without the store-managed ``_version`` / ``_updated_at`` fields."""
    return {key: value for key, value in doc.items() if key not in META_FIELDS}


def restore_operation(collection: str, doc_id: str, restore: dict[str, Any]) -> dict[str, Any]:
    """Build one restore operation for a rollback payload."""
    return {"collection": collection, "doc_id": doc_id, "restore": strip_meta(restore)}


def build_rollback_payload(*operations: dict[str, Any], note: str = "") -> dict[str, Any]:
    """Build the rollback payload persisted on a successful action-ledger record.

    A payload names what to restore and nothing about the store. The store
    call a rollback makes is computed from the document it restores
    (:mod:`margvia_tools.shopify.reversal`), because arguments frozen at
    execution time go stale: a markdown changed after the price change would
    be overwritten in the store and kept in the document, which is exactly
    the drift the field map exists to prevent. There is deliberately no way
    to freeze one here — the truth would then live in two places. Rows
    written before the projection existed carry a ``store_inverses`` list
    that only the executor reads, and only for a tool the projection does not
    cover.
    """
    return {"kind": ROLLBACK_KIND, "operations": list(operations), "note": note}


def rollback_idempotency_key(action_id: str) -> str:
    """Idempotency key for a manual/verifier rollback of ``action_id``.

    Keyed on the original action so an action can be rolled back at most once.
    """
    return f"rollback:{action_id}"


def compensation_idempotency_key(action_id: str) -> str:
    """Idempotency key for the automatic plan compensation of ``action_id``."""
    return f"compensate:{action_id}"
