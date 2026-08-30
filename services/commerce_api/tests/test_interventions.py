"""Durable, idempotent intake for incident-scoped merchant messages."""

import pytest
from margvia_commerce.domain.intervention_service import _instruction_decision_outcome

from .intervention_fixtures import seed_goal_and_incident


def message(incident: dict, *, source_text: str = "Request 20 Hair Oil units in two days."):
    return {
        "source_text": source_text,
        "expected_incident_version": incident["_version"],
        "expected_goal_version": 1,
        "idempotency_key": "msg-001",
        "channel": "console",
    }


async def test_submit_persists_before_enqueue_and_retries_idempotently(client, platform) -> None:
    incident = await seed_goal_and_incident(platform)

    response = await client.post(
        f"/v1/incidents/{incident['incident_id']}/messages", json=message(incident)
    )

    assert response.status_code == 202, response.text
    instruction_id = response.json()["merchant_instruction_id"]
    instruction = await platform.store.get("merchant_instructions", instruction_id)
    assert instruction["status"] == "RECEIVED"
    assert instruction["causation_ref"] == {
        "artifact_type": "incident",
        "artifact_id": incident["incident_id"],
    }
    task = platform.tasks.enqueued[0]
    assert task["target_url"].endswith(
        f"/internal/merchant-instructions/{instruction_id}/compile"
    )
    assert task["payload"] == {"expected_instruction_version": 1, "attempt": 0}

    retry = await client.post(
        f"/v1/incidents/{incident['incident_id']}/messages", json=message(incident)
    )
    assert retry.status_code == 202
    assert retry.json()["merchant_instruction_id"] == instruction_id
    assert len(platform.tasks.enqueued) == 1

    thread = await client.get(f"/v1/incidents/{incident['incident_id']}/thread")
    assert [item["merchant_instruction_id"] for item in thread.json()["instructions"]] == [
        instruction_id
    ]


async def test_submission_rejects_changed_idempotency_payload_and_stale_state(
    client, platform
) -> None:
    incident = await seed_goal_and_incident(platform)
    path = f"/v1/incidents/{incident['incident_id']}/messages"
    assert (await client.post(path, json=message(incident))).status_code == 202

    changed = await client.post(path, json=message(incident, source_text="Close it."))
    assert changed.status_code == 409
    assert changed.json()["detail"]["code"] == "IDEMPOTENCY_KEY_REUSED"

    stale_payload = message(incident)
    stale_payload["idempotency_key"] = "msg-002"
    stale_payload["expected_incident_version"] = 99
    stale = await client.post(path, json=stale_payload)
    assert stale.status_code == 409
    assert stale.json()["detail"]["code"] == "STALE_INCIDENT_VERSION"


async def test_reply_is_causally_linked_to_the_instruction_needing_clarification(
    client, platform
) -> None:
    incident = await seed_goal_and_incident(platform)
    path = f"/v1/incidents/{incident['incident_id']}/messages"
    first = await client.post(path, json=message(incident, source_text="Order more Hair Oil."))
    parent_id = first.json()["merchant_instruction_id"]
    parent = await platform.store.get("merchant_instructions", parent_id)
    await platform.store.patch(
        "merchant_instructions",
        parent_id,
        {"status": "NEEDS_CLARIFICATION"},
        expected_version=int(parent["_version"]),
    )
    reply_payload = message(incident, source_text="20 units with a two-day lead time.")
    reply_payload["idempotency_key"] = "msg-reply"
    reply_payload["parent_instruction_id"] = parent_id

    reply = await client.post(path, json=reply_payload)

    assert reply.status_code == 202
    assert reply.json()["causation_ref"] == {
        "artifact_type": "merchant_instruction",
        "artifact_id": parent_id,
    }


async def test_thread_projects_the_decision_produced_by_merchant_guidance(
    client, platform
) -> None:
    incident = await seed_goal_and_incident(platform)
    submitted = await client.post(
        f"/v1/incidents/{incident['incident_id']}/messages",
        json=message(incident, source_text="Baja los precios."),
    )
    instruction_id = submitted.json()["merchant_instruction_id"]
    instruction = await platform.store.get("merchant_instructions", instruction_id)
    assert instruction is not None
    await platform.store.put(
        "plans",
        "plan_price",
        {
            "plan_id": "plan_price",
            "store_id": "demo_store",
            "incident_id": incident["incident_id"],
            "workflow_run_id": "run_guidance",
            "steps": [
                {
                    "step": 1,
                    "tool": "update_product_price",
                    "parameters": {"sku": "HAIR-OIL-100", "new_price": 18.0},
                }
            ],
        },
    )
    await platform.store.patch(
        "merchant_instructions",
        instruction_id,
        {
            "status": "APPLIED",
            "directive": {
                "kind": "REQUEST_REPLAN",
                "scope": "CURRENT_INCIDENT_NEXT_RUN",
                "preferred_tools": ["update_product_price"],
                "excluded_tools": [],
            },
            "operation_workflow_run_id": "run_guidance",
            "result_refs": {
                "agent_run_id": "run_guidance",
                "selected_plan_id": "plan_price",
                "plan_ids": ["plan_price"],
                "reason_codes": [],
            },
        },
        expected_version=int(instruction["_version"]),
    )

    thread = await client.get(f"/v1/incidents/{incident['incident_id']}/thread")

    projected = next(
        item
        for item in thread.json()["instructions"]
        if item["merchant_instruction_id"] == instruction_id
    )
    assert projected["decision_outcome"] == {
        "status": "ACTED",
        "summary": (
            "Margvia reconsidered this decision using your instruction and selected "
            "a plan to adjust the product price."
        ),
        "workflow_run_id": "run_guidance",
        "selected_plan_id": "plan_price",
        "selected_tools": ["update_product_price"],
        "reason_codes": [],
        "decision_id": incident["incident_id"],
    }


@pytest.mark.parametrize(
    ("instruction_status", "selected_plan_id", "expected_status"),
    [
        ("APPLIED", None, "NO_ACTION"),
        ("REJECTED_POLICY", None, "BLOCKED_POLICY"),
        ("REJECTED_AUDIT", None, "BLOCKED_AUDIT"),
        ("REJECTED_STATE", None, "REJECTED_STATE"),
        ("STALE_VERSION", None, "STALE"),
        ("FAILED", None, "FAILED"),
        ("APPLIED", "plan_missing", "FAILED"),
    ],
)
def test_operational_instruction_outcome_has_a_closed_truthful_status(
    instruction_status: str,
    selected_plan_id: str | None,
    expected_status: str,
) -> None:
    instruction = {
        "incident_id": "inc_guidance",
        "status": instruction_status,
        "directive": {
            "kind": "REQUEST_REPLAN",
            "scope": "CURRENT_INCIDENT_NEXT_RUN",
            "preferred_tools": ["update_product_price"],
            "excluded_tools": [],
        },
        "operation_workflow_run_id": "run_guidance",
        "result_refs": {
            "agent_run_id": "run_guidance",
            "selected_plan_id": selected_plan_id,
            "plan_ids": [selected_plan_id] if selected_plan_id else [],
            "reason_codes": ["PRICE_CHANGE_LIMIT"],
        },
    }

    outcome = _instruction_decision_outcome(instruction, {})

    assert outcome is not None
    assert outcome["status"] == expected_status
    assert outcome["reason_codes"] == ["PRICE_CHANGE_LIMIT"]


def test_non_operational_instruction_has_no_decision_outcome() -> None:
    instruction = {
        "incident_id": "inc_guidance",
        "status": "APPLIED",
        "directive": {"kind": "REQUEST_EXPLANATION", "topic": "CURRENT_STATUS"},
        "operation_workflow_run_id": "run_guidance",
        "result_refs": {"agent_run_id": "run_guidance"},
    }

    assert _instruction_decision_outcome(instruction, {}) is None
