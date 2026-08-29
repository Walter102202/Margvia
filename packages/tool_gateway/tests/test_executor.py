"""Executor cross-cutting behavior: idempotency, versions, ledger, event causation."""

import logging

import pytest
from margvia_domain.action import ActionRecord
from margvia_platform.ports import VersionConflictError
from margvia_tools.executor import ToolGateway
from margvia_tools.tools.rollback_action import (
    apply_restore_operations,
    commit_restore,
    plan_restore,
)

from .conftest import PRODUCER_VERSION, STORE_ID, conflict_next_patch, make_request

LEDGER_FIELDS = {
    # PRD section 18 "Action ledger" field list
    "action_id",
    "plan_id",
    "goal_id",
    "incident_id",
    "workflow_run_id",
    "correlation_id",
    "root_trigger_id",
    "actor",
    "model_version",
    "tool",
    "parameters",
    "before_state",
    "after_state",
    "expected_effect",
    "constraint_evaluation",
    "idempotency_key",
    "started_at",
    "completed_at",
    "rollback_payload",
    "generated_event_ids",
    "verification_status",
    "observed_result",
    "trace_id",
    "span_id",
}


async def test_duplicate_idempotency_key_single_effect(gateway, platform, bus):
    first = make_request(
        "update_product_price",
        {"sku": "SKU-SHAMPOO", "new_price": 12.5},
        idempotency_key="idem-1",
    )
    second = make_request(
        "update_product_price",
        {"sku": "SKU-SHAMPOO", "new_price": 12.5},
        idempotency_key="idem-1",
    )
    result_1 = await gateway.execute(first)
    result_2 = await gateway.execute(second)

    assert result_1.status == "SUCCESS"
    assert result_2.status == "SKIPPED_IDEMPOTENT"
    assert result_2.error_code is None
    # the stored result is replayed
    assert result_2.after_state["price"] == 12.5
    assert result_2.emitted_event_ids == result_1.emitted_event_ids
    assert result_2.rollback_payload == result_1.rollback_payload

    # single effect: one write (v2), one event, one ledger record
    product = await platform.store.get("products", "p_shampoo")
    assert product["_version"] == 2
    assert len(bus.published) == 1
    records = await platform.store.query("actions", [("idempotency_key", "==", "idem-1")])
    assert len(records) == 1


async def test_failed_attempt_does_not_block_retry(gateway, platform):
    failed = await gateway.execute(
        make_request(
            "update_product_price",
            {"sku": "SKU-SHAMPOO", "new_price": 12.5},
            idempotency_key="idem-retry",
            expected_resource_version=999,
        )
    )
    assert failed.status == "FAILED"

    retried = await gateway.execute(
        make_request(
            "update_product_price",
            {"sku": "SKU-SHAMPOO", "new_price": 12.5},
            idempotency_key="idem-retry",
        )
    )
    assert retried.status == "SUCCESS"


async def test_version_conflict_yields_failed_with_code(gateway, platform, bus):
    req = make_request(
        "update_product_price",
        {"sku": "SKU-SHAMPOO", "new_price": 12.5},
        expected_resource_version=999,
    )
    result = await gateway.execute(req)

    assert result.status == "FAILED"
    assert result.error_code == "VERSION_CONFLICT"
    assert result.emitted_event_ids == []
    assert bus.published == []
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0
    # the failed attempt is still recorded in the ledger
    record = await platform.store.get("actions", req.action_id)
    assert record["status"] == "FAILED"
    assert record["error_code"] == "VERSION_CONFLICT"


async def test_matching_expected_version_succeeds(gateway):
    req = make_request(
        "update_product_price",
        {"sku": "SKU-SHAMPOO", "new_price": 12.5},
        expected_resource_version=1,
    )
    result = await gateway.execute(req)
    assert result.status == "SUCCESS"
    assert result.resource_version == 2


async def test_invalid_parameters_fail_before_any_effect(gateway, platform, bus):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": -3})
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "INVALID_PARAMETERS"
    assert bus.published == []
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0


async def test_ledger_record_has_prd_18_fields_and_parses(gateway, platform):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    await gateway.execute(req)
    doc = await platform.store.get("actions", req.action_id)
    assert LEDGER_FIELDS <= set(doc)
    # Additive display fields (business_started_at) ride alongside the strict
    # PRD-18 record, same contract as parse_model: validate the model's fields.
    record = ActionRecord.model_validate(
        {k: v for k, v in doc.items() if k in ActionRecord.model_fields}
    )
    assert record.tool == "update_product_price"
    assert record.actor == "agent"
    assert record.causation_ref.artifact_type == "plan"
    assert record.causation_ref.artifact_id == req.plan_id
    assert record.generated_event_ids  # child events referenced
    assert record.latency_ms >= 0
    assert record.resource_version == 2


async def test_emitted_event_has_prd_12_5_causation(gateway, platform, bus):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    result = await gateway.execute(req)
    event_id = result.emitted_event_ids[0]

    # persisted in the immutable event log
    event_doc = await platform.store.get("events", event_id)
    assert event_doc is not None
    assert event_doc["causation_ref"] == {
        "artifact_type": "action",
        "artifact_id": req.action_id,
    }
    assert event_doc["correlation_id"] == req.correlation_id
    assert event_doc["root_trigger_id"] == req.root_trigger_id
    assert event_doc["producer"]["service"] == "tool_gateway"

    # published payload carries the same envelope
    payload = bus.published[0][1]
    assert payload["event_id"] == event_id
    assert payload["causation_ref"]["artifact_id"] == req.action_id


async def test_publish_failure_still_writes_the_action_ledger_record(
    gateway, platform, bus, caplog
):
    """A GCP-only failure mode: the bus raises after the mutation is applied.

    PRD section 25 item 15 requires an immutable ledger entry for every applied
    tool call, so the ledger write must precede (and survive) publication.
    """

    async def exploding_publish(topic, payload, attributes):
        bus.published.append((topic, payload, dict(attributes)))
        raise ConnectionError("pubsub unavailable")

    bus.publish = exploding_publish  # type: ignore[method-assign]

    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    with caplog.at_level(logging.ERROR, logger="margvia_tools.executor"):
        result = await gateway.execute(req)

    assert result.status == "SUCCESS"
    # The mutation landed...
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 12.5
    # ...and so did its audit row, naming the events it minted.
    record = await platform.store.get("actions", req.action_id)
    assert record is not None
    assert record["status"] == "SUCCESS"
    assert record["generated_event_ids"] == result.emitted_event_ids
    assert "event publish failed after ledger write" in caplog.text
    # a lost publish leaves the event in the log, so no gap marker is needed
    assert "event_write_failed" not in record
    event = await platform.store.get("events", result.emitted_event_ids[0])
    assert event is not None


async def test_event_write_failure_marks_the_gap_on_the_ledger_row(
    gateway, platform, bus, caplog
):
    """A store outage on the events-log append after the ledger write.

    The call must still succeed (the mutation is applied and its audit row
    exists), but the ledger row's ``generated_event_ids`` now name events that
    exist nowhere — a retry replays SKIPPED_IDEMPOTENT without re-writing them
    — so the gap is recorded on the row itself (``event_write_failed``) instead
    of vanishing into a log line.
    """
    original_put = platform.store.put

    async def exploding_events_put(collection, doc_id, data, *, expected_version=None):
        if collection == "events":
            raise ConnectionError("document store unavailable")
        return await original_put(collection, doc_id, data, expected_version=expected_version)

    platform.store.put = exploding_events_put  # type: ignore[method-assign]

    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    with caplog.at_level(logging.ERROR, logger="margvia_tools.executor"):
        result = await gateway.execute(req)

    assert result.status == "SUCCESS"
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 12.5
    record = await platform.store.get("actions", req.action_id)
    assert record["status"] == "SUCCESS"
    assert record["generated_event_ids"] == result.emitted_event_ids
    # the gap is discoverable from the ledger, not only from the log line
    assert record["event_write_failed"] is True
    assert "event write failed after ledger write" in caplog.text
    # an event the immutable log lacks is never published
    assert bus.published == []
    assert await platform.store.get("events", result.emitted_event_ids[0]) is None


async def test_publish_happens_after_the_ledger_write(gateway, platform, bus):
    """Ordering guarantee: the bus can never observe an unrecorded mutation."""
    seen: list[bool] = []

    original_publish = bus.publish

    async def observing_publish(topic, payload, attributes):
        req_id = payload["causation_ref"]["artifact_id"]
        seen.append(await platform.store.get("actions", req_id) is not None)
        await original_publish(topic, payload, attributes)

    bus.publish = observing_publish  # type: ignore[method-assign]

    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    await gateway.execute(req)
    assert seen == [True]


async def test_unknown_tool_fails_gracefully(gateway, platform):
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})
    req.tool = "teleport_inventory"  # not in the PRD section 17 catalog
    result = await gateway.execute(req)
    assert result.status == "FAILED"
    assert result.error_code == "UNKNOWN_TOOL"
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0


class RefusingShopify:
    """Admin API fake that fails the way a transport failure actually arrives.

    A missing access scope, an expired token or a malformed query never reach
    the writer as ``userErrors``: the client raises its own transport error
    (``margvia_platform.shopify.client.ShopifyApiError``), a type
    ``margvia_tools`` cannot name without importing the adapter it must stay
    free of. The fake raises an unrelated exception class on purpose — the
    gateway has to classify it by where it came from, not by what it is.
    """

    def __init__(self) -> None:
        self.calls = 0

    async def graphql(self, query: str, variables: dict | None = None) -> dict:
        self.calls += 1
        raise RuntimeError("Admin API GraphQL errors: Access denied for productVariantsBulkUpdate")


async def test_a_store_refusal_is_reported_as_the_store_refusing(shopify_platform):
    """A missing scope is the merchant's to fix, so it must not read as our bug.

    ``EXTERNAL_STORE_REJECTED`` tells the console the shop declined the change;
    ``TOOL_EXECUTION_ERROR`` would send the merchant looking for a fault in
    Margvia while the fix is one checkbox in their custom app's scopes.
    """
    api = RefusingShopify()
    gateway = ToolGateway(shopify_platform, PRODUCER_VERSION, api)
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 12.5})

    result = await gateway.execute(req)

    assert api.calls == 1
    assert result.status == "FAILED"
    assert result.error_code == "EXTERNAL_STORE_REJECTED"
    record = await shopify_platform.store.get("actions", req.action_id)
    evaluation = record["constraint_evaluation"]
    assert evaluation["failed_check"] == "SHOPIFY_WRITE_REJECTED"
    # the operation and the store's own words survive into the ledger
    assert "set_variant_price" in evaluation["message"]
    assert "Access denied" in evaluation["message"]
    # the store refused before Margvia committed anything locally
    product = await shopify_platform.store.get("products", "p_shampoo")
    assert product["price"] == 15.0


# -- the two-phase restore -----------------------------------------------------


async def test_plan_restore_reads_without_writing(platform):
    """The plan is what the rollback WILL produce; nothing has moved yet."""

    [item] = await plan_restore(
        platform.store,
        platform.clock,
        [{"collection": "campaigns", "doc_id": "cmp_loyal", "restore": {"status": "paused"}}],
    )

    assert (item.collection, item.doc_id, item.version) == ("campaigns", "cmp_loyal", 1)
    assert item.fields == {"status": "paused"}
    assert item.current["status"] == "active"
    # the restored document is the current one with the restore merged in
    assert item.restored["status"] == "paused"
    assert item.restored["spend"] == 12.0
    campaign = await platform.store.get("campaigns", "cmp_loyal")
    assert campaign["status"] == "active"
    assert campaign["_version"] == 1


async def test_plan_restore_merges_nested_sections_into_the_restored_document(platform):
    """A storefront restore names one key; the planned document keeps its siblings."""

    [item] = await plan_restore(
        platform.store,
        platform.clock,
        [
            {
                "collection": "stores",
                "doc_id": STORE_ID,
                "restore": {"storefront": {"free_shipping_threshold": None}},
            }
        ],
    )

    assert item.restored["storefront"]["free_shipping_threshold"] is None
    assert item.restored["storefront"]["featured_ids"] == ["p_shampoo"]
    assert item.fields["storefront"]["checkout_message"] == ""


async def test_commit_restore_asserts_the_version_plan_restore_read(platform):
    """Another actor moving the document between the phases is a conflict, not a clobber."""

    planned = await plan_restore(
        platform.store,
        platform.clock,
        [{"collection": "campaigns", "doc_id": "cmp_loyal", "restore": {"status": "paused"}}],
    )
    await platform.store.patch("campaigns", "cmp_loyal", {"spend": 20.0})

    with pytest.raises(VersionConflictError):
        await commit_restore(platform.store, planned)

    campaign = await platform.store.get("campaigns", "cmp_loyal")
    assert campaign["status"] == "active"
    assert campaign["spend"] == 20.0


async def test_apply_restore_operations_is_the_two_phases_in_one_call(platform):
    [result] = await apply_restore_operations(
        platform.store,
        platform.clock,
        [{"collection": "campaigns", "doc_id": "cmp_loyal", "restore": {"status": "paused"}}],
    )

    assert result.before["status"] == "active"
    assert result.after["status"] == "paused"
    assert result.resource_version == 2


async def test_a_rollback_conflict_with_the_flag_off_records_no_store_receipt(gateway, platform):
    """Byte-identity: the simulated store's conflict row is exactly what it always was."""
    req = make_request("update_product_price", {"sku": "SKU-SHAMPOO", "new_price": 18.0})
    assert (await gateway.execute(req)).status == "SUCCESS"
    conflict_next_patch(platform.store, "products")

    rolled = await gateway.rollback_action(req.action_id, requested_by="merchant")

    assert rolled.status == "FAILED"
    assert rolled.error_code == "VERSION_CONFLICT"
    record = await platform.store.get("actions", rolled.action_id)
    assert set(record["constraint_evaluation"]) == {"failed_check", "message"}
    assert record["constraint_evaluation"]["failed_check"] == "RESOURCE_VERSION"
    product = await platform.store.get("products", "p_shampoo")
    assert product["price"] == 18.0
