"""Commerce-owned proposal and confirmation of versioned GoalContracts."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Literal

from margvia_domain import (
    AMENDABLE_CONSTRAINTS,
    AddAllowedAction,
    AmendGoalContractDirective,
    GoalAmendment,
    GoalContract,
    GoalRevision,
    MerchantInstruction,
    RemoveAllowedAction,
    SetConstraintValue,
)
from margvia_domain.business_clock import business_now
from margvia_events import RawEvent, envelope_attributes, new_child_event
from margvia_obs import attrs_inject
from margvia_platform.ports import Platform, Txn
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .event_service import PRODUCER_SERVICE

GOALS = "goals"
INCIDENTS = "incidents"
MERCHANT_INSTRUCTIONS = "merchant_instructions"
INTERVENTION_REQUESTS = "intervention_requests"
GOAL_AMENDMENTS = "goal_amendments"
GOAL_REVISIONS = "goal_revisions"
EVENTS = "events"


class ProposeGoalAmendment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchant_instruction_id: str = Field(min_length=1)
    expected_goal_version: int = Field(ge=1)
    expected_instruction_version: int = Field(ge=1)


class ConfirmGoalAmendment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_goal_store_version: int = Field(ge=1)
    expected_goal_version: int = Field(ge=1)
    expected_amendment_version: int = Field(ge=1)


class DeclineGoalAmendment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_amendment_version: int = Field(ge=1)


class GoalAmendmentConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: dict[str, Any]
    amendment: dict[str, Any]
    event_id: str
    reevaluation_status: Literal["PENDING", "COMPLETE"]


class GoalAmendmentNotFoundError(Exception):
    pass


class GoalAmendmentConflictError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _without_metadata(document: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in document.items() if not key.startswith("_")}


def _goal_contract(document: dict[str, Any]) -> GoalContract:
    fields = GoalContract.model_fields
    return GoalContract.model_validate(
        {key: value for key, value in document.items() if key in fields}
    )


def _contract_hash(contract: GoalContract) -> str:
    canonical = json.dumps(
        contract.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(canonical).hexdigest()


def _read_path(data: dict[str, Any], path: str) -> Any:
    current: Any = data
    for segment in path.split("."):
        current = current[segment]
    return current


def _write_path(data: dict[str, Any], path: str, value: Any) -> None:
    segments = path.split(".")
    current = data
    for segment in segments[:-1]:
        current = current[segment]
    current[segments[-1]] = value


def _amendment_id_for(store_id: str, merchant_instruction_id: str) -> str:
    """One amendment per instruction, by construction.

    A random id would make two concurrent proposals of the same instruction
    two documents, the loser's an orphan the merchant could still confirm.
    Deriving the id from the instruction turns the second ``put`` into a
    version conflict instead, on any store.
    """
    digest = hashlib.sha256(f"{store_id}:{merchant_instruction_id}".encode()).hexdigest()
    return f"gamend_{digest[:12]}"


class GoalAmendmentService:
    def __init__(self, platform: Platform, producer_version: str) -> None:
        self._platform = platform
        self._store = platform.store
        self._clock = platform.clock
        self._settings = platform.settings
        self._producer_version = producer_version

    async def propose(self, goal_id: str, command: ProposeGoalAmendment) -> dict:
        amendment_id = _amendment_id_for(
            self._settings.store_id, command.merchant_instruction_id
        )
        standing = await self._store.get(GOAL_AMENDMENTS, amendment_id)
        if standing is not None:
            return standing
        prior = await self._store.query(
            GOAL_AMENDMENTS,
            [
                ("store_id", "==", self._settings.store_id),
                ("merchant_instruction_id", "==", command.merchant_instruction_id),
            ],
        )
        if prior:
            return prior[0]
        goal = await self._store.get(GOALS, goal_id)
        instruction_doc = await self._store.get(
            MERCHANT_INSTRUCTIONS, command.merchant_instruction_id
        )
        if (
            goal is None
            or instruction_doc is None
            or goal.get("store_id") != self._settings.store_id
            or instruction_doc.get("store_id") != self._settings.store_id
            or instruction_doc.get("goal_id") != goal_id
        ):
            raise GoalAmendmentNotFoundError(goal_id)
        if int(goal.get("version", 1)) != command.expected_goal_version:
            raise GoalAmendmentConflictError(
                "STALE_GOAL_VERSION", "the GoalContract business version changed"
            )
        if int(instruction_doc["_version"]) != command.expected_instruction_version:
            # The instruction moved under us. If what moved it was the other
            # proposal of this same instruction, answer with its amendment.
            standing = await self._store.get(GOAL_AMENDMENTS, amendment_id)
            if standing is not None:
                return standing
            raise GoalAmendmentConflictError(
                "STALE_INSTRUCTION_VERSION", "the merchant instruction changed"
            )
        instruction = MerchantInstruction.model_validate(_without_metadata(instruction_doc))
        if not isinstance(instruction.directive, AmendGoalContractDirective):
            raise GoalAmendmentConflictError(
                "DIRECTIVE_NOT_ALLOWED_IN_STATE", "instruction is not a goal amendment"
            )
        current = _goal_contract(goal)
        proposed_data = current.model_dump(mode="python")
        change = instruction.directive.change
        before_value: Any
        after_value: Any
        effect: str
        if isinstance(change, SetConstraintValue):
            before_value = _read_path(proposed_data, change.constraint_path)
            after_value = change.new_value
            if before_value == after_value:
                raise GoalAmendmentConflictError(
                    "NO_CONTRACT_CHANGE", "the requested constraint already has that value"
                )
            _write_path(proposed_data, change.constraint_path, after_value)
            rule = AMENDABLE_CONSTRAINTS[change.constraint_path]
            relaxes = (
                after_value > before_value
                if rule.relaxation_direction == "increase"
                else after_value < before_value
            )
            effect = "RELAXATION" if relaxes else "TIGHTENING"
        elif isinstance(change, AddAllowedAction):
            before_value = list(current.allowed_actions)
            if change.tool in before_value:
                raise GoalAmendmentConflictError(
                    "NO_CONTRACT_CHANGE", "the action is already allowed"
                )
            proposed_data["allowed_actions"] = [*before_value, change.tool]
            after_value = list(proposed_data["allowed_actions"])
            effect = "PERMISSION_ADDED"
        elif isinstance(change, RemoveAllowedAction):
            before_value = list(current.allowed_actions)
            if change.tool not in before_value:
                raise GoalAmendmentConflictError(
                    "NO_CONTRACT_CHANGE", "the action is not currently allowed"
                )
            proposed_data["allowed_actions"] = [
                tool for tool in before_value if tool != change.tool
            ]
            after_value = list(proposed_data["allowed_actions"])
            effect = "PERMISSION_REMOVED"
        else:  # pragma: no cover - discriminated union is exhaustive
            raise GoalAmendmentConflictError(
                "INVALID_GOAL_AMENDMENT", "unsupported amendment change"
            )
        proposed_data["version"] = current.version + 1
        try:
            proposed = GoalContract.model_validate(proposed_data)
        except ValidationError as exc:
            raise GoalAmendmentConflictError(
                "INVALID_GOAL_AMENDMENT", str(exc)
            ) from exc
        parent = None
        if instruction.parent_instruction_id:
            parent = await self._store.get(
                MERCHANT_INSTRUCTIONS, instruction.parent_instruction_id
            )
        resume_instruction_id = (
            instruction.parent_instruction_id
            if parent and parent.get("status") in {"REJECTED_POLICY", "REJECTED_AUDIT"}
            else None
        )
        amendment = GoalAmendment(
            goal_amendment_id=amendment_id,
            store_id=self._settings.store_id,
            goal_id=goal_id,
            incident_id=instruction.incident_id,
            merchant_instruction_id=instruction.merchant_instruction_id,
            base_goal_version=current.version,
            proposed_goal_version=proposed.version,
            change=change,
            before_value=before_value,
            after_value=after_value,
            effect=effect,  # type: ignore[arg-type]
            proposed_contract_hash=_contract_hash(proposed),
            proposed_contract=proposed,
            expected_goal_store_version=int(goal["_version"]),
            resume_instruction_id=resume_instruction_id,
            correlation_id=instruction.correlation_id,
            root_trigger_id=instruction.root_trigger_id,
            causation_ref={
                "artifact_type": "merchant_instruction",
                "artifact_id": instruction.merchant_instruction_id,
            },
            created_at=self._clock.now(),
        )
        history = list(instruction_doc.get("status_history") or [])
        history.append(
            {
                "status": "AWAITING_CONFIRMATION",
                "at": self._clock.now().isoformat(),
                "code": None,
                "artifact_ref": {
                    "artifact_type": "goal_amendment",
                    "artifact_id": amendment_id,
                },
            }
        )

        async def create(txn: Txn) -> dict | None:
            # Amendment, instruction link and request state move together, or
            # not at all: a second proposal that lands first is answered with
            # its document rather than raced for the instruction patch.
            standing = await txn.get(GOAL_AMENDMENTS, amendment_id)
            if standing is not None:
                return standing
            current_instruction = await txn.get(
                MERCHANT_INSTRUCTIONS, instruction.merchant_instruction_id
            )
            if (
                current_instruction is None
                or int(current_instruction["_version"]) != command.expected_instruction_version
            ):
                raise GoalAmendmentConflictError(
                    "STALE_INSTRUCTION_VERSION", "the merchant instruction changed"
                )
            await txn.put(
                GOAL_AMENDMENTS,
                amendment_id,
                amendment.model_dump(mode="json"),
                expected_version=0,
            )
            await txn.patch(
                MERCHANT_INSTRUCTIONS,
                instruction.merchant_instruction_id,
                {
                    "status": "AWAITING_CONFIRMATION",
                    "status_history": history,
                    "result_refs": {"goal_amendment_id": amendment_id},
                },
                expected_version=int(current_instruction["_version"]),
            )
            if instruction.intervention_request_id:
                request = await txn.get(
                    INTERVENTION_REQUESTS, instruction.intervention_request_id
                )
                if request and request.get("status") == "OPEN":
                    await txn.patch(
                        INTERVENTION_REQUESTS,
                        instruction.intervention_request_id,
                        {"status": "PENDING_CONFIRMATION"},
                        expected_version=int(request["_version"]),
                    )
            return None

        standing = await self._store.run_transaction(create)
        if standing is not None:
            return standing
        stored = await self._store.get(GOAL_AMENDMENTS, amendment_id)
        assert stored is not None
        return stored

    async def confirm(
        self, goal_id: str, amendment_id: str, command: ConfirmGoalAmendment
    ) -> GoalAmendmentConfirmation:
        goal = await self._store.get(GOALS, goal_id)
        amendment = await self._store.get(GOAL_AMENDMENTS, amendment_id)
        if (
            goal is None
            or amendment is None
            or goal.get("store_id") != self._settings.store_id
            or amendment.get("store_id") != self._settings.store_id
            or amendment.get("goal_id") != goal_id
        ):
            raise GoalAmendmentNotFoundError(amendment_id)
        if amendment.get("status") == "CONFIRMED_PENDING_REEVALUATION":
            return await self._redeliver_confirmation(goal, amendment)
        occurred_at = await business_now(
            self._store, self._settings.store_id, self._clock.now()
        )
        event = new_child_event(
            amendment,
            "goal.amended",
            self._settings.store_id,
            [goal_id],
            {
                "goal_id": goal_id,
                "base_goal_version": amendment["base_goal_version"],
                "goal_version": amendment["proposed_goal_version"],
                "goal_amendment_id": amendment_id,
                "effect": amendment["effect"],
                "change": amendment["change"],
            },
            source="merchant_console",
            producer_service=PRODUCER_SERVICE,
            producer_version=self._producer_version,
            occurred_at=occurred_at,
            causation=("goal_amendment", amendment_id),
        )

        async def apply(txn: Txn) -> Literal["APPLIED", "STALE", "REDELIVER"]:
            current_goal = await txn.get(GOALS, goal_id)
            current_amendment = await txn.get(GOAL_AMENDMENTS, amendment_id)
            if (
                current_goal is None
                or current_amendment is None
                or current_goal.get("store_id") != self._settings.store_id
                or current_amendment.get("store_id") != self._settings.store_id
            ):
                raise GoalAmendmentNotFoundError(amendment_id)
            if current_amendment.get("status") == "CONFIRMED_PENDING_REEVALUATION":
                # The other copy of this confirmation committed between our
                # read above and this transaction. Checked BEFORE the version
                # test: that commit bumped the version, and a retry whose work
                # is done deserves its 200, not STALE_AMENDMENT_VERSION.
                return "REDELIVER"
            if int(current_amendment["_version"]) != command.expected_amendment_version:
                raise GoalAmendmentConflictError(
                    "STALE_AMENDMENT_VERSION", "the amendment changed"
                )
            if current_amendment.get("status") != "AWAITING_CONFIRMATION":
                raise GoalAmendmentConflictError(
                    "AMENDMENT_NOT_CONFIRMABLE", "the amendment is not awaiting confirmation"
                )
            base_version = int(current_amendment.get("base_goal_version", 0))
            proposed_version = int(current_amendment.get("proposed_goal_version", 0))
            if (
                current_goal.get("status") != "active"
                or base_version != int(current_goal.get("version", 1))
                or proposed_version != base_version + 1
            ):
                await txn.patch(
                    GOAL_AMENDMENTS,
                    amendment_id,
                    {"status": "STALE"},
                    expected_version=int(current_amendment["_version"]),
                )
                instruction = await txn.get(
                    MERCHANT_INSTRUCTIONS,
                    str(current_amendment["merchant_instruction_id"]),
                )
                if instruction is not None:
                    history = list(instruction.get("status_history") or [])
                    history.append(
                        {
                            "status": "STALE_VERSION",
                            "at": occurred_at.isoformat(),
                            "code": "AMENDMENT_STALE",
                            "artifact_ref": {
                                "artifact_type": "goal_amendment",
                                "artifact_id": amendment_id,
                            },
                        }
                    )
                    await txn.patch(
                        MERCHANT_INSTRUCTIONS,
                        str(instruction["merchant_instruction_id"]),
                        {
                            "status": "STALE_VERSION",
                            "status_history": history,
                            "completed_at": occurred_at.isoformat(),
                        },
                        expected_version=int(instruction["_version"]),
                    )
                    request_id = instruction.get("intervention_request_id")
                    request = (
                        await txn.get(INTERVENTION_REQUESTS, str(request_id))
                        if request_id
                        else None
                    )
                    if request is not None and request.get("status") in {
                        "OPEN",
                        "PENDING_CONFIRMATION",
                    }:
                        await txn.patch(
                            INTERVENTION_REQUESTS,
                            str(request_id),
                            {"status": "CANCELLED"},
                            expected_version=int(request["_version"]),
                        )
                return "STALE"
            if int(current_goal["_version"]) != command.expected_goal_store_version:
                raise GoalAmendmentConflictError(
                    "STALE_GOAL_VERSION", "the goal store version changed"
                )
            if int(current_goal.get("version", 1)) != command.expected_goal_version:
                raise GoalAmendmentConflictError(
                    "STALE_GOAL_VERSION", "the GoalContract business version changed"
                )
            incident = await txn.get(
                INCIDENTS, str(current_amendment["incident_id"])
            )
            if incident is None or incident.get("status") not in {
                "POLICY_BLOCKED",
                "NO_ACTION",
                "FAILED",
                "CLOSED_BY_MERCHANT",
            }:
                raise GoalAmendmentConflictError(
                    "AMENDMENT_CONFIRMATION_BUSY",
                    "wait for the current incident operation to finish",
                )
            if "baseline_weekly_revenue" not in current_goal:
                raise GoalAmendmentConflictError(
                    "BASELINE_REQUIRED", "the frozen lift baseline is missing"
                )
            current_contract = _goal_contract(current_goal)
            proposed_contract = GoalContract.model_validate(
                current_amendment["proposed_contract"]
            )
            if proposed_contract.horizon != current_contract.horizon:
                raise GoalAmendmentConflictError(
                    "HORIZON_CHANGED", "goal amendments must preserve the horizon"
                )
            baseline = float(current_goal["baseline_weekly_revenue"])
            revision_one = GoalRevision(
                goal_revision_id=f"{goal_id}:v{current_contract.version}",
                store_id=self._settings.store_id,
                goal_id=goal_id,
                version=current_contract.version,
                contract=current_contract,
                baseline_weekly_revenue=baseline,
                effective_at=datetime.fromisoformat(
                    str(current_goal.get("activated_at") or occurred_at.isoformat())
                ),
                contract_hash=_contract_hash(current_contract),
                correlation_id=str(current_amendment["correlation_id"]),
                root_trigger_id=str(current_amendment["root_trigger_id"]),
                causation_ref={"artifact_type": "goal", "artifact_id": goal_id},
            )
            revision_two = GoalRevision(
                goal_revision_id=f"{goal_id}:v{proposed_contract.version}",
                store_id=self._settings.store_id,
                goal_id=goal_id,
                version=proposed_contract.version,
                contract=proposed_contract,
                baseline_weekly_revenue=baseline,
                effective_at=occurred_at,
                contract_hash=_contract_hash(proposed_contract),
                amendment_id=amendment_id,
                correlation_id=str(current_amendment["correlation_id"]),
                root_trigger_id=str(current_amendment["root_trigger_id"]),
                causation_ref={
                    "artifact_type": "goal_amendment",
                    "artifact_id": amendment_id,
                },
            )
            if await txn.get(GOAL_REVISIONS, revision_one.goal_revision_id) is None:
                await txn.put(
                    GOAL_REVISIONS,
                    revision_one.goal_revision_id,
                    revision_one.model_dump(mode="json"),
                    expected_version=0,
                )
            await txn.put(
                GOAL_REVISIONS,
                revision_two.goal_revision_id,
                revision_two.model_dump(mode="json"),
                expected_version=0,
            )
            proposed_goal_doc = proposed_contract.model_dump(mode="json")
            # Frozen means byte-for-byte stable in the current pointer too;
            # Pydantic serializes +00:00 as Z, so retain the original wire object.
            proposed_goal_doc["horizon"] = current_goal["horizon"]
            await txn.patch(
                GOALS,
                goal_id,
                proposed_goal_doc,
                expected_version=int(current_goal["_version"]),
            )
            await txn.put(
                EVENTS, event.event_id, event.model_dump(mode="json"), expected_version=0
            )
            await txn.patch(
                GOAL_AMENDMENTS,
                amendment_id,
                {
                    "status": "CONFIRMED_PENDING_REEVALUATION",
                    "confirmed_by": "merchant",
                    "confirmed_at": occurred_at.isoformat(),
                    "amendment_event_id": event.event_id,
                },
                expected_version=int(current_amendment["_version"]),
            )
            instruction = await txn.get(
                MERCHANT_INSTRUCTIONS,
                str(current_amendment["merchant_instruction_id"]),
            )
            if instruction is not None:
                history = list(instruction.get("status_history") or [])
                history.append(
                    {
                        "status": "APPLIED",
                        "at": occurred_at.isoformat(),
                        "code": None,
                        "artifact_ref": {
                            "artifact_type": "goal_amendment",
                            "artifact_id": amendment_id,
                        },
                    }
                )
                await txn.patch(
                    MERCHANT_INSTRUCTIONS,
                    str(instruction["merchant_instruction_id"]),
                    {
                        "status": "APPLIED",
                        "status_history": history,
                        "completed_at": occurred_at.isoformat(),
                        "result_refs": {
                            **dict(instruction.get("result_refs") or {}),
                            "goal_amendment_id": amendment_id,
                            "event_id": event.event_id,
                        },
                    },
                    expected_version=int(instruction["_version"]),
                )
                request_id = instruction.get("intervention_request_id")
                if request_id:
                    request = await txn.get(INTERVENTION_REQUESTS, str(request_id))
                    if request and request.get("status") in {
                        "OPEN",
                        "PENDING_CONFIRMATION",
                    }:
                        await txn.patch(
                            INTERVENTION_REQUESTS,
                            str(request_id),
                            {
                                "status": "ANSWERED",
                                "answered_at": occurred_at.isoformat(),
                            },
                            expected_version=int(request["_version"]),
                        )

            return True

        outcome = await self._store.run_transaction(apply)
        if outcome == "STALE":
            raise GoalAmendmentConflictError(
                "AMENDMENT_STALE", "the goal lifecycle or business version changed"
            )
        return await self._redeliver_confirmation(
            await self._store.get(GOALS, goal_id) or goal,
            await self._store.get(GOAL_AMENDMENTS, amendment_id) or amendment,
        )

    async def _redeliver_confirmation(
        self, goal: dict, amendment: dict
    ) -> GoalAmendmentConfirmation:
        event_id = str(amendment.get("amendment_event_id") or "")
        if not event_id:
            raise GoalAmendmentConflictError(
                "MISSING_AMENDMENT_EVENT", "confirmed amendment has no event"
            )
        event_doc = await self._store.get(EVENTS, event_id)
        if event_doc is None:
            raise GoalAmendmentConflictError(
                "MISSING_AMENDMENT_EVENT", "confirmed amendment event is missing"
            )
        event = RawEvent.model_validate(_without_metadata(event_doc))
        await self._platform.bus.publish(
            self._settings.topic_commerce_events,
            event.model_dump(mode="json"),
            attrs_inject(envelope_attributes(event)),
        )
        await self._platform.tasks.enqueue(
            self._settings.queue_merchant_instructions,
            self._settings.signal_worker_url.rstrip("/")
            + f"/internal/goals/amendments/{amendment['goal_amendment_id']}/reevaluate",
            {"event_id": event_id, "attempt": 0},
            0,
            {"X-Margvia-Internal": self._settings.internal_token},
        )
        latest_goal = await self._store.get(GOALS, str(goal["goal_id"])) or goal
        latest_amendment = (
            await self._store.get(
                GOAL_AMENDMENTS, str(amendment["goal_amendment_id"])
            )
            or amendment
        )
        return GoalAmendmentConfirmation(
            goal=latest_goal,
            amendment=latest_amendment,
            event_id=event_id,
            reevaluation_status="PENDING",
        )

    async def decline(
        self, goal_id: str, amendment_id: str, command: DeclineGoalAmendment
    ) -> dict:
        declined_at = self._clock.now().isoformat()

        async def decline_transaction(txn: Txn) -> None:
            amendment = await txn.get(GOAL_AMENDMENTS, amendment_id)
            if (
                amendment is None
                or amendment.get("goal_id") != goal_id
                or amendment.get("store_id") != self._settings.store_id
            ):
                raise GoalAmendmentNotFoundError(amendment_id)
            if int(amendment["_version"]) != command.expected_amendment_version:
                raise GoalAmendmentConflictError(
                    "STALE_AMENDMENT_VERSION", "the amendment changed"
                )
            if amendment.get("status") != "AWAITING_CONFIRMATION":
                raise GoalAmendmentConflictError(
                    "AMENDMENT_NOT_CONFIRMABLE", "the amendment is not awaiting confirmation"
                )
            await txn.patch(
                GOAL_AMENDMENTS,
                amendment_id,
                {"status": "DECLINED", "declined_at": declined_at},
                expected_version=int(amendment["_version"]),
            )
            instruction = await txn.get(
                MERCHANT_INSTRUCTIONS, str(amendment["merchant_instruction_id"])
            )
            if instruction is not None and instruction.get("store_id") == self._settings.store_id:
                history = list(instruction.get("status_history") or [])
                history.append(
                    {
                        "status": "DECLINED",
                        "at": declined_at,
                        "code": "GOAL_AMENDMENT_DECLINED",
                        "artifact_ref": {
                            "artifact_type": "goal_amendment",
                            "artifact_id": amendment_id,
                        },
                    }
                )
                await txn.patch(
                    MERCHANT_INSTRUCTIONS,
                    str(instruction["merchant_instruction_id"]),
                    {
                        "status": "DECLINED",
                        "status_history": history,
                        "completed_at": declined_at,
                        "result_refs": {
                            **dict(instruction.get("result_refs") or {}),
                            "goal_amendment_id": amendment_id,
                        },
                    },
                    expected_version=int(instruction["_version"]),
                )
                request_id = instruction.get("intervention_request_id")
                request = (
                    await txn.get(INTERVENTION_REQUESTS, str(request_id)) if request_id else None
                )
                if request is not None and request.get("status") in {
                    "OPEN",
                    "PENDING_CONFIRMATION",
                }:
                    await txn.patch(
                        INTERVENTION_REQUESTS,
                        str(request_id),
                        {"status": "ANSWERED", "answered_at": declined_at},
                        expected_version=int(request["_version"]),
                    )

        await self._store.run_transaction(decline_transaction)
        stored = await self._store.get(GOAL_AMENDMENTS, amendment_id)
        assert stored is not None
        return stored
