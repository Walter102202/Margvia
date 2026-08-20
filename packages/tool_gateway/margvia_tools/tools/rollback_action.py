"""Tool ``rollback_action``: restore the captured before-state (PRD section 17).

Preconditions (section 17 table "Valid rollback payload"): the referenced
action exists, completed with status ``SUCCESS`` and carries a non-empty
rollback payload (see :mod:`margvia_tools.compensation` for the payload shape).

The tool merges the stored ``restore`` fields back through the optimistic-
concurrency ``patch``. The merge is field-scoped on purpose: a restore payload
names only the fields the action itself changed, so state that legitimately
moved on afterwards (accrued campaign ``spend``, for instance) survives the
rollback instead of being clobbered by a stale whole-document snapshot. It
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

from margvia_platform.ports import DocumentStore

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


async def apply_restore_operations(
    store: DocumentStore, operations: list[dict[str, Any]]
) -> list[RestoreResult]:
    """Merge every ``restore`` payload back, returning before/after per operation.

    ``patch`` (not ``put``) so fields absent from the payload keep their current
    values; a restore payload is the inverse of what the action changed, not a
    snapshot of the whole document. Each write asserts the version read
    immediately before it, so a change racing this loop surfaces as
    :class:`margvia_platform.ports.VersionConflictError`.
    """
    results: list[RestoreResult] = []
    for operation in operations:
        collection = str(operation["collection"])
        doc_id = str(operation["doc_id"])
        restore = dict(operation["restore"])
        current = await store.get(collection, doc_id)
        version = await store.patch(
            collection, doc_id, restore, expected_version=doc_version(current)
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
