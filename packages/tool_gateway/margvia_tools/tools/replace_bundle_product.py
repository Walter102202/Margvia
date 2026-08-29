"""Tool ``replace_bundle_product``: replace one bundle component (PRD section 17).

Preconditions (section 17 table "Substitute valid and stocked"):

- the bundle exists and contains ``old_sku``;
- ``new_sku`` is not already part of the bundle;
- the substitute product exists, is active and has available stock (> 0).

Mutates ``bundles/{bundle_id}`` and emits ``storefront.layout_changed``. The
inverse operation restores ``product_skus`` only, so fields other actions
legitimately change before a late rollback survive it.

In real-store mode the swap reaches the store first (``write_through``): the
buy-X-get-Y discount ``create_bundle`` opened for this bundle is moved to the
new members. Every member but the last sits on the buy side and the last on
the get side, and the substitute takes the old member's position, so the one
side that member sat on is sent and the other is left untouched. Its
percentage is recomputed from what the new members cost bought separately
(``margvia_tools.bundle_pricing``), because a substitute priced differently
changes what the bundle price saves (``margvia_domain.shopify_map``,
``bundles.product_skus``). The discount is addressed by the id
``create_bundle`` kept on the bundle document as ``external_discount_id``; a
bundle that carries none swaps locally and completely, the same rule
``pause_bundle`` follows. A local version conflict moves the discount back to
the previous members at the previous depth, because a swap that never
committed here must not leave the merchant's offer pointing at the substitute.
A rollback reverses the store first, from the document the rollback restores
(``margvia_tools.shopify.reversal``): the restored ``product_skus`` are the
members the discount is moved back to, at the depth they imply.
"""

from margvia_domain.business_clock import business_now

from ..bundle_pricing import bundle_depth
from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import ReplaceBundleProductParams
from .common import (
    BUNDLES,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    available_stock,
    commit,
    get_product_by_sku,
    read_back,
    require,
    require_active_product_by_sku,
    resolve_expected_version,
    write_through,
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
    substitute = await require_active_product_by_sku(inp.store, inp.store_id, params.new_sku)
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
    # The depth Shopify shows travels with the members: the same bundle price
    # saves a different share against a substitute priced differently. A
    # member whose product is gone from the catalog cannot be priced and does
    # not count, on either side of the swap.
    products = {params.new_sku: substitute}
    for sku in skus:
        product = await get_product_by_sku(inp.store, inp.store_id, sku)
        if product is not None:
            products[sku] = product
    bundle_price = float(bundle.get("bundle_price") or 0.0)
    depth_before = bundle_depth([products[sku] for sku in skus if sku in products], bundle_price)
    depth_after = bundle_depth([products[sku] for sku in new_skus if sku in products], bundle_price)

    expected = resolve_expected_version(bundle, inp.expected_resource_version)
    data = {**strip_meta(bundle), "product_skus": new_skus}
    discount_gid = str(bundle.get("external_discount_id") or "")

    receipt = None
    if discount_gid:
        receipt = await write_through(
            inp,
            lambda writer: writer.update_bundle_discount(
                discount_gid, skus_before=skus, skus_after=new_skus, discount_pct=depth_after
            ),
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
            else lambda writer: writer.update_bundle_discount(
                discount_gid, skus_before=new_skus, skus_after=skus, discount_pct=depth_before
            )
        ),
    )
    after = await read_back(inp, BUNDLES, params.bundle_id, data, version)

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
        constraint_evaluation={
            "substitute_stocked": {"new_sku": params.new_sku, "available": stock},
            "bundle_discount": {"discount_pct": depth_after},
            # Only a real-store run has a store discount to speak of: the
            # simulated row must not name an id the simulation never touched.
            **(
                {
                    "store_discount": (
                        {"discount_id": discount_gid}
                        if discount_gid
                        else {
                            "skipped": (
                                "this bundle carries no store discount; the swap is local only"
                            )
                        }
                    )
                }
                if inp.shopify is not None
                else {}
            ),
            **({"shopify": receipt} if receipt else {}),
        },
    )
