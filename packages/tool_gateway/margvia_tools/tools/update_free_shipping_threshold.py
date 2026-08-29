"""Tool ``update_free_shipping_threshold``: change the threshold (PRD section 17).

Precondition (section 17 table "Within configured range"): the new threshold
lies inside the store's ``shipping_threshold_range`` (``{min, max}`` on the
store document; defaults to ``0.0 .. 500.0`` when absent).

Mutates ``stores/{store_id}`` (``storefront.free_shipping_threshold``) and
emits ``storefront.layout_changed``. The inverse operation restores
``storefront.free_shipping_threshold`` only — restore dicts merge recursively,
so sibling storefront keys other tools own survive a late rollback.

In real-store mode the threshold reaches the store first (``write_through``):
Shopify has no store-wide "free shipping over N" setting, so the threshold is
the minimum subtotal of the ONE automatic free-shipping discount titled
"Margvia free shipping", found and updated in place so repeated changes never
stack competing discounts (``margvia_domain.shopify_map``,
``stores.storefront.free_shipping_threshold``). A rollback points that same
discount back at the previous subtotal, so undoing the change in Margvia undoes
it in the store — except for a store that carried no threshold at all, where
the discount did not exist before this call and there is no subtotal to return
it to.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import UpdateFreeShippingThresholdParams
from .common import (
    DEFAULT_SHIPPING_THRESHOLD_RANGE,
    STORES,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    commit,
    load_store_doc,
    require,
    resolve_expected_version,
    write_through,
)

EVENT_TYPE = "storefront.layout_changed"


async def apply(inp: ApplyInput) -> ApplyOutput:
    params = inp.params
    assert isinstance(params, UpdateFreeShippingThresholdParams)

    store_doc = await load_store_doc(inp.store, inp.store_id)
    configured = store_doc.get("shipping_threshold_range") or DEFAULT_SHIPPING_THRESHOLD_RANGE
    minimum = float(configured.get("min", DEFAULT_SHIPPING_THRESHOLD_RANGE["min"]))
    maximum = float(configured.get("max", DEFAULT_SHIPPING_THRESHOLD_RANGE["max"]))
    require(
        minimum <= params.threshold <= maximum,
        "THRESHOLD_IN_RANGE",
        f"threshold {params.threshold} is outside the configured range "
        f"[{minimum}, {maximum}]",
        threshold=params.threshold,
        min=minimum,
        max=maximum,
    )

    storefront = store_doc["storefront"]
    previous = storefront.get("free_shipping_threshold")
    expected = resolve_expected_version(store_doc, inp.expected_resource_version)
    data = {
        **strip_meta(store_doc),
        "storefront": {**storefront, "free_shipping_threshold": params.threshold},
    }

    starts_at = inp.clock.now().isoformat().replace("+00:00", "Z")
    receipt = await write_through(
        inp,
        lambda writer: writer.set_free_shipping_threshold(params.threshold, starts_at=starts_at),
    )
    version = await commit(
        inp,
        STORES,
        inp.store_id,
        data,
        expected,
        # A store that carried no threshold had no Margvia discount either, and
        # the one this call just created has no threshold to be pointed back at.
        undo_external=(
            None
            if previous is None
            else lambda writer: writer.set_free_shipping_threshold(
                float(previous), starts_at=starts_at
            )
        ),
    )
    after = await inp.store.get(STORES, inp.store_id) or data

    return ApplyOutput(
        before_state=store_doc,
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            restore_operation(
                STORES, inp.store_id, {"storefront": {"free_shipping_threshold": previous}}
            ),
            note=f"restore free-shipping threshold to {previous!r}",
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[inp.store_id],
                payload={
                    "old_threshold": previous,
                    "new_threshold": params.threshold,
                    "change": "free_shipping_threshold_updated",
                },
            )
        ],
        constraint_evaluation={
            "threshold_in_range": {"threshold": params.threshold, "min": minimum, "max": maximum},
            **({"shopify": receipt} if receipt else {}),
        },
    )
