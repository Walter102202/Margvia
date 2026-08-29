"""Tool ``set_featured_product``: change the hero/featured item (PRD section 17).

Precondition (section 17 table "Product active"): the product exists and is
active.

Mutates ``stores/{store_id}`` (``storefront.featured_product_id``; the
``featured_ids`` block is owned by ``reorder_storefront`` and left untouched)
and emits ``storefront.layout_changed``. The inverse operation restores
``storefront.featured_product_id`` only — restore dicts merge recursively, so
sibling storefront keys other tools own survive a late rollback.

In real-store mode the hero reaches the store first (``write_through``):
Shopify has no hero field, so leading the storefront means moving that one
product to the front of the ``frontpage`` collection, whose manual order is the
featured row (``margvia_domain.shopify_map``,
``stores.storefront.featured_ids``) — the rest of that order keeps its
positions under it, because ``reorder_storefront`` owns the block in the store
as well. A rollback reverses the store first, from the document the rollback
restores (``margvia_tools.shopify.reversal``): the restored
``featured_product_id`` leads the collection again, the rest of the order
keeping its positions under it. What it does not take back is the new hero's
membership of the collection, and a storefront that named no hero — or whose
previous hero has since left the catalog — has no lead to restore: the
projection emits nothing, the rollback receipt says why, and the local restore
proceeds.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import SetFeaturedProductParams
from .common import (
    PRODUCTS,
    STORES,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    commit,
    load_store_doc,
    read_back,
    require,
    resolve_expected_version,
    write_through,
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

    lead = [str(product["sku"])]
    previous_product = await inp.store.get(PRODUCTS, previous) if previous else None
    previous_lead = [str(previous_product["sku"])] if previous_product else []

    expected = resolve_expected_version(store_doc, inp.expected_resource_version)
    data = {
        **strip_meta(store_doc),
        "storefront": {**storefront, "featured_product_id": params.product_id},
    }

    receipt = await write_through(inp, lambda writer: writer.reorder_featured(lead))
    version = await commit(
        inp,
        STORES,
        inp.store_id,
        data,
        expected,
        undo_external=(
            (lambda writer: writer.reorder_featured(previous_lead)) if previous_lead else None
        ),
    )
    after = await read_back(inp, STORES, inp.store_id, data, version)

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
        constraint_evaluation={
            "product_active": True,
            **({"shopify": receipt} if receipt else {}),
        },
    )
