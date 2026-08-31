"""Idempotent event ingestion: state update, detector pipeline, signal publishing.

``handle`` is the single entry point for every raw event delivered to the
worker (PRD sections 9.4, 12.4, 13). One event is processed as ONE atomic
transaction that:

1. checks the idempotency marker (see below) and short-circuits replays,
2. recomputes and persists the ``BusinessSnapshot`` (history document with a
   ``snap_*`` id plus the ``current_{store_id}`` pointer, WF3 addendum item 3),
3. routes the event:
   - ``goal.activated``          -> prepare a ``goal_activated`` trigger message,
   - ``goal.daily_review_due``   -> deterministic PRD 9.3 gate, persisted as a
     ``daily_review_gate`` detector-run document; a ``daily_review`` trigger
     message only when the gate passes,
   - anything else               -> the seven detectors; every ``DetectorRun``
     is persisted and every emitted signal opens/updates its incident; a
     storefront ``order.created`` that took the SKU to 0 available also
     prepares a ``stock_exhausted`` trigger message (owner notice, no run),
4. stamps the idempotency marker.

``business-signals`` messages are published only after the transaction commits
so an aborted transaction can never emit a trigger.

Idempotency marker (documented choice)
--------------------------------------
The marker is the namespaced ``signal_worker`` field written on the
``events/{event_id}`` document itself (the option sanctioned by the WF3
write-ownership rule: "signal_worker writes ... incidents(+events processed
markers)"). When the event document does not exist yet (the worker received a
push before/without the producer's persist — normal in unit tests), the worker
appends the received envelope itself so the marker has a home; the ``events``
log stays append-only either way.

Local-mode transaction note: source-collection reads inside the transaction
function go through the raw store. The in-memory adapter serializes whole
transactions on a global lock, so those reads are consistent with the buffered
writes; the Firestore adapter would re-run the function on contention, which
is safe because all computation is deterministic and publishes happen only
after commit.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from margvia_detectors import DetectorContext, run_detectors
from margvia_domain.marketing_ledger import BASELINE_FIELD, campaign_spend_baseline
from margvia_events import RawEvent
from margvia_obs import business_span
from margvia_platform.ports import Platform, Txn

from margvia_signals.pipeline import (
    apply_signal,
    business_signal_message,
    evaluate_daily_review_gate,
)
from margvia_signals.state import (
    BUSINESS_SNAPSHOTS,
    DETECTOR_RUNS,
    EVENTS,
    build_affinity_pairs,
    build_off_sale_skus,
    build_sku_prices,
    build_sku_unit_costs,
    compute_snapshot,
    load_active_goal_doc,
    load_cooldowns,
    load_detector_config,
    load_incident_docs,
    load_source_docs,
    parse_goal_doc,
    parse_open_incidents,
    pointer_doc_id,
)

logger = logging.getLogger("margvia_signals.ingest")

#: Namespaced idempotency-marker field on ``events/{event_id}``.
MARKER_FIELD = "signal_worker"

GOAL_ACTIVATED = "goal.activated"
DAILY_REVIEW_DUE = "goal.daily_review_due"
GOALS = "goals"
ORDER_CREATED = "order.created"
#: Trigger type of the owner notice published when a purchase exhausts a SKU.
STOCK_EXHAUSTED = "stock_exhausted"


@dataclass
class IngestResult:
    """Summary of one ingestion, returned to the push endpoint."""

    status: Literal["PROCESSED", "DUPLICATE"]
    event_id: str
    event_type: str
    store_id: str
    state_version: int | None = None
    snapshot_id: str | None = None
    detector_run_ids: list[str] = field(default_factory=list)
    signal_ids: list[str] = field(default_factory=list)
    incident_ids: list[str] = field(default_factory=list)
    published_trigger_types: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _goal_id_from_event(event: RawEvent) -> str | None:
    """Goal id referenced by a goal.* event: payload first, else entity ids."""
    goal_id = event.payload.get("goal_id")
    if isinstance(goal_id, str) and goal_id:
        return goal_id
    return next((entity for entity in event.entity_ids if entity.startswith("goal_")), None)


def _exhausted_sku(event: RawEvent) -> str | None:
    """SKU a storefront purchase just took to 0 available, else ``None``.

    Only storefront purchases carry ``inventory_available_after`` and the
    typed ``items`` (``storefront_purchase_service``); scenario orders do not,
    and stay silent — an accepted subset. The exhausting purchase is the only
    one that reads 0: the next attempt fails ``INSUFFICIENT_STOCK`` upstream.
    """
    if event.event_type != ORDER_CREATED:
        return None
    payload = event.payload
    if payload.get("inventory_available_after") != 0:
        return None
    items = payload.get("items")
    if not isinstance(items, list) or not items or not isinstance(items[0], dict):
        return None
    sku = items[0].get("sku")
    return sku if isinstance(sku, str) and sku else None


async def handle(
    platform: Platform,
    event: RawEvent,
    *,
    include_incident_id: str | None = None,
) -> IngestResult:
    """Process one raw event idempotently; publish agent triggers after commit."""
    store = platform.store
    settings = platform.settings
    store_id = event.store_id
    now = event.occurred_at  # aware UTC (RawEvent validator); scenario/virtual time
    #: (payload, attributes, trigger_type) collected inside the transaction,
    #: published only after it commits. Reset on entry so a transaction retry
    #: can never duplicate messages.
    publishes: list[tuple[dict[str, Any], dict[str, str], str]] = []

    async def _process(txn: Txn) -> IngestResult:
        publishes.clear()
        existing_event = await txn.get(EVENTS, event.event_id)
        if existing_event is not None and MARKER_FIELD in existing_event:
            logger.info("event.replayed")
            return IngestResult(
                status="DUPLICATE",
                event_id=event.event_id,
                event_type=event.event_type,
                store_id=store_id,
                state_version=existing_event[MARKER_FIELD].get("state_version"),
            )

        # --- Transactional aggregate update (PRD 12.4) --------------------------------
        with business_span(
            "signal_worker.state_update",
            {"event_id": event.event_id, "store_id": store_id},
        ):
            source = await load_source_docs(store, store_id)
            pointer_id = pointer_doc_id(store_id)
            pointer = await txn.get(BUSINESS_SNAPSHOTS, pointer_id)
            state_version = int((pointer or {}).get("state_version", 0)) + 1
            snapshot = compute_snapshot(
                source,
                store_id=store_id,
                state_version=state_version,
                now=now,
                inventory_authority=(
                    "shopify" if settings.shopify_authoritative else "simulated"
                ),
            )
            snapshot_doc = snapshot.model_dump(mode="json")
            await txn.put(BUSINESS_SNAPSHOTS, snapshot.snapshot_id, snapshot_doc)
            await txn.put(BUSINESS_SNAPSHOTS, pointer_id, snapshot_doc)

        result = IngestResult(
            status="PROCESSED",
            event_id=event.event_id,
            event_type=event.event_type,
            store_id=store_id,
            state_version=state_version,
            snapshot_id=snapshot.snapshot_id,
        )

        goal_doc = await load_active_goal_doc(store, store_id)
        goal = parse_goal_doc(goal_doc)
        config = await load_detector_config(store, store_id)

        # --- Routing -------------------------------------------------------------------
        if event.event_type == GOAL_ACTIVATED:
            # Freeze the no-action baseline on the goal (PRD 10.2,
            # comparison_baseline "forecast_no_action"): the projection just
            # recomputed at activation business time, before any agent
            # intervention. The dashboard's revenue lift compares the live
            # projection against this frozen value.
            frozen_goal_id = _goal_id_from_event(event)
            if frozen_goal_id is not None:
                activated = await txn.get(GOALS, frozen_goal_id)
                if activated is not None:
                    frozen = False
                    if "baseline_weekly_revenue" not in activated:
                        activated["baseline_weekly_revenue"] = snapshot.projected_weekly_revenue
                        frozen = True
                    # Second frozen baseline (design extension, see
                    # margvia_domain.marketing_ledger): the per-campaign spend
                    # AT activation. The goal's marketing cap is "this week",
                    # so every reader charges the goal only what each campaign
                    # spends from here on; without this freeze the store's
                    # lifetime spend is billed to the goal on day zero.
                    if BASELINE_FIELD not in activated:
                        activated[BASELINE_FIELD] = campaign_spend_baseline(source.campaigns)
                        frozen = True
                    if frozen:
                        await txn.put(GOALS, frozen_goal_id, activated)
            # Direct agent trigger; no detector evaluation is needed (WF3 addendum 1).
            payload, attributes = business_signal_message(
                trigger_type="goal_activated",
                store_id=store_id,
                goal_id=_goal_id_from_event(event),
                signal_id=None,
                incident_id=None,
                correlation_id=event.correlation_id,
                root_trigger_id=event.root_trigger_id,
                occurred_at=now,
                event_type=event.event_type,
                goal_version=goal.version if goal is not None else None,
            )
            publishes.append((payload, attributes, "goal_activated"))
        elif event.event_type == DAILY_REVIEW_DUE:
            with business_span(
                "signal_worker.daily_review_gate",
                {"event_id": event.event_id, "store_id": store_id},
            ):
                incident_docs = await load_incident_docs(store, store_id)
                gate = evaluate_daily_review_gate(
                    event=event,
                    snapshot=snapshot,
                    goal=goal,
                    goal_doc=goal_doc,
                    incident_docs=incident_docs,
                    config=config,
                    source=source,
                    affinity_pairs=build_affinity_pairs(source, now),
                    now=now,
                )
                await txn.put(DETECTOR_RUNS, gate.detector_run_id, gate.doc)
                result.detector_run_ids.append(gate.detector_run_id)
                logger.info("detector_run.recorded")
            if goal is not None:
                # PRD 9.3 gates PLANNING, not the merchant's morning brief
                # (documented deviation, docs/reference.md): the trigger is
                # published for BOTH gate outcomes and carries the verdict, so
                # agent_runtime runs the planning stages only on TRIGGERED and
                # writes the brief either way. Without an active goal there is
                # nothing to brief on and nothing is published, as before.
                payload, attributes = business_signal_message(
                    trigger_type="daily_review",
                    store_id=store_id,
                    goal_id=goal.goal_id,
                    signal_id=None,
                    incident_id=None,
                    correlation_id=event.correlation_id,
                    root_trigger_id=event.root_trigger_id,
                    occurred_at=now,
                    event_type=event.event_type,
                    goal_version=goal.version if goal is not None else None,
                )
                payload["gate_decision"] = gate.doc["decision"]
                payload["gate_reason_code"] = gate.reason_code
                payload["gate"] = gate.doc["gate"]
                payload["detector_run_id"] = gate.detector_run_id
                virtual_day = event.payload.get("virtual_day")
                if isinstance(virtual_day, int) and not isinstance(virtual_day, bool):
                    payload["day_index"] = virtual_day
                attributes["gate_decision"] = gate.doc["decision"]
                publishes.append((payload, attributes, "daily_review"))
        else:
            with business_span(
                "signal_worker.detectors",
                {
                    "event_id": event.event_id,
                    "store_id": store_id,
                    "state_version": state_version,
                },
            ):
                incident_docs = await load_incident_docs(store, store_id)
                ctx = DetectorContext(
                    store_id=store_id,
                    goal=goal,
                    state_version=state_version,
                    snapshot=snapshot,
                    open_incidents=parse_open_incidents(
                        incident_docs, include_incident_id=include_incident_id
                    ),
                    cooldowns=await load_cooldowns(store, store_id),
                    input_event_ids=[event.event_id],
                    root_trigger_id=event.root_trigger_id,
                    correlation_id=event.correlation_id,
                    now=now,
                    config=config,
                    sku_prices=build_sku_prices(source),
                    sku_unit_costs=build_sku_unit_costs(source),
                    affinity_pairs=build_affinity_pairs(source, now),
                    off_sale_skus=build_off_sale_skus(source),
                )
                outcomes = run_detectors(ctx)
                for outcome in outcomes:
                    run = outcome.detector_run
                    await txn.put(DETECTOR_RUNS, run.detector_run_id, run.model_dump(mode="json"))
                    result.detector_run_ids.append(run.detector_run_id)
                    logger.info("detector_run.recorded")
                for outcome in outcomes:
                    if outcome.signal is None:
                        continue
                    signal, incident_id = await apply_signal(txn, outcome, now)
                    result.signal_ids.append(signal.signal_id)
                    result.incident_ids.append(incident_id)
                    payload, attributes = business_signal_message(
                        trigger_type="signal",
                        store_id=store_id,
                        goal_id=signal.goal_id,
                        signal_id=signal.signal_id,
                        incident_id=incident_id,
                        correlation_id=signal.correlation_id,
                        root_trigger_id=signal.root_trigger_id,
                        occurred_at=now,
                        event_type=signal.type,
                        goal_version=signal.goal_version,
                    )
                    publishes.append((payload, attributes, "signal"))
            if _exhausted_sku(event) is not None:
                # Business fact, not a detector signal: a storefront purchase
                # took the SKU to 0 available. The agent runtime turns it into
                # the STOCK_EXHAUSTED owner notice (no ADK run, no model call).
                # Inside the marker guard, so a replayed event never re-tells it.
                payload, attributes = business_signal_message(
                    trigger_type=STOCK_EXHAUSTED,
                    store_id=store_id,
                    goal_id=goal.goal_id if goal is not None else None,
                    signal_id=None,
                    incident_id=None,
                    correlation_id=event.correlation_id,
                    root_trigger_id=event.event_id,
                    occurred_at=now,
                    event_type=event.event_type,
                    goal_version=goal.version if goal is not None else None,
                )
                publishes.append((payload, attributes, STOCK_EXHAUSTED))

        # --- Idempotency marker (same transaction as every state change) ----------------
        marker = {"processed_at": now.isoformat(), "state_version": state_version}
        if existing_event is None:
            event_doc = event.model_dump(mode="json")
            event_doc[MARKER_FIELD] = marker
            await txn.put(EVENTS, event.event_id, event_doc)
        else:
            await txn.patch(EVENTS, event.event_id, {MARKER_FIELD: marker})
        return result

    result = await store.run_transaction(_process)

    if result.status == "PROCESSED":
        for payload, attributes, trigger_type in publishes:
            await platform.bus.publish(settings.topic_business_signals, payload, attributes)
            result.published_trigger_types.append(trigger_type)
            logger.info("signal.published")
    return result
