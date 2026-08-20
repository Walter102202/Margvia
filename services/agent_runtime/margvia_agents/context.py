"""LoadContext: deterministic construction of the PRD 15.4 structured context.

Agents receive structured summaries, never the raw event history: the active
GoalContract, the current business snapshot, the signal evidence, active
incidents and locked entities, eligible actions, remaining budget and horizon,
and prior action outcomes. Everything is read from the document store; nothing
here calls a model.
"""

from __future__ import annotations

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
)
from margvia_platform.ports import Platform
from margvia_sim import SimulationConfig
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
    bundles: list[dict[str, Any]] = field(default_factory=list)
    campaigns: list[dict[str, Any]] = field(default_factory=list)
    storefront: dict[str, Any] = field(default_factory=dict)
    prior_actions: list[dict[str, Any]] = field(default_factory=list)
    open_incident_count: int = 0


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
    raw_config = store_doc.get("simulation_config") or {}
    try:
        sim_config = SimulationConfig.model_validate(raw_config)
    except ValidationError:
        sim_config = SimulationConfig()

    product_docs = await store.query(PRODUCTS, [("store_id", "==", store_id)])
    catalog: list[dict[str, Any]] = []
    economics = dict(sim_config.sku_economics)
    id_to_sku = dict(sim_config.product_id_to_sku)
    for doc in sorted(product_docs, key=lambda item: str(item.get("product_id"))):
        sku = str(doc.get("sku"))
        inventory_doc = await store.get(INVENTORY, sku)
        available = 0
        if inventory_doc is not None:
            available = int(inventory_doc.get("on_hand", 0)) - int(
                inventory_doc.get("reserved", 0)
            )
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
        if sku not in economics and doc.get("price"):
            from margvia_sim import SkuEconomics

            economics[sku] = SkuEconomics(
                unit_price=float(doc["price"]),
                unit_cost=float(doc.get("unit_cost", 0.0)),
                discount_pct=float(doc.get("discount_pct", 0.0) or 0.0),
                elasticity=doc.get("elasticity"),
            )
        if doc.get("product_id"):
            id_to_sku.setdefault(str(doc["product_id"]), sku)
    sim_config = sim_config.model_copy(
        update={"sku_economics": economics, "product_id_to_sku": id_to_sku}
    )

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

    # Remaining marketing budget: hard cap minus observed spend (snapshot aggregate).
    remaining = Decimal(str(goal.hard_constraints.maximum_marketing_spend)) - Decimal(
        str(snapshot.marketing_spend_total)
    )
    remaining_budget = max(Decimal(0), remaining)

    # Prior action outcomes for the same goal (compact, PRD 15.4).
    action_docs = await store.query(ACTIONS, [("goal_id", "==", goal.goal_id)], limit=25)
    prior_actions = [
        {
            "action_id": doc.get("action_id"),
            "tool": doc.get("tool"),
            "status": doc.get("status"),
            "incident_id": doc.get("incident_id"),
        }
        for doc in action_docs
    ]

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
        bundles=bundles,
        campaigns=campaigns,
        storefront=storefront,
        prior_actions=prior_actions,
        open_incident_count=len(open_incidents),
    )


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


def _signal_context(ctx: RunContext) -> dict[str, Any] | None:
    if ctx.signal is None:
        return None
    signal = ctx.signal
    return {
        "signal_id": signal.signal_id,
        "type": signal.type,
        "severity": signal.severity.value,
        "entity_ids": list(signal.entity_ids),
        "evidence": dict(signal.evidence),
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
        "locked_entity_ids": sorted(ctx.locked_entity_ids),
        "prior_actions": ctx.prior_actions,
    }


def planner_context(
    ctx: RunContext, trigger_type: str, diagnosis: dict[str, Any]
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
    return {
        "trigger_type": trigger_type,
        "diagnosis": diagnosis,
        "signal": signal_block,
        "eligible_actions": eligible,
        "allowed_actions": list(goal.allowed_actions),
        "locked_entity_ids": sorted(ctx.locked_entity_ids),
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
        "bundles": ctx.bundles,
        "campaigns": ctx.campaigns,
        "storefront": {
            "free_shipping_threshold": ctx.storefront.get("free_shipping_threshold")
        },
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
        "locked_entity_ids": sorted(ctx.locked_entity_ids),
    }
