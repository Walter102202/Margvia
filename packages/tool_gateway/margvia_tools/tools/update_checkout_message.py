"""Tool ``update_checkout_message``: change checkout copy (PRD section 17).

Precondition (section 17 table "Approved template family"): ``template_id``
belongs to the store's ``approved_checkout_templates`` list (defaults to
:data:`margvia_tools.tools.common.DEFAULT_APPROVED_TEMPLATES` when absent).

Mutates ``stores/{store_id}`` (``storefront.checkout_message`` and
``storefront.checkout_message_template_id``) and emits
``storefront.layout_changed``. The inverse operation restores those two keys
only — restore dicts merge recursively, so sibling storefront keys other
tools own survive a late rollback.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import UpdateCheckoutMessageParams
from .common import (
    DEFAULT_APPROVED_TEMPLATES,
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
    assert isinstance(params, UpdateCheckoutMessageParams)

    store_doc = await load_store_doc(inp.store, inp.store_id)
    approved = list(
        store_doc.get("approved_checkout_templates") or DEFAULT_APPROVED_TEMPLATES
    )
    require(
        params.template_id in approved,
        "TEMPLATE_APPROVED",
        f"template {params.template_id!r} is not in the approved template family",
        template_id=params.template_id,
        approved_templates=approved,
    )

    storefront = store_doc["storefront"]
    expected = resolve_expected_version(store_doc, inp.expected_resource_version)
    data = {
        **strip_meta(store_doc),
        "storefront": {
            **storefront,
            "checkout_message": params.message,
            "checkout_message_template_id": params.template_id,
        },
    }
    version = await inp.store.put(STORES, inp.store_id, data, expected_version=expected)
    after = await inp.store.get(STORES, inp.store_id) or data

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
                        "checkout_message": storefront.get("checkout_message"),
                        "checkout_message_template_id": storefront.get(
                            "checkout_message_template_id"
                        ),
                    }
                },
            ),
            note="restore previous checkout message",
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[inp.store_id],
                payload={
                    "template_id": params.template_id,
                    "message": params.message,
                    "change": "checkout_message_updated",
                },
            )
        ],
        constraint_evaluation={"template_approved": {"template_id": params.template_id}},
    )
