"""Explicit confirmation versions a goal without moving horizon or baseline."""

import asyncio

from margvia_domain import (
    DirectiveCompilation,
    InstructionStatusEntry,
    MerchantInstruction,
)

from .intervention_fixtures import seed_goal_and_incident


async def seed_amendment_instruction(platform) -> tuple[dict, dict, dict]:
    incident = await seed_goal_and_incident(platform)
    goal = await platform.store.get("goals", incident["goal_id"])
    assert goal is not None
    await platform.store.patch(
        "goals",
        goal["goal_id"],
        {"baseline_weekly_revenue": 8_400.0},
        expected_version=int(goal["_version"]),
    )
    goal = await platform.store.get("goals", incident["goal_id"])
    assert goal is not None
    compilation = DirectiveCompilation.model_validate(
        {
            "status": "READY",
            "directive": {
                "kind": "AMEND_GOAL_CONTRACT",
                "change": {
                    "type": "SET_CONSTRAINT_VALUE",
                    "constraint_path": (
                        "risk_constraints.maximum_stockout_probability_after_action"
                    ),
                    "new_value": 0.25,
                },
            },
            "reason_code": None,
            "missing_fields": [],
        }
    )
    now = platform.clock.now()
    instruction = MerchantInstruction(
        merchant_instruction_id="minst_amend_goal",
        store_id=goal["store_id"],
        goal_id=goal["goal_id"],
        compiled_goal_version=1,
        incident_id=incident["incident_id"],
        source_text="Allow up to 25% stockout risk.",
        expected_incident_version=incident["_version"],
        expected_goal_store_version=goal["_version"],
        idempotency_key="amend-001",
        payload_hash="amend-fixture-hash",
        compilation=compilation,
        directive=compilation.directive,
        status="VALIDATED",
        status_history=[InstructionStatusEntry(status="VALIDATED", at=now)],
        correlation_id=incident["correlation_id"],
        root_trigger_id=incident["root_trigger_id"],
        causation_ref={"artifact_type": "incident", "artifact_id": incident["incident_id"]},
        created_at=now,
        compiled_at=now,
    )
    await platform.store.put(
        "merchant_instructions",
        instruction.merchant_instruction_id,
        instruction.model_dump(mode="json"),
        expected_version=0,
    )
    stored_instruction = await platform.store.get(
        "merchant_instructions", instruction.merchant_instruction_id
    )
    assert stored_instruction is not None
    return goal, incident, stored_instruction


async def test_proposal_requires_confirmation_then_versions_same_frozen_goal(
    client, platform, internal_headers
) -> None:
    before, incident, instruction = await seed_amendment_instruction(platform)

    proposed = await client.post(
        f"/internal/goals/{before['goal_id']}/amendments",
        json={
            "merchant_instruction_id": instruction["merchant_instruction_id"],
            "expected_goal_version": before["version"],
            "expected_instruction_version": instruction["_version"],
        },
        headers=internal_headers,
    )

    assert proposed.status_code == 200, proposed.text
    amendment = proposed.json()
    unchanged = await platform.store.get("goals", before["goal_id"])
    assert amendment["status"] == "AWAITING_CONFIRMATION"
    assert amendment["effect"] == "RELAXATION"
    assert amendment["before_value"] == 0.10
    assert amendment["after_value"] == 0.25
    assert unchanged["version"] == 1
    assert unchanged["risk_constraints"] == before["risk_constraints"]

    confirmed = await client.post(
        f"/v1/goals/{before['goal_id']}/amendments/"
        f"{amendment['goal_amendment_id']}/confirm",
        json={
            "expected_goal_store_version": before["_version"],
            "expected_goal_version": before["version"],
            "expected_amendment_version": amendment["_version"],
        },
    )

    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    after = await platform.store.get("goals", before["goal_id"])
    assert body["amendment"]["status"] == "CONFIRMED_PENDING_REEVALUATION"
    assert after["goal_id"] == before["goal_id"]
    assert after["version"] == before["version"] + 1
    assert after["horizon"] == before["horizon"]
    assert after["baseline_weekly_revenue"] == before["baseline_weekly_revenue"]
    assert after["risk_constraints"][
        "maximum_stockout_probability_after_action"
    ] == 0.25
    assert await platform.store.get("goal_revisions", f"{before['goal_id']}:v1")
    assert await platform.store.get("goal_revisions", f"{before['goal_id']}:v2")
    event = await platform.store.get("events", body["event_id"])
    assert event["event_type"] == "goal.amended"
    assert event["causation_ref"] == {
        "artifact_type": "goal_amendment",
        "artifact_id": amendment["goal_amendment_id"],
    }
    assert event["root_trigger_id"] == incident["root_trigger_id"]
    assert platform.tasks.enqueued[-1]["target_url"].endswith(
        f"/internal/goals/amendments/{amendment['goal_amendment_id']}/reevaluate"
    )
    thread = (
        await client.get(f"/v1/incidents/{incident['incident_id']}/thread")
    ).json()
    assert thread["goal_comparisons"] == [
        {
            "from_version": 1,
            "to_version": 2,
            "change": {
                "type": "SET_CONSTRAINT_VALUE",
                "constraint_path": (
                    "risk_constraints.maximum_stockout_probability_after_action"
                ),
                "before": 0.10,
                "after": 0.25,
            },
            "effect": "RELAXATION",
        }
    ]
    trace = (
        await client.get(f"/v1/incidents/{incident['incident_id']}/trace")
    ).json()
    assert trace["artifacts"]["goal_amendments"][0]["goal_amendment_id"] == amendment[
        "goal_amendment_id"
    ]
    assert [item["version"] for item in trace["artifacts"]["goal_revisions"]] == [1, 2]
    stages = [entry["stage"] for entry in trace["timeline"]]
    assert stages.index("merchant_instruction") < stages.index("goal_amendment_confirmed")


async def test_paused_goal_makes_pending_amendment_stale(
    client, platform, internal_headers
) -> None:
    goal, _incident, instruction = await seed_amendment_instruction(platform)
    proposed = await client.post(
        f"/internal/goals/{goal['goal_id']}/amendments",
        json={
            "merchant_instruction_id": instruction["merchant_instruction_id"],
            "expected_goal_version": goal["version"],
            "expected_instruction_version": instruction["_version"],
        },
        headers=internal_headers,
    )
    amendment = proposed.json()
    await platform.store.patch(
        "goals", goal["goal_id"], {"status": "paused"}, expected_version=int(goal["_version"])
    )
    paused = await platform.store.get("goals", goal["goal_id"])

    response = await client.post(
        f"/v1/goals/{goal['goal_id']}/amendments/{amendment['goal_amendment_id']}/confirm",
        json={
            "expected_goal_store_version": paused["_version"],
            "expected_goal_version": paused["version"],
            "expected_amendment_version": amendment["_version"],
        },
    )

    assert response.status_code == 409
    assert (await platform.store.get("goals", goal["goal_id"]))["status"] == "paused"
    stored = await platform.store.get("goal_amendments", amendment["goal_amendment_id"])
    assert stored["status"] == "STALE"
    stale_instruction = await platform.store.get(
        "merchant_instructions", instruction["merchant_instruction_id"]
    )
    assert stale_instruction["status"] == "STALE_VERSION"


async def test_decline_terminalizes_the_instruction(client, platform, internal_headers) -> None:
    goal, _incident, instruction = await seed_amendment_instruction(platform)
    proposed = await client.post(
        f"/internal/goals/{goal['goal_id']}/amendments",
        json={
            "merchant_instruction_id": instruction["merchant_instruction_id"],
            "expected_goal_version": goal["version"],
            "expected_instruction_version": instruction["_version"],
        },
        headers=internal_headers,
    )
    amendment = proposed.json()

    response = await client.post(
        f"/v1/goals/{goal['goal_id']}/amendments/{amendment['goal_amendment_id']}/decline",
        json={"expected_amendment_version": amendment["_version"]},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "DECLINED"
    stored_instruction = await platform.store.get(
        "merchant_instructions", instruction["merchant_instruction_id"]
    )
    assert stored_instruction["status"] == "DECLINED"
    thread = await client.get(f"/v1/incidents/{stored_instruction['incident_id']}/thread")
    assert thread.json()["active_instruction_id"] is None


def _yield_after(monkeypatch, store, method: str) -> None:
    """Make ``store.<method>`` hand the loop back after answering.

    The in-memory store never awaits real I/O, so two coroutines that both
    read "nothing here yet" before either writes would otherwise run back to
    back and never interleave. Firestore interleaves them for free; this is
    the local stand-in for that window.
    """
    original = getattr(store, method)

    async def yielding(*args, **kwargs):
        result = await original(*args, **kwargs)
        await asyncio.sleep(0)
        return result

    monkeypatch.setattr(store, method, yielding)


async def test_concurrent_proposals_of_one_instruction_yield_one_amendment(
    client, platform, internal_headers, monkeypatch
) -> None:
    # A second caller (a lease-expiry retry, an operator replay) proposing the
    # same instruction while the first is mid-flight: both must answer with
    # the SAME amendment, and the instruction must point at it. A second
    # amendment document would be an orphan the merchant could later confirm.
    before, _incident, instruction = await seed_amendment_instruction(platform)
    _yield_after(monkeypatch, platform.store, "query")
    body = {
        "merchant_instruction_id": instruction["merchant_instruction_id"],
        "expected_goal_version": before["version"],
        "expected_instruction_version": instruction["_version"],
    }
    path = f"/internal/goals/{before['goal_id']}/amendments"

    first, second = await asyncio.gather(
        client.post(path, json=body, headers=internal_headers),
        client.post(path, json=body, headers=internal_headers),
    )

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["goal_amendment_id"] == second.json()["goal_amendment_id"]
    amendments = await platform.store.query(
        "goal_amendments",
        [("merchant_instruction_id", "==", instruction["merchant_instruction_id"])],
    )
    assert len(amendments) == 1
    stored = await platform.store.get(
        "merchant_instructions", instruction["merchant_instruction_id"]
    )
    assert stored["status"] == "AWAITING_CONFIRMATION"
    assert stored["result_refs"] == {"goal_amendment_id": amendments[0]["goal_amendment_id"]}


async def test_a_double_submitted_confirmation_is_answered_idempotently(
    client, platform, internal_headers, monkeypatch
) -> None:
    # The merchant's client retried the confirm (or double-clicked) and both
    # copies passed the pre-transaction read. One applies; the other must get
    # the same 200 its retry exists for — not a 409 for a request that worked.
    before, _incident, instruction = await seed_amendment_instruction(platform)
    proposed = await client.post(
        f"/internal/goals/{before['goal_id']}/amendments",
        json={
            "merchant_instruction_id": instruction["merchant_instruction_id"],
            "expected_goal_version": before["version"],
            "expected_instruction_version": instruction["_version"],
        },
        headers=internal_headers,
    )
    amendment = proposed.json()
    _yield_after(monkeypatch, platform.store, "get")
    path = (
        f"/v1/goals/{before['goal_id']}/amendments/{amendment['goal_amendment_id']}/confirm"
    )
    body = {
        "expected_goal_store_version": before["_version"],
        "expected_goal_version": before["version"],
        "expected_amendment_version": amendment["_version"],
    }

    first, second = await asyncio.gather(
        client.post(path, json=body), client.post(path, json=body)
    )

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert first.json()["event_id"] == second.json()["event_id"]
    after = await platform.store.get("goals", before["goal_id"])
    assert after["version"] == before["version"] + 1
    events = await platform.store.query("events", [("event_type", "==", "goal.amended")])
    assert len(events) == 1
    revisions = await platform.store.query(
        "goal_revisions", [("goal_id", "==", before["goal_id"])]
    )
    assert sorted(item["version"] for item in revisions) == [1, 2]
