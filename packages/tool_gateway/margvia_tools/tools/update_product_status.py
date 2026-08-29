"""Tool ``update_product_status``: stop selling a SKU, or put it back on sale.

The action the rest of the catalog cannot express. Every other inventory lever
dampens demand around a supply constraint (raise the price, drop the bundle,
demote the placement) or resolves it later (``request_restock``); none of them
stops the store from taking an order it cannot fill. When stock cannot cover
the goal's horizon, continuing to sell is not neutral — an oversold order costs
the refund, the support thread and the customer, all of which exceed the margin
the sale would have earned.

Preconditions:

- a product with the SKU exists — deliberately NOT "exists and is active",
  because putting a paused product back on sale is half of what this tool is
  for;
- the call actually changes something. Writing the current value back would
  produce a ledger record, an event and a verification while the store stays
  exactly as it was, so it is rejected here rather than recorded as a change
  that never happened (the ActionPlanner is told never to propose it).

Mutates ``products/{product_id}.active`` and emits
``storefront.layout_changed``: what changed is which products the storefront
offers, which is the same class of change as reordering it or replacing a
bundle member. The inverse operation restores ``active`` only, so a price or
discount another actor legitimately changed before a late rollback survives it.

In real-store mode the change reaches the store first (``write_through``):
Shopify expresses "on sale" as ``Product.status`` (``margvia_domain.shopify_map``,
``products.active``), and the outbound write is ACTIVE or DRAFT — never
ARCHIVED, which no single call can undo, and this tool's whole premise is that
the pause is reversible. A rollback reverses the store first, from the
document the rollback restores (``margvia_tools.shopify.reversal``): the
product's status is written from the restored ``active`` — back on sale, or
drafted again — before Margvia's own document changes, so if the store refuses,
Margvia has not yet claimed the pause was undone. A catalog sync run while the
product was off sale marks its catalog link inactive (the sync reads "inactive"
off the draft itself), so the status write is the one store write that
addresses the SKU through a link of any state (``ShopifyWriter.link``,
``any_status``) — in both directions: putting a product back on sale through
the link the sync drafted, and drafting it again when that publish is rolled
back, when no sync has run in between and the link is still inactive. What
blocks it is a SKU with no link at all.

One precondition exists only in real-store mode: ``SINGLE_VARIANT_PRODUCT``.
``Product.status`` is one field for every variant of a product, and Shopify
has no per-variant availability, so a SKU that is one variant of a
multi-variant product cannot be drafted or published alone — the write would
move its siblings with it, which is not what the agent decided. The tool asks
the writer for the SKU's siblings (``ShopifyWriter.sibling_skus``, links of
any state) and refuses, naming them, before the store is touched.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import UpdateProductStatusParams
from .common import (
    PRODUCTS,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    commit,
    get_product_by_sku,
    read_back,
    require,
    resolve_expected_version,
    write_through,
)

EVENT_TYPE = "storefront.layout_changed"


async def apply(inp: ApplyInput) -> ApplyOutput:
    params = inp.params
    assert isinstance(params, UpdateProductStatusParams)

    product = await get_product_by_sku(inp.store, inp.store_id, params.sku)
    require(
        product is not None,
        "PRODUCT_EXISTS",
        f"no product with sku {params.sku!r}",
        sku=params.sku,
    )
    assert product is not None
    was_active = bool(product.get("active"))
    require(
        was_active != params.active,
        "STATUS_CHANGES",
        f"product {params.sku!r} is already {'on sale' if was_active else 'off sale'}",
        sku=params.sku,
        active=was_active,
        requested_active=params.active,
    )

    product_id = str(product["product_id"])
    expected = resolve_expected_version(product, inp.expected_resource_version)
    data = {**strip_meta(product), "active": params.active}

    if inp.shopify is not None:
        siblings = await inp.shopify.sibling_skus(params.sku)
        require(
            not siblings,
            "SINGLE_VARIANT_PRODUCT",
            f"{params.sku!r} is one variant of a Shopify product that also carries "
            f"{siblings}; Shopify has no per-variant availability, so changing its status "
            f"would {'put them on sale' if params.active else 'take them off sale'} too",
            sku=params.sku,
            sibling_skus=siblings,
        )

    receipt = await write_through(
        inp, lambda writer: writer.set_product_active(params.sku, active=params.active)
    )
    version = await commit(
        inp,
        PRODUCTS,
        product_id,
        data,
        expected,
        undo_external=lambda writer: writer.set_product_active(params.sku, active=was_active),
    )
    after = await read_back(inp, PRODUCTS, product_id, data, version)

    return ApplyOutput(
        before_state=product,
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            restore_operation(PRODUCTS, product_id, {"active": was_active}),
            note=f"restore {params.sku} to {'on sale' if was_active else 'off sale'}",
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[product_id, params.sku],
                payload={
                    "product_id": product_id,
                    "sku": params.sku,
                    "old_active": was_active,
                    "new_active": params.active,
                    "change": "product_status_changed",
                },
            )
        ],
        constraint_evaluation={
            "product_exists": True,
            "status_changes": {"from": was_active, "to": params.active},
            **({"shopify": receipt} if receipt else {}),
        },
    )
