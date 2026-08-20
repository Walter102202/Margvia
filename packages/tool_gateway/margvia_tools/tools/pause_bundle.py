"""Tool ``pause_bundle``: stop selling a bundle (PRD section 17).

Precondition (section 17 table): the bundle exists and is currently active.

Mutates ``bundles/{bundle_id}`` (``status -> "paused"``) and emits
``storefront.layout_changed``. The inverse operation restores the previous
(active) ``status`` only, so fields other actions legitimately change before
a late rollback survive it.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import PauseBundleParams
from .common import BUNDLES, ApplyInput, ApplyOutput, EventDraft, require, resolve_expected_version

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
    version = await inp.store.put(BUNDLES, params.bundle_id, data, expected_version=expected)
    after = await inp.store.get(BUNDLES, params.bundle_id) or data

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
        constraint_evaluation={"bundle_active": True},
    )
