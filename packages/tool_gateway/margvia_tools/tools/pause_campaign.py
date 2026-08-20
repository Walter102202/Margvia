"""Tool ``pause_campaign``: stop a sandbox campaign (PRD section 17).

Precondition (section 17 table): the campaign exists and is currently active.

Mutates ``campaigns/{campaign_id}`` (``status -> "paused"``, sets
``paused_at``) and emits ``campaign.paused``. The inverse operation restores
the previous ``status``/``paused_at`` only, so metrics that kept accruing
before a late rollback survive it.
"""

from ..compensation import build_rollback_payload, restore_operation, strip_meta
from ..params import PauseCampaignParams
from .common import (
    CAMPAIGNS,
    ApplyInput,
    ApplyOutput,
    EventDraft,
    require,
    resolve_expected_version,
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
    data = {
        **strip_meta(campaign),
        "status": "paused",
        "paused_at": inp.clock.now().isoformat(),
    }
    version = await inp.store.put(CAMPAIGNS, params.campaign_id, data, expected_version=expected)
    after = await inp.store.get(CAMPAIGNS, params.campaign_id) or data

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
        constraint_evaluation={"campaign_active": True},
    )
