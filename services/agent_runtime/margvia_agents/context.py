"""LoadContext: deterministic construction of the PRD 15.4 structured context.

Agents receive structured summaries, never the raw event history: the active
GoalContract, the current business snapshot, the signal evidence, active
incidents and locked entities, eligible actions, remaining budget and horizon,
and prior action outcomes. Everything is read from the document store; nothing
here calls a model.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from margvia_domain import (
    BusinessSignal,
    BusinessSnapshot,
    GoalContract,
    Incident,
    IncidentStatus,
    InventoryItem,
    project_inventory,
)
from margvia_domain.latest_change import (
    ExecutedChange,
    executed_changes_from_actions,
    latest_change,
)
from margvia_domain.marketing_ledger import goal_marketing_spend
from margvia_platform.ports import Platform
from margvia_sim import SimulationConfig, SkuEconomics
from pydantic import BaseModel, ValidationError

GOALS = "goals"
SNAPSHOTS = "business_snapshots"
SIGNALS = "signals"
INCIDENTS = "incidents"
STORES = "stores"
PRODUCTS = "products"
INVENTORY = "inventory"
BUNDLES = "bundles"
CAMPAIGNS = "campaigns"
ACTIONS = "actions"
VERIFICATIONS = "verifications"

#: Incident statuses that still hold resource locks (non-terminal, PRD section 18).
OPEN_INCIDENT_STATUSES: tuple[str, ...] = (
    IncidentStatus.OPEN.value,
    IncidentStatus.PLANNING.value,
    IncidentStatus.EXECUTING.value,
    IncidentStatus.MONITORING.value,
    IncidentStatus.REPLANNING.value,
    IncidentStatus.ROLLING_BACK.value,
)


class MissingContextError(Exception):
    """A required context artifact (active goal) is missing; the run cannot plan."""


def strip_meta(doc: dict[str, Any]) -> dict[str, Any]:
    """Drop store-managed fields so documents round-trip through strict models."""
    return {key: value for key, value in doc.items() if not key.startswith("_")}


def parse_model[TModel: BaseModel](model_type: type[TModel], doc: dict[str, Any]) -> TModel:
    """Validate a stored document against a strict domain model.

    Stored documents carry store-managed metadata and additive service-side
    fields (e.g. ``goals.activated_at`` written by the commerce API); strict
    models forbid extras, so only declared model fields are passed through —
    same contract as ``margvia_signals.state.parse_model``.
    """
    allowed = model_type.model_fields.keys()
    return model_type.model_validate(
        {key: value for key, value in strip_meta(doc).items() if key in allowed}
    )


@dataclass
class RunContext:
    """Everything a bounded workflow run needs, loaded once (PRD 15.4)."""

    goal: GoalContract
    snapshot: BusinessSnapshot
    sim_config: SimulationConfig
    signal: BusinessSignal | None = None
    incident: Incident | None = None
    locked_entity_ids: set[str] = field(default_factory=set)
    remaining_budget: Decimal = Decimal(0)
    horizon_days_remaining: int = 1
    catalog: list[dict[str, Any]] = field(default_factory=list)
    segments: list[dict[str, Any]] = field(default_factory=list)
    bundles: list[dict[str, Any]] = field(default_factory=list)
    campaigns: list[dict[str, Any]] = field(default_factory=list)
    storefront: dict[str, Any] = field(default_factory=dict)
    #: Entity-scoped outcome memory of the goal (PRD 15.4): the goal's most
    #: recent actions joined with their verification verdict and rollback —
    #: see :func:`margvia_agents.memory.project_prior_outcomes` for the row.
    prior_outcomes: list[dict[str, Any]] = field(default_factory=list)
    #: ``{"tool", "parameters"}`` of every action of THIS incident that a
    #: verification already rolled back (PRD 9.5 replan input).
    rolled_back_steps: list[dict[str, Any]] = field(default_factory=list)
    open_incident_count: int = 0
    #: Open incidents of the store, projected to what a merchant-facing
    #: summary may name (``{incident_id, signal_type, severity, status,
    #: entity_ids}``). The count above answers "how busy is the store"; these
    #: rows answer "which situations", which is what the morning brief needs.
    open_incidents: list[dict[str, Any]] = field(default_factory=list)
    #: Marketing spend charged to THIS goal (since activation, per campaign) —
    #: never ``snapshot.marketing_spend_total``. ``remaining_budget`` above is
    #: the cap minus this; the brief states both to the merchant, so it reads
    #: the same figure the Console's budget card shows.
    marketing_spend_since_activation: float = 0.0
    #: The goal's executed changes, one row per DECISION — an incident (its
    #: replans included) or an incident-less strategic run
    #: (:mod:`margvia_domain.latest_change`). Same rule the Console's operating
    #: summary counts by, so "Margvia made N changes" cannot mean two numbers.
    executed_changes: list[ExecutedChange] = field(default_factory=list)


def merge_product_economics(
    sim_config: SimulationConfig, product_docs: Iterable[Mapping[str, Any]]
) -> SimulationConfig:
    """Per-SKU economics from the ``products`` collection, over the store's seed config.

    Price, cost, discount and elasticity fill in only where the seed config
    (``stores.simulation_config.sku_economics``) has no entry for the SKU — the
    seed is authored, the document is the fallback. ``active`` is stamped from
    the document in every case: whether a product is on sale is live state the
    seed cannot know, and a product off sale must not be forecast as selling
    (:func:`margvia_sim.build_state` parks its demand). Also fills
    ``product_id_to_sku`` for placement tools that name products by id.

    Shared by LoadContext and the verifier so that a run starting after an
    executed ``update_product_status`` and the read that verifies it see the
    same catalog. A document with no price and no seed entry contributes no
    economics at all (there is nothing to price), active or not.
    """
    economics = dict(sim_config.sku_economics)
    id_to_sku = dict(sim_config.product_id_to_sku)
    for doc in sorted(product_docs, key=lambda item: str(item.get("product_id"))):
        sku = str(doc.get("sku"))
        active = bool(doc.get("active", True))
        if sku in economics:
            if economics[sku].active != active:
                economics[sku] = economics[sku].model_copy(update={"active": active})
        elif doc.get("price"):
            economics[sku] = SkuEconomics(
                unit_price=float(doc["price"]),
                unit_cost=float(doc.get("unit_cost", 0.0)),
                discount_pct=float(doc.get("discount_pct", 0.0) or 0.0),
                elasticity=doc.get("elasticity"),
                active=active,
            )
        if doc.get("product_id"):
            id_to_sku.setdefault(str(doc["product_id"]), sku)
    return sim_config.model_copy(
        update={"sku_economics": economics, "product_id_to_sku": id_to_sku}
    )


def _empty_snapshot(store_id: str, now: datetime) -> BusinessSnapshot:
    return BusinessSnapshot(
        snapshot_id="snap_bootstrap00", store_id=store_id, state_version=0, as_of=now
    )


def _horizon_days_remaining(goal: GoalContract, now: datetime) -> int:
    end_at = goal.horizon.end_at
    reference = now
    if end_at.tzinfo is None and reference.tzinfo is not None:
        reference = reference.replace(tzinfo=None)
    remaining = (end_at - reference).total_seconds() / 86_400
    total = (goal.horizon.end_at - goal.horizon.start_at).total_seconds() / 86_400
    return max(1, min(round(total), round(remaining) if remaining > 0 else 1))


async def load_run_context(
    platform: Platform,
    *,
    store_id: str,
    goal_id: str | None,
    signal_id: str | None,
    incident_id: str | None,
) -> RunContext:
    """Build the full structured run context from the document store."""
    store = platform.store
    # Deliberately the REAL clock, not the business clock: horizon_days_remaining
    # feeds the deterministic simulation, and the interpolated virtual clock
    # varies with real scheduling jitter x time_scale — outcomes must never
    # depend on machine load (determinism conventions; the business clock
    # governs event stamps and display, see margvia_domain.business_clock).
    now = platform.clock.now()

    # Active goal: explicit reference first, else the single active goal.
    goal_doc = await store.get(GOALS, goal_id) if goal_id else None
    if goal_doc is None:
        candidates = await store.query(
            GOALS, [("store_id", "==", store_id), ("status", "==", "active")], limit=1
        )
        goal_doc = candidates[0] if candidates else None
    if goal_doc is None:
        raise MissingContextError(f"no active goal for store {store_id!r}")
    goal = parse_model(GoalContract, goal_doc)

    # Snapshot: goal activation can precede the signal worker's first snapshot,
    # so a missing or not-yet-complete pointer doc falls back to an empty baseline.
    snapshot_doc = await store.get(SNAPSHOTS, f"current_{store_id}")
    try:
        snapshot = (
            parse_model(BusinessSnapshot, snapshot_doc)
            if snapshot_doc is not None
            else _empty_snapshot(store_id, now)
        )
    except ValidationError:
        snapshot = _empty_snapshot(store_id, now)

    signal: BusinessSignal | None = None
    if signal_id:
        signal_doc = await store.get(SIGNALS, signal_id)
        if signal_doc is not None:
            signal = parse_model(BusinessSignal, signal_doc)

    incident: Incident | None = None
    if incident_id:
        incident_doc = await store.get(INCIDENTS, incident_id)
        if incident_doc is not None:
            incident = parse_model(Incident, incident_doc)

    # Simulation config: store doc field, per-SKU economics filled from products.
    store_doc = await store.get(STORES, store_id) or {}
    segments: list[dict[str, Any]] = []
    for segment in store_doc.get("segments") or []:
        if not isinstance(segment, Mapping) or segment.get("allowlisted") is not True:
            continue
        segment_id = _token_or_none(segment.get("segment_id"))
        size = segment.get("size")
        if (
            segment_id is None
            or not isinstance(size, int)
            or isinstance(size, bool)
            or size < 0
        ):
            continue
        segments.append({"segment_id": segment_id, "size": size})
    segments.sort(key=lambda item: item["segment_id"])
    raw_config = store_doc.get("simulation_config") or {}
    try:
        sim_config = SimulationConfig.model_validate(raw_config)
    except ValidationError:
        sim_config = SimulationConfig()

    product_docs = await store.query(PRODUCTS, [("store_id", "==", store_id)])
    catalog: list[dict[str, Any]] = []
    for doc in sorted(product_docs, key=lambda item: str(item.get("product_id"))):
        sku = str(doc.get("sku"))
        inventory_doc = await store.get(INVENTORY, sku)
        available = 0
        if inventory_doc is not None:
            try:
                inventory = parse_model(InventoryItem, inventory_doc)
                projection = project_inventory(
                    inventory,
                    snapshot.as_of,
                    authority=(
                        "shopify"
                        if platform.settings.shopify_authoritative
                        else "simulated"
                    ),
                )
                available = projection.available
            except ValidationError:
                available = 0
        velocity = snapshot.sku_velocity.get(sku)
        catalog.append(
            {
                "product_id": doc.get("product_id"),
                "sku": sku,
                "name": doc.get("name"),
                "price": doc.get("price"),
                "unit_cost": doc.get("unit_cost"),
                "discount_pct": doc.get("discount_pct", 0.0),
                "active": doc.get("active", True),
                "available": available,
                "velocity": velocity.recent_daily_velocity if velocity else 0.0,
            }
        )
    sim_config = merge_product_economics(sim_config, product_docs)

    bundle_docs = await store.query(BUNDLES, [("store_id", "==", store_id)])
    bundles = [
        {
            "bundle_id": doc.get("bundle_id"),
            "product_skus": doc.get("product_skus") or [],
            "active": doc.get("status") == "active",
        }
        for doc in sorted(bundle_docs, key=lambda item: str(item.get("bundle_id")))
    ]

    campaign_docs = await store.query(CAMPAIGNS, [("store_id", "==", store_id)])
    campaigns = []
    for doc in sorted(campaign_docs, key=lambda item: str(item.get("campaign_id"))):
        campaign_id = str(doc.get("campaign_id"))
        row: dict[str, Any] = {"campaign_id": campaign_id, "status": doc.get("status")}
        # Campaign replacement needs the current executable offer, not its
        # merchant-authored name or any other free text. Keep the identifier
        # token-shaped and the two controls finite and typed before this row can
        # enter planner context.
        offer = doc.get("offer") if isinstance(doc.get("offer"), Mapping) else {}
        target_id = _token_or_none(offer.get("product_or_bundle_id"))
        offer_pct = offer.get("offer_pct")
        daily_budget = offer.get("daily_budget")
        if target_id is not None:
            row["product_or_bundle_id"] = target_id
        if (
            isinstance(offer_pct, int | float)
            and not isinstance(offer_pct, bool)
            and math.isfinite(float(offer_pct))
            and 0 <= float(offer_pct) < 1
        ):
            row["offer_pct"] = float(offer_pct)
        if (
            isinstance(daily_budget, int | float)
            and not isinstance(daily_budget, bool)
            and math.isfinite(float(daily_budget))
            and float(daily_budget) > 0
        ):
            row["daily_budget"] = float(daily_budget)
        # Deterministic performance evidence from the worker's snapshot (only
        # active campaigns are tracked there), so the planner can reason about
        # campaign efficiency without inventing numbers (PRD 15.4).
        metrics = snapshot.campaigns.get(campaign_id)
        if metrics is not None:
            row.update(
                {
                    "spend": metrics.spend,
                    "attributable_revenue": metrics.attributable_revenue,
                    "conversion_rate": metrics.conversion_rate,
                    "baseline_conversion_rate": metrics.baseline_conversion_rate,
                    "incremental_profit": metrics.incremental_profit,
                }
            )
        campaigns.append(row)

    storefront = dict(store_doc.get("storefront") or {})
    # Current placement holders for the simulator's reallocation model —
    # storefront state the BusinessSnapshot does not carry (same seam as
    # sku_economics above).
    hero = storefront.get("featured_product_id")
    sim_config = sim_config.model_copy(
        update={
            "current_featured_product_id": hero if isinstance(hero, str) else None,
            "current_featured_ids": [
                item for item in storefront.get("featured_ids") or [] if isinstance(item, str)
            ],
        }
    )

    # Locked entities: every open incident with strictly higher priority than the
    # current one (all open incidents when this run has no incident).
    open_incidents = await store.query(
        INCIDENTS,
        [("store_id", "==", store_id), ("status", "in", list(OPEN_INCIDENT_STATUSES))],
    )
    locked: set[str] = set()
    own_priority = int(incident.priority) if incident is not None else None
    for doc in open_incidents:
        if incident is not None and doc.get("incident_id") == incident.incident_id:
            continue
        doc_priority = int(doc.get("priority", 7))
        if own_priority is None or doc_priority < own_priority:
            locked.update(str(item) for item in doc.get("locked_entity_ids") or [])
    # Gate rule 8 matches step parameters against these ids as plain strings,
    # but incidents lock SKUs while placement tools name product_ids. Expand
    # every locked id with its catalog alias so a strategic or review run
    # cannot stomp an active incident's remedy by naming the entity through
    # the other identifier (PRD 16.3 rule 8).
    if locked:
        for entry in catalog:
            aliases = {
                str(value) for value in (entry.get("sku"), entry.get("product_id")) if value
            }
            if aliases & locked:
                locked.update(aliases)

    # Remaining marketing budget: hard cap minus the spend the GOAL incurred —
    # per campaign, from the baseline frozen at activation onward
    # (margvia_domain.marketing_ledger), never the store's lifetime aggregate.
    # This is what policy rule 2 gates every proposed campaign against, so
    # charging the goal for last month's campaigns would block plans the
    # merchant's budget actually allows.
    marketing_spend = goal_marketing_spend(goal_doc, campaign_docs)
    remaining = Decimal(str(goal.hard_constraints.maximum_marketing_spend)) - Decimal(
        str(marketing_spend)
    )
    remaining_budget = max(Decimal(0), remaining)

    # Prior action outcomes of the goal, per entity (PRD 15.4): every action
    # joined with its verification verdict and rollback, bounded to the most
    # recent rows. The ledger is the memory — the model itself keeps none
    # (one ADK session per bounded run). Lazy import: memory.py reuses the
    # projection primitives defined below.
    from .memory import project_prior_outcomes, step_entity_ids

    action_docs = await store.query(ACTIONS, [("goal_id", "==", goal.goal_id)])
    verification_docs = await store.query(VERIFICATIONS, [("goal_id", "==", goal.goal_id)])
    prior_outcomes = project_prior_outcomes(action_docs, verification_docs)
    # One row per executed DECISION, not per ledger row: the shared count behind
    # both "Since activation Margvia made N changes" sentences. The entity
    # projection is handed in so this module never becomes a second copy of
    # ``memory.ENTITY_PARAMETER_KEYS``.
    executed_changes = executed_changes_from_actions(
        action_docs,
        entity_ids_for=lambda doc: step_entity_ids(
            str(doc.get("tool") or ""), dict(doc.get("parameters") or {})
        ),
    )

    # Steps this incident already rolled back: a replan that re-proposes the
    # exact call a verification just reversed is not a replan (PRD 9.5).
    rolled_back_steps = (
        await _rolled_back_steps(store, incident.incident_id) if incident is not None else []
    )

    return RunContext(
        goal=goal,
        snapshot=snapshot,
        sim_config=sim_config,
        signal=signal,
        incident=incident,
        locked_entity_ids=locked,
        remaining_budget=remaining_budget,
        horizon_days_remaining=_horizon_days_remaining(goal, now),
        catalog=catalog,
        segments=segments,
        bundles=bundles,
        campaigns=campaigns,
        storefront=storefront,
        prior_outcomes=prior_outcomes,
        rolled_back_steps=rolled_back_steps,
        open_incident_count=len(open_incidents),
        open_incidents=[
            {
                "incident_id": str(doc.get("incident_id")),
                "signal_type": str(doc.get("signal_type") or ""),
                "severity": str(doc.get("severity") or ""),
                "status": str(doc.get("status") or ""),
                "entity_ids": project_entity_ids(
                    [str(item) for item in doc.get("entity_ids") or []]
                ),
            }
            for doc in sorted(open_incidents, key=lambda item: str(item.get("incident_id")))
        ],
        marketing_spend_since_activation=marketing_spend,
        executed_changes=executed_changes,
    )


async def _rolled_back_steps(store: Any, incident_id: str) -> list[dict[str, Any]]:
    """Tool calls of ``incident_id`` that a rollback already reversed.

    A ``rollback_action`` ledger record names the action it reversed in its
    ``parameters.action_id``; the reversed action's own ``tool``/``parameters``
    are what the planner must not simply re-issue after a HARMFUL verification.
    """
    docs = await store.query(ACTIONS, [("incident_id", "==", incident_id)])
    by_id = {str(doc.get("action_id")): doc for doc in docs}
    steps: list[dict[str, Any]] = []
    for doc in docs:
        if doc.get("tool") != "rollback_action" or doc.get("status") != "SUCCESS":
            continue
        target_id = str((doc.get("parameters") or {}).get("action_id") or "")
        target = by_id.get(target_id) or await store.get(ACTIONS, target_id)
        if target is None:
            continue
        steps.append(
            {"tool": target.get("tool"), "parameters": dict(target.get("parameters") or {})}
        )
    return steps


# --- per-stage structured context builders (JSON-serializable) --------------------------------


def _goal_context(ctx: RunContext) -> dict[str, Any]:
    goal = ctx.goal
    return {
        "goal_id": goal.goal_id,
        "objective_metric": goal.objective.metric,
        "direction": goal.objective.direction,
        "minimum_gross_margin_pct": goal.hard_constraints.minimum_gross_margin_pct,
        "maximum_marketing_spend": goal.hard_constraints.maximum_marketing_spend,
        "remaining_budget": float(ctx.remaining_budget),
        "horizon_days_remaining": ctx.horizon_days_remaining,
        "risk_constraints": goal.risk_constraints.model_dump(),
        "allowed_actions": list(goal.allowed_actions),
    }


#: Evidence keys whose value must be a number, a boolean or ``None``.
_EVIDENCE_NUMERIC_KEYS: frozenset[str] = frozenset(
    {
        "activation_buffer_pct",
        "adjusted_daily_forecast",
        "age_days",
        "attributable_revenue",
        "available_inventory",
        "baseline_completion_rate",
        "baseline_conversion_rate",
        "capital_at_risk",
        "checkout_starts",
        "completed",
        "completion_drop_points",
        "completion_rate",
        "confidence",
        "confirmed_inbound_until_goal_end",
        "constraint_at_risk",
        "conversion_rate",
        "conversion_relative_drop",
        "conversions",
        "days_of_supply",
        "days_of_supply_a",
        "days_of_supply_b",
        "dominant_reason_share",
        "estimated_lost_revenue",
        "estimated_revenue_at_risk",
        "excess_units",
        "feasible_discount_pct",
        "forecast_demand_until_goal_end",
        "hours_active",
        "incremental_profit",
        "inventory_age_days",
        "lift",
        "margin_after_discount",
        "margin_shortfall_pct",
        "minimum_gross_margin_pct",
        "orders",
        "orders_with_both",
        "projected_gross_margin_pct",
        "projected_spend_next_window",
        "projected_weekly_revenue",
        "recipients",
        "relative_drop",
        "resolve_threshold",
        "sessions",
        "spend",
        "stockout_probability",
        "support",
        "top_abandon_reason_share",
        "total_orders",
        "unserved_forecast_demand",
    }
)

#: Evidence keys whose value is an identifier-like token (or ``None``).
_EVIDENCE_TOKEN_KEYS: frozenset[str] = frozenset(
    {
        "campaign_id",
        "dominant_abandon_reason",
        "projected_stockout_date",
        "sku",
        "sku_a",
        "sku_b",
        "top_abandon_reason",
    }
)

#: Evidence keys holding a ``{token: count}`` tally.
_EVIDENCE_TALLY_KEYS: frozenset[str] = frozenset({"abandon_reasons"})

#: Identifier-like token accepted inside projected evidence.
_EVIDENCE_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:+-]{0,63}$")


def _numeric_or_none(value: Any) -> Any | None:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return None


def _token_or_none(value: Any) -> str | None:
    if isinstance(value, str) and _EVIDENCE_TOKEN_RE.match(value):
        return value
    return None


#: One refused item of a projection: ``{"key": ..., "reason": ContextDropReason}``.
DroppedItem = dict[str, str]


def project_evidence_report(
    evidence: Mapping[str, Any],
) -> tuple[dict[str, Any], list[DroppedItem]]:
    """Project detector evidence and report WHY each refused item was refused.

    Signal evidence is derived from the public, unauthenticated commerce
    endpoints, and it is embedded verbatim in the JSON context block handed to
    the LLM stages. Passing it through unfiltered lets any caller write prompt
    text (PRD 26 security / PRD 31 prompt injection). Unknown keys are dropped
    (``unknown_key``), numeric keys must carry numbers (``non_numeric`` nulls the
    value), and every string is restricted to a short identifier-like token
    (``not_token`` nulls the value, or drops the tally entry) — free text can
    never reach a prompt through this path. The report is what the Console shows
    as "what came in vs what the model was shown" (PRD 7.10), so the reasons are
    decided here, once, and never re-derived downstream.
    """
    projected: dict[str, Any] = {}
    dropped: list[DroppedItem] = []
    for key, value in evidence.items():
        if key in _EVIDENCE_NUMERIC_KEYS:
            projected[key] = _numeric_or_none(value)
            if value is not None and projected[key] is None:
                dropped.append({"key": key, "reason": "non_numeric"})
        elif key in _EVIDENCE_TOKEN_KEYS:
            projected[key] = _token_or_none(value)
            if value is not None and projected[key] is None:
                dropped.append({"key": key, "reason": "not_token"})
        elif key in _EVIDENCE_TALLY_KEYS and isinstance(value, Mapping):
            tally: dict[str, Any] = {}
            for name, count in value.items():
                token = _token_or_none(name)
                number = _numeric_or_none(count)
                if token is None:
                    dropped.append({"key": f"{key}.{name}", "reason": "not_token"})
                elif number is None:
                    dropped.append({"key": f"{key}.{name}", "reason": "non_numeric"})
                else:
                    tally[token] = number
            projected[key] = tally
        elif key in _EVIDENCE_TALLY_KEYS:
            # A known key with a wrong-shaped value is neutralised, not hidden:
            # shown as null, like a numeric key carrying a non-number.
            projected[key] = None
            dropped.append({"key": key, "reason": "non_numeric"})
        else:
            dropped.append({"key": key, "reason": "unknown_key"})
    return projected, dropped


def project_evidence(evidence: Mapping[str, Any]) -> dict[str, Any]:
    """Project detector evidence onto the keys/value shapes agents may see.

    Thin wrapper over :func:`project_evidence_report` for callers that only need
    the projected evidence (the stage contexts).
    """
    return project_evidence_report(evidence)[0]


#: Placeholder emitted in place of an entity id that is not identifier-shaped.
_ENTITY_ID_PLACEHOLDER = "unrecognized_entity_id"


def project_entity_ids_report(
    entity_ids: Iterable[Any],
) -> tuple[list[str], list[DroppedItem]]:
    """Project entity ids onto the identifier shape agents may see, reporting
    every id the placeholder replaced (reason ``placeholder``).

    Entity ids name SKUs, products, bundles, campaigns and stores — and SKU
    strings originate on the same public, unauthenticated commerce endpoints as
    the evidence ``project_evidence`` filters (an order item's free-text sku is
    accepted verbatim by ``POST /v1/orders`` and reaches ``signal.entity_ids``
    whenever a detector names it, PRD 26 / PRD 31). Any id that is not an
    identifier-like token is replaced with a placeholder, so this projection
    guards only what enters a prompt; the raw ids on :class:`RunContext` keep
    serving locks, queries and tool parameters.
    """
    projected: list[str] = []
    dropped: list[DroppedItem] = []
    for item in entity_ids:
        token = _token_or_none(item)
        if token is None:
            dropped.append({"key": str(item), "reason": "placeholder"})
            projected.append(_ENTITY_ID_PLACEHOLDER)
        else:
            projected.append(token)
    return projected, dropped


def project_entity_ids(entity_ids: Iterable[Any]) -> list[str]:
    """Project entity ids onto the identifier shape agents may see (see
    :func:`project_entity_ids_report`)."""
    return project_entity_ids_report(entity_ids)[0]


#: Longest string persisted on the "received" side of a context projection —
#: detector evidence, never a prompt (PRD 24.8), but bounded all the same.
_PROJECTION_STRING_LIMIT = 200


def _truncate_strings(value: Any, limit: int) -> tuple[Any, bool]:
    """Cut every string inside ``value`` to ``limit`` chars; report whether any was."""
    if isinstance(value, str):
        return (value[:limit], True) if len(value) > limit else (value, False)
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        truncated = False
        for key, inner in value.items():
            cut_key, key_cut = _truncate_strings(str(key), limit)
            cut_value, value_cut = _truncate_strings(inner, limit)
            out[cut_key] = cut_value
            truncated = truncated or key_cut or value_cut
        return out, truncated
    if isinstance(value, list | tuple):
        items = [_truncate_strings(inner, limit) for inner in value]
        return [item for item, _ in items], any(cut for _, cut in items)
    return value, False


def context_projection_record(
    *, evidence: Mapping[str, Any], entity_ids: Iterable[Any]
) -> dict[str, Any]:
    """Build the persisted ``context_projection`` of a run (PRD 15.4 / 24.8).

    Both sides of the projection plus the drop reasons, exactly as the stage
    contexts compute them; every string on the received side (evidence values,
    entity ids, dropped keys) is cut to 200 characters and ``truncated`` says so.
    """
    ids = list(entity_ids)
    evidence_out, evidence_dropped = project_evidence_report(evidence)
    entity_ids_out, ids_dropped = project_entity_ids_report(ids)
    evidence_in, evidence_cut = _truncate_strings(dict(evidence), _PROJECTION_STRING_LIMIT)
    entity_ids_in, ids_cut = _truncate_strings([str(item) for item in ids], _PROJECTION_STRING_LIMIT)
    dropped, dropped_cut = _truncate_strings(
        evidence_dropped + ids_dropped, _PROJECTION_STRING_LIMIT
    )
    return {
        "evidence_in": evidence_in,
        "evidence_out": evidence_out,
        "entity_ids_in": entity_ids_in,
        "entity_ids_out": entity_ids_out,
        "dropped": dropped,
        "truncated": evidence_cut or ids_cut or dropped_cut,
    }


def _signal_context(ctx: RunContext) -> dict[str, Any] | None:
    if ctx.signal is None:
        return None
    signal = ctx.signal
    return {
        "signal_id": signal.signal_id,
        "type": signal.type,
        "severity": signal.severity.value,
        "entity_ids": project_entity_ids(signal.entity_ids),
        "evidence": project_evidence(signal.evidence),
        "goal_impact": dict(signal.goal_impact),
        "eligible_actions": list(signal.eligible_actions),
        "materiality_score": signal.materiality_score,
    }


def _snapshot_context(ctx: RunContext) -> dict[str, Any]:
    snapshot = ctx.snapshot
    return {
        "state_version": snapshot.state_version,
        "rolling_7d_net_revenue": snapshot.rolling_7d_net_revenue,
        "rolling_7d_gross_margin_pct": snapshot.rolling_7d_gross_margin_pct,
        "projected_weekly_revenue": snapshot.projected_weekly_revenue,
        "marketing_spend_total": snapshot.marketing_spend_total,
        "conversion_rate": snapshot.conversion.conversion_rate,
        "baseline_conversion_rate": snapshot.conversion.baseline_conversion_rate,
        "checkout_completion_rate": snapshot.checkout.completion_rate,
        "baseline_completion_rate": snapshot.checkout.baseline_completion_rate,
    }


def director_context(ctx: RunContext, trigger_type: str) -> dict[str, Any]:
    """PRD 15.4 context for the CommerceDirector stage."""
    return {
        "trigger_type": trigger_type,
        "goal": _goal_context(ctx),
        "signal": _signal_context(ctx),
        "snapshot": _snapshot_context(ctx),
        "open_incident_count": ctx.open_incident_count,
        "locked_entity_ids": project_entity_ids(sorted(ctx.locked_entity_ids)),
        "prior_outcomes": ctx.prior_outcomes,
    }


def planner_context(
    ctx: RunContext,
    trigger_type: str,
    diagnosis: dict[str, Any],
    *,
    preferred_tools: list[str] | None = None,
    excluded_tools: list[str] | None = None,
) -> dict[str, Any]:
    """PRD 15.4 context for the ActionPlanner stage."""
    goal = ctx.goal
    signal_block = _signal_context(ctx)
    eligible = (
        [tool for tool in (signal_block or {}).get("eligible_actions", [])
         if tool in set(goal.allowed_actions)]
        if signal_block
        else list(goal.allowed_actions)
    )
    preferred = list(preferred_tools or [])
    excluded = set(excluded_tools or [])
    eligible = [tool for tool in eligible if tool not in excluded]
    preferred_rank = {tool: index for index, tool in enumerate(preferred)}
    eligible.sort(key=lambda tool: (preferred_rank.get(tool, len(preferred)), tool))
    return {
        "trigger_type": trigger_type,
        "diagnosis": diagnosis,
        "signal": signal_block,
        "eligible_actions": eligible,
        "allowed_actions": list(goal.allowed_actions),
        "preferred_tools": preferred,
        "excluded_tools": sorted(excluded),
        "locked_entity_ids": project_entity_ids(sorted(ctx.locked_entity_ids)),
        "constraints": {
            "minimum_gross_margin_pct": goal.hard_constraints.minimum_gross_margin_pct,
            "remaining_budget": float(ctx.remaining_budget),
            "maximum_price_change_pct_per_action": (
                goal.risk_constraints.maximum_price_change_pct_per_action
            ),
            "maximum_discount_pct": goal.risk_constraints.maximum_discount_pct,
            "maximum_stockout_probability_after_action": (
                goal.risk_constraints.maximum_stockout_probability_after_action
            ),
        },
        "catalog": ctx.catalog,
        "segments": ctx.segments,
        "bundles": ctx.bundles,
        "campaigns": ctx.campaigns,
        # Current storefront state, so the planner can tell a real change from a
        # call that would leave the storefront exactly as it already is.
        "storefront": {
            "free_shipping_threshold": ctx.storefront.get("free_shipping_threshold"),
            "featured_ids": list(ctx.storefront.get("featured_ids") or []),
            "featured_product_id": ctx.storefront.get("featured_product_id"),
        },
        "rolled_back_steps": ctx.rolled_back_steps,
        # What the goal already tried, per entity, and how it verified (PRD
        # 15.4): the planner must not re-propose a call that verified HARMFUL
        # or was rolled back on the same entity in the same direction.
        "prior_outcomes": ctx.prior_outcomes,
        "conversion": {
            "rate": ctx.snapshot.conversion.conversion_rate,
            "baseline": ctx.snapshot.conversion.baseline_conversion_rate,
        },
        "checkout": {
            "rate": ctx.snapshot.checkout.completion_rate,
            "baseline": ctx.snapshot.checkout.baseline_completion_rate,
        },
        "include_no_action": True,
    }


def auditor_context(
    ctx: RunContext, plans: list[dict[str, Any]]
) -> dict[str, Any]:
    """RiskAuditor context: ONLY policy-passing plans (structural, PRD 15.2)."""
    return {
        "plans": plans,
        "locked_entity_ids": project_entity_ids(sorted(ctx.locked_entity_ids)),
        # The auditor flags a plan repeating a HARMFUL / rolled-back call on
        # the same entity (PRD 15.4); the runner's deterministic guard backs it.
        "prior_outcomes": ctx.prior_outcomes,
    }


#: Products with fewer than this many days of supply are named as a risk in the
#: morning brief (mirrors the dashboard's ``STOCKOUT_RISK_DAYS``).
BRIEF_STOCKOUT_RISK_DAYS: float = 7.0

#: How many rows of each kind the brief is shown. The brief is four paragraphs;
#: a longer list only invites the writer to pad it.
BRIEF_ROW_LIMIT: int = 5


def _brief_stockout_risks(ctx: RunContext) -> list[dict[str, Any]]:
    """Catalog rows projected to run out inside the week, worst first."""
    risks: list[dict[str, Any]] = []
    for entry in ctx.catalog:
        velocity = float(entry.get("velocity") or 0.0)
        if velocity <= 0.0:
            continue
        days = float(entry.get("available") or 0) / velocity
        if days >= BRIEF_STOCKOUT_RISK_DAYS:
            continue
        risks.append(
            {
                "sku": entry.get("sku"),
                "name": entry.get("name"),
                "available": entry.get("available"),
                "days_of_supply": round(days, 2),
            }
        )
    risks.sort(key=lambda row: (row["days_of_supply"], str(row["sku"])))
    return risks[:BRIEF_ROW_LIMIT]


def _brief_recent_decisions(ctx: RunContext) -> list[dict[str, Any]]:
    """The goal's most recent actions with how each verified (PRD 15.4 memory).

    The same ledger projection the planner reasons over, cut to what a merchant
    sentence needs — the brief must describe outcomes the Console can show, not
    a second, differently-derived version of them.
    """
    rows = [
        {
            "action_id": row.get("action_id"),
            "tool": row.get("tool"),
            "entity_ids": list(row.get("entity_ids") or []),
            "status": row.get("status"),
            "verification_outcome": row.get("verification_outcome"),
            "rolled_back": bool(row.get("rolled_back")),
            "at": row.get("at"),
        }
        for row in ctx.prior_outcomes
    ]
    return rows[-BRIEF_ROW_LIMIT:]


def _brief_snapshot_context(ctx: RunContext) -> dict[str, Any]:
    """The PRD 15.4 snapshot block minus the store's lifetime marketing spend.

    Every other stage reasons about the store; the brief speaks to the merchant
    about the goal, and ``marketing_spend_total`` is the one figure in the
    block that answers a different question than the one the brief asks
    ("$100 of your $300 is gone" beside a card reading "$60.00 used so far").
    The goal-scoped figures live in the context's ``budget`` block instead.
    """
    snapshot = dict(_snapshot_context(ctx))
    snapshot.pop("marketing_spend_total", None)
    return snapshot


def _brief_changes_made(ctx: RunContext) -> dict[str, Any]:
    """How many changes Margvia has made toward the goal, and which was last.

    Counted by :mod:`margvia_domain.latest_change`, the same helper behind the
    Console's "Since activation Margvia made N changes; latest: …" — one
    executed decision is one change on both surfaces, replans included.
    """
    latest = latest_change(ctx.executed_changes)
    return {
        "count": len([change for change in ctx.executed_changes if change.at]),
        "latest": latest.model_dump(exclude={"label"}) if latest is not None else None,
    }


def morning_brief_context(
    ctx: RunContext,
    *,
    business_date: str,
    day_index: int | None,
    gate_decision: str | None,
    gate: dict[str, Any] | None,
) -> dict[str, Any]:
    """Structured context for the MorningBriefWriter stage (design extension).

    Everything here is already deterministic somewhere else: the goal contract,
    the §9.3 gate facts the signal worker computed for this very review, the
    outcome memory, the open incidents and the catalog. The writer turns them
    into prose and may name only the ids that appear in this dict — see
    :func:`margvia_agents.agents.morning_brief.mentionable_ids`.
    """
    goal = ctx.goal
    facts = dict(gate or {})
    return {
        "business_date": business_date,
        "day_index": day_index,
        "goal": {
            "goal_id": goal.goal_id,
            "source_text": goal.source_text,
            "objective_metric": goal.objective.metric,
            "horizon_days_remaining": ctx.horizon_days_remaining,
            "maximum_marketing_spend": goal.hard_constraints.maximum_marketing_spend,
            "minimum_gross_margin_pct": goal.hard_constraints.minimum_gross_margin_pct,
        },
        # The gate's own numbers, not a re-derivation: the brief and the
        # "Last review" line must never disagree about the same day.
        "gate_decision": gate_decision,
        "pace": {
            "realized_revenue": facts.get("realized_revenue"),
            "target_pace": facts.get("target_pace"),
            "underperforming": facts.get("underperforming"),
            "elapsed_days": facts.get("elapsed_days"),
            "remaining_days": facts.get("remaining_days"),
            "remaining_budget": facts.get("remaining_budget", float(ctx.remaining_budget)),
        },
        # Goal-scoped, from the marketing ledger — the same three numbers the
        # Console's budget card and its "Where the budget went" panel show.
        # The store's lifetime aggregate is deliberately absent from the whole
        # context (see :func:`_brief_snapshot_context`): a model shown it will
        # quote it, and the merchant would read two budgets on one screen.
        "budget": {
            "maximum_marketing_spend": goal.hard_constraints.maximum_marketing_spend,
            "spent_since_activation": ctx.marketing_spend_since_activation,
            "remaining": float(ctx.remaining_budget),
        },
        "snapshot": _brief_snapshot_context(ctx),
        "changes_made": _brief_changes_made(ctx),
        "recent_decisions": _brief_recent_decisions(ctx),
        "open_incidents": ctx.open_incidents[:BRIEF_ROW_LIMIT],
        "opportunities": list(facts.get("opportunities") or [])[:BRIEF_ROW_LIMIT],
        "stockout_risks": _brief_stockout_risks(ctx),
    }
