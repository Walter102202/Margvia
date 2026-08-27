"""Tool ``replace_bundle_product``: replace one bundle component (PRD section 17).

Preconditions (section 17 table "Substitute valid and stocked"):

- the bundle exists and contains ``old_sku``;
- ``new_sku`` is not already part of the bundle;
- the substitute product exists, is active and has available stock (> 0).

Mutates ``bundles/{bundle_id}`` and emits ``storefront.layout_changed``. The
inverse operation restores ``product_skus`` only, so fields other actions
legitimately change before a late rollback survive it.
"""

from margvia_domain.business_clock import business_now

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import ReplaceBundleProductParams
from .common import (
    BUNDLES,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    available_stock,
    require,
    require_active_product_by_sku,
    resolve_expected_version,
)

EVENT_TYPE = "storefront.layout_changed"


async def apply(inp: ApplyInput) -> ApplyOutput:
    params = inp.params
    assert isinstance(params, ReplaceBundleProductParams)

    bundle = await inp.store.get(BUNDLES, params.bundle_id)
    require(
        bundle is not None,
        "BUNDLE_EXISTS",
        f"no bundle {params.bundle_id!r}",
        bundle_id=params.bundle_id,
    )
    assert bundle is not None
    skus: list[str] = list(bundle.get("product_skus", []))
    require(
        params.old_sku in skus,
        "OLD_SKU_IN_BUNDLE",
        f"sku {params.old_sku!r} is not part of bundle {params.bundle_id!r}",
        bundle_id=params.bundle_id,
        old_sku=params.old_sku,
        product_skus=skus,
    )
    require(
        params.new_sku not in skus,
        "NEW_SKU_NOT_IN_BUNDLE",
        f"sku {params.new_sku!r} is already part of bundle {params.bundle_id!r}",
        bundle_id=params.bundle_id,
        new_sku=params.new_sku,
    )
    await require_active_product_by_sku(inp.store, inp.store_id, params.new_sku)
    as_of = await business_now(inp.store, inp.store_id, inp.clock.now())
    stock = await available_stock(
        inp.store,
        params.new_sku,
        as_of=as_of,
        authority=inp.inventory_authority,
    )
    require(
        stock > 0,
        "SUBSTITUTE_STOCKED",
        f"substitute sku {params.new_sku!r} has no available stock",
        new_sku=params.new_sku,
        available=stock,
    )

    new_skus = [params.new_sku if sku == params.old_sku else sku for sku in skus]
    expected = resolve_expected_version(bundle, inp.expected_resource_version)
    data = {**strip_meta(bundle), "product_skus": new_skus}
    version = await inp.store.put(BUNDLES, params.bundle_id, data, expected_version=expected)
    after = await inp.store.get(BUNDLES, params.bundle_id) or data

    return ApplyOutput(
        before_state=bundle,
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            restore_operation(BUNDLES, params.bundle_id, {"product_skus": skus}),
            note=f"restore {params.old_sku} in bundle {params.bundle_id}",
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[params.bundle_id, params.old_sku, params.new_sku],
                payload={
                    "bundle_id": params.bundle_id,
                    "old_sku": params.old_sku,
                    "new_sku": params.new_sku,
                    "product_skus": new_skus,
                    "change": "bundle_product_replaced",
                },
            )
        ],
        constraint_evaluation={"substitute_stocked": {"new_sku": params.new_sku, "available": stock}},
    )
