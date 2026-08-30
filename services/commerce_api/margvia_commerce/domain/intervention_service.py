"""Durable merchant-message intake and incident thread projection.

The public command persists an immutable natural-language instruction before
submitting asynchronous compilation.  It never changes incident state and no
raw merchant text can reach a tool executor.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Literal

from margvia_domain import (
    CausationRef,
    InstructionStatusEntry,
    MerchantInstruction,
    MerchantInstructionStatus,
    new_id,
)
from margvia_domain.business_clock import business_now
from margvia_platform.ports import Platform, Txn
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .narrative_service import tool_business_text

INCIDENTS = "incidents"
GOALS = "goals"
INTERVENTION_REQUESTS = "intervention_requests"
MERCHANT_INSTRUCTIONS = "merchant_instructions"
MERCHANT_INSTRUCTION_KEYS = "merchant_instruction_keys"
GOAL_AMENDMENTS = "goal_amendments"
GOAL_REVISIONS = "goal_revisions"
PLANS = "plans"
OPERATIONAL_DIRECTIVES = frozenset({"EXECUTE_ACTION", "REQUEST_REPLAN"})


def _instruction_decision_outcome(
    instruction: dict[str, Any], plans_by_id: dict[str, dict]
) -> dict[str, Any] | None:
    directive = instruction.get("directive") or {}
    workflow_run_id = instruction.get("operation_workflow_run_id")
    if directive.get("kind") not in OPERATIONAL_DIRECTIVES or not workflow_run_id:
        return None
    refs = instruction.get("result_refs") or {}
    selected_plan_id = refs.get("selected_plan_id")
    reason_codes = list(
        dict.fromkeys(
            [str(code) for code in refs.get("reason_codes") or []]
            + [
                str(error.get("code"))
                for error in instruction.get("validation_errors") or []
                if error.get("code")
            ]
        )
    )
    base = {
        "workflow_run_id": str(workflow_run_id),
        "selected_plan_id": str(selected_plan_id) if selected_plan_id else None,
        "selected_tools": [],
        "reason_codes": reason_codes,
        "decision_id": str(instruction.get("incident_id")),
    }
    status = str(instruction.get("status") or "")
    if status == "APPLIED" and selected_plan_id:
        selected_plan = plans_by_id.get(str(selected_plan_id))
        if selected_plan is None:
            return {
                "status": "FAILED",
                "summary": "Margvia read your instruction, but its decision record is incomplete.",
                **base,
            }
        selected_tools = list(
            dict.fromkeys(
                str(step.get("tool"))
                for step in selected_plan.get("steps") or []
                if step.get("tool")
            )
        )
        actions = [tool_business_text(tool) for tool in selected_tools]
        action = ", then ".join(actions) if actions else "make a business change"
        return {
            "status": "ACTED",
            "summary": (
                "Margvia reconsidered this decision using your instruction and selected "
                f"a plan to {action}."
            ),
            **base,
            "selected_tools": selected_tools,
        }
    if status == "APPLIED":
        return {
            "status": "NO_ACTION",
            "summary": (
                "Margvia reconsidered this decision and decided that no safe, worthwhile "
                "change should run now."
            ),
            **base,
        }
    terminal_copy = {
        "REJECTED_POLICY": (
            "BLOCKED_POLICY",
            "Margvia considered your instruction, but your goal rules stopped the proposed change.",
        ),
        "REJECTED_AUDIT": (
            "BLOCKED_AUDIT",
            "Margvia considered your instruction, but the safety review stopped the proposed change.",
        ),
        "REJECTED_STATE": (
            "REJECTED_STATE",
            "Margvia read your instruction, but the situation changed before it could run.",
        ),
        "STALE_VERSION": (
            "STALE",
            "Margvia read your instruction, but the goal changed before it could run.",
        ),
        "FAILED": (
            "FAILED",
            "Margvia read your instruction, but the new decision could not finish.",
        ),
    }
    outcome = terminal_copy.get(status)
    if outcome is None:
        return None
    outcome_status, summary = outcome
    return {"status": outcome_status, "summary": summary, **base}


class MerchantMessageCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_text: str = Field(min_length=1, max_length=2_000)
    intervention_request_id: str | None = None
    parent_instruction_id: str | None = None
    expected_incident_version: int = Field(ge=1)
    expected_goal_version: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1, max_length=200)
    channel: Literal["console"] = "console"

    @field_validator("source_text")
    @classmethod
    def source_text_must_have_content(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("source_text cannot be blank")
        return stripped


class IncidentThread(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incident_id: str
    requests: list[dict[str, Any]] = Field(default_factory=list)
    instructions: list[dict[str, Any]] = Field(default_factory=list)
    amendments: list[dict[str, Any]] = Field(default_factory=list)
    goal_revisions: list[dict[str, Any]] = Field(default_factory=list)
    turns: list[dict[str, Any]] = Field(default_factory=list)
    goal_comparisons: list[dict[str, Any]] = Field(default_factory=list)
    active_instruction_id: str | None = None
    can_submit: bool
    allowed_directives: list[str] = Field(default_factory=list)


class InterventionNotFoundError(Exception):
    pass


class InterventionConflictError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class InterventionQueueError(Exception):
    def __init__(self, instruction_id: str) -> None:
        super().__init__(f"could not enqueue instruction {instruction_id}")
        self.instruction_id = instruction_id


def canonical_command_hash(command: MerchantMessageCommand) -> str:
    payload = json.dumps(
        command.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def instruction_key_id(store_id: str, idempotency_key: str) -> str:
    value = f"{store_id}\0{idempotency_key}".encode()
    return "mkey_" + hashlib.sha256(value).hexdigest()


async def require_store_incident(txn: Txn, store_id: str, incident_id: str) -> dict:
    incident = await txn.get(INCIDENTS, incident_id)
    if incident is None or incident.get("store_id") != store_id:
        raise InterventionNotFoundError(f"incident {incident_id!r} does not exist")
    return incident


def require_expected_version(document: dict, expected_version: int) -> None:
    if int(document.get("_version", 0)) != expected_version:
        raise InterventionConflictError(
            "STALE_INCIDENT_VERSION",
            f"incident version changed from {expected_version} to {document.get('_version')}",
        )


def require_same_payload(document: dict, payload_hash: str) -> None:
    if document.get("payload_hash") != payload_hash:
        raise InterventionConflictError(
            "IDEMPOTENCY_KEY_REUSED",
            "the idempotency key was already used for a different merchant message",
        )


def parse_instruction(document: dict) -> MerchantInstruction:
    data = {key: value for key, value in document.items() if not key.startswith("_")}
    return MerchantInstruction.model_validate(data)


def build_received_instruction(
    *,
    incident: dict,
    goal: dict,
    command: MerchantMessageCommand,
    payload_hash: str,
    now: datetime,
    causation_ref: CausationRef,
) -> MerchantInstruction:
    instruction_id = new_id("minst")
    return MerchantInstruction(
        merchant_instruction_id=instruction_id,
        store_id=str(incident["store_id"]),
        goal_id=str(incident["goal_id"]),
        incident_id=str(incident["incident_id"]),
        intervention_request_id=command.intervention_request_id,
        parent_instruction_id=command.parent_instruction_id,
        source_text=command.source_text,
        channel=command.channel,
        expected_incident_version=command.expected_incident_version,
        expected_goal_store_version=int(goal["_version"]),
        idempotency_key=command.idempotency_key,
        payload_hash=payload_hash,
        status=MerchantInstructionStatus.RECEIVED,
        status_history=[
            InstructionStatusEntry(status=MerchantInstructionStatus.RECEIVED, at=now)
        ],
        correlation_id=str(incident["correlation_id"]),
        root_trigger_id=str(incident["root_trigger_id"]),
        causation_ref=causation_ref,
        created_at=now,
    )


class InterventionService:
    def __init__(self, platform: Platform) -> None:
        self._platform = platform
        self._store = platform.store
        self._clock = platform.clock
        self._settings = platform.settings
        self.store_id = platform.settings.store_id

    async def submit_message(
        self, incident_id: str, command: MerchantMessageCommand
    ) -> MerchantInstruction:
        payload_hash = canonical_command_hash(command)
        key_id = instruction_key_id(self.store_id, command.idempotency_key)

        async def create(txn: Txn) -> tuple[MerchantInstruction, bool]:
            incident = await require_store_incident(txn, self.store_id, incident_id)
            require_expected_version(incident, command.expected_incident_version)
            goal_id = str(incident.get("goal_id") or "")
            goal = await txn.get(GOALS, goal_id) if goal_id else None
            if goal is None or goal.get("store_id") != self.store_id:
                raise InterventionNotFoundError(f"goal {goal_id!r} does not exist")
            if int(goal.get("version", 1)) != command.expected_goal_version:
                raise InterventionConflictError(
                    "STALE_GOAL_VERSION",
                    "the active GoalContract version changed before this message",
                )
            if goal.get("status") in {"cancelled", "completed"}:
                raise InterventionConflictError(
                    "GOAL_NOT_ACTIVE", "the incident goal no longer accepts instructions"
                )

            key_doc = await txn.get(MERCHANT_INSTRUCTION_KEYS, key_id)
            if key_doc is not None:
                existing = await txn.get(
                    MERCHANT_INSTRUCTIONS, str(key_doc["merchant_instruction_id"])
                )
                if existing is None:
                    raise RuntimeError("idempotency key points to a missing instruction")
                require_same_payload(existing, payload_hash)
                return parse_instruction(existing), False

            cause = CausationRef(artifact_type="incident", artifact_id=incident_id)
            if command.intervention_request_id:
                request = await txn.get(
                    INTERVENTION_REQUESTS, command.intervention_request_id
                )
                if (
                    request is None
                    or request.get("store_id") != self.store_id
                    or request.get("incident_id") != incident_id
                ):
                    raise InterventionNotFoundError(
                        f"intervention request {command.intervention_request_id!r} does not exist"
                    )
                if request.get("status") not in {"OPEN", "PENDING_CONFIRMATION"}:
                    raise InterventionConflictError(
                        "INTERVENTION_REQUEST_CLOSED",
                        "the intervention request no longer accepts an answer",
                    )
                cause = CausationRef(
                    artifact_type="intervention_request",
                    artifact_id=command.intervention_request_id,
                )
            if command.parent_instruction_id:
                parent = await txn.get(
                    MERCHANT_INSTRUCTIONS, command.parent_instruction_id
                )
                if (
                    parent is None
                    or parent.get("store_id") != self.store_id
                    or parent.get("incident_id") != incident_id
                ):
                    raise InterventionNotFoundError(
                        f"parent instruction {command.parent_instruction_id!r} does not exist"
                    )
                if parent.get("status") not in {
                    "NEEDS_CLARIFICATION",
                    "REJECTED_POLICY",
                    "REJECTED_AUDIT",
                    "REJECTED_STATE",
                    "STALE_VERSION",
                }:
                    raise InterventionConflictError(
                        "PARENT_INSTRUCTION_CLOSED",
                        "the selected parent instruction does not accept a reply",
                    )
                depth = 1
                ancestor = parent
                while ancestor.get("parent_instruction_id"):
                    depth += 1
                    if depth > 3:
                        raise InterventionConflictError(
                            "CLARIFICATION_LIMIT_REACHED",
                            "the clarification chain already has three merchant answers",
                        )
                    ancestor = await txn.get(
                        MERCHANT_INSTRUCTIONS, str(ancestor["parent_instruction_id"])
                    )
                    if ancestor is None:
                        raise InterventionNotFoundError("clarification parent chain is incomplete")
                cause = CausationRef(
                    artifact_type="merchant_instruction",
                    artifact_id=command.parent_instruction_id,
                )

            instruction = build_received_instruction(
                incident=incident,
                goal=goal,
                command=command,
                payload_hash=payload_hash,
                now=self._clock.now(),
                causation_ref=cause,
            )
            await txn.put(
                MERCHANT_INSTRUCTIONS,
                instruction.merchant_instruction_id,
                instruction.model_dump(mode="json"),
                expected_version=0,
            )
            await txn.put(
                MERCHANT_INSTRUCTION_KEYS,
                key_id,
                {
                    "store_id": self.store_id,
                    "idempotency_key_hash": key_id,
                    "merchant_instruction_id": instruction.merchant_instruction_id,
                    "payload_hash": payload_hash,
                },
                expected_version=0,
            )
            return instruction, True

        instruction, created = await self._store.run_transaction(create)
        if created or instruction.status is MerchantInstructionStatus.QUEUE_FAILED:
            await self._enqueue_compile(instruction)
        return instruction

    async def _enqueue_compile(self, instruction: MerchantInstruction) -> None:
        stored = await self._store.get(
            MERCHANT_INSTRUCTIONS, instruction.merchant_instruction_id
        )
        if stored is None:
            raise RuntimeError("persisted merchant instruction disappeared before enqueue")
        try:
            await self._platform.tasks.enqueue(
                self._settings.queue_merchant_instructions,
                self._settings.agent_runtime_url.rstrip("/")
                + f"/internal/merchant-instructions/{instruction.merchant_instruction_id}/compile",
                {
                    "expected_instruction_version": int(stored["_version"]),
                    "attempt": 0,
                },
                0,
                {"X-Margvia-Internal": self._settings.internal_token},
            )
        except Exception as exc:
            now = self._clock.now()
            history = list(stored.get("status_history") or [])
            history.append(
                InstructionStatusEntry(
                    status=MerchantInstructionStatus.QUEUE_FAILED,
                    at=now,
                    code="QUEUE_FAILED",
                ).model_dump(mode="json")
            )
            await self._store.patch(
                MERCHANT_INSTRUCTIONS,
                instruction.merchant_instruction_id,
                {"status": "QUEUE_FAILED", "status_history": history},
                expected_version=int(stored["_version"]),
            )
            raise InterventionQueueError(instruction.merchant_instruction_id) from exc

    async def get_instruction(self, instruction_id: str) -> dict:
        instruction = await self._store.get(MERCHANT_INSTRUCTIONS, instruction_id)
        if instruction is None or instruction.get("store_id") != self.store_id:
            raise InterventionNotFoundError(
                f"merchant instruction {instruction_id!r} does not exist"
            )
        return instruction

    async def get_thread(self, incident_id: str) -> IncidentThread:
        incident = await self._store.get(INCIDENTS, incident_id)
        if incident is None or incident.get("store_id") != self.store_id:
            raise InterventionNotFoundError(f"incident {incident_id!r} does not exist")
        goal = (
            await self._store.get(GOALS, str(incident.get("goal_id")))
            if incident.get("goal_id")
            else None
        )
        filters = [("store_id", "==", self.store_id), ("incident_id", "==", incident_id)]
        requests = await self._store.query(INTERVENTION_REQUESTS, filters)
        await self._refresh_request_lifecycle(goal, requests)
        requests = await self._store.query(INTERVENTION_REQUESTS, filters)
        instructions = await self._store.query(MERCHANT_INSTRUCTIONS, filters)
        amendments = await self._store.query(GOAL_AMENDMENTS, filters)
        revisions = await self._store.query(
            GOAL_REVISIONS,
            [("store_id", "==", self.store_id), ("goal_id", "==", incident.get("goal_id"))],
        )
        plans = await self._store.query(
            PLANS,
            [("store_id", "==", self.store_id), ("incident_id", "==", incident_id)],
        )
        requests.sort(key=lambda item: str(item.get("created_at") or ""))
        instructions.sort(key=lambda item: str(item.get("created_at") or ""))
        amendments.sort(key=lambda item: str(item.get("created_at") or ""))
        revisions.sort(key=lambda item: int(item.get("version", 0)))
        plans_by_id = {str(plan.get("plan_id")): plan for plan in plans}
        projected_instructions: list[dict[str, Any]] = []
        for instruction in instructions:
            projected = dict(instruction)
            outcome = _instruction_decision_outcome(instruction, plans_by_id)
            if outcome is not None:
                projected["decision_outcome"] = outcome
            projected_instructions.append(projected)
        instructions = projected_instructions

        turns = [
            {
                "turn_id": item["intervention_request_id"],
                "role": "assistant",
                "kind": "INTERVENTION_REQUEST",
                "at": item.get("created_at"),
                "reason": item.get("reason"),
            }
            for item in requests
        ] + [
            {
                "turn_id": item["merchant_instruction_id"],
                "role": "merchant",
                "kind": "MERCHANT_INSTRUCTION",
                "at": item.get("created_at"),
                "text": item.get("source_text"),
                "status": item.get("status"),
            }
            for item in instructions
        ]
        turns.extend(
            {
                "turn_id": item["goal_amendment_id"],
                "role": "margvia",
                "kind": "GOAL_AMENDMENT",
                "at": item.get("confirmed_at") or item.get("created_at"),
                "status": item.get("status"),
                "effect": item.get("effect"),
                "before_value": item.get("before_value"),
                "after_value": item.get("after_value"),
            }
            for item in amendments
        )
        turns.sort(key=lambda item: str(item.get("at") or ""))
        comparisons: list[dict[str, Any]] = []
        for amendment in amendments:
            if amendment.get("status") not in {
                "CONFIRMED_PENDING_REEVALUATION",
                "CONFIRMED",
            }:
                continue
            change = dict(amendment.get("change") or {})
            change.pop("new_value", None)
            comparison_change = {
                **change,
                "before": amendment.get("before_value"),
                "after": amendment.get("after_value"),
            }
            before_policy = next(
                (
                    plan.get("policy")
                    for plan in reversed(plans)
                    if int(plan.get("goal_version", 1))
                    == int(amendment.get("base_goal_version", 0))
                    and not (plan.get("policy") or {}).get("allowed", True)
                ),
                None,
            )
            after_policy = next(
                (
                    plan.get("policy")
                    for plan in reversed(plans)
                    if int(plan.get("goal_version", 1))
                    == int(amendment.get("proposed_goal_version", 0))
                ),
                None,
            )
            comparison: dict[str, Any] = {
                "from_version": amendment.get("base_goal_version"),
                "to_version": amendment.get("proposed_goal_version"),
                "change": comparison_change,
                "effect": amendment.get("effect"),
            }
            if before_policy is not None:
                comparison["before_policy"] = before_policy
            if after_policy is not None:
                comparison["after_policy"] = after_policy
            comparisons.append(comparison)
        terminal = {
            "NEEDS_CLARIFICATION",
            "UNSUPPORTED",
            "FAILED_SCHEMA",
            "APPLIED",
            "REJECTED_POLICY",
            "REJECTED_AUDIT",
            "REJECTED_STATE",
            "STALE_VERSION",
            "DECLINED",
            "FAILED",
        }
        active = next(
            (
                item["merchant_instruction_id"]
                for item in reversed(instructions)
                if item.get("status") not in terminal
            ),
            None,
        )
        open_request = next(
            (
                item
                for item in reversed(requests)
                if item.get("status") in {"OPEN", "PENDING_CONFIRMATION"}
            ),
            None,
        )
        allowed = list((open_request or {}).get("allowed_directives") or [])
        if not allowed:
            allowed = [
                "EXECUTE_ACTION",
                "REQUEST_REPLAN",
                "ACCEPT_AND_CLOSE",
                "REQUEST_EXPLANATION",
                "AMEND_GOAL_CONTRACT",
            ]
        can_submit = bool(goal and goal.get("status") in {"active", "paused"})
        return IncidentThread(
            incident_id=incident_id,
            requests=requests,
            instructions=instructions,
            amendments=amendments,
            goal_revisions=revisions,
            turns=turns,
            goal_comparisons=comparisons,
            active_instruction_id=active,
            can_submit=can_submit,
            allowed_directives=allowed,
        )

    async def _refresh_request_lifecycle(
        self, goal: dict | None, requests: list[dict]
    ) -> None:
        now = await business_now(self._store, self.store_id, self._clock.now())
        for request in requests:
            if request.get("status") not in {"OPEN", "PENDING_CONFIRMATION"}:
                continue
            status: str | None = None
            if goal is None or goal.get("status") in {"cancelled", "completed"}:
                status = "CANCELLED"
            else:
                expires = request.get("expires_at")
                if expires and datetime.fromisoformat(str(expires)) <= now:
                    status = "EXPIRED"
            if status:
                await self._store.patch(
                    INTERVENTION_REQUESTS,
                    str(request["intervention_request_id"]),
                    {"status": status},
                    expected_version=int(request["_version"]),
                )
