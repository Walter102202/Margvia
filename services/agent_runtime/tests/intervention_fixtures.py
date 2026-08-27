"""Production-shaped merchant-instruction fixtures for agent runtime tests."""

from margvia_domain import (
    DirectiveCompilation,
    InstructionStatusEntry,
    MerchantInstruction,
)
from margvia_platform.ports import Platform

from .conftest import CORRELATION_ID, GOAL_ID, INCIDENT_ID, ROOT_TRIGGER_ID, STORE_ID


async def seed_instruction_chain(platform: Platform) -> dict:
    incident = await platform.store.get("incidents", INCIDENT_ID)
    goal = await platform.store.get("goals", GOAL_ID)
    assert incident is not None and goal is not None
    await platform.store.patch(
        "incidents",
        INCIDENT_ID,
        {"status": "NO_ACTION", "goal_version": 1},
        expected_version=int(incident["_version"]),
    )
    now = platform.clock.now()
    instruction = MerchantInstruction(
        merchant_instruction_id="minst_compile0001",
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        incident_id=INCIDENT_ID,
        source_text="Request 20 Herbal Shampoo units with a two-day lead time.",
        expected_incident_version=2,
        expected_goal_store_version=int(goal["_version"]),
        idempotency_key="compile-001",
        payload_hash="fixture-hash",
        status_history=[InstructionStatusEntry(status="RECEIVED", at=now)],
        correlation_id=CORRELATION_ID,
        root_trigger_id=ROOT_TRIGGER_ID,
        causation_ref={"artifact_type": "incident", "artifact_id": INCIDENT_ID},
        created_at=now,
    )
    await platform.store.put(
        "merchant_instructions",
        instruction.merchant_instruction_id,
        instruction.model_dump(mode="json"),
        expected_version=0,
    )
    stored = await platform.store.get(
        "merchant_instructions", instruction.merchant_instruction_id
    )
    assert stored is not None
    return stored


async def seed_validated_instruction(
    platform: Platform, directive: dict, *, incident_status: str
) -> dict:
    incident = await platform.store.get("incidents", INCIDENT_ID)
    goal = await platform.store.get("goals", GOAL_ID)
    assert incident is not None and goal is not None
    await platform.store.patch(
        "incidents",
        INCIDENT_ID,
        {"status": incident_status, "goal_version": 1},
        expected_version=int(incident["_version"]),
    )
    current = await platform.store.get("incidents", INCIDENT_ID)
    assert current is not None
    compilation = DirectiveCompilation(
        status="READY", directive=directive, reason_code=None, missing_fields=[]
    )
    now = platform.clock.now()
    instruction = MerchantInstruction(
        merchant_instruction_id="minst_dispatch001",
        store_id=STORE_ID,
        goal_id=GOAL_ID,
        compiled_goal_version=1,
        incident_id=INCIDENT_ID,
        source_text="merchant test instruction",
        expected_incident_version=int(current["_version"]),
        expected_goal_store_version=int(goal["_version"]),
        idempotency_key="dispatch-001",
        payload_hash="dispatch-fixture-hash",
        compilation=compilation,
        directive=compilation.directive,
        status="VALIDATED",
        status_history=[
            InstructionStatusEntry(status="RECEIVED", at=now),
            InstructionStatusEntry(status="VALIDATED", at=now),
        ],
        compile_workflow_run_id="run_compile_fixture",
        correlation_id=CORRELATION_ID,
        root_trigger_id=ROOT_TRIGGER_ID,
        causation_ref={"artifact_type": "incident", "artifact_id": INCIDENT_ID},
        created_at=now,
        compiled_at=now,
    )
    await platform.store.put(
        "merchant_instructions",
        instruction.merchant_instruction_id,
        instruction.model_dump(mode="json"),
        expected_version=0,
    )
    stored = await platform.store.get(
        "merchant_instructions", instruction.merchant_instruction_id
    )
    assert stored is not None
    return stored
