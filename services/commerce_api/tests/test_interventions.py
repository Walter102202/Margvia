"""Durable, idempotent intake for incident-scoped merchant messages."""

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
