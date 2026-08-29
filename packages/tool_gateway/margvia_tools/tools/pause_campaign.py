"""Tool ``pause_campaign``: stop a sandbox campaign (PRD section 17).

Precondition (section 17 table): the campaign exists and is currently active.

Mutates ``campaigns/{campaign_id}`` (``status -> "paused"``, sets
``paused_at``) and emits ``campaign.paused``. The inverse operation restores
the previous ``status``/``paused_at`` only, so metrics that kept accruing
before a late rollback survive it.

In real-store mode the pause reaches the store first (``write_through``): the
campaign's marketing activity, addressed by Margvia's own campaign id, is
upserted as ``PAUSED`` (``margvia_domain.shopify_map``, ``campaigns.status``).
The upsert replaces the activity's whole state, so it carries the campaign's
current title and daily budget along with the new status — the daily figure
kept under ``offer``, never the campaign-total ``budget`` beside it. A local
version conflict re-activates it, because a pause that never committed here
must not leave the merchant's campaign stopped. A rollback reverses the store
first, from the document the rollback restores
(``margvia_tools.shopify.reversal``): the activity is upserted to the restored
status and the daily budget under ``offer`` as it stands at rollback time —
active again — so reactivating the campaign here reactivates it in the store.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import PauseCampaignParams
from .common import (
    CAMPAIGNS,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    commit,
    read_back,
    require,
    resolve_expected_version,
    write_through,
)

EVENT_TYPE = "campaign.paused"


async def apply(inp: ApplyInput) -> ApplyOutput:
    params = inp.params
    assert isinstance(params, PauseCampaignParams)

    campaign = await inp.store.get(CAMPAIGNS, params.campaign_id)
    require(
        campaign is not None,
        "CAMPAIGN_EXISTS",
        f"no campaign {params.campaign_id!r}",
        campaign_id=params.campaign_id,
    )
    assert campaign is not None
    require(
        campaign.get("status") == "active",
        "CAMPAIGN_ACTIVE",
        f"campaign {params.campaign_id!r} is not active",
        campaign_id=params.campaign_id,
        status=campaign.get("status"),
    )

    expected = resolve_expected_version(campaign, inp.expected_resource_version)
    title = str(campaign["name"])
    daily_budget = float((campaign.get("offer") or {}).get("daily_budget") or 0.0)
    data = {
        **strip_meta(campaign),
        "status": "paused",
        "paused_at": inp.clock.now().isoformat(),
    }

    receipt = await write_through(
        inp,
        lambda writer: writer.upsert_campaign(
            params.campaign_id, title=title, active=False, daily_budget=daily_budget
        ),
    )
    version = await commit(
        inp,
        CAMPAIGNS,
        params.campaign_id,
        data,
        expected,
        undo_external=lambda writer: writer.upsert_campaign(
            params.campaign_id, title=title, active=True, daily_budget=daily_budget
        ),
    )
    after = await read_back(inp, CAMPAIGNS, params.campaign_id, data, version)

    return ApplyOutput(
        before_state=campaign,
        after_state=after,
        resource_version=version,
        rollback_payload=build_rollback_payload(
            restore_operation(
                CAMPAIGNS,
                params.campaign_id,
                {"status": campaign["status"], "paused_at": campaign.get("paused_at")},
            ),
            note=f"reactivate campaign {params.campaign_id}",
        ),
        events=[
            EventDraft(
                event_type=EVENT_TYPE,
                entity_ids=[params.campaign_id],
                payload={"campaign_id": params.campaign_id, "change": "campaign_paused"},
            )
        ],
        constraint_evaluation={
            "campaign_active": True,
            **({"shopify": receipt} if receipt else {}),
        },
    )
