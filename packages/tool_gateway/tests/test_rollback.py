"""Manual rollback: restores before-state as its own causally-linked tool call."""

from datetime import UTC, datetime

from margvia_platform.local.store import InMemoryDocumentStore
from margvia_platform.ports import Platform
from margvia_tools.executor import ToolGateway

from .conftest import (
    PRODUCER_VERSION,
    STORE_ID,
    NullTaskQueue,
    make_request,
    seed_documents,
)


class SettableClock:
    """Clock port pinned to a settable instant, for rollback-time assertions."""

    def __init__(self, at: datetime) -> None:
        self.at = at

    def now(self) -> datetime:
        return self.at


async def test_rollback_restores_before_state(gateway, platform, bus):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    executed = await gateway.execute(req)
    assert executed.status == "SUCCESS"

    result = await gateway.rollback_action(req.action_id, requested_by="merchant")

    assert result.status == "SUCCESS"
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0
    # rollback captured its own before/after around the restore
    assert result.before_state["products/p_shampoo"]["price"] == 12.5
    assert result.after_state["products/p_shampoo"]["price"] == 15.0
    # rollback of a rollback is not offered (PRD section 17: reversibility N/A)
    assert result.rollback_payload == {}


async def test_rollback_writes_own_ledger_record_with_causation(gateway, platform):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    await gateway.execute(req)
    await gateway.rollback_action(req.action_id, requested_by="merchant")

    records = await platform.store.query(
        "actions", [("tool", "==", "rollback_action")]
    )
    assert len(records) == 1
    record = records[0]
    assert record["actor"] == "merchant"
    assert record["status"] == "SUCCESS"
    assert record["parameters"]["action_id"] == req.action_id
    assert record["causation_ref"] == {
        "artifact_type": "action",
        "artifact_id": req.action_id,
    }
    # causal identity inherited from the original action
    assert record["correlation_id"] == req.correlation_id
    assert record["root_trigger_id"] == req.root_trigger_id
    assert record["plan_id"] == req.plan_id
    assert record["action_id"] != req.action_id  # its own record


async def test_rollback_event_carries_12_5_causation(gateway, platform, bus):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    await gateway.execute(req)
    result = await gateway.rollback_action(req.action_id, requested_by="merchant")

    assert len(result.emitted_event_ids) == 1
    event = await platform.store.get("events", result.emitted_event_ids[0])
    assert event["event_type"] == "product.price_changed"
    assert event["causation_ref"]["artifact_type"] == "action"
    # caused by the rollback action itself, not the original
    assert event["causation_ref"]["artifact_id"] != req.action_id
    assert event["correlation_id"] == req.correlation_id
    assert event["root_trigger_id"] == req.root_trigger_id
    assert event["payload"]["restored_from_action_id"] == req.action_id


async def test_rollback_is_idempotent_per_action(gateway, platform):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    await gateway.execute(req)
    first = await gateway.rollback_action(req.action_id, requested_by="merchant")
    second = await gateway.rollback_action(req.action_id, requested_by="merchant")

    assert first.status == "SUCCESS"
    assert second.status == "SKIPPED_IDEMPOTENT"
    product = await platform.store.get("products", "p_shampoo")
    # v1 seed, v2 price change, v3 restore — the second rollback wrote nothing
    assert product["_version"] == 3
    assert product["price"] == 15.0


async def test_rollback_unknown_action_fails(gateway):
    result = await gateway.rollback_action("act_missing00001", requested_by="merchant")
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_rollback_of_failed_action_fails(gateway, platform):
    req = make_request(
        "update_product_price",
        {"sku": "SKU-SHAMPOO", "new_price": 12.5},
        expected_resource_version=999,  # forces FAILED
    )
    executed = await gateway.execute(req)
    assert executed.status == "FAILED"

    result = await gateway.rollback_action(req.action_id, requested_by="merchant")
    assert result.status == "FAILED"
    assert result.error_code == "PRECONDITION_FAILED"


async def test_restore_operations_merge_instead_of_replacing_the_document(platform):
    """A restore payload names only the fields to put back; the rest survive."""
    from margvia_tools.tools.rollback_action import apply_restore_operations

    results = await apply_restore_operations(
        platform.store,
        platform.clock,
        [{"collection": "campaigns", "doc_id": "cmp_loyal", "restore": {"status": "paused"}}],
    )

    campaign = await platform.store.get("campaigns", "cmp_loyal")
    assert campaign["status"] == "paused"
    assert campaign["spend"] == 12.0
    assert campaign["attributable_revenue"] == 80.0
    assert campaign["name"] == "Loyalty push"
    assert results[0].after["spend"] == 12.0


async def test_rollback_of_created_campaign_keeps_the_spend_it_incurred(gateway, platform):
    """Rolling back ``create_campaign`` pauses it; it does not erase real spend.

    ``marketing_spend_total`` is recomputed live from the campaign documents, so
    restoring the creation-time zeros would reset the goal's
    ``maximum_marketing_spend`` hard constraint and let the same money be spent
    twice (PRD sections 10.2, 16.3).
    """
    req = make_request(
        "create_campaign",
        {
            "campaign_id": "cmp_new",
            "segment_id": "seg_loyal",
            "product_or_bundle_id": "p_shampoo",
            "offer_pct": 0.1,
            "daily_budget": 50.0,
        },
    )
    executed = await gateway.execute(req)
    assert executed.status == "SUCCESS"

    # Spend accrues on the created campaign the way the commerce API records it.
    created = await platform.store.get("campaigns", "cmp_new")
    await platform.store.patch(
        "campaigns",
        "cmp_new",
        {
            "spend": 180.0,
            "attributable_revenue": 240.0,
            "recipients": 400,
            "conversions": 6,
        },
        expected_version=created["_version"],
    )

    result = await gateway.rollback_action(req.action_id, requested_by="merchant")
    assert result.status == "SUCCESS"

    campaign = await platform.store.get("campaigns", "cmp_new")
    assert campaign["status"] == "paused"
    assert campaign["paused_at"] is not None
    assert campaign["spend"] == 180.0
    assert campaign["attributable_revenue"] == 240.0
    assert campaign["recipients"] == 400
    assert campaign["conversions"] == 6
    # the campaign document itself is otherwise intact
    assert campaign["budget"] == 50.0
    assert campaign["offer"]["daily_budget"] == 50.0


async def test_rollback_of_created_campaign_stamps_paused_at_at_rollback_time(
    settings, bus
):
    """``paused_at`` reflects when the rollback RAN, not when the payload was built.

    The payload is built while ``create_campaign`` executes, but a verifier-
    driven rollback runs days later (PRD section 27 verification windows);
    persisting the creation-time clock reading would record a campaign paused
    before its entire active life.
    """
    clock = SettableClock(datetime(2026, 8, 19, 12, 0, 0, tzinfo=UTC))
    store = InMemoryDocumentStore(clock)
    for collection, docs in seed_documents().items():
        for doc_id, doc in docs.items():
            await store.put(collection, doc_id, doc)
    platform = Platform(
        settings=settings, store=store, bus=bus, tasks=NullTaskQueue(), clock=clock
    )
    gateway = ToolGateway(platform, PRODUCER_VERSION)

    req = make_request(
        "create_campaign",
        {
            "campaign_id": "cmp_new",
            "segment_id": "seg_loyal",
            "product_or_bundle_id": "p_shampoo",
            "offer_pct": 0.1,
            "daily_budget": 50.0,
        },
    )
    executed = await gateway.execute(req)
    assert executed.status == "SUCCESS"

    clock.at = datetime(2026, 8, 22, 9, 30, 0, tzinfo=UTC)  # three days later
    result = await gateway.rollback_action(req.action_id, requested_by="verifier")
    assert result.status == "SUCCESS"

    campaign = await platform.store.get("campaigns", "cmp_new")
    assert campaign["status"] == "paused"
    assert campaign["paused_at"] == clock.at.isoformat()


async def test_price_rollback_preserves_a_concurrent_discount_change(gateway, platform):
    """Field-scoped restore: a late price rollback must not also revert fields
    another action legitimately changed on the same document in between."""
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    executed = await gateway.execute(req)
    assert executed.status == "SUCCESS"

    discounted = await gateway.execute(
        make_request("update_product_discount", {"sku": "SKU-SHAMPOO", "discount_pct": 0.25})
    )
    assert discounted.status == "SUCCESS"

    result = await gateway.rollback_action(req.action_id, requested_by="verifier")
    assert result.status == "SUCCESS"
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0  # the price change is reverted...
    assert product["discount_pct"] == 0.25  # ...the intervening discount survives


async def test_rollback_of_created_bundle_preserves_a_concurrent_component_swap(
    gateway, platform
):
    """Rolling back ``create_bundle`` pauses it without reverting fields later
    actions changed (the way a ``replace_bundle_product`` records a swap)."""
    req = make_request(
        "create_bundle",
        {
            "bundle_id": "bnd_new",
            "product_skus": ["SKU-SHAMPOO", "SKU-COND"],
            "bundle_price": 24.0,
            "title": "Wash & Care",
        },
    )
    executed = await gateway.execute(req)
    assert executed.status == "SUCCESS"

    created = await platform.store.get("bundles", "bnd_new")
    await platform.store.patch(
        "bundles",
        "bnd_new",
        {"product_skus": ["SKU-SHAMPOO", "SKU-SOAP"]},
        expected_version=created["_version"],
    )

    result = await gateway.rollback_action(req.action_id, requested_by="verifier")
    assert result.status == "SUCCESS"
    bundle = await platform.store.get("bundles", "bnd_new")
    assert bundle["status"] == "paused"
    assert bundle["product_skus"] == ["SKU-SHAMPOO", "SKU-SOAP"]  # the swap survives
    assert bundle["bundle_price"] == 24.0


async def test_storefront_rollback_preserves_a_concurrent_sibling_key_change(
    gateway, platform
):
    """Nested field-scoped restore: rolling back one storefront tool must not
    clobber a sibling ``storefront`` key another tool changed in between."""
    req = make_request("update_free_shipping_threshold", {"threshold": 35.0})
    executed = await gateway.execute(req)
    assert executed.status == "SUCCESS"

    featured = await gateway.execute(
        make_request("set_featured_product", {"product_id": "p_conditioner"})
    )
    assert featured.status == "SUCCESS"

    result = await gateway.rollback_action(req.action_id, requested_by="verifier")
    assert result.status == "SUCCESS"
    storefront = (await platform.store.get("stores", STORE_ID))["storefront"]
    assert storefront["free_shipping_threshold"] == 50.0  # reverted
    assert storefront["featured_product_id"] == "p_conditioner"  # sibling survives
    assert storefront["product_order"] == ["p_shampoo", "p_conditioner", "p_soap"]


async def test_rollback_of_campaign_pause_emits_campaign_started(gateway, platform):
    req = make_request("pause_campaign", {"campaign_id": "cmp_loyal"})
    await gateway.execute(req)
    result = await gateway.rollback_action(req.action_id, requested_by="merchant")

    assert result.status == "SUCCESS"
    campaign = await platform.store.get("campaigns", "cmp_loyal")
    assert campaign["status"] == "active"
    event = await platform.store.get("events", result.emitted_event_ids[0])
    assert event["event_type"] == "campaign.started"
