"""Tool ``rollback_action``: restore the captured before-state (PRD section 17).

Preconditions (section 17 table "Valid rollback payload"): the referenced
action exists, completed with status ``SUCCESS`` and carries a non-empty
rollback payload (see :mod:`margvia_tools.compensation` for the payload shape).

The tool merges the stored ``restore`` fields back through the optimistic-
concurrency ``patch``. The merge is field-scoped on purpose: a restore payload
names only the fields the action itself changed, so state that legitimately
moved on afterwards (accrued campaign ``spend``, for instance) survives the
rollback instead of being clobbered by a stale whole-document snapshot. Dict
values merge recursively against the document read at rollback time — the
store's ``patch`` replaces top-level values wholesale, so without the pre-merge
a payload naming one ``storefront`` key would erase its siblings. A field
valued :data:`margvia_tools.compensation.AT_ROLLBACK_TIME` is stamped with the
executing clock's ``now()``, so timestamps like ``paused_at`` reflect when the
rollback ran rather than when the payload was built. It
is executed by :class:`margvia_tools.executor.ToolGateway` both for manual
rollbacks (``rollback_action``) and for automatic plan compensation; each
execution produces its own action-ledger record and span (PRD section 17
"Multi-step execution"). Rollback records themselves carry an empty rollback
payload (section 17: reversibility "N/A").

Emitted child events depend on the restored collection:

- ``products``  -> ``product.price_changed``
- ``campaigns`` -> ``campaign.started`` / ``campaign.paused`` (by restored
  status) or ``campaign.metrics_updated``
- ``inventory`` -> ``inventory.adjusted``
- ``bundles`` / ``stores`` / anything else -> ``storefront.layout_changed``
"""

from dataclasses import dataclass
from typing import Any

from margvia_platform.ports import Clock, DocumentStore

from ..compensation import AT_ROLLBACK_TIME, REMOVE_ITEMS
from .common import doc_version

_RESTORE_EVENT_TYPES: dict[str, str] = {
    "products": "product.price_changed",
    "bundles": "storefront.layout_changed",
    "stores": "storefront.layout_changed",
    "inventory": "inventory.adjusted",
}
_DEFAULT_RESTORE_EVENT = "storefront.layout_changed"


def event_type_for_restore(collection: str, restored: dict[str, Any]) -> str:
    """Deterministic raw event type describing the restore of one document."""
    if collection == "campaigns":
        status = restored.get("status")
        if status == "active":
            return "campaign.started"
        if status == "paused":
            return "campaign.paused"
        return "campaign.metrics_updated"
    return _RESTORE_EVENT_TYPES.get(collection, _DEFAULT_RESTORE_EVENT)


@dataclass
class RestoreResult:
    """Outcome of restoring one document from a rollback operation."""

    collection: str
    doc_id: str
    before: dict[str, Any] | None
    after: dict[str, Any]
    resource_version: int


def _stamp_rollback_time(value: Any, now_iso: str) -> Any:
    """Replace every :data:`AT_ROLLBACK_TIME` sentinel with the execution timestamp."""
    if value == AT_ROLLBACK_TIME:
        return now_iso
    if isinstance(value, dict):
        return {key: _stamp_rollback_time(item, now_iso) for key, item in value.items()}
    return value


def _remove_items(current: Any, matches: Any) -> Any:
    """Drop ONE element of ``current`` per entry in ``matches`` (subset match).

    The inverse of appending to a list. Removing one occurrence per recorded
    item — rather than every match — keeps two identical appends distinguishable
    by count, so rolling back one of them leaves the other in place.
    """
    if not isinstance(current, list) or not isinstance(matches, list):
        return current
    remaining = list(current)
    for match in matches:
        for index, item in enumerate(remaining):
            if isinstance(item, dict) and isinstance(match, dict) and all(
                item.get(key) == value for key, value in match.items()
            ):
                del remaining[index]
                break
    return remaining


def _merge_restore(current: Any, restore: Any) -> Any:
    """Merge one restore value over the document's current value.

    Dicts merge recursively (keys the payload omits keep their current value —
    the field-scoped contract, applied to nested sections like ``storefront``);
    a :data:`REMOVE_ITEMS` directive drops the elements an action appended to a
    list, leaving anything appended since the action alone; any other value
    replaces the current one outright.
    """
    if isinstance(restore, dict) and REMOVE_ITEMS in restore:
        return _remove_items(current, restore[REMOVE_ITEMS])
    if isinstance(restore, dict) and isinstance(current, dict):
        merged = dict(current)
        for key, value in restore.items():
            merged[key] = _merge_restore(current.get(key), value)
        return merged
    return restore


async def apply_restore_operations(
    store: DocumentStore, clock: Clock, operations: list[dict[str, Any]]
) -> list[RestoreResult]:
    """Merge every ``restore`` payload back, returning before/after per operation.

    ``patch`` (not ``put``) so fields absent from the payload keep their current
    values; a restore payload is the inverse of what the action changed, not a
    snapshot of the whole document. Nested dicts are pre-merged against the
    document read here (the store's ``patch`` only merges top-level keys) and
    :data:`AT_ROLLBACK_TIME` sentinels are stamped with ``clock.now()``. Each
    write asserts the version read immediately before it, so a change racing
    this loop surfaces as :class:`margvia_platform.ports.VersionConflictError`.
    """
    now_iso = clock.now().isoformat()
    results: list[RestoreResult] = []
    for operation in operations:
        collection = str(operation["collection"])
        doc_id = str(operation["doc_id"])
        restore = _stamp_rollback_time(dict(operation["restore"]), now_iso)
        current = await store.get(collection, doc_id)
        fields = {
            key: _merge_restore((current or {}).get(key), value)
            for key, value in restore.items()
        }
        version = await store.patch(
            collection, doc_id, fields, expected_version=doc_version(current)
        )
        after = await store.get(collection, doc_id) or restore
        results.append(
            RestoreResult(
                collection=collection,
                doc_id=doc_id,
                before=current,
                after=after,
                resource_version=version,
            )
        )
    return results
