"""Tool ``set_featured_product``: change the hero/featured item (PRD section 17).

Precondition (section 17 table "Product active"): the product exists and is
active.

Mutates ``stores/{store_id}`` (``storefront.featured_product_id``; the
``featured_ids`` block is owned by ``reorder_storefront`` and left untouched)
and emits ``storefront.layout_changed``. The inverse operation restores
``storefront.featured_product_id`` only — restore dicts merge recursively, so
sibling storefront keys other tools own survive a late rollback.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import SetFeaturedProductParams
from .common import (
    PRODUCTS,
    STORES,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    load_store_doc,
    require,
    resolve_expected_version,
)

EVENT_TYPE = "storefront.layout_changed"


async def apply(inp: ApplyInput) -> ApplyOutput:
    params = inp.params
    assert isinstance(params, SetFeaturedProductParams)

    product = await inp.store.get(PRODUCTS, params.product_id)
    require(
        product is not None,
        "PRODUCT_EXISTS",
        f"no product {params.product_id!r}",
        product_id=params.product_id,
    )
    assert product is not None
    require(
        bool(product.get("active")),
        "PRODUCT_ACTIVE",
        f"product {params.product_id!r} is not active",
        product_id=params.product_id,
        active=product.get("active"),
    )

    store_doc = await load_store_doc(inp.store, inp.store_id)
    storefront = store_doc["storefront"]
    previous = storefront.get("featured_product_id")

    expected = resolve_expected_version(store_doc, inp.expected_resource_version)
    data = {
        **strip_meta(store_doc),
        "storefront": {**storefront, "featured_product_id": params.product_id},
    }
    version = await inp.store.put(STORES, inp.store_id, data, expected_version=expected)
    after = await inp.store.get(STORES, inp.store_id) or data

    return ApplyOutput(
        before_state=store_doc,
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            restore_operation(
                STORES, inp.store_id, {"storefront": {"featured_product_id": previous}}
            ),
            note=f"restore featured product to {previous!r}",
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[inp.store_id, params.product_id],
                payload={
                    "featured_product_id": params.product_id,
                    "previous_featured_product_id": previous,
                    "change": "featured_product_set",
                },
            )
        ],
        constraint_evaluation={"product_active": True},
    )
