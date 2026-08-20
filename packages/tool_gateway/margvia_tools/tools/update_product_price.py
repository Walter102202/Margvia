"""Tool ``update_product_price``: change a SKU's list price (PRD section 17).

Preconditions (section 17 table "Within price-change and margin limits"):

- product with the SKU exists and is active;
- ``new_price >= unit_cost`` (structural non-negative-margin floor — the
  goal-specific price-change and margin limits are enforced upstream by the
  policy gate, PRD section 16.3, which runs before any tool call).

Mutates ``products/{product_id}`` and emits ``product.price_changed``. The
inverse operation restores ``price`` only, so fields other actors legitimately
change before a late rollback (``discount_pct``, ``unit_cost``) survive it.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import UpdateProductPriceParams
from .common import (
    PRODUCTS,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    require,
    require_active_product_by_sku,
    resolve_expected_version,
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
    expected = resolve_expected_version(product, inp.expected_resource_version)
    data = {**strip_meta(product), "price": params.new_price}
    version = await inp.store.put(PRODUCTS, product_id, data, expected_version=expected)
    after = await inp.store.get(PRODUCTS, product_id) or data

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
        },
    )
