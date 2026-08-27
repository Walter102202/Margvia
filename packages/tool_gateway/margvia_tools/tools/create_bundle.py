"""Tool ``create_bundle``: create a product bundle (PRD section 17).

Preconditions (section 17 table "Valid products, stock and margin"):

- ``bundle_id`` (when supplied) is not already taken;
- every component SKU exists, is active and has available stock (> 0);
- ``bundle_price >= sum(unit_cost)`` of the components (non-negative margin).

Creates ``bundles/{bundle_id}`` (shape: :class:`margvia_domain.entities.Bundle`)
and emits ``storefront.layout_changed``. The inverse operation pauses the
created bundle — it restores ``status`` only (there is no delete tool; pausing
is the PRD section 17 reversal for creations), so fields later actions
legitimately changed (a ``replace_bundle_product`` component swap, for
instance) survive the rollback.
"""

from margvia_domain.business_clock import business_now
from margvia_domain.entities import Bundle
from margvia_domain.ids import new_id

from ..compensation import build_rollback_payload, restore_operation
from ..params import CreateBundleParams
from .common import (
    BUNDLES,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    available_stock,
    require,
    require_active_product_by_sku,
)

EVENT_TYPE = "storefront.layout_changed"


async def apply(inp: ApplyInput) -> ApplyOutput:
    params = inp.params
    assert isinstance(params, CreateBundleParams)

    bundle_id = params.bundle_id or new_id("bnd")
    existing = await inp.store.get(BUNDLES, bundle_id)
    require(
        existing is None,
        "BUNDLE_ID_AVAILABLE",
        f"bundle {bundle_id!r} already exists",
        bundle_id=bundle_id,
    )

    total_unit_cost = 0.0
    stock_by_sku: dict[str, int] = {}
    as_of = await business_now(inp.store, inp.store_id, inp.clock.now())
    for sku in params.product_skus:
        product = await require_active_product_by_sku(inp.store, inp.store_id, sku)
        total_unit_cost += float(product["unit_cost"])
        stock = await available_stock(
            inp.store,
            sku,
            as_of=as_of,
            authority=inp.inventory_authority,
        )
        stock_by_sku[sku] = stock
        require(
            stock > 0,
            "PRODUCT_STOCKED",
            f"sku {sku!r} has no available stock",
            sku=sku,
            available=stock,
        )
    require(
        params.bundle_price >= total_unit_cost,
        "BUNDLE_MARGIN_NON_NEGATIVE",
        f"bundle price {params.bundle_price} is below total unit cost {total_unit_cost}",
        bundle_price=params.bundle_price,
        total_unit_cost=total_unit_cost,
    )

    doc = Bundle(
        bundle_id=bundle_id,
        store_id=inp.store_id,
        name=params.title,
        product_skus=list(params.product_skus),
        bundle_price=params.bundle_price,
        status="active",
        created_at=inp.clock.now(),
    ).model_dump(mode="json")
    expected = inp.expected_resource_version if inp.expected_resource_version is not None else 0
    version = await inp.store.put(BUNDLES, bundle_id, doc, expected_version=expected)
    after = await inp.store.get(BUNDLES, bundle_id) or doc

    return ApplyOutput(
        before_state={},
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            restore_operation(BUNDLES, bundle_id, {"status": "paused"}),
            note=f"pause created bundle {bundle_id}",
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[bundle_id, *params.product_skus],
                payload={
                    "bundle_id": bundle_id,
                    "title": params.title,
                    "product_skus": list(params.product_skus),
                    "bundle_price": params.bundle_price,
                    "change": "bundle_created",
                },
            )
        ],
        constraint_evaluation={
            "products_active_and_stocked": stock_by_sku,
            "bundle_margin_non_negative": {
                "bundle_price": params.bundle_price,
                "total_unit_cost": total_unit_cost,
            },
        },
    )
