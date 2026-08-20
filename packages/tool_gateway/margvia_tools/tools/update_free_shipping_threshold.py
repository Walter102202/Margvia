"""Tool ``update_free_shipping_threshold``: change the threshold (PRD section 17).

Precondition (section 17 table "Within configured range"): the new threshold
lies inside the store's ``shipping_threshold_range`` (``{min, max}`` on the
store document; defaults to ``0.0 .. 500.0`` when absent).

Mutates ``stores/{store_id}`` (``storefront.free_shipping_threshold``) and
emits ``storefront.layout_changed``. The inverse operation restores
``storefront.free_shipping_threshold`` only — restore dicts merge recursively,
so sibling storefront keys other tools own survive a late rollback.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import UpdateFreeShippingThresholdParams
from .common import (
    DEFAULT_SHIPPING_THRESHOLD_RANGE,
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
    version = await inp.store.put(STORES, inp.store_id, data, expected_version=expected)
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
            "threshold_in_range": {"threshold": params.threshold, "min": minimum, "max": maximum}
        },
    )
