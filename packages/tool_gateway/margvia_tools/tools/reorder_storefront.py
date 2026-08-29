"""Tool ``reorder_storefront``: change the storefront product ordering (PRD section 17).

Precondition (section 17 table "Product IDs valid"): every id in
``featured_ids`` is the ``product_id`` of an existing active product.

Semantics: ``featured_ids`` becomes ``storefront.featured_ids`` (the promoted
block shown first), and ``storefront.product_order`` is rebuilt as
``featured_ids`` followed by the remaining products in their previous relative
order (products absent from the previous order stay unlisted; the storefront
appends any remainder). Mutates ``stores/{store_id}`` and emits
``storefront.layout_changed``. The inverse operation restores
``storefront.featured_ids``/``storefront.product_order`` only — restore dicts
merge recursively, so sibling storefront keys other tools own survive a late
rollback.

In real-store mode the new order reaches the store first (``write_through``):
the promoted block is the ``frontpage`` collection's manual order, so those
products are joined to that collection and moved into position
(``margvia_domain.shopify_map``, ``stores.storefront.featured_ids``). Shopify
addresses them by SKU, which the products read for the precondition already
carry, so the translation costs no extra read. The tail of ``product_order``
below the promoted block has no Shopify counterpart and stays Margvia's own
bookkeeping. A rollback reverses the store first, from the document the
rollback restores (``margvia_tools.shopify.reversal``): the restored
``featured_ids``, translated to SKUs through the catalog, lead the collection
again. The membership is not undone — products this call joined to the
collection stay members of it behind the restored ones, because Shopify
reorders a collection without removing anything from it — and an id no longer
in Margvia's products is left out of the restored order rather than failing
the rollback. A product still listed whose Shopify link a sync has retired is
not skipped the same way: its SKU is emitted, the writer cannot address it,
and the rollback fails ``EXTERNAL_STORE_REJECTED`` before Margvia's own
documents change.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import ReorderStorefrontParams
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
    assert isinstance(params, ReorderStorefrontParams)

    products = await inp.store.query(PRODUCTS, [("store_id", "==", inp.store_id)])
    active_ids = {str(p["product_id"]) for p in products if p.get("active")}
    unknown = [pid for pid in params.featured_ids if pid not in active_ids]
    require(
        not unknown,
        "PRODUCT_IDS_VALID",
        f"unknown or inactive product ids: {unknown}",
        unknown_ids=unknown,
    )

    store_doc = await load_store_doc(inp.store, inp.store_id)
    storefront = store_doc["storefront"]
    previous_featured: list[str] = list(storefront.get("featured_ids", []))
    previous_order: list[str] = list(storefront.get("product_order", []))
    new_order = list(params.featured_ids) + [
        pid for pid in previous_order if pid not in params.featured_ids
    ]

    sku_by_id = {str(p["product_id"]): str(p["sku"]) for p in products}
    featured_skus = [sku_by_id[pid] for pid in params.featured_ids]
    # Built on every call, simulated mode included, so an id the catalog no
    # longer carries must not raise here.
    previous_skus = [sku_by_id[pid] for pid in previous_featured if pid in sku_by_id]

    expected = resolve_expected_version(store_doc, inp.expected_resource_version)
    data = {
        **strip_meta(store_doc),
        "storefront": {
            **storefront,
            "featured_ids": list(params.featured_ids),
            "product_order": new_order,
        },
    }

    receipt = await write_through(inp, lambda writer: writer.reorder_featured(featured_skus))
    version = await commit(
        inp,
        STORES,
        inp.store_id,
        data,
        expected,
        undo_external=lambda writer: writer.reorder_featured(previous_skus),
    )
    after = await read_back(inp, STORES, inp.store_id, data, version)

    return ApplyOutput(
        before_state=store_doc,
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            restore_operation(
                STORES,
                inp.store_id,
                {
                    "storefront": {
                        "featured_ids": previous_featured,
                        "product_order": previous_order,
                    }
                },
            ),
            note="restore previous storefront ordering",
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[inp.store_id, *params.featured_ids],
                payload={
                    "featured_ids": list(params.featured_ids),
                    "product_order": new_order,
                    "change": "storefront_reordered",
                },
            )
        ],
        constraint_evaluation={
            "product_ids_valid": list(params.featured_ids),
            **({"shopify": receipt} if receipt else {}),
        },
    )
