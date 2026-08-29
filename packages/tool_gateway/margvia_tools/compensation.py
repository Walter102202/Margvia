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

#: Writer methods a rollback payload may name. A payload is data read back from
#: the action ledger days after it was written, so the set of things it can ask
#: the store to do is closed here rather than resolved by name at rollback time.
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
    }
)


def strip_meta(doc: dict[str, Any]) -> dict[str, Any]:
    """Return ``doc`` without the store-managed ``_version`` / ``_updated_at`` fields."""
    return {key: value for key, value in doc.items() if key not in META_FIELDS}


def restore_operation(collection: str, doc_id: str, restore: dict[str, Any]) -> dict[str, Any]:
    """Build one restore operation for a rollback payload."""
    return {"collection": collection, "doc_id": doc_id, "restore": strip_meta(restore)}


def store_inverse(method: str, **kwargs: Any) -> dict[str, Any]:
    """One call that undoes this action in the merchant's real store.

    Recorded as data — a method name from :data:`INVERTIBLE_IN_STORE` and its
    arguments — rather than as a closure, because the payload is persisted on
    the ledger and may be replayed days later by a different process than the
    one that built it.
    """
    if method not in INVERTIBLE_IN_STORE:
        raise ValueError(f"{method!r} is not an invertible store operation")
    return {"method": method, "kwargs": kwargs}


def build_rollback_payload(
    *operations: dict[str, Any],
    note: str = "",
    store_inverses: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the rollback payload persisted on a successful action-ledger record.

    ``store_inverses`` is what makes a rollback true in real-store mode: without
    it, undoing a decision would restore Margvia's model of the shop while
    leaving the shop itself changed — the console would say the price went back
    and the storefront would still show the new one.
    """
    payload = {"kind": ROLLBACK_KIND, "operations": list(operations), "note": note}
    if store_inverses:
        payload["store_inverses"] = list(store_inverses)
    return payload


def rollback_idempotency_key(action_id: str) -> str:
    """Idempotency key for a manual/verifier rollback of ``action_id``.

    Keyed on the original action so an action can be rolled back at most once.
    """
    return f"rollback:{action_id}"


def compensation_idempotency_key(action_id: str) -> str:
    """Idempotency key for the automatic plan compensation of ``action_id``."""
    return f"compensate:{action_id}"
