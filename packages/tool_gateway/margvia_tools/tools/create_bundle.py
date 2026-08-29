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

In real-store mode the bundle reaches the store first (``write_through``) as an
automatic buy-X-get-Y discount over the member products: buying every member
but the last earns a percentage off that last one
(``margvia_domain.shopify_map``, ``bundles.bundle_id``). The percentage is the
saving the bundle price implies against what the members cost bought
separately, measured net of their standing markdowns because that is what
Shopify charges for them. Shopify concentrates the saving on one member, so the
storefront advertises the bundle's depth rather than reproducing its exact
total. A bundle priced at or above its members implies no percentage at all,
and then nothing is written to the store and the local bundle stands on its
own. The discount's global id comes back on the receipt and is kept on the
bundle document as ``external_discount_id``, because ``pause_bundle`` has no
other way to address that discount later; the store inverse turns it off rather
than deleting it, which is the reversal Margvia already performs locally.
"""

from margvia_domain.business_clock import business_now
from margvia_domain.entities import Bundle
from margvia_domain.ids import new_id

from ..compensation import build_rollback_payload, restore_operation, store_inverse
from ..params import CreateBundleParams
from .common import (
    BUNDLES,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    available_stock,
    commit,
    require,
    require_active_product_by_sku,
    write_through,
)

EVENT_TYPE = "storefront.layout_changed"

#: Deepest percentage the store can be asked to take off a member. Shopify's
#: buy-X-get-Y percentage is rounded to four places, and a full 100% would give
#: the member away — which no bundle price above zero can mean.
MAX_DISCOUNT_PCT = 0.9999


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
    member_price_total = 0.0
    stock_by_sku: dict[str, int] = {}
    as_of = await business_now(inp.store, inp.store_id, inp.clock.now())
    for sku in params.product_skus:
        product = await require_active_product_by_sku(inp.store, inp.store_id, sku)
        total_unit_cost += float(product["unit_cost"])
        # What a shopper pays for this member on its own: Margvia keeps the
        # markdown beside the list price, and the store charges the two combined.
        member_price_total += float(product["price"]) * (
            1.0 - float(product.get("discount_pct", 0.0))
        )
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

    depth = 1.0 - params.bundle_price / member_price_total if member_price_total > 0 else 0.0
    discount_pct = round(min(max(depth, 0.0), MAX_DISCOUNT_PCT), 4)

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

    receipt = None
    if discount_pct > 0:
        receipt = await write_through(
            inp,
            lambda writer: writer.create_bundle_discount(
                bundle_id,
                skus=list(params.product_skus),
                discount_pct=discount_pct,
                starts_at=as_of.isoformat().replace("+00:00", "Z"),
            ),
        )
    discount_gid = str((receipt or {}).get("external_ids", {}).get("discount") or "")
    if discount_gid:
        doc["external_discount_id"] = discount_gid

    version = await commit(
        inp,
        BUNDLES,
        bundle_id,
        doc,
        expected,
        undo_external=(
            None
            if not discount_gid
            else lambda writer: writer.set_discount_active(discount_gid, active=False)
        ),
    )
    after = await inp.store.get(BUNDLES, bundle_id) or doc

    return ApplyOutput(
        before_state={},
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            restore_operation(BUNDLES, bundle_id, {"status": "paused"}),
            note=f"pause created bundle {bundle_id}",
            store_inverses=(
                [store_inverse("set_discount_active", discount_gid=discount_gid, active=False)]
                if discount_gid
                else None
            ),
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
            "bundle_discount": {
                "discount_pct": discount_pct,
                "member_price_total": round(member_price_total, 2),
                **(
                    {}
                    if discount_pct > 0
                    else {"skipped": "the bundle price is not below the members' combined price"}
                ),
            },
            **({"shopify": receipt} if receipt else {}),
        },
    )
