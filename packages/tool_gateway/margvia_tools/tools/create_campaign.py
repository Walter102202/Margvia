"""Tool ``create_campaign``: activate a sandbox campaign (PRD section 17).

Preconditions (section 17 table "Segment allowlisted, spend available"):

- the segment exists on the store document's ``segments`` list and is
  allowlisted;
- ``product_or_bundle_id`` resolves to an existing active product or bundle;
- ``campaign_id`` (when supplied) is not already taken.

``daily_budget > 0`` is enforced by the parameter model; budget-versus-goal
spend limits are enforced upstream by the policy gate (PRD section 16.3).

Creates ``campaigns/{campaign_id}`` (shape:
:class:`margvia_domain.entities.Campaign`, with the offer configuration under
``offer = {product_or_bundle_id, offer_pct, daily_budget}``) and emits
``campaign.started``. The inverse operation pauses the created campaign — it
restores ``status``/``paused_at`` only, with ``paused_at`` stamped at rollback
EXECUTION time (:data:`margvia_tools.compensation.AT_ROLLBACK_TIME`): a
verifier-driven rollback runs days after creation, and freezing the creation
clock here would record a campaign paused before it started. A created
campaign cannot be un-created, and the ``spend`` / ``attributable_revenue`` /
``recipients`` / ``conversions`` it accrued between creation and rollback
really happened, so they are deliberately left intact (restoring the
creation-time zeros would reset ``marketing_spend_total`` and reopen the
goal's marketing-budget hard constraint, PRD section 10.2).

In real-store mode the campaign is opened in the store first
(``write_through``), as a Shopify marketing activity carrying the same daily
budget and keyed by Margvia's own campaign id: that id IS the ``remoteId``,
which is what makes a redelivered create update the one activity instead of
opening a second (``margvia_domain.shopify_map``, ``campaigns.campaign_id``).
Creating has an inverse in the store even though it has none in Margvia — if
the local commit then loses a version race, the activity is deleted rather
than left spending the merchant's budget behind a campaign that does not
exist here. A rollback reverses the store first, from the document the
rollback restores (``margvia_tools.shopify.reversal``): the activity is
upserted to the restored status and daily budget — paused, at the daily
figure the campaign carries under ``offer`` at rollback time — so a
rolled-back campaign stops spending in the store the moment it stops here. It
is paused, not deleted: the rollback mirrors the document, and the document
keeps the campaign.
"""

from margvia_domain.entities import Campaign
from margvia_domain.ids import new_id

from ..compensation import AT_ROLLBACK_TIME, build_rollback_payload, restore_operation
from ..params import CreateCampaignParams
from .common import (
    BUNDLES,
    CAMPAIGNS,
    PRODUCTS,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    commit,
    load_store_doc,
    read_back,
    require,
    write_through,
)

EVENT_TYPE = "campaign.started"


async def _target_exists(inp: ApplyInput, target_id: str) -> bool:
    """True when ``target_id`` is an active product or an active bundle."""
    product = await inp.store.get(PRODUCTS, target_id)
    if product is not None:
        return bool(product.get("active"))
    bundle = await inp.store.get(BUNDLES, target_id)
    if bundle is not None:
        return bundle.get("status") == "active"
    return False


async def apply(inp: ApplyInput) -> ApplyOutput:
    params = inp.params
    assert isinstance(params, CreateCampaignParams)

    campaign_id = params.campaign_id or new_id("cmp")
    existing = await inp.store.get(CAMPAIGNS, campaign_id)
    require(
        existing is None,
        "CAMPAIGN_ID_AVAILABLE",
        f"campaign {campaign_id!r} already exists",
        campaign_id=campaign_id,
    )

    store_doc = await load_store_doc(inp.store, inp.store_id)
    segments = store_doc.get("segments") or []
    segment = next(
        (s for s in segments if s.get("segment_id") == params.segment_id), None
    )
    require(
        segment is not None,
        "SEGMENT_EXISTS",
        f"no segment {params.segment_id!r} configured for store {inp.store_id!r}",
        segment_id=params.segment_id,
    )
    assert segment is not None
    require(
        segment.get("allowlisted") is True,
        "SEGMENT_ALLOWLISTED",
        f"segment {params.segment_id!r} is not allowlisted for campaigns",
        segment_id=params.segment_id,
        allowlisted=segment.get("allowlisted"),
    )
    target_ok = await _target_exists(inp, params.product_or_bundle_id)
    require(
        target_ok,
        "TARGET_EXISTS",
        f"{params.product_or_bundle_id!r} is not an active product or bundle",
        product_or_bundle_id=params.product_or_bundle_id,
    )

    name = f"{params.segment_id}: {params.offer_pct:.0%} off {params.product_or_bundle_id}"
    doc = Campaign(
        campaign_id=campaign_id,
        store_id=inp.store_id,
        name=name,
        segment_id=params.segment_id,
        status="active",
        budget=params.daily_budget,
        started_at=inp.clock.now(),
        offer={
            "product_or_bundle_id": params.product_or_bundle_id,
            "offer_pct": params.offer_pct,
            "daily_budget": params.daily_budget,
        },
    ).model_dump(mode="json")
    expected = inp.expected_resource_version if inp.expected_resource_version is not None else 0

    receipt = await write_through(
        inp,
        lambda writer: writer.upsert_campaign(
            campaign_id, title=name, active=True, daily_budget=params.daily_budget
        ),
    )
    version = await commit(
        inp,
        CAMPAIGNS,
        campaign_id,
        doc,
        expected,
        undo_external=lambda writer: writer.delete_campaign(campaign_id),
    )
    after = await read_back(inp, CAMPAIGNS, campaign_id, doc, version)

    return ApplyOutput(
        before_state={},
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            restore_operation(
                CAMPAIGNS,
                campaign_id,
                {"status": "paused", "paused_at": AT_ROLLBACK_TIME},
            ),
            note=f"pause created campaign {campaign_id}",
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[campaign_id, params.segment_id, params.product_or_bundle_id],
                payload={
                    "campaign_id": campaign_id,
                    "segment_id": params.segment_id,
                    "product_or_bundle_id": params.product_or_bundle_id,
                    "offer_pct": params.offer_pct,
                    "daily_budget": params.daily_budget,
                },
            )
        ],
        constraint_evaluation={
            "segment_allowlisted": {"segment_id": params.segment_id},
            "target_exists": {"product_or_bundle_id": params.product_or_bundle_id},
            **({"shopify": receipt} if receipt else {}),
        },
    )
