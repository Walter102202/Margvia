"""Tool ``pause_bundle``: stop selling a bundle (PRD section 17).

Precondition (section 17 table): the bundle exists and is currently active.

Mutates ``bundles/{bundle_id}`` (``status -> "paused"``) and emits
``storefront.layout_changed``. The inverse operation restores the previous
(active) ``status`` only, so fields other actions legitimately change before
a late rollback survive it.

In real-store mode the pause reaches the store first (``write_through``): the
buy-X-get-Y discount ``create_bundle`` opened for this bundle is deactivated,
which stops the offer without losing it, so the same discount id can be turned
back on (``margvia_domain.shopify_map``, ``bundles.active``). The discount is
addressed by the id ``create_bundle`` kept on the bundle document as
``external_discount_id``. A bundle that carries none — created before Margvia
wrote bundles through, or priced too high to imply a discount at all — has
nothing to switch off in the store, and pausing it here is the whole and
correct change rather than a failure. A local version conflict re-activates the
discount, because a pause that never committed here must not leave the
merchant's bundle offer stopped. A rollback reverses the store first, from the
document the rollback restores (``margvia_tools.shopify.reversal``): the
restored ``status`` is active again, so the same discount is switched back on
— nothing about that call is frozen on the ledger row.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import PauseBundleParams
from .common import (
    BUNDLES,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    commit,
    read_back,
    require,
    resolve_expected_version,
    write_through,
)

EVENT_TYPE = "storefront.layout_changed"


async def apply(inp: ApplyInput) -> ApplyOutput:
    params = inp.params
    assert isinstance(params, PauseBundleParams)

    bundle = await inp.store.get(BUNDLES, params.bundle_id)
    require(
        bundle is not None,
        "BUNDLE_EXISTS",
        f"no bundle {params.bundle_id!r}",
        bundle_id=params.bundle_id,
    )
    assert bundle is not None
    require(
        bundle.get("status") == "active",
        "BUNDLE_ACTIVE",
        f"bundle {params.bundle_id!r} is not active",
        bundle_id=params.bundle_id,
        status=bundle.get("status"),
    )

    expected = resolve_expected_version(bundle, inp.expected_resource_version)
    data = {**strip_meta(bundle), "status": "paused"}
    discount_gid = str(bundle.get("external_discount_id") or "")

    receipt = None
    if discount_gid:
        receipt = await write_through(
            inp, lambda writer: writer.set_discount_active(discount_gid, active=False)
        )
    version = await commit(
        inp,
        BUNDLES,
        params.bundle_id,
        data,
        expected,
        undo_external=(
            None
            if not discount_gid
            else lambda writer: writer.set_discount_active(discount_gid, active=True)
        ),
    )
    after = await read_back(inp, BUNDLES, params.bundle_id, data, version)

    return ApplyOutput(
        before_state=bundle,
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            restore_operation(BUNDLES, params.bundle_id, {"status": bundle["status"]}),
            note=f"reactivate bundle {params.bundle_id}",
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[params.bundle_id],
                payload={"bundle_id": params.bundle_id, "change": "bundle_paused"},
            )
        ],
        constraint_evaluation={
            "bundle_active": True,
            "store_discount": (
                {"discount_id": discount_gid}
                if discount_gid
                else {"skipped": "this bundle carries no store discount; the pause is local only"}
            ),
            **({"shopify": receipt} if receipt else {}),
        },
    )
