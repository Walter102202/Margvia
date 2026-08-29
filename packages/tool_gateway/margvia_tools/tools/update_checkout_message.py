"""Tool ``update_checkout_message``: change checkout copy (PRD section 17).

Precondition (section 17 table "Approved template family"): ``template_id``
belongs to the store's ``approved_checkout_templates`` list (defaults to
:data:`margvia_tools.tools.common.DEFAULT_APPROVED_TEMPLATES` when absent).

Mutates ``stores/{store_id}`` (``storefront.checkout_message`` and
``storefront.checkout_message_template_id``) and emits
``storefront.layout_changed``. The inverse operation restores those two keys
only — restore dicts merge recursively, so sibling storefront keys other
tools own survive a late rollback.

In real-store mode the copy reaches the store first (``write_through``): Shopify
has no first-class checkout-message field outside Plus scripts, so the message
lands in the ``margvia`` shop metafield the theme reads
(``margvia_domain.shopify_map``, ``stores.storefront.checkout_message``). A
rollback reverses the store first, from the document the rollback restores
(``margvia_tools.shopify.reversal``): the metafield is rewritten with the
restored copy — an empty metafield for a store that carried none — so the
storefront never keeps text the rollback took back. The template id stays
Margvia's own bookkeeping and is not mirrored either way.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import UpdateCheckoutMessageParams
from .common import (
    DEFAULT_APPROVED_TEMPLATES,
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

METAFIELD_KEY = "checkout_message"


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
    old_message = storefront.get("checkout_message") or ""
    expected = resolve_expected_version(store_doc, inp.expected_resource_version)
    data = {
        **strip_meta(store_doc),
        "storefront": {
            **storefront,
            "checkout_message": params.message,
            "checkout_message_template_id": params.template_id,
        },
    }

    receipt = await write_through(
        inp, lambda writer: writer.set_shop_metafield(METAFIELD_KEY, params.message)
    )
    version = await commit(
        inp,
        STORES,
        inp.store_id,
        data,
        expected,
        undo_external=lambda writer: writer.set_shop_metafield(METAFIELD_KEY, old_message),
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
        constraint_evaluation={
            "template_approved": {"template_id": params.template_id},
            **({"shopify": receipt} if receipt else {}),
        },
    )
