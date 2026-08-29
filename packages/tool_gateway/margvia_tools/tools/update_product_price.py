"""Tool ``update_product_price``: change a SKU's list price (PRD section 17).

Preconditions (section 17 table "Within price-change and margin limits"):

- product with the SKU exists and is active;
- ``new_price >= unit_cost`` (structural non-negative-margin floor — the
  goal-specific price-change and margin limits are enforced upstream by the
  policy gate, PRD section 16.3, which runs before any tool call).

Mutates ``products/{product_id}`` and emits ``product.price_changed``. The
inverse operation restores ``price`` only, so fields other actors legitimately
change before a late rollback (``discount_pct``, ``unit_cost``) survive it.

In real-store mode the price reaches the store first (``write_through``): the
customer-facing price is the list price net of the SKU's standing markdown, and
the struck-through price beside it is the list price itself, which is the pair
Shopify uses to express what Margvia carries in two fields
(``margvia_domain.shopify_map``, ``products.price``). A rollback reverses the
store first, from the document the rollback restores
(``margvia_tools.shopify.reversal``): the pair is rebuilt from the restored
product — the price this rollback puts back, beside the markdown the product
carries at rollback time — so a markdown another action changed after this one
survives the rollback in the store exactly as it survives it here. Nothing
about the store is frozen on the ledger.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import UpdateProductPriceParams
from .common import (
    PRODUCTS,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    commit,
    read_back,
    require,
    require_active_product_by_sku,
    resolve_expected_version,
    write_through,
)

EVENT_TYPE = "product.price_changed"


async def apply(inp: ApplyInput) -> ApplyOutput:
    params = inp.params
    assert isinstance(params, UpdateProductPriceParams)

    product = await require_active_product_by_sku(inp.store, inp.store_id, params.sku)
    unit_cost = float(product["unit_cost"])
    require(
        params.new_price >= unit_cost,
        "MARGIN_NON_NEGATIVE",
        f"new price {params.new_price} is below unit cost {unit_cost} for sku {params.sku!r}",
        sku=params.sku,
        new_price=params.new_price,
        unit_cost=unit_cost,
    )

    product_id = str(product["product_id"])
    old_price = float(product["price"])
    discount_pct = float(product.get("discount_pct", 0.0))
    expected = resolve_expected_version(product, inp.expected_resource_version)
    data = {**strip_meta(product), "price": params.new_price}

    receipt = await write_through(
        inp,
        lambda writer: writer.set_price(
            params.sku, list_price=params.new_price, discount_pct=discount_pct
        ),
    )
    version = await commit(
        inp,
        PRODUCTS,
        product_id,
        data,
        expected,
        undo_external=lambda writer: writer.set_price(
            params.sku, list_price=old_price, discount_pct=discount_pct
        ),
    )
    after = await read_back(inp, PRODUCTS, product_id, data, version)

    return ApplyOutput(
        before_state=product,
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            restore_operation(PRODUCTS, product_id, {"price": old_price}),
            note=f"restore price of {params.sku} to {old_price}",
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[product_id, params.sku],
                payload={
                    "product_id": product_id,
                    "sku": params.sku,
                    "old_price": old_price,
                    "new_price": params.new_price,
                    "change": "price_updated",
                },
            )
        ],
        constraint_evaluation={
            "product_active": True,
            "margin_non_negative": {"new_price": params.new_price, "unit_cost": unit_cost},
            **({"shopify": receipt} if receipt else {}),
        },
    )
