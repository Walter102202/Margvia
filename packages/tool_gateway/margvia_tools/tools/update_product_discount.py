"""Tool ``update_product_discount``: add/change/remove a SKU discount (PRD section 17).

Preconditions (section 17 table "Within discount and margin limits"):

- product with the SKU exists and is active;
- the effective price ``price * (1 - discount_pct)`` stays at or above
  ``unit_cost`` (structural non-negative-margin floor — goal-specific discount
  limits are enforced upstream by the policy gate, PRD section 16.3).

Mutates ``products/{product_id}`` and emits ``product.price_changed`` (the
effective selling price changed). The inverse operation restores
``discount_pct`` only, so fields other actors legitimately change before a
late rollback (``price``, ``unit_cost``) survive it.

In real-store mode the markdown reaches the store first (``write_through``) as
Shopify's price/compareAtPrice pair: the customer pays the list price net of the
new markdown and sees the list price struck through beside it. It is never sent
as a Shopify discount object, which would stack on top of the already
marked-down price at checkout (``margvia_domain.shopify_map``,
``products.discount_pct``). A rollback reverses the store first, from the
document the rollback restores (``margvia_tools.shopify.reversal``): the pair
is rebuilt from the restored product — the markdown this rollback puts back,
against the list price the product carries at rollback time — so a price
another action changed after this one survives the rollback in the store
exactly as it survives it here.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import UpdateProductDiscountParams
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
    assert isinstance(params, UpdateProductDiscountParams)

    product = await require_active_product_by_sku(inp.store, inp.store_id, params.sku)
    price = float(product["price"])
    unit_cost = float(product["unit_cost"])
    effective_price = price * (1 - params.discount_pct)
    require(
        effective_price >= unit_cost,
        "MARGIN_NON_NEGATIVE",
        f"discounted price {effective_price:.4f} is below unit cost {unit_cost} "
        f"for sku {params.sku!r}",
        sku=params.sku,
        effective_price=effective_price,
        unit_cost=unit_cost,
        discount_pct=params.discount_pct,
    )

    product_id = str(product["product_id"])
    old_discount = float(product.get("discount_pct", 0.0))
    expected = resolve_expected_version(product, inp.expected_resource_version)
    data = {**strip_meta(product), "discount_pct": params.discount_pct}

    receipt = await write_through(
        inp,
        lambda writer: writer.set_price(
            params.sku, list_price=price, discount_pct=params.discount_pct
        ),
    )
    version = await commit(
        inp,
        PRODUCTS,
        product_id,
        data,
        expected,
        undo_external=lambda writer: writer.set_price(
            params.sku, list_price=price, discount_pct=old_discount
        ),
    )
    after = await read_back(inp, PRODUCTS, product_id, data, version)

    return ApplyOutput(
        before_state=product,
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            restore_operation(PRODUCTS, product_id, {"discount_pct": old_discount}),
            note=f"restore discount of {params.sku} to {old_discount}",
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[product_id, params.sku],
                payload={
                    "product_id": product_id,
                    "sku": params.sku,
                    "price": price,
                    "old_discount_pct": old_discount,
                    "new_discount_pct": params.discount_pct,
                    "change": "discount_updated",
                },
            )
        ],
        constraint_evaluation={
            "product_active": True,
            "margin_non_negative": {"effective_price": effective_price, "unit_cost": unit_cost},
            **({"shopify": receipt} if receipt else {}),
        },
    )
