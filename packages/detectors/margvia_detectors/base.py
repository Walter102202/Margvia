"""Detector foundation: context, config, protocol and outcome shapes (PRD sections 13-14).

Deterministic detectors evaluate a :class:`~margvia_domain.BusinessSnapshot` against
the PRD section 14 trigger tables. Every evaluation ALWAYS produces a persisted
:class:`~margvia_domain.DetectorRun` (PRD 13.3) and additionally a
:class:`~margvia_domain.BusinessSignal` (PRD 13.1) when the decision is
``TRIGGERED`` or ``UPDATED_EXISTING_INCIDENT``.

Context extensions (documented deviation)
-----------------------------------------
The locked ``DetectorContext`` contract carries the snapshot, goal, incidents and
cooldowns. Some PRD section 14 inputs are not part of the ``BusinessSnapshot``
domain model, so — per the build-plan instruction "extend DetectorConfig/context
inputs, NOT the domain model" — this package adds *defaulted* fields:

* ``DetectorContext.sku_prices`` / ``DetectorContext.sku_unit_costs`` — current
  per-SKU economics for impact estimation and bundle margin feasibility. When a
  SKU is missing, detectors fall back to blended averages derived from the
  snapshot (see :func:`unit_price` / :func:`unit_cost`).
* ``DetectorContext.affinity_pairs`` — precomputed order-basket co-occurrence
  counts for the bundle-opportunity detector (PRD 14.5); default empty, in which
  case the detector reports ``BELOW_THRESHOLD``.
* ``DetectorContext.off_sale_skus`` — the SKUs whose product is off sale
  (``products.active`` false). A product off sale sells nothing, whatever its
  velocity window still shows of the sales made before the pause, so
  :func:`adjusted_daily` reads it as zero demand and the stock detectors never
  name it: a pause the agent made (``update_product_status``) is not a stockout
  to re-detect, and the zero demand it causes is not overstock evidence. The
  same rule the simulator (``build_state``) and the verifier apply.
* ``DetectorConfig.average_order_value`` — demo AOV used to translate conversion
  and checkout completion drops into USD impact.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, ClassVar, Protocol, runtime_checkable

from margvia_domain import (
    BusinessSignal,
    BusinessSnapshot,
    DetectorRun,
    DomainModel,
    GoalContract,
    Incident,
    Severity,
    VerificationWindow,
)
from margvia_forecasting import forecast_daily_demand
from pydantic import Field

__all__ = [
    "AffinityPair",
    "BaseDetector",
    "BundleOpportunityConfig",
    "CampaignUnderperformingConfig",
    "CheckoutFrictionConfig",
    "ConversionDropConfig",
    "CooldownConfig",
    "Detection",
    "Detector",
    "DetectorConfig",
    "DetectorContext",
    "DetectorOutcome",
    "InventoryRiskConfig",
    "MarginFloorConfig",
    "MaterialityConfig",
    "OverstockConfig",
    "adjusted_daily",
    "blended_gross_margin",
    "remaining_horizon_days",
    "unit_cost",
    "unit_price",
]


# --- Configuration (all PRD section 13.2 / 13.4 / 14 defaults; demo values, not universal rules) --


class MaterialityConfig(DomainModel):
    """PRD 13.2 materiality gate parameters (demo configuration)."""

    min_impact_usd: float = 100.0
    projected_weekly_revenue_fraction: float = 0.02


class CooldownConfig(DomainModel):
    """PRD 13.4 defaults: six hours reactive, 24 hours for opportunity signals."""

    reactive_hours: float = 6.0
    opportunity_hours: float = 24.0


class InventoryRiskConfig(DomainModel):
    """PRD 14.1 trigger plus the 13.4 hysteresis pair (activate > 0.65, resolve < 0.40)."""

    activate_stockout_probability: float = 0.65
    resolve_stockout_probability: float = 0.40
    critical_stockout_probability: float = 0.90
    monte_carlo_draws: int = 500
    monte_carlo_seed: int = 20260819
    default_horizon_days: int = 7
    verification_window: VerificationWindow = Field(
        default_factory=lambda: VerificationWindow(window_type="hours", window_value=6)
    )


class ConversionDropConfig(DomainModel):
    """PRD 14.2 trigger: >= 100 sessions and conversion >= 25% below baseline."""

    min_sessions: int = 100
    activate_relative_drop: float = 0.25
    resolve_relative_drop: float = 0.10
    high_relative_drop: float = 0.40
    critical_relative_drop: float = 0.60
    verification_window: VerificationWindow = Field(
        default_factory=lambda: VerificationWindow(window_type="sessions", window_value=100)
    )


class MarginFloorConfig(DomainModel):
    """PRD 14.3 trigger: projected margin below minimum plus a one-point buffer."""

    activation_buffer_pct: float = 0.01
    resolve_buffer_pct: float = 0.02
    verification_window: VerificationWindow = Field(
        default_factory=lambda: VerificationWindow(window_type="hours", window_value=24)
    )


class CampaignUnderperformingConfig(DomainModel):
    """PRD 14.4 trigger: >= 4 simulated hours and (>= 100 recipients or >= $20 spend)
    and (negative incremental profit or conversion >= 30% below baseline)."""

    min_hours_active: float = 4.0
    min_recipients: int = 100
    min_spend_usd: float = 20.0
    activate_conversion_drop: float = 0.30
    critical_loss_usd: float = 100.0
    #: Hours of continued spend at the observed rate counted into estimated impact.
    projected_spend_hours: float = 24.0
    verification_window: VerificationWindow = Field(
        default_factory=lambda: VerificationWindow(window_type="hours", window_value=6)
    )


class BundleOpportunityConfig(DomainModel):
    """PRD 14.5 trigger: support >= 0.05, confidence >= 0.20, lift >= 1.5,
    sufficient inventory coverage and a margin-feasible discount."""

    min_support: float = 0.05
    min_confidence: float = 0.20
    min_lift: float = 1.5
    medium_lift: float = 3.0
    #: "Enough inventory for the horizon": both SKUs must cover this many days of supply.
    min_days_of_supply: float = 7.0
    #: Discount assumed when checking that the bundle preserves the minimum margin.
    feasible_discount_pct: float = 0.10
    verification_window: VerificationWindow = Field(
        default_factory=lambda: VerificationWindow(window_type="orders", window_value=50)
    )


class OverstockConfig(DomainModel):
    """PRD 14.6 trigger: > 45 days of supply and >= 30 days of inventory age."""

    activate_days_of_supply: float = 45.0
    resolve_days_of_supply: float = 30.0
    medium_days_of_supply: float = 90.0
    min_inventory_age_days: int = 30
    verification_window: VerificationWindow = Field(
        default_factory=lambda: VerificationWindow(window_type="days", window_value=7)
    )


class CheckoutFrictionConfig(DomainModel):
    """PRD 14.7 trigger: >= 50 checkout starts, completion >= 15 points below baseline,
    >= 40% of abandonments sharing one supported reason.

    ``verification_window`` uses ``sessions`` as the closest supported window type to
    "next 50 checkout starts" (PRD 14.7 verification).
    """

    min_checkout_starts: int = 50
    activate_completion_drop_points: float = 0.15
    resolve_completion_drop_points: float = 0.05
    high_completion_drop_points: float = 0.30
    min_common_reason_share: float = 0.40
    supported_reasons: list[str] = Field(
        default_factory=lambda: [
            "shipping_cost",
            "payment_failed",
            "price_concern",
            "delivery_time",
        ]
    )
    verification_window: VerificationWindow = Field(
        default_factory=lambda: VerificationWindow(window_type="sessions", window_value=50)
    )


class DetectorConfig(DomainModel):
    """All detector thresholds, hysteresis pairs and cooldown defaults (PRD 13-14).

    Loaded from the scenario seed (``stores/<id>.detector_config``); every default
    below matches the PRD section 14 trigger tables and section 13.2/13.4 defaults.
    ``resolve_*`` fields are the hysteresis resolution thresholds (PRD 13.4) consumed
    by the verification layer; activation always uses the ``activate_*`` values.
    """

    materiality: MaterialityConfig = Field(default_factory=MaterialityConfig)
    cooldown: CooldownConfig = Field(default_factory=CooldownConfig)
    inventory_risk: InventoryRiskConfig = Field(default_factory=InventoryRiskConfig)
    conversion_drop: ConversionDropConfig = Field(default_factory=ConversionDropConfig)
    margin_floor: MarginFloorConfig = Field(default_factory=MarginFloorConfig)
    campaign_underperforming: CampaignUnderperformingConfig = Field(
        default_factory=CampaignUnderperformingConfig
    )
    bundle_opportunity: BundleOpportunityConfig = Field(default_factory=BundleOpportunityConfig)
    overstock: OverstockConfig = Field(default_factory=OverstockConfig)
    checkout_friction: CheckoutFrictionConfig = Field(default_factory=CheckoutFrictionConfig)
    #: Demo AOV used to price conversion/checkout drops when order values are unknown.
    average_order_value: float = 40.0
    #: Last-resort unit price when neither context prices nor snapshot revenue help.
    fallback_unit_price: float = 25.0
    #: Blended margin fallback when the snapshot has no rolling margin yet.
    fallback_gross_margin_pct: float = 0.30


# --- Context ---------------------------------------------------------------------------------


@dataclass
class AffinityPair:
    """Order-basket co-occurrence counts for one directed product pair (PRD 11, 14.5)."""

    sku_a: str
    sku_b: str
    orders_with_a: int
    orders_with_b: int
    orders_with_both: int
    total_orders: int


@dataclass
class DetectorContext:
    """Deterministic evaluation input built by the signal worker (locked contract).

    The trailing defaulted fields are documented extensions (see module docstring);
    constructing the context with only the locked fields remains valid.
    """

    store_id: str
    goal: GoalContract | None
    state_version: int
    snapshot: BusinessSnapshot
    open_incidents: list[Incident]
    cooldowns: dict[str, datetime]  # deduplication_key -> cooldown_until
    input_event_ids: list[str]
    root_trigger_id: str
    correlation_id: str
    now: datetime
    config: DetectorConfig
    # --- extensions (defaulted; documented deviation) ---
    sku_prices: dict[str, float] = field(default_factory=dict)
    sku_unit_costs: dict[str, float] = field(default_factory=dict)
    affinity_pairs: list[AffinityPair] = field(default_factory=list)
    off_sale_skus: frozenset[str] = field(default_factory=frozenset)


# --- Outcomes ---------------------------------------------------------------------------------


@dataclass
class DetectorOutcome:
    """Result of one detector evaluation: a DetectorRun always, a signal only on emission."""

    detector_run: DetectorRun
    signal: BusinessSignal | None  # only when decision is TRIGGERED / UPDATED_EXISTING_INCIDENT


@dataclass
class Detection:
    """Intermediate detector verdict before the materiality/cooldown gate (internal shape).

    ``triggered`` reports only whether the PRD section 14 trigger condition holds;
    the gate in :mod:`margvia_detectors.materiality` decides the final
    ``DetectorDecision`` and reason code. ``not_applicable_reason`` short-circuits
    the gate to ``SUPPRESSED`` with that reason (e.g. ``GOAL_NOT_AFFECTED`` when the
    margin detector has no goal to derive a floor from).
    """

    triggered: bool
    observed_value: float | None
    threshold_value: float | None
    entity_id: str
    entity_ids: list[str]
    severity: Severity
    estimated_impact: float | None
    evidence: dict[str, Any]
    eligible_actions: list[str]
    verification_window: VerificationWindow
    goal_impact: dict[str, Any] = field(default_factory=dict)
    not_applicable_reason: str | None = None


@runtime_checkable
class Detector(Protocol):
    """Locked detector protocol: named, typed, deterministic evaluation."""

    name: ClassVar[str]
    signal_type: ClassVar[str]

    def evaluate(self, ctx: DetectorContext) -> DetectorOutcome: ...


class BaseDetector:
    """Shared evaluate() skeleton: detect the trigger, then apply the section 13.2 gate."""

    name: ClassVar[str]
    signal_type: ClassVar[str]

    def evaluate(self, ctx: DetectorContext) -> DetectorOutcome:
        # Deferred import: materiality builds DetectorRun/BusinessSignal from base types.
        from margvia_detectors.materiality import resolve_outcome

        return resolve_outcome(self, ctx, self._detect(ctx))

    def _detect(self, ctx: DetectorContext) -> Detection:
        raise NotImplementedError


# --- Shared deterministic helpers -------------------------------------------------------------


def _as_utc(moment: datetime) -> datetime:
    """Coerce a naive datetime to UTC so horizon arithmetic never mixes aware/naive."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def remaining_horizon_days(ctx: DetectorContext, default_days: int) -> int:
    """Whole days left until the goal horizon ends (minimum 1; ``default_days`` if no goal)."""
    if ctx.goal is None:
        return default_days
    seconds = (_as_utc(ctx.goal.horizon.end_at) - _as_utc(ctx.now)).total_seconds()
    return max(1, math.ceil(seconds / 86_400))


def adjusted_daily(ctx: DetectorContext, sku: str) -> float:
    """Adjusted daily forecast for one SKU, deriving the PRD 11 base blend when unset.

    Zero for a product off sale: nobody can buy it, so the sales its velocity
    window still shows are the past, not a forecast (module docstring).
    """
    if sku in ctx.off_sale_skus:
        return 0.0
    velocity = ctx.snapshot.sku_velocity.get(sku)
    if velocity is None:
        return 0.0
    if velocity.adjusted_daily_forecast is not None:
        return velocity.adjusted_daily_forecast
    return forecast_daily_demand(velocity.recent_daily_velocity, velocity.same_weekday_baseline)


def blended_gross_margin(ctx: DetectorContext) -> float:
    """Store-level blended margin: snapshot rolling margin, else the configured fallback."""
    margin = ctx.snapshot.rolling_7d_gross_margin_pct
    return margin if margin is not None else ctx.config.fallback_gross_margin_pct


def unit_price(ctx: DetectorContext, sku: str) -> float:
    """Unit price for impact estimation: context price, else blended average, else fallback.

    The blended average derives purely from the snapshot:
    ``projected_weekly_revenue / (7 x total recent daily velocity)``.
    """
    price = ctx.sku_prices.get(sku)
    if price is not None and price > 0:
        return price
    total_velocity = sum(
        velocity.recent_daily_velocity for velocity in ctx.snapshot.sku_velocity.values()
    )
    if total_velocity > 0 and ctx.snapshot.projected_weekly_revenue > 0:
        return ctx.snapshot.projected_weekly_revenue / (7.0 * total_velocity)
    return ctx.config.fallback_unit_price


def unit_cost(ctx: DetectorContext, sku: str) -> float:
    """Unit cost: context cost, else price scaled by the blended gross margin."""
    cost = ctx.sku_unit_costs.get(sku)
    if cost is not None and cost >= 0:
        return cost
    return unit_price(ctx, sku) * (1.0 - blended_gross_margin(ctx))
