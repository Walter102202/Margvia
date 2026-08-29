"""ToolGateway: the only path through which agent decisions mutate commerce state.

Execution pipeline per tool call (PRD section 17):

1. validate typed parameters (:mod:`margvia_tools.params`);
2. check the section 17 preconditions;
3. read the current document(s), capture the before-state;
4. mutate via ``store.put(expected_version=...)`` (optimistic concurrency —
   a conflict yields a ``FAILED`` result with ``error_code="VERSION_CONFLICT"``);
5. build the rollback payload (inverse operation + before values);
6. mint the child event(s) via :func:`margvia_events.action_caused_event` and
   reserve their ids;
7. write the immutable action-ledger record
   (:class:`margvia_domain.ActionRecord`, ``actions`` collection, PRD section
   18 field list) — failed attempts are recorded too — and only THEN append
   the events to the immutable ``events`` log and publish them on
   ``settings.topic_commerce_events`` with ``envelope_attributes`` merged with
   the active trace context (``attrs_inject``). Event persistence/publication
   never fails the call: a bus outage must never leave an applied mutation
   without its ledger row (PRD section 25 item 15). A lost publish is
   log-only — the event survives in the ``events`` log for reconciliation —
   but a failed events-log append leaves ids in ``generated_event_ids`` that
   exist nowhere, so that gap is additionally recorded on the ledger row
   itself (``event_write_failed: true``) to stay discoverable; an event that
   missed the log is never published (the log is the audit authority);
8. everything wrapped in ``business_span("tool.execute", ids)``.

Idempotency: the ``actions`` collection is queried by ``idempotency_key``; a
prior SUCCESS record short-circuits to ``SKIPPED_IDEMPOTENT`` with the stored
result and no second effect (a prior FAILED attempt does not block a retry).
The plan-step key is ``{workflow_run_id}:{plan_id}:step-N``. Both halves are
only as stable as the run id: ``plan_id`` is minted by the agent runtime from
``workflow_run_id`` (``sha256("{run}:candidate:{index}")``), so the key protects
a Pub/Sub or Cloud Tasks redelivery ONLY because the runtime derives
``workflow_run_id`` deterministically from the trigger's identity
(``margvia_agents.runner.derive_workflow_run_id``: trigger type + delivery
reference + incident + goal version + incident replan count, where the
delivery reference is the verification run for a verifier replan and the
signal / root event / correlation id otherwise). A verifier-driven replan
therefore differs from the original run in BOTH its reference and its replan
count, so its steps get fresh keys and execute; a manual or verifier rollback
is keyed on the ACTION it reverts
(:func:`margvia_tools.compensation.rollback_idempotency_key`) and is
independent of any run id. A trigger with no delivery reference at all (a
bare scheduler payload) gets a fresh run id and is never deduplicated; a run
that ended ``RUNNING`` or generic ``FAILED`` is retried under the same id, so
the keys here replay its applied steps as ``SKIPPED_IDEMPOTENT``.

Commerce documents live in ``products`` / ``inventory`` / ``bundles`` /
``campaigns`` / ``stores``; the exact document shapes — including the
``stores/{store_id}.storefront`` config with ``featured_ids``,
``product_order``, ``free_shipping_threshold`` and ``checkout_message`` — are
documented in :mod:`margvia_tools.tools.common`.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from margvia_domain import CausationRef
from margvia_domain.action import ActionRecord
from margvia_domain.business_clock import business_now
from margvia_domain.enums import ToolName
from margvia_domain.ids import new_id
from margvia_domain.plan import CandidatePlan
from margvia_events.envelope import RawEvent
from margvia_events.factory import action_caused_event, envelope_attributes
from margvia_obs.propagation import attrs_inject
from margvia_obs.spans import business_span, current_trace_ids
from margvia_platform.ports import Platform, VersionConflictError
from pydantic import ValidationError

from .catalog import TOOL_CATALOG, get_tool
from .compensation import (
    INVERTIBLE_IN_STORE,
    compensation_idempotency_key,
    rollback_idempotency_key,
)
from .params import RollbackActionParams
from .shopify.operations import ShopifyWriteError
from .shopify.protocol import ShopifyGraphQL
from .shopify.reversal import STORE_REVERSALS, Projection, StoreCall, project_store_state
from .shopify.writer import ShopifyIdentityError, ShopifyWriter
from .tools.common import PRODUCTS, ApplyInput, ApplyOutput, EventDraft, PreconditionError
from .tools.rollback_action import (
    PlannedRestore,
    commit_restore,
    event_type_for_restore,
    plan_restore,
)

logger = logging.getLogger(__name__)

ACTIONS_COLLECTION = "actions"
EVENTS_COLLECTION = "events"

PRODUCER_SERVICE = "tool_gateway"
EVENT_SOURCE = "tool_gateway"
COMPENSATION_ACTOR = "gateway:compensation"

ERROR_UNKNOWN_TOOL = "UNKNOWN_TOOL"
ERROR_INVALID_PARAMETERS = "INVALID_PARAMETERS"
ERROR_PRECONDITION_FAILED = "PRECONDITION_FAILED"
ERROR_VERSION_CONFLICT = "VERSION_CONFLICT"
ERROR_TOOL_EXECUTION = "TOOL_EXECUTION_ERROR"
#: The real store rejected the change. Distinct from a local precondition
#: because the merchant can act on it (grant a scope, resync the catalog)
#: and because it proves the store, not Margvia, refused.
ERROR_EXTERNAL_STORE_REJECTED = "EXTERNAL_STORE_REJECTED"

#: What the ledger says when a withdrawn transfer cannot be put back: Shopify
#: mints a transfer's identity on creation, so the re-projection that
#: compensates every other family has nothing to address here. The divergence
#: lasts one attempt: the redelivered rollback finds the withdrawal on this
#: row's receipt and completes the local restore (``TRANSFER_ALREADY_WITHDRAWN``).
RESTOCK_REPROJECTION_SKIPPED = "a deleted transfer cannot be recreated under its original identity"
#: What the ledger says when a redelivered rollback finds the transfer already
#: withdrawn: the first attempt deleted it and then lost its version race, and
#: the store holds nothing under that id to delete again.
TRANSFER_ALREADY_WITHDRAWN = (
    "transfer {transfer} was already withdrawn by rollback {action_id}, which lost its "
    "version race after the store was reverted; nothing left to delete"
)
#: What the ledger says when a row written before the projection existed loses
#: the same race: its frozen ``store_inverses`` were replayed, and there is no
#: projection to run the other way.
LEGACY_REPROJECTION_SKIPPED = (
    "a row written before the projection existed carries frozen inverses only; "
    "nothing can be re-projected"
)
#: What the ledger says when the action reached the store but the rollback
#: cannot: the flag was turned off since, or the service has not attached its
#: connection yet. The local restore still runs — the merchant asked for the
#: decision undone — but a plain ``SUCCESS`` would read as the store having
#: been reverted too, and it was not.
NO_STORE_CONNECTION_SKIPPED = (
    "the action reached the connected store, but this rollback has no store connection; "
    "the store keeps the change"
)

ExecutionStatus = Literal["SUCCESS", "FAILED", "SKIPPED_IDEMPOTENT"]
PlanStatus = Literal["SUCCESS", "FAILED_COMPENSATED", "FAILED_PARTIAL"]


class StoreReversedConflict(VersionConflictError):
    """The store was reverted, then the local commit lost a version race.

    A plain conflict says the documents did not move; this one says the
    merchant's shop already did, and ``shopify`` records both what was reversed
    and what was written afterwards to bring the store back in line with the
    document as it stands (``{"reversed": [...], "reprojected": [...]}``). It
    is still a :class:`VersionConflictError`, so the executor files the row as
    ``FAILED / VERSION_CONFLICT`` like any other.
    """

    def __init__(self, message: str, *, shopify: dict[str, Any]) -> None:
        super().__init__(message)
        self.shopify = shopify


@dataclass
class ToolCallRequest:
    """Everything a tool call requires (PRD section 17 "Tool call requirements")."""

    tool: ToolName
    parameters: dict
    action_id: str
    plan_id: str
    goal_id: str
    incident_id: str
    signal_id: str | None
    workflow_run_id: str
    tool_call_id: str
    correlation_id: str
    root_trigger_id: str
    idempotency_key: str
    expected_resource_version: int | None = None
    goal_version: int = 1


@dataclass
class ToolCallResult:
    """Everything a tool call returns (PRD section 17 response fields)."""

    status: ExecutionStatus
    tool_call_id: str
    before_state: dict
    after_state: dict
    resource_version: int
    emitted_event_ids: list[str]
    rollback_payload: dict
    latency_ms: int
    error_code: str | None = None
    trace_id: str | None = None
    span_id: str | None = None
    #: The action-ledger row this call was filed under (``None`` when no row
    #: was written, e.g. an unknown tool). Set for rollbacks so the caller can
    #: link the compensating row without re-querying the ledger.
    action_id: str | None = None


@dataclass
class PlanExecutionContext:
    """Causal / audit context shared by every step of one plan execution."""

    goal_id: str
    workflow_run_id: str
    correlation_id: str
    root_trigger_id: str
    goal_version: int = 1
    signal_id: str | None = None
    actor: str = "agent"
    model_version: str | None = None
    expected_effect: dict = field(default_factory=dict)


@dataclass
class PlanExecutionResult:
    """Outcome of one sequential plan execution (PRD section 17 multi-step rules)."""

    plan_id: str
    status: PlanStatus
    step_results: list[ToolCallResult]
    compensation_results: list[ToolCallResult]
    failed_step: int | None
    action_ids: list[str]
    compensation_action_ids: list[str]


class ToolGateway:
    """Executes typed tool calls against the platform's document store and bus."""

    def __init__(
        self,
        platform: Platform,
        producer_version: str,
        shopify_api: "ShopifyGraphQL | None" = None,
    ):
        self._platform = platform
        self._settings = platform.settings
        self._store = platform.store
        self._bus = platform.bus
        self._clock = platform.clock
        self._producer_version = producer_version
        # Real-store mode only. Without a connection every tool sees
        # ``ApplyInput.shopify is None`` and mutates Margvia alone, which is
        # the behaviour the whole simulated-mode test suite pins.
        self._shopify: ShopifyWriter | None = (
            ShopifyWriter(shopify_api, platform.store, platform.settings.store_id)
            if shopify_api is not None and platform.settings.shopify_enabled
            else None
        )

    def attach_shopify(self, shopify_api: "ShopifyGraphQL") -> None:
        """Give the gateway its store connection once the service has opened one.

        ``commerce_api`` builds the gateway at import time and the Shopify
        client in its lifespan, so the connection arrives after construction.
        """
        if self._settings.shopify_enabled:
            self._shopify = ShopifyWriter(
                shopify_api, self._platform.store, self._settings.store_id
            )

    async def _reverse_in_store(self, calls: list[StoreCall]) -> list[dict[str, Any]]:
        """Make the store calls a rollback needs, in execution order; one receipt each.

        Every call names a method from
        :data:`margvia_tools.compensation.INVERTIBLE_IN_STORE` and its
        arguments; nothing else is callable. The projection only produces
        names from that set, but a legacy payload's ``store_inverses`` is data
        written to the ledger by an earlier process and replayed here without
        review, so the set is enforced on every call rather than trusted — and
        before any call is made, so a bad name in the middle of a list cannot
        leave the calls ahead of it applied under a row the executor refuses.
        """
        if not calls or self._shopify is None:
            return []
        unknown = [call.method for call in calls if call.method not in INVERTIBLE_IN_STORE]
        if unknown:
            raise PreconditionError(
                "ROLLBACK_STORE_INVERSE",
                f"rollback names {unknown}, which are not invertible store operations",
                {"methods": unknown},
            )
        # The status write moves the whole Shopify product. The forward path
        # refused a SKU with sibling variants; a sibling added between the
        # action and its rollback (a variant the merchant created, then a
        # sync) would be moved by the reversal, so the rollback refuses the
        # same way — before any call — rather than draft or publish a product
        # the action never touched. The merchant acts in the store.
        for call in calls:
            if call.method != "set_product_active":
                continue
            sku = str(call.kwargs.get("sku") or "")
            siblings = await self._shopify.sibling_skus(sku)
            if siblings:
                raise PreconditionError(
                    "SINGLE_VARIANT_PRODUCT",
                    f"{sku!r} is one variant of a Shopify product that also carries "
                    f"{siblings}; Shopify has no per-variant availability, so reversing its "
                    "status would move them too",
                    {"sku": sku, "sibling_skus": siblings},
                )
        receipts: list[dict[str, Any]] = []
        for call in calls:
            receipt = await getattr(self._shopify, call.method)(**dict(call.kwargs))
            receipts.append(receipt.as_dict())
        return receipts

    async def _plan_store_reversal(
        self, original: dict[str, Any], payload: dict[str, Any], planned: list[PlannedRestore]
    ) -> tuple[list[StoreCall], list[str]]:
        """The store calls that make the shop equal to the planned documents.

        Projected from the restored documents for every tool in
        :data:`STORE_REVERSALS`; a row written before the projection existed
        falls back to the frozen ``store_inverses`` it carries, replayed
        newest change first. Nothing is planned without a store connection —
        and when the original action did reach the store, the receipt says
        the store keeps the change rather than letting the local restore
        pass for a full reversal.
        """
        if self._shopify is None:
            return [], [NO_STORE_CONNECTION_SKIPPED] if self._reached_the_store(original) else []
        tool = str(original.get("tool") or "")
        if tool in STORE_REVERSALS:
            projection = project_store_state(
                tool,
                restored={f"{p.collection}/{p.doc_id}": p.restored for p in planned},
                current={f"{p.collection}/{p.doc_id}": (p.current or {}) for p in planned},
                external_ids=self._external_ids(original),
                catalog=await self._catalog(),
                now_iso=self._now_iso(),
            )
            return await self._without_deletes_already_made(original, projection)
        legacy = list(payload.get("store_inverses") or [])
        return [
            StoreCall(str(inverse.get("method") or ""), dict(inverse.get("kwargs") or {}))
            for inverse in reversed(legacy)
        ], []

    async def _without_deletes_already_made(
        self, original: dict[str, Any], projection: Projection
    ) -> tuple[list[StoreCall], list[str]]:
        """Drop the one projected call the store refuses to make twice.

        A rollback that lost its version race after the store was reverted is
        filed ``FAILED``, so the idempotency guard does not stop its
        redelivery (the verifier's or the merchant's next request). Every
        projected write but ``delete_transfer`` is an absolute set the
        redelivery simply makes again; a transfer the first attempt already
        withdrew has no id left in the store, a second delete comes back as a
        refusal, and a redelivery that kept re-projecting it would fail
        ``EXTERNAL_STORE_REJECTED`` every time — the local lot never removed,
        and no sync to reconcile it, because the catalog sync copies
        ``inbound`` from the local document. The receipt on the failed row is
        the record that the transfer is gone: the redelivery skips the delete,
        says so, and completes the local restore.
        """
        calls, skipped = list(projection.calls), list(projection.skipped)
        if not any(call.method == "delete_transfer" for call in calls):
            return calls, skipped
        withdrawn = await self._transfers_already_withdrawn(str(original.get("action_id") or ""))
        kept: list[StoreCall] = []
        for call in calls:
            gid = str(call.kwargs.get("transfer_gid") or "")
            if call.method == "delete_transfer" and gid in withdrawn:
                skipped.append(
                    TRANSFER_ALREADY_WITHDRAWN.format(transfer=gid, action_id=withdrawn[gid])
                )
            else:
                kept.append(call)
        return kept, skipped

    async def _transfers_already_withdrawn(self, action_id: str) -> dict[str, str]:
        """Transfer ids a failed rollback of ``action_id`` already deleted, by that rollback's id.

        Read off the ``reversed`` receipts of the ``FAILED`` rows under the
        rollback and compensation keys of the action — the same query shape
        the idempotency guard uses, on the other status.
        """
        withdrawn: dict[str, str] = {}
        for key in (rollback_idempotency_key(action_id), compensation_idempotency_key(action_id)):
            rows = await self._store.query(
                ACTIONS_COLLECTION,
                [("idempotency_key", "==", key), ("status", "==", "FAILED")],
            )
            for row in rows:
                shopify = (row.get("constraint_evaluation") or {}).get("shopify") or {}
                for receipt in shopify.get("reversed") or []:
                    operations = receipt.get("operations") or []
                    gid = (receipt.get("external_ids") or {}).get("transfer")
                    if receipt.get("applied") and "delete_inventory_transfer" in operations and gid:
                        withdrawn[str(gid)] = str(row.get("action_id") or "")
        return withdrawn

    async def _reproject_current(
        self, original: dict[str, Any], planned: list[PlannedRestore]
    ) -> list[dict[str, Any]] | dict[str, Any]:
        """Bring the store back to the documents AS THEY STAND after a lost commit.

        The store was already reverted when the local restore lost its version
        race, so the documents are re-read and projected once more — the same
        function, no second mechanism. The store now holds the documents the
        reversal was planned from, so the projection runs FROM those TO the
        re-read ones: a bundle's member delta is what moves the discount
        forward again, and projecting a document against itself would send an
        empty delta while the row claimed the store agreed. Two rows cannot be
        compensated and say so instead: ``request_restock``, whose reversal
        deleted a transfer whose identity Shopify minted, and a row written
        before the projection existed, whose frozen inverses have no
        projection to run the other way. A re-projection that itself fails is
        logged, not raised: the conflict is the error worth reporting.
        """
        tool = str(original.get("tool") or "")
        if self._shopify is None:
            if self._reached_the_store(original):
                return {"skipped": NO_STORE_CONNECTION_SKIPPED}
            return []
        if tool not in STORE_REVERSALS:
            return {"skipped": LEGACY_REPROJECTION_SKIPPED}
        if tool == "request_restock":
            return {"skipped": RESTOCK_REPROJECTION_SKIPPED}
        current: dict[str, dict[str, Any]] = {}
        for item in planned:
            doc = await self._store.get(item.collection, item.doc_id)
            current[f"{item.collection}/{item.doc_id}"] = doc or {}
        try:
            projection = project_store_state(
                tool,
                restored=current,
                current={f"{p.collection}/{p.doc_id}": p.restored for p in planned},
                external_ids=self._external_ids(original),
                catalog=await self._catalog(),
                now_iso=self._now_iso(),
            )
            return await self._reverse_in_store(projection.calls)
        except Exception as exc:
            logger.exception("could not re-project the store after a rollback conflict")
            return {"error": f"{type(exc).__name__}: {exc}"}

    async def _catalog(self) -> dict[str, dict[str, Any]]:
        """Every product of the store, by id: the SKUs and prices a projection resolves."""
        docs = await self._store.query(PRODUCTS, [("store_id", "==", self._settings.store_id)])
        return {str(doc["product_id"]): doc for doc in docs}

    @staticmethod
    def _store_receipt(original: dict[str, Any]) -> dict[str, Any]:
        """The receipt the original action recorded for its store write (empty when none)."""
        return (original.get("constraint_evaluation") or {}).get("shopify") or {}

    @classmethod
    def _external_ids(cls, original: dict[str, Any]) -> dict[str, str]:
        """The ids the original action's store receipt minted (a discount, a transfer)."""
        receipt = cls._store_receipt(original)
        return {str(k): str(v) for k, v in (receipt.get("external_ids") or {}).items()}

    @classmethod
    def _reached_the_store(cls, original: dict[str, Any]) -> bool:
        """Whether the original action changed the connected store.

        A receipt that applied nothing (a store with no frontpage collection,
        a bundle priced too high to imply a discount) leaves the store nothing
        to keep, so only an applied receipt counts.
        """
        return bool(cls._store_receipt(original).get("applied"))

    def _now_iso(self) -> str:
        """``starts_at`` for a re-pointed discount, in the form the forward path sends."""
        return self._clock.now().isoformat().replace("+00:00", "Z")

    # ------------------------------------------------------------------ execute

    async def execute(self, req: ToolCallRequest) -> ToolCallResult:
        """Execute one tool call end-to-end (validation through ledger write)."""
        result, _ = await self._execute(req)
        return result

    async def _execute(
        self,
        req: ToolCallRequest,
        *,
        actor: str = "agent",
        model_version: str | None = None,
        expected_effect: dict | None = None,
    ) -> tuple[ToolCallResult, str]:
        """Run one tool call; returns the result plus the ledger record's action id."""
        started_at = self._clock.now()
        t0 = time.perf_counter()
        span_ids = {
            "tool": req.tool,
            "action_id": req.action_id,
            "plan_id": req.plan_id,
            "goal_id": req.goal_id,
            "incident_id": req.incident_id,
            "workflow_run_id": req.workflow_run_id,
            "correlation_id": req.correlation_id,
            "root_trigger_id": req.root_trigger_id,
            "tool_call_id": req.tool_call_id,
            "idempotency_key": req.idempotency_key,
        }
        with business_span("tool.execute", span_ids):
            trace_id, span_id = current_trace_ids()

            if req.tool not in TOOL_CATALOG:
                # No ledger record: ActionRecord.tool is a closed ToolName literal.
                result = ToolCallResult(
                    status="FAILED",
                    tool_call_id=req.tool_call_id,
                    before_state={},
                    after_state={},
                    resource_version=0,
                    emitted_event_ids=[],
                    rollback_payload={},
                    latency_ms=max(0, int((time.perf_counter() - t0) * 1000)),
                    error_code=ERROR_UNKNOWN_TOOL,
                    trace_id=trace_id,
                    span_id=span_id,
                )
                return result, req.action_id

            replay = await self._find_completed(req.idempotency_key)
            if replay is not None:
                return self._skipped_result(replay, req, trace_id, span_id), str(
                    replay["action_id"]
                )

            status: ExecutionStatus = "SUCCESS"
            error_code: str | None = None
            out: ApplyOutput | None = None
            params_dump: dict[str, Any] = dict(req.parameters)
            constraint_evaluation: dict[str, Any] = {}
            try:
                spec = get_tool(req.tool)
                params = spec.param_model.model_validate(req.parameters)
                params_dump = params.model_dump(mode="json")
                if req.tool == "rollback_action":
                    assert isinstance(params, RollbackActionParams)
                    actor = params.requested_by
                    out = await self._apply_rollback_tool(params)
                else:
                    assert spec.apply is not None
                    out = await spec.apply(
                        ApplyInput(
                            store=self._store,
                            clock=self._clock,
                            store_id=self._settings.store_id,
                            params=params,
                            expected_resource_version=req.expected_resource_version,
                            inventory_authority=(
                                "shopify"
                                if self._settings.shopify_enabled
                                else "simulated"
                            ),
                            shopify=self._shopify,
                            action_uri=f"margvia://action/{req.action_id}",
                        )
                    )
                constraint_evaluation = out.constraint_evaluation
            except ValidationError as exc:
                status, error_code = "FAILED", ERROR_INVALID_PARAMETERS
                constraint_evaluation = {
                    "validation_errors": [
                        {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]}
                        for e in exc.errors()
                    ]
                }
            except PreconditionError as exc:
                status, error_code = "FAILED", ERROR_PRECONDITION_FAILED
                constraint_evaluation = {
                    "failed_check": exc.check,
                    "message": exc.message,
                    "observed": exc.evaluation,
                }
            except (ShopifyWriteError, ShopifyIdentityError) as exc:
                # The store refused the change (a stale quantity, a price it
                # will not take, a SKU the catalog sync never linked). Nothing
                # was mutated anywhere: the external write runs before the
                # local commit precisely so this failure costs nothing.
                status, error_code = "FAILED", ERROR_EXTERNAL_STORE_REJECTED
                constraint_evaluation = {
                    "failed_check": "SHOPIFY_WRITE_REJECTED",
                    "message": str(exc),
                }
            except VersionConflictError as exc:
                status, error_code = "FAILED", ERROR_VERSION_CONFLICT
                constraint_evaluation = {
                    "failed_check": "RESOURCE_VERSION",
                    "message": str(exc),
                }
                # The store moved twice inside this call (StoreReversedConflict),
                # or its undo failed and it keeps the change (commit()): either
                # way the row says so.
                if getattr(exc, "shopify", None):
                    constraint_evaluation["shopify"] = exc.shopify
            except Exception as exc:  # unexpected: fail the call, never the caller
                status, error_code = "FAILED", ERROR_TOOL_EXECUTION
                constraint_evaluation = {
                    "failed_check": "UNEXPECTED_ERROR",
                    "message": f"{type(exc).__name__}: {exc}",
                    # A failed local commit whose store undo failed too: the
                    # store keeps the change, and the row must state it.
                    **({"shopify": exc.shopify} if getattr(exc, "shopify", None) else {}),
                }

            # Mint the child events (ids only) here; they are persisted and
            # published AFTER the ledger write below, so a bus failure can
            # never cost the action its audit row (PRD section 25 item 15).
            # Business time, not wall time: during a Scenario Lab run the
            # whole event timeline is virtual, and a real-clock stamp here
            # would snap the merchant console back to today. The same instant
            # doubles as the ledger row's display stamp below.
            occurred_at = await business_now(
                self._store, self._settings.store_id, self._clock.now()
            )
            emitted_events: list[RawEvent] = []
            emitted_event_ids: list[str] = []
            if status == "SUCCESS" and out is not None:
                for draft in out.events:
                    event = self._build_event(req, draft, occurred_at)
                    emitted_event_ids.append(event.event_id)
                    emitted_events.append(event)

            completed_at = self._clock.now()
            latency_ms = max(0, int((time.perf_counter() - t0) * 1000))
            record = ActionRecord(
                action_id=req.action_id,
                plan_id=req.plan_id,
                goal_id=req.goal_id,
                goal_version=req.goal_version,
                incident_id=req.incident_id,
                workflow_run_id=req.workflow_run_id,
                signal_id=req.signal_id,
                correlation_id=req.correlation_id,
                root_trigger_id=req.root_trigger_id,
                causation_ref=self._causation_for(req, params_dump),
                actor=actor,
                model_version=model_version,
                tool=req.tool,
                parameters=params_dump,
                before_state=out.before_state if out else {},
                after_state=out.after_state if out and status == "SUCCESS" else {},
                expected_effect=expected_effect or {},
                constraint_evaluation=constraint_evaluation,
                idempotency_key=req.idempotency_key,
                status=status,
                error_code=error_code,
                resource_version=out.resource_version if out and status == "SUCCESS" else None,
                latency_ms=latency_ms,
                started_at=started_at,
                completed_at=completed_at,
                rollback_payload=(
                    out.rollback_payload if out and status == "SUCCESS" else {}
                ),
                generated_event_ids=emitted_event_ids,
                tool_call_id=req.tool_call_id,
                trace_id=trace_id,
                span_id=span_id,
                store_id=self._settings.store_id,
            )
            await self._store.put(
                ACTIONS_COLLECTION,
                req.action_id,
                {
                    **record.model_dump(mode="json"),
                    # Merchant-facing DISPLAY stamp (PRD 22.3): started_at /
                    # completed_at above stay on the real clock for
                    # deterministic bookkeeping (latency, ordering, replays).
                    "business_started_at": occurred_at.isoformat(),
                },
            )

            # Neither failure below may raise: the mutation is applied and its
            # ledger row written, so the call must still report its result. A
            # failed events-log append is worse than a failed publish (the ids
            # in generated_event_ids would reference events existing nowhere),
            # so that gap is marked on the ledger row to stay discoverable.
            event_write_failed = False
            for event in emitted_events:
                try:
                    doc = await self._persist_event(event)
                except Exception:
                    event_write_failed = True
                    logger.exception("event write failed after ledger write")
                    continue  # never publish an event the immutable log lacks
                try:
                    await self._publish_event(event, doc)
                except Exception:
                    logger.exception("event publish failed after ledger write")
            if event_write_failed:
                try:
                    await self._store.patch(
                        ACTIONS_COLLECTION, req.action_id, {"event_write_failed": True}
                    )
                except Exception:
                    logger.exception(
                        "could not mark event_write_failed on action %s", req.action_id
                    )

            result = ToolCallResult(
                status=status,
                tool_call_id=req.tool_call_id,
                before_state=record.before_state,
                after_state=record.after_state,
                resource_version=record.resource_version or 0,
                emitted_event_ids=emitted_event_ids,
                rollback_payload=record.rollback_payload,
                latency_ms=latency_ms,
                error_code=error_code,
                trace_id=trace_id,
                span_id=span_id,
            )
            return result, req.action_id

    # ------------------------------------------------------------- execute_plan

    async def execute_plan(
        self, plan: CandidatePlan, ctx: PlanExecutionContext
    ) -> PlanExecutionResult:
        """Run plan steps sequentially; stop on failure and compensate in reverse.

        Prior successful (or idempotently skipped) steps are compensated in
        reverse order, each compensation with its own tool-call record. If any
        compensation fails, the plan finishes ``FAILED_PARTIAL`` (PRD section
        17); when all compensations succeed it finishes ``FAILED_COMPENSATED``.
        """
        step_results: list[ToolCallResult] = []
        action_ids: list[str] = []
        applied_action_ids: list[str] = []
        failed_step: int | None = None

        for step in plan.steps:
            req = ToolCallRequest(
                tool=step.tool,
                parameters=dict(step.parameters),
                action_id=new_id("act"),
                plan_id=plan.plan_id,
                goal_id=ctx.goal_id,
                incident_id=plan.incident_id,
                signal_id=ctx.signal_id,
                workflow_run_id=ctx.workflow_run_id,
                tool_call_id=new_id("tc"),
                correlation_id=ctx.correlation_id,
                root_trigger_id=ctx.root_trigger_id,
                idempotency_key=(
                    f"{ctx.workflow_run_id}:{plan.plan_id}:step-{step.step}"
                ),
                expected_resource_version=None,
                goal_version=ctx.goal_version,
            )
            result, ledger_id = await self._execute(
                req,
                actor=ctx.actor,
                model_version=ctx.model_version,
                expected_effect=ctx.expected_effect,
            )
            step_results.append(result)
            action_ids.append(ledger_id)
            if result.status == "FAILED":
                failed_step = step.step
                break
            applied_action_ids.append(ledger_id)

        if failed_step is None:
            return PlanExecutionResult(
                plan_id=plan.plan_id,
                status="SUCCESS",
                step_results=step_results,
                compensation_results=[],
                failed_step=None,
                action_ids=action_ids,
                compensation_action_ids=[],
            )

        compensation_results: list[ToolCallResult] = []
        compensation_action_ids: list[str] = []
        compensation_failed = False
        for prior_action_id in reversed(applied_action_ids):
            comp_req = ToolCallRequest(
                tool="rollback_action",
                parameters={
                    "action_id": prior_action_id,
                    "requested_by": COMPENSATION_ACTOR,
                },
                action_id=new_id("act"),
                plan_id=plan.plan_id,
                goal_id=ctx.goal_id,
                incident_id=plan.incident_id,
                signal_id=ctx.signal_id,
                workflow_run_id=ctx.workflow_run_id,
                tool_call_id=new_id("tc"),
                correlation_id=ctx.correlation_id,
                root_trigger_id=ctx.root_trigger_id,
                idempotency_key=compensation_idempotency_key(prior_action_id),
                expected_resource_version=None,
                goal_version=ctx.goal_version,
            )
            comp_result, comp_ledger_id = await self._execute(
                comp_req, actor=COMPENSATION_ACTOR, model_version=ctx.model_version
            )
            compensation_results.append(comp_result)
            compensation_action_ids.append(comp_ledger_id)
            if comp_result.status == "FAILED":
                compensation_failed = True

        return PlanExecutionResult(
            plan_id=plan.plan_id,
            status="FAILED_PARTIAL" if compensation_failed else "FAILED_COMPENSATED",
            step_results=step_results,
            compensation_results=compensation_results,
            failed_step=failed_step,
            action_ids=action_ids,
            compensation_action_ids=compensation_action_ids,
        )

    # ---------------------------------------------------------------- rollback

    async def rollback_action(
        self, action_id: str, *, requested_by: str, workflow_run_id: str | None = None
    ) -> ToolCallResult:
        """Apply the stored rollback payload of ``action_id`` as its own tool call.

        The rollback inherits the original action's causal identity (correlation,
        root trigger, plan/goal/incident ids) and is idempotent per original
        action: a second request returns ``SKIPPED_IDEMPOTENT``.

        ``workflow_run_id`` is the run that *requested* the rollback. A
        verification run counts this compensating call on its own
        ``tool_call_count``, so the ledger row must be filed under that same run
        for PRD 27's "tool-call count matches action-ledger records" to hold.
        It defaults to the original action's run for callers with no agent run of
        their own (e.g. a merchant-initiated manual rollback).
        """
        original = await self._store.get(ACTIONS_COLLECTION, action_id)
        if original is None:
            return ToolCallResult(
                status="FAILED",
                tool_call_id=new_id("tc"),
                before_state={},
                after_state={},
                resource_version=0,
                emitted_event_ids=[],
                rollback_payload={},
                latency_ms=0,
                error_code=ERROR_PRECONDITION_FAILED,
            )
        req = ToolCallRequest(
            tool="rollback_action",
            parameters={"action_id": action_id, "requested_by": requested_by},
            action_id=new_id("act"),
            plan_id=str(original["plan_id"]),
            goal_id=str(original["goal_id"]),
            incident_id=str(original["incident_id"]),
            signal_id=original.get("signal_id"),
            workflow_run_id=workflow_run_id or str(original["workflow_run_id"]),
            tool_call_id=new_id("tc"),
            correlation_id=str(original["correlation_id"]),
            root_trigger_id=str(original["root_trigger_id"]),
            idempotency_key=rollback_idempotency_key(action_id),
            expected_resource_version=None,
            goal_version=int(original.get("goal_version", 1)),
        )
        result, ledger_action_id = await self._execute(req, actor=requested_by)
        # The verifier's post-rollback read hangs off this row (its causation).
        result.action_id = ledger_action_id
        return result

    # ----------------------------------------------------------------- helpers

    async def _apply_rollback_tool(self, params: RollbackActionParams) -> ApplyOutput:
        """Restore the before-state captured by a previous successful action."""
        original = await self._store.get(ACTIONS_COLLECTION, params.action_id)
        if original is None:
            raise PreconditionError(
                "ACTION_EXISTS",
                f"no action {params.action_id!r} in the ledger",
                {"action_id": params.action_id},
            )
        if original.get("status") != "SUCCESS":
            raise PreconditionError(
                "ACTION_SUCCEEDED",
                f"action {params.action_id!r} did not complete successfully",
                {"action_id": params.action_id, "status": original.get("status")},
            )
        payload = original.get("rollback_payload") or {}
        operations = payload.get("operations") or []
        if not operations:
            raise PreconditionError(
                "ROLLBACK_PAYLOAD_PRESENT",
                f"action {params.action_id!r} has no rollback payload",
                {"action_id": params.action_id},
            )

        # Plan the local restore, revert the store to the planned documents,
        # then commit — the forward path's order: if the shop refuses the
        # reversal, Margvia has not yet claimed the decision was undone. The
        # store call is projected from the document the rollback produces, so
        # a change another action made since (a markdown after a price change)
        # is what the store receives, not what this action saw.
        planned = await plan_restore(self._store, self._clock, operations)
        calls, skipped = await self._plan_store_reversal(original, payload, planned)
        reversed_receipts = await self._reverse_in_store(calls)
        try:
            results = await commit_restore(self._store, planned)
        except VersionConflictError as exc:
            if not reversed_receipts:
                raise  # the store never moved; a plain conflict is the whole truth
            reprojected = await self._reproject_current(original, planned)
            raise StoreReversedConflict(
                str(exc), shopify={"reversed": reversed_receipts, "reprojected": reprojected}
            ) from exc
        before_state = {
            f"{r.collection}/{r.doc_id}": (r.before or {}) for r in results
        }
        after_state = {f"{r.collection}/{r.doc_id}": r.after for r in results}
        if reversed_receipts or skipped:
            after_state["shopify"] = {"reversed": reversed_receipts, "skipped": skipped}
        events = [
            EventDraft(
                event_type=event_type_for_restore(r.collection, r.after),
                entity_ids=[r.doc_id],
                payload={
                    "change": "rollback",
                    "restored_from_action_id": params.action_id,
                    "collection": r.collection,
                    "doc_id": r.doc_id,
                },
            )
            for r in results
        ]
        return ApplyOutput(
            before_state=before_state,
            after_state=after_state,
            resource_version=results[-1].resource_version,
            rollback_payload={},  # rollback itself is not reversible (PRD section 17)
            events=events,
            constraint_evaluation={
                "rolled_back_action_id": params.action_id,
                "reverses_tool": original.get("tool"),
                "note": payload.get("note", ""),
            },
        )

    async def _find_completed(self, idempotency_key: str) -> dict | None:
        """Prior SUCCESS ledger record for the key, if any (idempotency guard)."""
        docs = await self._store.query(
            ACTIONS_COLLECTION,
            [("idempotency_key", "==", idempotency_key), ("status", "==", "SUCCESS")],
            limit=1,
        )
        return docs[0] if docs else None

    def _skipped_result(
        self,
        stored: dict,
        req: ToolCallRequest,
        trace_id: str | None,
        span_id: str | None,
    ) -> ToolCallResult:
        """Replay the stored result for a duplicate idempotency key, effect-free."""
        return ToolCallResult(
            status="SKIPPED_IDEMPOTENT",
            tool_call_id=req.tool_call_id,
            before_state=dict(stored.get("before_state") or {}),
            after_state=dict(stored.get("after_state") or {}),
            resource_version=int(stored.get("resource_version") or 0),
            emitted_event_ids=list(stored.get("generated_event_ids") or []),
            rollback_payload=dict(stored.get("rollback_payload") or {}),
            latency_ms=0,
            error_code=None,
            trace_id=trace_id,
            span_id=span_id,
        )

    def _causation_for(self, req: ToolCallRequest, params_dump: dict) -> CausationRef:
        """Direct parent artifact of the ledger record (PRD section 12.3)."""
        if req.tool == "rollback_action" and params_dump.get("action_id"):
            return CausationRef(
                artifact_type="action", artifact_id=str(params_dump["action_id"])
            )
        return CausationRef(artifact_type="plan", artifact_id=req.plan_id)

    def _build_event(self, req: ToolCallRequest, draft: EventDraft, occurred_at) -> RawEvent:
        """Materialize one child event with the PRD section 12.5 causation shape."""
        return action_caused_event(
            req.action_id,
            req.correlation_id,
            req.root_trigger_id,
            draft.event_type,  # type: ignore[arg-type]  # EventType literal
            self._settings.store_id,
            draft.entity_ids,
            draft.payload,
            source=EVENT_SOURCE,
            producer_service=PRODUCER_SERVICE,
            producer_version=self._producer_version,
            occurred_at=occurred_at,
        )

    async def _persist_event(self, event: RawEvent) -> dict:
        """Append the event to the immutable log; returns the stored document."""
        doc = event.model_dump(mode="json")
        await self._store.put(EVENTS_COLLECTION, event.event_id, doc)
        return doc

    async def _publish_event(self, event: RawEvent, doc: dict) -> None:
        """Publish an already-persisted event on the commerce-events topic."""
        attributes = attrs_inject(envelope_attributes(event))
        await self._bus.publish(self._settings.topic_commerce_events, doc, attributes)
