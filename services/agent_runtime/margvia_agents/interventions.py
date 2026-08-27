"""Compile durable merchant instructions through the bounded ADK stage path."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from margvia_domain import (
    MERCHANT_TRANSITIONS,
    AcceptAndCloseDirective,
    AmendGoalContractDirective,
    CausationRef,
    DirectiveCompilation,
    DomainModel,
    ExecuteActionDirective,
    Incident,
    InstructionStatusEntry,
    InterventionRequest,
    MerchantInstruction,
    MerchantInstructionStatus,
    RequestExplanationDirective,
    RequestReplanDirective,
    new_id,
)
from margvia_platform.ports import Platform, Txn, VersionConflictError
from margvia_tools.params import PARAM_MODELS
from pydantic import Field, ValidationError

from .agents import incident_directive_compiler
from .graph import SchemaViolationError, StageError
from .recorder import RunRecorder

MERCHANT_INSTRUCTIONS = "merchant_instructions"
INCIDENTS = "incidents"
GOALS = "goals"
PRODUCTS = "products"
PLANS = "plans"
INTERVENTION_REQUESTS = "intervention_requests"
DELIVERY_MARKERS = "agent_run_deliveries"
DELIVERY_LEASE_SECONDS = 900.0


async def create_intervention_request(
    platform: Platform,
    *,
    incident: Incident,
    workflow_run_id: str,
    reason: str,
    reason_codes: list[str] | None = None,
    evaluated_values: dict[str, Any] | None = None,
    verification_policy: Any | None = None,
    channel: Any | None = None,
) -> dict[str, Any]:
    """Persist the mandatory business artifact before any best-effort notification."""
    existing = await platform.store.query(
        INTERVENTION_REQUESTS,
        [
            ("store_id", "==", incident.store_id),
            ("incident_id", "==", incident.incident_id),
        ],
    )
    for item in existing:
        if item.get("status") in {"OPEN", "PENDING_CONFIRMATION"}:
            return item
    goal = await platform.store.get(GOALS, str(incident.goal_id or ""))
    if goal is None:
        raise InstructionNotFoundError(str(incident.goal_id))
    expires_at = datetime.fromisoformat(str(goal["horizon"]["end_at"]))
    request = InterventionRequest(
        intervention_request_id=new_id("ireq"),
        store_id=incident.store_id,
        goal_id=str(incident.goal_id),
        goal_version=incident.goal_version,
        incident_id=incident.incident_id,
        workflow_run_id=workflow_run_id,
        reason=reason,
        reason_codes=list(reason_codes or []),
        evaluated_values=dict(evaluated_values or {}),
        allowed_directives=[
            "EXECUTE_ACTION",
            "REQUEST_REPLAN",
            "ACCEPT_AND_CLOSE",
            "REQUEST_EXPLANATION",
            "AMEND_GOAL_CONTRACT",
        ],
        verification_policy=verification_policy,
        correlation_id=incident.correlation_id,
        root_trigger_id=incident.root_trigger_id,
        causation_ref={"artifact_type": "agent_run", "artifact_id": workflow_run_id},
        created_at=platform.clock.now(),
        expires_at=expires_at,
    )
    await platform.store.put(
        INTERVENTION_REQUESTS,
        request.intervention_request_id,
        request.model_dump(mode="json"),
        expected_version=0,
    )
    stored = await platform.store.get(
        INTERVENTION_REQUESTS, request.intervention_request_id
    )
    assert stored is not None
    if channel is not None:
        try:
            delivery = await channel.notify(request)
            await platform.store.patch(
                INTERVENTION_REQUESTS,
                request.intervention_request_id,
                {"channel_delivery": delivery.model_dump(mode="json")},
                expected_version=int(stored["_version"]),
            )
            stored = await platform.store.get(
                INTERVENTION_REQUESTS, request.intervention_request_id
            ) or stored
        except Exception as exc:
            await platform.store.patch(
                INTERVENTION_REQUESTS,
                request.intervention_request_id,
                {"channel_delivery": {"status": "FAILED", "error": str(exc)}},
                expected_version=int(stored["_version"]),
            )
    return stored


class InstructionNotFoundError(Exception):
    pass


class InstructionStaleError(Exception):
    pass


class InstructionInProgressError(Exception):
    pass


@dataclass(frozen=True)
class InstructionProcessingResult:
    instruction: dict[str, Any]
    duplicate: bool = False


class DirectiveValidationResult(DomainModel):
    allowed: bool
    code: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


def _parse_claimed_at(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _without_store_metadata(document: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in document.items() if not key.startswith("_")}


class InstructionProcessor:
    """Owns compilation only; validated directives are dispatched separately."""

    def __init__(self, platform: Platform, engine: Any) -> None:
        self._platform = platform
        self._store = platform.store
        self._clock = platform.clock
        self._settings = platform.settings
        self._engine = engine

    async def compile(
        self, instruction_id: str, expected_version: int, attempt: int
    ) -> InstructionProcessingResult:
        claim_key = f"compile:{instruction_id}:{attempt}"
        winner = await self._claim(
            claim_key,
            {"merchant_instruction_id": instruction_id, "phase": "compile", "attempt": attempt},
        )
        if winner is not None:
            if winner.get("claim_status") == "COMPLETED":
                instruction = await self._require_instruction(instruction_id)
                return InstructionProcessingResult(instruction=instruction, duplicate=True)
            raise InstructionInProgressError(instruction_id)

        recorder: RunRecorder | None = None
        run_status = "FAILED"
        try:
            instruction = await self._require_instruction(instruction_id)
            parsed = MerchantInstruction.model_validate(_without_store_metadata(instruction))
            if parsed.status is MerchantInstructionStatus.VALIDATED:
                await self._enqueue_dispatch(instruction)
                await self._close_claim(
                    claim_key,
                    {
                        "merchant_instruction_id": instruction_id,
                        "instruction_status": parsed.status.value,
                        "compile_workflow_run_id": parsed.compile_workflow_run_id,
                    },
                )
                return InstructionProcessingResult(instruction=instruction, duplicate=True)
            if parsed.status not in {
                MerchantInstructionStatus.RECEIVED,
                MerchantInstructionStatus.QUEUE_FAILED,
                MerchantInstructionStatus.COMPILING,
            }:
                await self._close_claim(
                    claim_key,
                    {
                        "merchant_instruction_id": instruction_id,
                        "instruction_status": parsed.status.value,
                        "compile_workflow_run_id": parsed.compile_workflow_run_id,
                    },
                )
                return InstructionProcessingResult(instruction=instruction, duplicate=True)
            if (
                parsed.status is not MerchantInstructionStatus.COMPILING
                and int(instruction["_version"]) != expected_version
            ):
                raise InstructionStaleError(instruction_id)

            incident = await self._store.get(INCIDENTS, parsed.incident_id)
            goal = await self._store.get(GOALS, parsed.goal_id)
            if (
                incident is None
                or goal is None
                or incident.get("store_id") != self._settings.store_id
                or goal.get("store_id") != self._settings.store_id
            ):
                raise InstructionNotFoundError(instruction_id)
            goal_version = int(goal.get("version", 1))
            workflow_run_id = new_id("run")
            recorder = RunRecorder(
                self._platform,
                workflow_run_id=workflow_run_id,
                trigger_type="merchant_instruction_compile",
                trigger_ref=instruction_id,
                store_id=self._settings.store_id,
                model_name=self._engine.model_name,
                goal_id=parsed.goal_id,
                incident_id=parsed.incident_id,
                correlation_id=parsed.correlation_id,
                root_trigger_id=parsed.root_trigger_id,
                causation_ref=CausationRef(
                    artifact_type="merchant_instruction", artifact_id=instruction_id
                ),
                goal_version=goal_version,
                adk_session_id=workflow_run_id,
                catalog=self._engine.pricing_catalog,
            )
            await recorder.start()
            instruction = await self._patch_status(
                instruction,
                MerchantInstructionStatus.COMPILING,
                extra={"compile_workflow_run_id": workflow_run_id},
            )
            entities = await self._safe_entities()
            prior_instructions: list[dict[str, Any]] = []
            parent_id = parsed.parent_instruction_id
            while parent_id and len(prior_instructions) < 4:
                parent = await self._store.get(MERCHANT_INSTRUCTIONS, parent_id)
                if parent is None or parent.get("incident_id") != parsed.incident_id:
                    raise InstructionNotFoundError(parent_id)
                prior_instructions.append(
                    {
                        "merchant_instruction_id": parent_id,
                        "source_text": parent.get("source_text"),
                        "status": parent.get("status"),
                        "compilation": parent.get("compilation"),
                        "directive": parent.get("directive"),
                    }
                )
                parent_id = parent.get("parent_instruction_id")
            prior_instructions.reverse()
            session_id = await self._engine.stage_invoker.ensure_session(workflow_run_id)
            output = await self._engine.stage_invoker.invoke(
                incident_directive_compiler.spec(),
                session_id,
                {
                    "source_text": parsed.source_text,
                    "prior_instructions": prior_instructions,
                    "entities": entities,
                    "allowed_actions": list(goal.get("allowed_actions") or []),
                    "incident": {
                        "incident_id": parsed.incident_id,
                        "status": incident.get("status"),
                        "signal_type": incident.get("signal_type"),
                        "evidence": incident.get("evidence") or {},
                    },
                    "goal": {
                        "version": goal_version,
                        "hard_constraints": goal.get("hard_constraints") or {},
                        "risk_constraints": goal.get("risk_constraints") or {},
                    },
                },
                recorder,
            )
            assert isinstance(output, DirectiveCompilation)
            if output.status == "READY":
                final_status = MerchantInstructionStatus.VALIDATED
                directive = output.directive.model_dump(mode="json") if output.directive else None
            elif output.status == "NEEDS_CLARIFICATION":
                final_status = MerchantInstructionStatus.NEEDS_CLARIFICATION
                directive = None
            else:
                final_status = MerchantInstructionStatus.UNSUPPORTED
                directive = None
            instruction = await self._patch_status(
                instruction,
                final_status,
                code=str(output.reason_code) if output.reason_code else None,
                extra={
                    "compilation": output.model_dump(mode="json"),
                    "directive": directive,
                    "compiled_goal_version": goal_version,
                    "compiled_at": self._clock.now().isoformat(),
                },
            )
            run_status = "SUCCESS"
        except SchemaViolationError as exc:
            if recorder is None:
                raise
            recorder.record_error(str(exc))
            current = await self._require_instruction(instruction_id)
            instruction = await self._patch_status(
                current,
                MerchantInstructionStatus.FAILED_SCHEMA,
                code="FAILED_SCHEMA",
                extra={
                    "compile_workflow_run_id": recorder.workflow_run_id,
                    "completed_at": self._clock.now().isoformat(),
                },
            )
            run_status = "FAILED_SCHEMA"
        except (StageError, ValidationError) as exc:
            if recorder is not None:
                recorder.record_error(str(exc))
            current = await self._require_instruction(instruction_id)
            instruction = await self._patch_status(
                current,
                MerchantInstructionStatus.FAILED,
                code="INTERNAL_ERROR",
                extra={"completed_at": self._clock.now().isoformat()},
            )
            run_status = "FAILED"
        except Exception:
            await self._fail_claim(claim_key)
            raise
        finally:
            if recorder is not None:
                await recorder.finalize(run_status)

        if instruction.get("status") == MerchantInstructionStatus.VALIDATED.value:
            try:
                await self._enqueue_dispatch(instruction)
            except Exception:
                await self._fail_claim(claim_key)
                raise
        await self._close_claim(
            claim_key,
            {
                "merchant_instruction_id": instruction_id,
                "instruction_status": instruction.get("status"),
                "compile_workflow_run_id": instruction.get("compile_workflow_run_id"),
            },
        )
        return InstructionProcessingResult(instruction=instruction)

    async def dispatch(
        self, instruction_id: str, expected_version: int, attempt: int
    ) -> InstructionProcessingResult:
        claim_key = f"dispatch:{instruction_id}:{attempt}"
        winner = await self._claim(
            claim_key,
            {"merchant_instruction_id": instruction_id, "phase": "dispatch", "attempt": attempt},
        )
        if winner is not None:
            if winner.get("claim_status") == "COMPLETED":
                return InstructionProcessingResult(
                    instruction=await self._require_instruction(instruction_id),
                    duplicate=True,
                )
            raise InstructionInProgressError(instruction_id)
        try:
            instruction = await self._require_instruction(instruction_id)
            parsed = MerchantInstruction.model_validate(_without_store_metadata(instruction))
            if parsed.status in {
                MerchantInstructionStatus.APPLIED,
                MerchantInstructionStatus.REJECTED_POLICY,
                MerchantInstructionStatus.REJECTED_AUDIT,
                MerchantInstructionStatus.REJECTED_STATE,
                MerchantInstructionStatus.STALE_VERSION,
                MerchantInstructionStatus.DECLINED,
                MerchantInstructionStatus.FAILED,
            }:
                await self._answer_linked_request(instruction)
                await self._close_claim(
                    claim_key,
                    {
                        "merchant_instruction_id": instruction_id,
                        "instruction_status": parsed.status.value,
                    },
                )
                return InstructionProcessingResult(instruction=instruction, duplicate=True)
            if parsed.status is MerchantInstructionStatus.PROCESSING:
                instruction = await self._dispatch_operational(instruction, parsed, resume=True)
                await self._close_claim(
                    claim_key,
                    {
                        "merchant_instruction_id": instruction_id,
                        "instruction_status": instruction.get("status"),
                        "operation_workflow_run_id": instruction.get(
                            "operation_workflow_run_id"
                        ),
                    },
                )
                return InstructionProcessingResult(instruction=instruction, duplicate=True)
            if int(instruction["_version"]) != expected_version:
                raise InstructionStaleError(instruction_id)
            if parsed.status is not MerchantInstructionStatus.VALIDATED:
                raise InstructionStaleError(instruction_id)
            incident = await self._store.get(INCIDENTS, parsed.incident_id)
            goal = await self._store.get(GOALS, parsed.goal_id)
            if incident is None or goal is None:
                raise InstructionNotFoundError(instruction_id)
            validation = await self.validate_directive(parsed, incident, goal)
            if not validation.allowed:
                rejected_status = (
                    MerchantInstructionStatus.STALE_VERSION
                    if validation.code in {"STALE_INCIDENT_VERSION", "STALE_GOAL_VERSION"}
                    else MerchantInstructionStatus.REJECTED_STATE
                )
                instruction = await self._patch_status(
                    instruction,
                    rejected_status,
                    code=validation.code,
                    extra={
                        "validation_errors": [
                            {
                                "code": validation.code,
                                "field": None,
                                "message": validation.code or "directive rejected",
                                "details": validation.details,
                            }
                        ],
                        "completed_at": self._clock.now().isoformat(),
                    },
                )
            elif isinstance(parsed.directive, RequestExplanationDirective):
                instruction = await self._dispatch_explanation(instruction, parsed.directive)
            elif isinstance(parsed.directive, AcceptAndCloseDirective):
                instruction = await self._dispatch_close(instruction, parsed.directive)
            else:
                normalized = validation.details.get("normalized_directive")
                if isinstance(normalized, dict):
                    instruction = await self._store_and_reload_directive(
                        instruction, normalized
                    )
                    parsed = MerchantInstruction.model_validate(
                        _without_store_metadata(instruction)
                    )
                instruction = await self._dispatch_operational(instruction, parsed)
        except Exception:
            await self._fail_claim(claim_key)
            raise
        await self._close_claim(
            claim_key,
            {
                "merchant_instruction_id": instruction_id,
                "instruction_status": instruction.get("status"),
                "operation_workflow_run_id": instruction.get("operation_workflow_run_id"),
            },
        )
        return InstructionProcessingResult(instruction=instruction)

    async def validate_directive(
        self, instruction: MerchantInstruction, incident: dict, goal: dict
    ) -> DirectiveValidationResult:
        if (
            incident.get("store_id") != instruction.store_id
            or goal.get("store_id") != instruction.store_id
            or incident.get("goal_id") != instruction.goal_id
        ):
            return DirectiveValidationResult(allowed=False, code="DIRECTIVE_NOT_ALLOWED_IN_STATE")
        if int(incident.get("_version", 0)) != instruction.expected_incident_version:
            return DirectiveValidationResult(
                allowed=False,
                code="STALE_INCIDENT_VERSION",
                details={"current_version": incident.get("_version")},
            )
        if (
            int(goal.get("_version", 0)) != instruction.expected_goal_store_version
            or int(goal.get("version", 1)) != instruction.compiled_goal_version
        ):
            return DirectiveValidationResult(
                allowed=False,
                code="STALE_GOAL_VERSION",
                details={"current_goal_version": goal.get("version")},
            )
        directive = instruction.directive
        if directive is None:
            return DirectiveValidationResult(allowed=False, code="DIRECTIVE_NOT_ALLOWED_IN_STATE")
        if isinstance(directive, RequestExplanationDirective):
            return DirectiveValidationResult(allowed=True)

        busy = await self._store.query(
            MERCHANT_INSTRUCTIONS,
            [
                ("store_id", "==", instruction.store_id),
                ("incident_id", "==", instruction.incident_id),
            ],
        )
        if any(
            item.get("merchant_instruction_id") != instruction.merchant_instruction_id
            and item.get("status") in {"QUEUED", "PROCESSING", "AWAITING_CONFIRMATION"}
            for item in busy
        ):
            return DirectiveValidationResult(allowed=False, code="INCIDENT_BUSY")

        status = str(incident.get("status") or "")
        if isinstance(directive, AcceptAndCloseDirective):
            allowed_targets = MERCHANT_TRANSITIONS.get(Incident.model_validate(
                _without_store_metadata(incident)
            ).status, frozenset())
            return DirectiveValidationResult(
                allowed=any(target.value == "CLOSED_BY_MERCHANT" for target in allowed_targets),
                code=(
                    None
                    if any(target.value == "CLOSED_BY_MERCHANT" for target in allowed_targets)
                    else "DIRECTIVE_NOT_ALLOWED_IN_STATE"
                ),
            )
        if status == "FAILED" and not bool((incident.get("evidence") or {}).get("recoverable")):
            return DirectiveValidationResult(allowed=False, code="FAILED_NOT_RECOVERABLE")
        if status not in {"POLICY_BLOCKED", "NO_ACTION", "FAILED"}:
            return DirectiveValidationResult(allowed=False, code="DIRECTIVE_NOT_ALLOWED_IN_STATE")
        if goal.get("status") != "active":
            return DirectiveValidationResult(allowed=False, code="GOAL_NOT_ACTIVE")
        if isinstance(directive, RequestReplanDirective):
            if int(incident.get("replan_count", 0)) >= 2:
                return DirectiveValidationResult(allowed=False, code="REPLAN_LIMIT_REACHED")
            allowed_actions = set(goal.get("allowed_actions") or [])
            if set(directive.preferred_tools) - allowed_actions:
                return DirectiveValidationResult(allowed=False, code="GOAL_AMENDMENT_REQUIRED")
            return DirectiveValidationResult(allowed=True)
        if isinstance(directive, ExecuteActionDirective):
            model = PARAM_MODELS.get(directive.tool)
            if model is None or directive.tool == "rollback_action":
                return DirectiveValidationResult(allowed=False, code="TOOL_NOT_PLANNABLE")
            if directive.tool not in set(goal.get("allowed_actions") or []):
                return DirectiveValidationResult(allowed=False, code="GOAL_AMENDMENT_REQUIRED")
            try:
                normalized = model.model_validate(directive.parameters).model_dump(
                    exclude_unset=True
                )
            except ValidationError as exc:
                return DirectiveValidationResult(
                    allowed=False,
                    code="INVALID_TOOL_PARAMETERS",
                    details={"validation": str(exc)},
                )
            sku = normalized.get("sku")
            if isinstance(sku, str):
                products = await self._store.query(
                    PRODUCTS,
                    [("store_id", "==", instruction.store_id), ("sku", "==", sku)],
                )
                if not products or not products[0].get("active", True):
                    return DirectiveValidationResult(allowed=False, code="UNKNOWN_ENTITY")
            directive.parameters = normalized
            return DirectiveValidationResult(
                allowed=True, details={"normalized_directive": directive.model_dump(mode="json")}
            )
        return DirectiveValidationResult(allowed=True)

    async def _dispatch_explanation(
        self, instruction: dict[str, Any], directive: RequestExplanationDirective
    ) -> dict[str, Any]:
        instruction = await self._patch_status(
            instruction, MerchantInstructionStatus.QUEUED
        )
        instruction = await self._patch_status(
            instruction, MerchantInstructionStatus.PROCESSING
        )
        plans = await self._store.query(
            PLANS,
            [
                ("store_id", "==", instruction["store_id"]),
                ("incident_id", "==", instruction["incident_id"]),
            ],
        )
        plans.sort(key=lambda item: str(item.get("created_at") or item.get("_updated_at") or ""))
        reason_codes: list[str] = []
        evaluated_values: dict[str, Any] = {}
        plan_ids: list[str] = []
        for plan in plans:
            policy = plan.get("policy") or {}
            codes = list(policy.get("reason_codes") or [])
            if codes:
                plan_ids.append(str(plan.get("plan_id")))
            for code in codes:
                if code not in reason_codes:
                    reason_codes.append(str(code))
            evaluated_values.update(policy.get("evaluated_values") or {})
        copy_key = {
            "WHY_BLOCKED": "policy_blocked",
            "WHY_NO_ACTION": "no_action",
            "WHAT_WAS_TRIED": "actions_tried",
            "WHAT_CAN_I_DO": "available_options",
            "CURRENT_STATUS": "current_status",
        }[directive.topic]
        explanation = {
            "copy_key": copy_key,
            "reason_codes": reason_codes,
            "evaluated_values": evaluated_values,
            "plan_ids": plan_ids,
            "goal_version": instruction.get("compiled_goal_version"),
            "topic": directive.topic,
        }
        completed_instruction = await self._patch_status(
            instruction,
            MerchantInstructionStatus.APPLIED,
            extra={
                "result_refs": {"explanation": explanation},
                "completed_at": self._clock.now().isoformat(),
            },
        )
        await self._answer_linked_request(completed_instruction)
        return completed_instruction

    async def _dispatch_close(
        self, instruction: dict[str, Any], directive: AcceptAndCloseDirective
    ) -> dict[str, Any]:
        now = self._clock.now()

        async def close(txn: Txn) -> None:
            current_instruction = await txn.get(
                MERCHANT_INSTRUCTIONS, str(instruction["merchant_instruction_id"])
            )
            incident_doc = await txn.get(INCIDENTS, str(instruction["incident_id"]))
            if current_instruction is None or incident_doc is None:
                raise InstructionNotFoundError(str(instruction["merchant_instruction_id"]))
            if int(current_instruction["_version"]) != int(instruction["_version"]):
                raise InstructionStaleError(str(instruction["merchant_instruction_id"]))
            incident = Incident.model_validate(_without_store_metadata(incident_doc))
            incident.transition_merchant("CLOSED_BY_MERCHANT")
            await txn.patch(
                INCIDENTS,
                incident.incident_id,
                {
                    "status": incident.status.value,
                    "merchant_disposition": directive.disposition,
                    "active_instruction_id": None,
                },
                expected_version=int(incident_doc["_version"]),
            )
            history = list(current_instruction.get("status_history") or [])
            history.extend(
                InstructionStatusEntry(status=status, at=now).model_dump(mode="json")
                for status in (
                    MerchantInstructionStatus.QUEUED,
                    MerchantInstructionStatus.PROCESSING,
                    MerchantInstructionStatus.APPLIED,
                )
            )
            await txn.patch(
                MERCHANT_INSTRUCTIONS,
                str(instruction["merchant_instruction_id"]),
                {
                    "status": "APPLIED",
                    "status_history": history,
                    "result_refs": {
                        "incident_id": incident.incident_id,
                        "merchant_disposition": directive.disposition,
                    },
                    "completed_at": now.isoformat(),
                },
                expected_version=int(current_instruction["_version"]),
            )
            request_id = current_instruction.get("intervention_request_id")
            if request_id:
                request = await txn.get(INTERVENTION_REQUESTS, str(request_id))
                if request is not None and request.get("status") in {
                    "OPEN",
                    "PENDING_CONFIRMATION",
                }:
                    await txn.patch(
                        INTERVENTION_REQUESTS,
                        str(request_id),
                        {"status": "ANSWERED", "answered_at": now.isoformat()},
                        expected_version=int(request["_version"]),
                    )

        await self._store.run_transaction(close)
        return await self._require_instruction(str(instruction["merchant_instruction_id"]))

    async def _dispatch_operational(
        self,
        instruction: dict[str, Any],
        parsed: MerchantInstruction,
        *,
        resume: bool = False,
    ) -> dict[str, Any]:
        from .runner import TriggerPayload

        directive = parsed.directive
        if isinstance(directive, AmendGoalContractDirective):
            if not resume:
                instruction = await self._patch_status(
                    instruction, MerchantInstructionStatus.QUEUED
                )
                instruction = await self._patch_status(
                    instruction, MerchantInstructionStatus.PROCESSING
                )
            await self._engine.propose_goal_amendment(
                parsed.goal_id,
                parsed.merchant_instruction_id,
                expected_goal_version=int(parsed.compiled_goal_version or 0),
                expected_instruction_version=int(instruction["_version"]),
            )
            return await self._require_instruction(parsed.merchant_instruction_id)
        if not isinstance(directive, ExecuteActionDirective | RequestReplanDirective):
            raise NotImplementedError(
                f"operational directive {getattr(directive, 'kind', None)} is not wired"
            )
        operation_run_id = str(instruction.get("operation_workflow_run_id") or new_id("run"))
        if not resume:
            instruction = await self._patch_status(
                instruction, MerchantInstructionStatus.QUEUED
            )
            instruction = await self._patch_status(
                instruction,
                MerchantInstructionStatus.PROCESSING,
                extra={"operation_workflow_run_id": operation_run_id},
            )
        incident_doc = await self._store.get(INCIDENTS, parsed.incident_id)
        if incident_doc is None:
            raise InstructionNotFoundError(parsed.incident_id)
        if not resume and isinstance(directive, RequestReplanDirective):
            incident = Incident.model_validate(_without_store_metadata(incident_doc))
            incident.transition_merchant("REPLANNING")
            await self._store.patch(
                INCIDENTS,
                incident.incident_id,
                {
                    "status": incident.status.value,
                    "replan_count": incident.replan_count,
                    "active_instruction_id": parsed.merchant_instruction_id,
                },
                expected_version=int(incident_doc["_version"]),
            )
        elif not resume:
            await self._store.patch(
                INCIDENTS,
                parsed.incident_id,
                {"active_instruction_id": parsed.merchant_instruction_id},
                expected_version=int(incident_doc["_version"]),
            )
        trigger = TriggerPayload(
            trigger_type="merchant_instruction",
            store_id=parsed.store_id,
            goal_id=parsed.goal_id,
            signal_id=incident_doc.get("signal_id"),
            incident_id=parsed.incident_id,
            correlation_id=parsed.correlation_id,
            root_trigger_id=parsed.root_trigger_id,
            merchant_instruction_id=parsed.merchant_instruction_id,
            goal_version=parsed.compiled_goal_version,
            causation_ref={
                "artifact_type": "merchant_instruction",
                "artifact_id": parsed.merchant_instruction_id,
            },
            preferred_tools=(
                list(directive.preferred_tools)
                if isinstance(directive, RequestReplanDirective)
                else []
            ),
            excluded_tools=(
                list(directive.excluded_tools)
                if isinstance(directive, RequestReplanDirective)
                else []
            ),
        )
        if isinstance(directive, ExecuteActionDirective):
            summary = await self._engine.run_directed(
                trigger, directive, workflow_run_id=operation_run_id
            )
        else:
            summary = await self._engine.run(trigger, workflow_run_id=operation_run_id)

        plans = await self._store.query(
            PLANS, [("workflow_run_id", "==", operation_run_id)]
        )
        rejected_policy = [plan for plan in plans if plan.get("status") == "REJECTED_POLICY"]
        rejected_audit = [plan for plan in plans if plan.get("status") == "REJECTED_AUDIT"]
        if summary["status"] == "REJECTED_POLICY" or (
            summary["status"] == "NO_ACTION" and rejected_policy and not summary.get("selected_plan_id")
        ):
            final_status = MerchantInstructionStatus.REJECTED_POLICY
        elif summary["status"] == "REJECTED_AUDIT" or (
            summary["status"] == "NO_ACTION" and rejected_audit and not rejected_policy
        ):
            final_status = MerchantInstructionStatus.REJECTED_AUDIT
        elif summary["status"] in {"SUCCESS", "NO_ACTION"}:
            final_status = MerchantInstructionStatus.APPLIED
        else:
            final_status = MerchantInstructionStatus.FAILED
        reason_codes = sorted(
            {
                str(code)
                for plan in rejected_policy
                for code in (plan.get("policy") or {}).get("reason_codes", [])
            }
        )
        current_incident = await self._store.get(INCIDENTS, parsed.incident_id)
        if current_incident is not None:
            await self._store.patch(
                INCIDENTS,
                parsed.incident_id,
                {"active_instruction_id": None},
                expected_version=int(current_incident["_version"]),
            )
        result_refs = {
            "agent_run_id": operation_run_id,
            "selected_plan_id": summary.get("selected_plan_id"),
            "plan_ids": [plan.get("plan_id") for plan in plans],
            "reason_codes": reason_codes,
        }
        completed_instruction = await self._patch_status(
            instruction,
            final_status,
            code=reason_codes[0] if reason_codes else None,
            extra={
                "operation_workflow_run_id": operation_run_id,
                "result_refs": result_refs,
                "completed_at": self._clock.now().isoformat(),
            },
        )
        await self._answer_linked_request(completed_instruction)
        return completed_instruction

    async def _answer_linked_request(self, instruction: dict[str, Any]) -> None:
        request_id = instruction.get("intervention_request_id")
        if not request_id:
            return
        request = await self._store.get(INTERVENTION_REQUESTS, str(request_id))
        if request is not None and request.get("status") in {
            "OPEN",
            "PENDING_CONFIRMATION",
        }:
            await self._store.patch(
                INTERVENTION_REQUESTS,
                str(request_id),
                {"status": "ANSWERED", "answered_at": self._clock.now().isoformat()},
                expected_version=int(request["_version"]),
            )

    async def _store_and_reload_directive(
        self, instruction: dict[str, Any], directive: dict[str, Any]
    ) -> dict[str, Any]:
        await self._store.patch(
            MERCHANT_INSTRUCTIONS,
            str(instruction["merchant_instruction_id"]),
            {"directive": directive},
            expected_version=int(instruction["_version"]),
        )
        return await self._require_instruction(str(instruction["merchant_instruction_id"]))

    async def _enqueue_dispatch(self, instruction: dict[str, Any]) -> None:
        await self._platform.tasks.enqueue(
            self._settings.queue_merchant_instructions,
            self._settings.agent_runtime_url.rstrip("/")
            + f"/internal/merchant-instructions/{instruction['merchant_instruction_id']}/dispatch",
            {
                "expected_instruction_version": int(instruction["_version"]),
                "attempt": 0,
            },
            0,
            {"X-Margvia-Internal": self._settings.internal_token},
        )

    async def _require_instruction(self, instruction_id: str) -> dict[str, Any]:
        instruction = await self._store.get(MERCHANT_INSTRUCTIONS, instruction_id)
        if instruction is None or instruction.get("store_id") != self._settings.store_id:
            raise InstructionNotFoundError(instruction_id)
        return instruction

    async def _safe_entities(self) -> list[dict[str, str]]:
        products = await self._store.query(
            PRODUCTS, [("store_id", "==", self._settings.store_id)]
        )
        return [
            {
                "product_id": str(item.get("product_id") or ""),
                "sku": str(item.get("sku") or ""),
                "name": str(item.get("name") or ""),
            }
            for item in products
            if item.get("active", True) and item.get("sku")
        ]

    async def _patch_status(
        self,
        instruction: dict[str, Any],
        status: MerchantInstructionStatus,
        *,
        code: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        history = list(instruction.get("status_history") or [])
        history.append(
            InstructionStatusEntry(status=status, at=self._clock.now(), code=code).model_dump(
                mode="json"
            )
        )
        fields = {"status": status.value, "status_history": history, **(extra or {})}
        try:
            await self._store.patch(
                MERCHANT_INSTRUCTIONS,
                str(instruction["merchant_instruction_id"]),
                fields,
                expected_version=int(instruction["_version"]),
            )
        except VersionConflictError as exc:
            raise InstructionStaleError(str(instruction["merchant_instruction_id"])) from exc
        return await self._require_instruction(str(instruction["merchant_instruction_id"]))

    async def _claim(
        self, claim_key: str, fields: dict[str, Any]
    ) -> dict[str, Any] | None:
        claim = {
            "claim_key": claim_key,
            "store_id": self._settings.store_id,
            "claim_status": "IN_PROGRESS",
            "claimed_at": self._clock.now().isoformat(),
            **fields,
        }
        try:
            await self._store.put(DELIVERY_MARKERS, claim_key, claim, expected_version=0)
            return None
        except VersionConflictError:
            existing = await self._store.get(DELIVERY_MARKERS, claim_key) or {}
        if existing.get("claim_status") == "COMPLETED":
            return existing
        claimed_at = _parse_claimed_at(existing.get("claimed_at"))
        age = (
            (self._clock.now() - claimed_at).total_seconds()
            if claimed_at is not None
            else DELIVERY_LEASE_SECONDS
        )
        if existing.get("claim_status") != "FAILED" and age < DELIVERY_LEASE_SECONDS:
            return existing
        try:
            await self._store.put(
                DELIVERY_MARKERS,
                claim_key,
                claim,
                expected_version=int(existing.get("_version") or 0),
            )
            return None
        except VersionConflictError:
            return await self._store.get(DELIVERY_MARKERS, claim_key) or existing

    async def _close_claim(self, claim_key: str, echo: dict[str, Any]) -> None:
        await self._store.patch(
            DELIVERY_MARKERS,
            claim_key,
            {
                "claim_status": "COMPLETED",
                "closed_at": self._clock.now().isoformat(),
                **echo,
            },
        )

    async def _fail_claim(self, claim_key: str) -> None:
        try:
            await self._store.patch(
                DELIVERY_MARKERS,
                claim_key,
                {"claim_status": "FAILED", "closed_at": self._clock.now().isoformat()},
            )
        except Exception:
            pass
