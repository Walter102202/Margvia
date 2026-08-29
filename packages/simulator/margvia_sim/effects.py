"""Per-tool deterministic effect models for plan simulation (PRD sections 16.1-16.2).

The simulator answers "what would this plan do to the business over the goal
horizon?" with pure, seed-deterministic code. Each registered gateway tool
has an effect model here; effects compose **sequentially** over a mutable
:class:`SimState` built from a deep-copied :class:`~margvia_domain.summaries.BusinessSnapshot`.

Modeled economy (all rates are per-day, totals are per-horizon):

- **SKU channel** — standalone demand x effective price (``unit_price x (1 - discount_pct)``)
  and unit cost, per SKU with known economics.
- **Bundle channel** — active bundles sell ``units_per_day`` at ``bundle_price``;
  each bundle unit consumes one unit of every component SKU (inventory-relevant).
  A configurable share of bundle units cannibalizes standalone component sales.
- **Campaign channel** — signed revenue/COGS adjustments from campaign creation
  (offer discounts, unresolved targets) and pauses; marketing spend is tracked
  separately because gross margin never subtracts it (PRD section 11).
- **Checkout channel** — checkout-completion-rate changes scale baseline daily
  orders proportionally; lowering the free-shipping threshold additionally incurs
  a shipping subsidy cost (treated as fulfillment COGS for margin purposes).

Every coefficient (elasticities, uplifts, attach rates, campaign reach/conversion,
confidence table, pessimism factor) lives in :class:`SimulationConfig`, which the
scenario seed will load later (build plan Task 4.1); the defaults here are
sensible demo values.

Unknown entities (SKU without economics, unknown bundle/campaign id, invalid
parameters) never raise: the step contributes no effect and a human-readable
note is appended to ``SimState.notes`` so the simulation stays explainable.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from margvia_domain.plan import PlanStep
from margvia_domain.summaries import BusinessSnapshot
from margvia_forecasting import (
    adjusted_forecast,
    available_inventory,
    forecast_daily_demand,
    price_effect_factor,
)
from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "TOOL_FAMILIES",
    "BundleEconomics",
    "BundleState",
    "SimState",
    "SimulationConfig",
    "SkuEconomics",
    "SkuState",
    "StateTotals",
    "apply_step",
    "build_state",
    "plan_confidence",
    "state_totals",
]

# --- Tool families (confidence table keys) --------------------------------------------------------

#: Maps every gateway tool to its confidence family (PRD build plan Task 2.3:
#: "confidence = table per tool family from config").
TOOL_FAMILIES: Final[dict[str, str]] = {
    "update_product_price": "pricing",
    "update_product_discount": "pricing",
    "create_bundle": "bundling",
    "pause_bundle": "bundling",
    "replace_bundle_product": "bundling",
    "reorder_storefront": "merchandising",
    "set_featured_product": "merchandising",
    "create_campaign": "marketing",
    "pause_campaign": "marketing",
    "update_free_shipping_threshold": "checkout",
    "update_checkout_message": "checkout",
    "request_restock": "inventory",
    # Taking a product off sale is a merchandising decision, not a supply one:
    # the demand it removes is certain, but where that demand goes is the same
    # open question every placement change carries.
    "update_product_status": "merchandising",
    "rollback_action": "rollback",
}


def _default_confidence_table() -> dict[str, float]:
    return {
        "pricing": 0.75,
        "bundling": 0.70,
        "merchandising": 0.65,
        "marketing": 0.60,
        "checkout": 0.70,
        # A confirmed replenishment is a supply commitment, not a demand bet.
        "inventory": 0.80,
        "rollback": 0.50,
        "no_action": 0.95,
    }


# --- Configuration (loaded from the scenario seed later; demo defaults here) ---------------------


class _SimModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SkuEconomics(_SimModel):
    """Per-SKU economics the simulator needs but the snapshot does not carry.

    The agent runtime builds this from the ``products`` collection (price, cost,
    discount, elasticity) right before simulation; the scenario seed ships the
    initial values (``simulation_config.json``, build plan Task 4.1).
    """

    unit_price: float = Field(gt=0)
    unit_cost: float = Field(ge=0)
    discount_pct: float = Field(default=0.0, ge=0, lt=1)
    elasticity: float | None = Field(
        default=None,
        lt=0,
        description="Price elasticity of demand; falls back to SimulationConfig.default_elasticity.",
    )
    active: bool = Field(
        default=True,
        description=(
            "Whether the product is on sale (``products.active``). A product off "
            "sale sells nothing: build_state parks its velocity-derived demand as "
            "paused demand instead of forecasting it."
        ),
    )


class BundleEconomics(_SimModel):
    """Currently existing bundle, so pause/replace effects can be simulated."""

    product_skus: list[str] = Field(min_length=2)
    bundle_price: float = Field(gt=0)
    attach_rate_per_day: float | None = Field(
        default=None,
        ge=0,
        description="Bundle units sold per day; falls back to bundle_attach_rate_per_day.",
    )
    active: bool = True


class SimulationConfig(_SimModel):
    """All simulator coefficients (elasticities, uplifts, confidence table).

    Loaded from the scenario seed later; every default is a documented demo
    value, not a universal business truth.
    """

    # Entity economics (state the BusinessSnapshot does not carry).
    sku_economics: dict[str, SkuEconomics] = Field(default_factory=dict)
    bundles: dict[str, BundleEconomics] = Field(default_factory=dict)
    product_id_to_sku: dict[str, str] = Field(
        default_factory=dict,
        description="product_id -> sku map; identity is assumed for unmapped ids.",
    )
    current_free_shipping_threshold: float | None = Field(default=75.0, ge=0)

    # Pricing / promotion effects.
    default_elasticity: float = Field(default=-1.5, lt=0)
    promo_visibility_uplift: float = Field(
        default=1.10,
        ge=1.0,
        description="Extra demand multiplier when a discount deepens (promo badge visibility).",
    )

    # Bundle effects.
    bundle_attach_rate_per_day: float = Field(default=1.5, ge=0)
    bundle_cannibalization_pct: float = Field(
        default=0.30,
        ge=0,
        le=1,
        description="Share of bundle units that replace standalone component purchases.",
    )

    # Placement effects.
    placement_featured_factor: float = Field(default=1.15, gt=0)
    hero_featured_factor: float = Field(default=1.25, gt=0)
    placement_demand_reallocation: bool = Field(
        default=False,
        description=(
            "When true, SKU placement REALLOCATES attention instead of minting "
            "demand: a newly featured SKU's uplift is drawn pro-rata from every "
            "other SKU's standalone demand, and a SKU losing its placement "
            "releases its uplift back the same way, so total standalone demand "
            "is conserved. This is what lets a PRD 14.1 exposure-reduction plan "
            "actually lower the at-risk SKU's stockout probability. Bundle "
            "placement keeps the multiplicative model in both modes (bundles "
            "have no standalone demand to shift). False keeps the legacy model "
            "(featuring mints demand; de-featuring changes nothing)."
        ),
    )
    current_featured_product_id: str | None = Field(
        default=None,
        description=(
            "Product (sku or product_id) currently holding the hero slot — "
            "storefront state the BusinessSnapshot does not carry. Its observed "
            "demand is assumed to already include hero_featured_factor. Only "
            "meaningful when placement_demand_reallocation is true."
        ),
    )
    current_featured_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Products (skus or product_ids) currently in the storefront featured "
            "list; observed demand is assumed to already include "
            "placement_featured_factor. Only meaningful when "
            "placement_demand_reallocation is true."
        ),
    )
    placement_reallocation_share: float = Field(
        default=1.0,
        ge=0,
        le=1,
        description=(
            "Share of a placement uplift that is attention SHIFTED from the "
            "other SKUs - drawn from them on promotion, returned to them on "
            "demotion. The remaining 1 - share is net-new visibility demand: "
            "browsers a prominent placement converts who would otherwise have "
            "bounced; it appears on promotion and evaporates on demotion. 1.0 "
            "is pure conservation. Only read when placement_demand_reallocation "
            "is true."
        ),
    )
    placement_conversion_recovery_share: float = Field(
        default=0.0,
        ge=0,
        le=1,
        description=(
            "Share of the store's CURRENT conversion shortfall (relative gap "
            "vs the baseline conversion rate, expressed in baseline orders/day) "
            "that one real merchandising rotation recovers: shoppers the stale "
            "featured block was failing to convert. Consumed on first rotation "
            "- a second rotation cannot recover the same gap again. 0 disables "
            "the channel. Only read when placement_demand_reallocation is true."
        ),
    )
    inventory_capped_revenue: bool = Field(
        default=False,
        description=(
            "When true, a SKU's standalone channel can sell at most its "
            "available units over the horizon: demand beyond inventory earns "
            "no revenue and incurs no COGS. This prices lost sales into the "
            "score - an exposure-reduction plan that diverts demand an at-risk "
            "SKU could never have served stops being modeled as pure revenue "
            "loss. Bundle units are not capped (documented simplification). "
            "False keeps uncapped revenue."
        ),
    )

    # Campaign effects (reach x conversion x AOV).
    campaign_reach_per_day: float = Field(default=200.0, ge=0)
    campaign_conversion_rate: float = Field(default=0.02, ge=0, le=1)
    campaign_average_order_value: float = Field(
        default=45.0, gt=0, description="AOV fallback when the campaign target cannot be resolved."
    )
    campaign_pause_incremental_attribution: bool = Field(
        default=False,
        description=(
            "When true, pausing a campaign forgoes only its INCREMENTAL revenue "
            "share, clamp(1 - baseline_conversion_rate / campaign_conversion_rate, "
            "0, 1): recipients of a campaign converting at or below the store "
            "baseline are modeled as reverting to organic behavior, so pausing "
            "such a campaign forgoes no revenue (it is never revenue-POSITIVE; "
            "its saved spend is carried by expected_marketing_spend). False keeps "
            "the naive model (the full attributable revenue is lost)."
        ),
    )

    # Checkout / shipping effects.
    average_order_value: float = Field(default=45.0, gt=0)
    default_checkout_completion_rate: float = Field(default=0.60, gt=0, lt=1)
    default_blended_margin_pct: float = Field(default=0.40, ge=0, lt=1)
    shipping_completion_uplift_per_10_usd: float = Field(
        default=0.02,
        ge=0,
        description="Absolute completion-rate points gained per $10 of threshold reduction.",
    )
    newly_free_order_share_per_usd: float = Field(
        default=0.01,
        ge=0,
        description="Share of orders newly qualifying for free shipping per $1 of reduction.",
    )
    shipping_cost_per_order: float = Field(default=6.0, ge=0)
    checkout_message_completion_uplift: float = Field(
        default=0.01,
        ge=0,
        description="Absolute completion-rate points gained by a better checkout message.",
    )

    # Risk model.
    pessimism_factor: float = Field(
        default=0.25,
        ge=0,
        le=1,
        description="Share of a positive profit effect assumed in the pessimistic branch.",
    )
    confidence_by_family: dict[str, float] = Field(default_factory=_default_confidence_table)
    default_confidence: float = Field(default=0.50, ge=0, le=1)
    mc_draws: int = Field(default=500, gt=0)


# --- Simulation state -----------------------------------------------------------------------------


@dataclass
class SkuState:
    """Mutable per-SKU simulation state. ``unit_price is None`` means no economics known."""

    sku: str
    demand_per_day: float = 0.0
    unit_price: float | None = None
    unit_cost: float = 0.0
    discount_pct: float = 0.0
    elasticity: float = -1.5
    available: int | None = None
    safety_stock: int = 0
    #: Confirmed replenishment as (day_offset, units) pairs relative to the
    #: horizon start: snapshot inbound lots plus any request_restock step.
    #: Credited on arrival day by the Monte-Carlo stockout probability.
    inbound_arrivals: list[tuple[int, int]] = field(default_factory=list)
    #: Whether the SKU is on sale at this point of the simulation: the
    #: product's ``active`` flag in the baseline, then whatever the last
    #: ``update_product_status`` step set. Kept alongside ``demand_per_day``
    #: because zero demand alone cannot tell "off sale" from "nobody buys it".
    active: bool = True
    #: Standalone demand held back while the SKU is off sale — parked either
    #: by :func:`build_state` for a product already paused before the plan,
    #: or by an ``update_product_status`` step in the plan — so a step that
    #: puts it back on sale releases what the listing was holding. ``None``
    #: means the SKU is on sale.
    paused_demand_per_day: float | None = None

    def units_arriving_within(self, horizon_days: int) -> int:
        """Total inbound units whose arrival day falls inside the horizon."""
        return sum(
            units for day, units in self.inbound_arrivals if day < horizon_days and units > 0
        )

    def sellable_units_within(self, horizon_days: int, *, reserve: int = 0) -> float:
        """Units the SKU can actually SELL over the horizon, day by day.

        How much arrives is not how much sells: a lot landing on day 6 of a
        7-day horizon can only serve day 6's demand. Adding arrivals into one
        horizon-wide ceiling priced a day-6 delivery exactly like a day-0 one,
        which overstated the revenue the ranking scores AND left the planner no
        reason to prefer a short lead time over a long one.

        ``reserve`` is stock held back from selling (safety stock).
        """
        stock = float(max(0, (self.available or 0) - reserve))
        arrivals: dict[int, int] = {}
        for day, units in self.inbound_arrivals:
            if units > 0 and day < horizon_days:
                # A lot whose ETA already passed is available from day zero.
                arrivals[max(0, day)] = arrivals.get(max(0, day), 0) + units
        sold = 0.0
        for day in range(horizon_days):
            stock += arrivals.get(day, 0)
            take = min(self.demand_per_day, stock)
            sold += take
            stock -= take
        return sold

    @property
    def effective_price(self) -> float | None:
        if self.unit_price is None:
            return None
        return self.unit_price * (1.0 - self.discount_pct)


@dataclass
class BundleState:
    """Mutable per-bundle simulation state; inactive bundles sell (and consume) nothing."""

    bundle_id: str
    product_skus: list[str]
    bundle_price: float
    units_per_day: float
    active: bool = True


@dataclass
class SimState:
    """Full mutable simulation state; steps compose sequentially over one instance."""

    horizon_days: int
    skus: dict[str, SkuState] = field(default_factory=dict)
    bundles: dict[str, BundleState] = field(default_factory=dict)
    #: campaign_id -> (spend_per_day, attributable_revenue_per_day) for pause effects.
    campaign_rates: dict[str, tuple[float, float]] = field(default_factory=dict)
    #: campaign_id -> (conversion_rate, baseline_conversion_rate) for incremental
    #: attribution (see SimulationConfig.campaign_pause_incremental_attribution).
    campaign_conversion: dict[str, tuple[float | None, float | None]] = field(
        default_factory=dict
    )
    paused_campaign_ids: set[str] = field(default_factory=set)
    baseline_daily_orders: float = 0.0
    original_completion_rate: float = 0.60
    checkout_completion_rate: float = 0.60
    blended_margin_pct: float = 0.40
    free_shipping_threshold: float | None = None
    extra_checkout_orders_per_day: float = 0.0
    campaign_revenue_per_day: float = 0.0
    campaign_cogs_per_day: float = 0.0
    marketing_spend_delta: float = 0.0
    shipping_subsidy_total: float = 0.0
    created_bundle_count: int = 0
    #: Current placement holders (maintained only under
    #: ``config.placement_demand_reallocation``): the hero-slot SKU and the
    #: storefront featured list, so a plan that removes a placement releases
    #: the demand that placement was holding.
    hero_sku: str | None = None
    featured_skus: set[str] = field(default_factory=set)
    #: Store-level conversion shortfall vs baseline, in baseline orders/day;
    #: a real placement rotation can recover part of it (and consumes it).
    conversion_gap_orders_per_day: float = 0.0
    conversion_recovery_orders_per_day: float = 0.0
    notes: list[str] = field(default_factory=list)

    def inventory_demand_per_day(self, sku: str) -> float:
        """Standalone demand plus one component unit per active-bundle unit (never negative)."""
        state = self.skus[sku]
        bundle_draw = sum(
            bundle.units_per_day
            for bundle in self.bundles.values()
            if bundle.active and sku in bundle.product_skus
        )
        return max(0.0, state.demand_per_day + bundle_draw)


def build_state(
    snapshot: BusinessSnapshot, horizon_days: int, config: SimulationConfig
) -> SimState:
    """Deterministically derive the baseline :class:`SimState` from a snapshot + config.

    - SKU set = union of snapshot velocity/stock keys and config economics keys.
    - Baseline demand = ``adjusted_daily_forecast`` when the worker set it, else the
      PRD section 11 blend ``forecast_daily_demand(recent, same_weekday)``.
    - A product off sale (``SkuEconomics.active`` False) sells nothing: its
      baseline demand is 0 and the velocity-derived figure is held as
      ``paused_demand_per_day``. That figure is what the SKU sold BEFORE the
      pause — the velocity window keeps up to seven days of it — so a plan
      that puts the product back on sale releases it, and as the window
      empties the evidence fades on its own. Honest both ways: there is no
      demand for a product nobody can buy, and no evidence of demand for one
      nobody could buy for a week. Without this rule every run after an
      executed pause priced the residual velocity as a live stockout risk,
      and the pause that removed the risk could never verify.
    - Baseline daily orders = ``projected_weekly_revenue / 7 / average_order_value``.
    - Existing bundles come from config (the snapshot does not carry them); the
      snapshot's velocities are assumed to already reflect their cannibalization.
    """
    state = SimState(
        horizon_days=horizon_days,
        baseline_daily_orders=max(
            0.0, snapshot.projected_weekly_revenue / 7.0 / config.average_order_value
        ),
        blended_margin_pct=(
            snapshot.rolling_7d_gross_margin_pct
            if snapshot.rolling_7d_gross_margin_pct is not None
            else config.default_blended_margin_pct
        ),
        free_shipping_threshold=config.current_free_shipping_threshold,
    )
    completion = (
        snapshot.checkout.completion_rate
        if snapshot.checkout.completion_rate
        else config.default_checkout_completion_rate
    )
    state.original_completion_rate = completion
    state.checkout_completion_rate = completion

    sku_keys = set(snapshot.sku_velocity) | set(snapshot.stock) | set(config.sku_economics)
    for sku in sorted(sku_keys):
        sku_state = SkuState(sku=sku)
        velocity = snapshot.sku_velocity.get(sku)
        if velocity is not None:
            if velocity.adjusted_daily_forecast is not None:
                sku_state.demand_per_day = velocity.adjusted_daily_forecast
            else:
                sku_state.demand_per_day = forecast_daily_demand(
                    velocity.recent_daily_velocity, velocity.same_weekday_baseline
                )
        economics = config.sku_economics.get(sku)
        if economics is not None:
            sku_state.unit_price = economics.unit_price
            sku_state.unit_cost = economics.unit_cost
            sku_state.discount_pct = economics.discount_pct
            sku_state.elasticity = (
                economics.elasticity
                if economics.elasticity is not None
                else config.default_elasticity
            )
            if not economics.active:
                sku_state.active = False
                sku_state.paused_demand_per_day = sku_state.demand_per_day
                sku_state.demand_per_day = 0.0
        else:
            sku_state.elasticity = config.default_elasticity
        stock = snapshot.stock.get(sku)
        if stock is not None:
            sku_state.available = (
                stock.available
                if stock.available > 0
                else available_inventory(stock.on_hand, stock.reserved)
            )
            sku_state.safety_stock = stock.safety_stock
            # Confirmed inbound lots become day-offset arrivals relative to the
            # snapshot instant (past-dated lots are credited immediately),
            # mirroring projected_stockout_date's crediting rule.
            for lot in stock.inbound:
                if lot.quantity > 0:
                    offset = max(0, (lot.eta - snapshot.as_of.date()).days)
                    sku_state.inbound_arrivals.append((offset, lot.quantity))
        state.skus[sku] = sku_state

    for bundle_id, economics in sorted(config.bundles.items()):
        attach = (
            economics.attach_rate_per_day
            if economics.attach_rate_per_day is not None
            else config.bundle_attach_rate_per_day
        )
        state.bundles[bundle_id] = BundleState(
            bundle_id=bundle_id,
            product_skus=list(economics.product_skus),
            bundle_price=economics.bundle_price,
            units_per_day=attach,
            active=economics.active,
        )

    if config.placement_demand_reallocation:
        # Observed velocities already include the uplift of the CURRENT layout,
        # so the baseline only records who holds each placement; effects release
        # or move that demand when a step changes the layout.
        hero = config.current_featured_product_id
        if isinstance(hero, str):
            resolved = config.product_id_to_sku.get(hero, hero)
            if resolved in state.skus:
                state.hero_sku = resolved
        for identifier in config.current_featured_ids:
            if isinstance(identifier, str):
                resolved = config.product_id_to_sku.get(identifier, identifier)
                if resolved in state.skus:
                    state.featured_skus.add(resolved)
        rate = snapshot.conversion.conversion_rate
        baseline_rate = snapshot.conversion.baseline_conversion_rate
        if rate is not None and baseline_rate:
            shortfall = max(0.0, (baseline_rate - rate) / baseline_rate)
            state.conversion_gap_orders_per_day = shortfall * state.baseline_daily_orders

    for campaign_id, campaign in snapshot.campaigns.items():
        days_active = campaign.hours_active / 24.0 if campaign.hours_active > 0 else 1.0
        state.campaign_rates[campaign_id] = (
            campaign.spend / days_active,
            campaign.attributable_revenue / days_active,
        )
        state.campaign_conversion[campaign_id] = (
            campaign.conversion_rate,
            campaign.baseline_conversion_rate,
        )
    return state


# --- Horizon totals -------------------------------------------------------------------------------


@dataclass(frozen=True)
class StateTotals:
    """Modeled-economy totals over the horizon; ``total_cogs`` includes the shipping subsidy."""

    revenue: float
    variable_cogs: float
    shipping_subsidy: float
    marketing_spend: float

    @property
    def total_cogs(self) -> float:
        return self.variable_cogs + self.shipping_subsidy


def state_totals(state: SimState, config: SimulationConfig) -> StateTotals:
    """Sum every channel over the horizon. Marketing spend stays out of COGS (PRD section 11)."""
    horizon = float(state.horizon_days)
    revenue = 0.0
    variable_cogs = 0.0
    for sku_state in state.skus.values():
        effective = sku_state.effective_price
        if effective is None:
            continue
        units = sku_state.demand_per_day * horizon
        if config.inventory_capped_revenue and sku_state.available is not None:
            units = min(units, sku_state.sellable_units_within(state.horizon_days))
        revenue += units * effective
        variable_cogs += units * sku_state.unit_cost
    for bundle in state.bundles.values():
        if not bundle.active:
            continue
        revenue += bundle.units_per_day * bundle.bundle_price * horizon
        variable_cogs += bundle.units_per_day * _bundle_unit_cost(state, bundle) * horizon
    revenue += state.campaign_revenue_per_day * horizon
    variable_cogs += state.campaign_cogs_per_day * horizon
    checkout_revenue = state.extra_checkout_orders_per_day * config.average_order_value * horizon
    revenue += checkout_revenue
    variable_cogs += checkout_revenue * (1.0 - state.blended_margin_pct)
    recovery_revenue = (
        state.conversion_recovery_orders_per_day * config.average_order_value * horizon
    )
    revenue += recovery_revenue
    variable_cogs += recovery_revenue * (1.0 - state.blended_margin_pct)
    return StateTotals(
        revenue=revenue,
        variable_cogs=variable_cogs,
        shipping_subsidy=state.shipping_subsidy_total,
        marketing_spend=state.marketing_spend_delta,
    )


def _bundle_unit_cost(state: SimState, bundle: BundleState) -> float:
    """COGS of one bundle unit: sum of known component unit costs (unknown components cost 0)."""
    return sum(
        state.skus[sku].unit_cost for sku in bundle.product_skus if sku in state.skus
    )


# --- Confidence -----------------------------------------------------------------------------------


def plan_confidence(steps: list[PlanStep], config: SimulationConfig) -> float:
    """Weakest-link confidence: min over each step's tool-family confidence.

    An empty plan (explicit NO_ACTION) uses the ``"no_action"`` table entry —
    predicting the baseline is the highest-confidence forecast available.
    """
    table = config.confidence_by_family
    if not steps:
        return table.get("no_action", config.default_confidence)
    return min(
        table.get(TOOL_FAMILIES.get(step.tool, ""), config.default_confidence) for step in steps
    )


# --- Per-tool effect models -----------------------------------------------------------------------


def apply_step(state: SimState, step: PlanStep, config: SimulationConfig) -> None:
    """Apply one plan step's effect model to the state (in place, deterministic)."""
    applier = _EFFECTS.get(step.tool)
    if applier is None:
        state.notes.append(f"{step.tool}: no simulation effect model; step ignored")
        return
    applier(state, step.parameters, config)


def _note(state: SimState, tool: str, message: str) -> None:
    state.notes.append(f"{tool}: {message}")


def _positive_float(value: Any) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool) and value > 0:
        return float(value)
    return None


def _fraction(value: Any) -> float | None:
    """Accept a fraction in [0, 1) — discounts and offers are fractions, not percents."""
    if isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value < 1:
        return float(value)
    return None


def _resolve_sku(state: SimState, config: SimulationConfig, identifier: Any) -> SkuState | None:
    """Resolve a sku or product_id to a SkuState (product_id_to_sku map, identity fallback)."""
    if not isinstance(identifier, str):
        return None
    sku = config.product_id_to_sku.get(identifier, identifier)
    return state.skus.get(sku)


def _apply_update_product_price(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """Price change: demand scales by ``(new/old) ** elasticity``; margin follows the new price."""
    tool = "update_product_price"
    sku_state = state.skus.get(params.get("sku", ""))
    new_price = _positive_float(params.get("new_price"))
    if sku_state is None or sku_state.unit_price is None:
        _note(state, tool, f"unknown sku or missing economics for {params.get('sku')!r}; no effect")
        return
    if new_price is None:
        _note(state, tool, f"invalid new_price {params.get('new_price')!r}; no effect")
        return
    factor = price_effect_factor(sku_state.unit_price, new_price, sku_state.elasticity)
    sku_state.demand_per_day = adjusted_forecast(
        sku_state.demand_per_day, price_effect_factor=factor
    )
    sku_state.unit_price = new_price


def _apply_update_product_discount(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """Discount change: elasticity on the effective price, plus a visibility uplift when deepening.

    Demand factor = ``(new_effective / old_effective) ** elasticity``; if the discount
    deepened, multiply by ``promo_visibility_uplift``. Margin takes the hit through the
    lower effective price while unit cost is unchanged.
    """
    tool = "update_product_discount"
    sku_state = state.skus.get(params.get("sku", ""))
    new_discount = _fraction(params.get("discount_pct"))
    if sku_state is None or sku_state.unit_price is None:
        _note(state, tool, f"unknown sku or missing economics for {params.get('sku')!r}; no effect")
        return
    if new_discount is None:
        _note(state, tool, f"invalid discount_pct {params.get('discount_pct')!r}; no effect")
        return
    old_effective = sku_state.effective_price
    new_effective = sku_state.unit_price * (1.0 - new_discount)
    factor = price_effect_factor(old_effective, new_effective, sku_state.elasticity)
    uplift = config.promo_visibility_uplift if new_discount > sku_state.discount_pct else 1.0
    sku_state.demand_per_day = adjusted_forecast(
        sku_state.demand_per_day, promotion_factor=uplift, price_effect_factor=factor
    )
    sku_state.discount_pct = new_discount


def _cannibalize_component(state: SimState, sku: str, units_per_day: float) -> None:
    """Shift ``units x cannibalization_pct`` of standalone demand into the bundle (floor 0)."""
    if sku in state.skus:
        state.skus[sku].demand_per_day = max(0.0, state.skus[sku].demand_per_day - units_per_day)


def _recapture_component(state: SimState, sku: str, units_per_day: float) -> None:
    """Return previously cannibalized standalone demand to the component."""
    if sku in state.skus:
        state.skus[sku].demand_per_day += units_per_day


def _apply_create_bundle(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """New bundle: sells ``bundle_attach_rate_per_day`` units/day at ``bundle_price``.

    A ``bundle_cannibalization_pct`` share of those units replaces standalone component
    purchases; every bundle unit consumes one unit of each component's inventory.
    """
    tool = "create_bundle"
    product_skus = params.get("product_skus")
    bundle_price = _positive_float(params.get("bundle_price"))
    if not isinstance(product_skus, list) or len(product_skus) < 2 or bundle_price is None:
        _note(state, tool, "invalid product_skus or bundle_price; no effect")
        return
    units = config.bundle_attach_rate_per_day
    cannibalized = units * config.bundle_cannibalization_pct
    for sku in product_skus:
        if sku not in state.skus:
            _note(state, tool, f"component {sku!r} unknown; contributes zero cost")
        _cannibalize_component(state, sku, cannibalized)
    state.created_bundle_count += 1
    bundle_id = f"sim_bundle_{state.created_bundle_count}"
    state.bundles[bundle_id] = BundleState(
        bundle_id=bundle_id,
        product_skus=[sku for sku in product_skus if isinstance(sku, str)],
        bundle_price=bundle_price,
        units_per_day=units,
        active=True,
    )


def _apply_pause_bundle(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """Pause: bundle revenue and component inventory draw stop; cannibalized demand returns."""
    tool = "pause_bundle"
    bundle = state.bundles.get(params.get("bundle_id", ""))
    if bundle is None:
        _note(state, tool, f"unknown bundle {params.get('bundle_id')!r}; no effect")
        return
    if not bundle.active:
        _note(state, tool, f"bundle {bundle.bundle_id} already paused; no effect")
        return
    bundle.active = False
    recaptured = bundle.units_per_day * config.bundle_cannibalization_pct
    for sku in bundle.product_skus:
        _recapture_component(state, sku, recaptured)


def _apply_replace_bundle_product(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """Swap one component: the old SKU's demand and inventory draw are relieved, the new
    SKU's are loaded. A paused bundle is re-listed by the replacement (judgment call:
    pausing is the safety step of an in-place edit, replacing re-enables selling).
    """
    tool = "replace_bundle_product"
    bundle = state.bundles.get(params.get("bundle_id", ""))
    old_sku = params.get("old_sku")
    new_sku = params.get("new_sku")
    if bundle is None:
        _note(state, tool, f"unknown bundle {params.get('bundle_id')!r}; no effect")
        return
    if old_sku not in bundle.product_skus or not isinstance(new_sku, str):
        _note(state, tool, f"old_sku {old_sku!r} not in bundle or invalid new_sku; no effect")
        return
    cannibalized = bundle.units_per_day * config.bundle_cannibalization_pct
    if bundle.active:
        _recapture_component(state, old_sku, cannibalized)
        _cannibalize_component(state, new_sku, cannibalized)
        bundle.product_skus = [new_sku if sku == old_sku else sku for sku in bundle.product_skus]
    else:
        bundle.product_skus = [new_sku if sku == old_sku else sku for sku in bundle.product_skus]
        bundle.active = True
        for sku in bundle.product_skus:
            _cannibalize_component(state, sku, cannibalized)


def _has_inventory_headroom(state: SimState, sku_state: SkuState) -> bool:
    """Whether redirected demand can actually become purchases of this SKU.

    A SKU whose demand already exceeds what its SELLABLE inventory (available
    net of safety stock, the same threshold the Monte-Carlo stockout model
    uses) can serve over the horizon shows as out of stock; shoppers
    redirected toward it cannot buy it, so it never RECEIVES reallocated
    demand (it can still lose demand). Confirmed inbound arriving within the
    horizon counts as sellable. Unknown stock counts as headroom.
    """
    if sku_state.available is None:
        return True
    # Capacity, not sales: this asks whether the SKU could serve MORE than its
    # own demand, so it must not use ``sellable_units_within`` (which is capped
    # by that demand and would make the comparison always false).
    sellable = max(
        0, sku_state.available - sku_state.safety_stock
    ) + sku_state.units_arriving_within(state.horizon_days)
    return sku_state.demand_per_day * state.horizon_days < float(sellable)


def _promote_sku(
    state: SimState, sku: str, factor: float, config: SimulationConfig, tool: str
) -> None:
    """Grant ``sku`` a placement uplift.

    Of the uplift ``demand x (factor - 1)``, ``placement_reallocation_share`` is
    attention shifted pro-rata from the other SKUs (capped at what they actually
    have, so no SKU goes negative) and the rest is net-new visibility demand.
    """
    target = state.skus[sku]
    desired = target.demand_per_day * (factor - 1.0)
    if desired <= 0:
        return
    others = [state.skus[key] for key in sorted(state.skus) if key != sku]
    donors = [other for other in others if other.demand_per_day > 0]
    available = sum(other.demand_per_day for other in donors)
    drawn = min(desired * config.placement_reallocation_share, available)
    if drawn > 0:
        for other in donors:
            other.demand_per_day -= drawn * (other.demand_per_day / available)
    minted = desired * (1.0 - config.placement_reallocation_share)
    if drawn + minted <= 0:
        _note(state, tool, f"no demand available to shift toward {sku}; placement has no effect")
        return
    target.demand_per_day += drawn + minted


def _demote_sku(
    state: SimState, sku: str, factor: float, config: SimulationConfig, tool: str
) -> None:
    """Remove ``sku``'s placement uplift.

    The SKU loses the full uplift; only the ``placement_reallocation_share``
    that was shifted attention returns pro-rata to the other SKUs - the
    net-new visibility part evaporates with the placement.
    """
    source = state.skus[sku]
    released = source.demand_per_day * (1.0 - 1.0 / factor)
    if released <= 0:
        return
    others = [state.skus[key] for key in sorted(state.skus) if key != sku]
    if not others:
        _note(state, tool, f"released placement demand of {sku} has no SKU to absorb it; dropped")
        return
    source.demand_per_day -= released
    returned = released * config.placement_reallocation_share
    if returned <= 0:
        return
    recipients = [other for other in others if _has_inventory_headroom(state, other)]
    if not recipients:
        _note(state, tool, f"no in-stock SKU can absorb demand released by {sku}; it evaporates")
        return
    weight = sum(other.demand_per_day for other in recipients)
    if weight > 0:
        for other in recipients:
            other.demand_per_day += returned * (other.demand_per_day / weight)
    else:
        equal_share = returned / len(recipients)
        for other in recipients:
            other.demand_per_day += equal_share


def _recover_conversion(state: SimState, config: SimulationConfig, tool: str) -> None:
    """One real rotation recovers part of the store's conversion shortfall.

    The gap is consumed as it is recovered, so stacking rotations cannot farm
    the same depressed conversion twice.
    """
    recovered = state.conversion_gap_orders_per_day * config.placement_conversion_recovery_share
    if recovered <= 0:
        return
    state.conversion_recovery_orders_per_day += recovered
    state.conversion_gap_orders_per_day -= recovered
    _note(
        state,
        tool,
        f"rotation recovers {recovered:.2f} orders/day of the depressed conversion",
    )


def _apply_reorder_storefront(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """Featured-list placement.

    Legacy model: each listed product/bundle gets ``placement_featured_factor``.
    Under ``placement_demand_reallocation`` the list REPLACES the current one:
    SKUs leaving the list release their uplift, SKUs entering it draw theirs,
    both pro-rata, conserving total standalone demand. Bundles keep the
    multiplicative model in both modes.
    """
    tool = "reorder_storefront"
    featured_ids = params.get("featured_ids")
    if not isinstance(featured_ids, list) or not featured_ids:
        _note(state, tool, "invalid or empty featured_ids; no effect")
        return
    if not config.placement_demand_reallocation:
        for featured_id in featured_ids:
            if isinstance(featured_id, str) and featured_id in state.bundles:
                state.bundles[featured_id].units_per_day *= config.placement_featured_factor
                continue
            sku_state = _resolve_sku(state, config, featured_id)
            if sku_state is None:
                _note(state, tool, f"featured id {featured_id!r} unknown; ignored")
                continue
            sku_state.demand_per_day = adjusted_forecast(
                sku_state.demand_per_day, placement_factor=config.placement_featured_factor
            )
        return
    new_featured: set[str] = set()
    for featured_id in featured_ids:
        if isinstance(featured_id, str) and featured_id in state.bundles:
            state.bundles[featured_id].units_per_day *= config.placement_featured_factor
            continue
        sku_state = _resolve_sku(state, config, featured_id)
        if sku_state is None:
            _note(state, tool, f"featured id {featured_id!r} unknown; ignored")
            continue
        new_featured.add(sku_state.sku)
    changed = bool(new_featured.symmetric_difference(state.featured_skus))
    for sku in sorted(state.featured_skus - new_featured):
        if sku in state.skus:
            _demote_sku(state, sku, config.placement_featured_factor, config, tool)
    for sku in sorted(new_featured - state.featured_skus):
        _promote_sku(state, sku, config.placement_featured_factor, config, tool)
    state.featured_skus = new_featured
    if changed:
        _recover_conversion(state, config, tool)


def _apply_set_featured_product(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """Hero placement.

    Legacy model: the featured product's demand gets ``hero_featured_factor``.
    Under ``placement_demand_reallocation`` the hero slot MOVES: the outgoing
    hero releases its uplift and the incoming one draws it, both pro-rata,
    conserving total standalone demand.
    """
    tool = "set_featured_product"
    sku_state = _resolve_sku(state, config, params.get("product_id"))
    if sku_state is None:
        _note(state, tool, f"unknown product {params.get('product_id')!r}; no effect")
        return
    if not config.placement_demand_reallocation:
        sku_state.demand_per_day = adjusted_forecast(
            sku_state.demand_per_day, placement_factor=config.hero_featured_factor
        )
        return
    if state.hero_sku == sku_state.sku:
        _note(state, tool, f"{sku_state.sku} already holds the hero slot; no effect")
        return
    if state.hero_sku is not None and state.hero_sku in state.skus:
        _demote_sku(state, state.hero_sku, config.hero_featured_factor, config, tool)
    _promote_sku(state, sku_state.sku, config.hero_featured_factor, config, tool)
    state.hero_sku = sku_state.sku
    _recover_conversion(state, config, tool)


def _apply_create_campaign(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """Campaign: ``reach x conversion`` incremental orders/day at the target's price.

    - SKU target: demand (and inventory draw) rises by the campaign orders; the offer
      discount enters as a negative campaign-revenue adjustment.
    - Bundle target: bundle units rise; same offer treatment.
    - Unresolved target: revenue at the fallback AOV with blended-margin COGS.
    - ``daily_budget x horizon_days`` is committed marketing spend (never COGS).
    """
    tool = "create_campaign"
    offer_pct = _fraction(params.get("offer_pct"))
    daily_budget = params.get("daily_budget")
    if offer_pct is None or not isinstance(daily_budget, int | float) or daily_budget < 0:
        _note(state, tool, "invalid offer_pct or daily_budget; no effect")
        return
    orders_per_day = config.campaign_reach_per_day * config.campaign_conversion_rate
    target = params.get("product_or_bundle_id")

    bundle = state.bundles.get(target) if isinstance(target, str) else None
    sku_state = _resolve_sku(state, config, target)
    if bundle is not None and bundle.active:
        bundle.units_per_day += orders_per_day
        state.campaign_revenue_per_day -= orders_per_day * bundle.bundle_price * offer_pct
    elif sku_state is not None and not sku_state.active:
        # A campaign adds absolute demand to its target; a product nobody can
        # buy gets none of it (the gateway refuses the call anyway). Its own
        # branch, not a condition on the one below: falling through would
        # credit the fallback AOV to a product that is off sale.
        _note(state, tool, f"{sku_state.sku} is off sale; a campaign cannot sell it; no effect")
        return
    elif sku_state is not None and sku_state.effective_price is not None:
        sku_state.demand_per_day += orders_per_day
        state.campaign_revenue_per_day -= orders_per_day * sku_state.effective_price * offer_pct
    else:
        _note(state, tool, f"target {target!r} unresolved; using fallback AOV")
        aov = config.campaign_average_order_value
        state.campaign_revenue_per_day += orders_per_day * aov * (1.0 - offer_pct)
        state.campaign_cogs_per_day += orders_per_day * aov * (1.0 - state.blended_margin_pct)
    state.marketing_spend_delta += float(daily_budget) * state.horizon_days


def _apply_pause_campaign(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """Pause: lose the campaign's attributable revenue/day, save its spend/day, both x horizon."""
    tool = "pause_campaign"
    campaign_id = params.get("campaign_id", "")
    rates = state.campaign_rates.get(campaign_id)
    if rates is None or campaign_id in state.paused_campaign_ids:
        _note(state, tool, f"unknown or already paused campaign {campaign_id!r}; no effect")
        return
    spend_per_day, revenue_per_day = rates
    if config.campaign_pause_incremental_attribution:
        conversion, baseline = state.campaign_conversion.get(campaign_id, (None, None))
        if conversion and baseline and conversion > 0:
            # Only the incremental share of the attributable revenue is truly
            # forgone; recipients revert to organic (baseline-rate) behavior.
            # Clamped to [0, 1]: a campaign converting at or below the organic
            # baseline is simply not incremental, so pausing it forgoes nothing
            # and can never be modeled as revenue-positive (PRD section 11 has
            # no revenue upside for a pause; the saved spend is carried by
            # ``expected_marketing_spend``).
            incremental_share = min(1.0, max(0.0, 1.0 - baseline / conversion))
            forgone = revenue_per_day * incremental_share
            _note(
                state,
                tool,
                f"incremental attribution: share {incremental_share:.4f} of "
                f"{revenue_per_day:.2f}/day attributable revenue forgone",
            )
            revenue_per_day = forgone
    state.paused_campaign_ids.add(campaign_id)
    state.campaign_revenue_per_day -= revenue_per_day
    state.campaign_cogs_per_day -= revenue_per_day * (1.0 - state.blended_margin_pct)
    state.marketing_spend_delta -= spend_per_day * state.horizon_days


def _shift_completion_rate(state: SimState, delta_rate: float) -> None:
    """Move the completion rate and rescale extra orders proportionally to the original rate."""
    new_rate = min(0.99, max(0.01, state.checkout_completion_rate + delta_rate))
    state.checkout_completion_rate = new_rate
    state.extra_checkout_orders_per_day = state.baseline_daily_orders * (
        new_rate / state.original_completion_rate - 1.0
    )


def _apply_update_free_shipping_threshold(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """Threshold change: completion uplift per $10 lowered (symmetric when raised), plus a
    shipping subsidy for orders that newly qualify for free shipping (COGS-side cost).
    """
    tool = "update_free_shipping_threshold"
    threshold = params.get("threshold")
    if not isinstance(threshold, int | float) or isinstance(threshold, bool) or threshold < 0:
        _note(state, tool, f"invalid threshold {params.get('threshold')!r}; no effect")
        return
    if state.free_shipping_threshold is None:
        _note(state, tool, "no current threshold known; threshold set, effect not modeled")
        state.free_shipping_threshold = float(threshold)
        return
    reduction = state.free_shipping_threshold - float(threshold)
    delta_rate = config.shipping_completion_uplift_per_10_usd * (reduction / 10.0)
    _shift_completion_rate(state, delta_rate)
    newly_free_share = min(1.0, max(0.0, reduction) * config.newly_free_order_share_per_usd)
    orders_per_day = state.baseline_daily_orders + state.extra_checkout_orders_per_day
    state.shipping_subsidy_total += (
        config.shipping_cost_per_order * newly_free_share * orders_per_day * state.horizon_days
    )
    state.free_shipping_threshold = float(threshold)


def _apply_update_checkout_message(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """Better checkout copy: a small absolute completion-rate uplift, no extra cost."""
    _shift_completion_rate(state, config.checkout_message_completion_uplift)


def _apply_request_restock(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """Confirmed replenishment: ``units`` join the SKU's supply after ``lead_time_days``.

    The arrival is recorded as an inbound schedule entry, so the Monte-Carlo
    stockout probability still prices the pre-arrival exposure window: demand
    can exhaust the current stock before the lot lands. Demand, price and
    margin are untouched — a restock changes supply, not the offer.
    """
    tool = "request_restock"
    sku_state = state.skus.get(params.get("sku", ""))
    units = params.get("units")
    lead_time = _positive_float(params.get("lead_time_days"))
    if sku_state is None:
        _note(state, tool, f"unknown sku {params.get('sku')!r}; no effect")
        return
    if not isinstance(units, int) or isinstance(units, bool) or units <= 0 or lead_time is None:
        _note(state, tool, "invalid units or lead_time_days; no effect")
        return
    arrival_day = math.ceil(lead_time)
    sku_state.inbound_arrivals.append((arrival_day, units))
    if arrival_day >= state.horizon_days:
        _note(
            state,
            tool,
            f"restock of {sku_state.sku} arrives on day {arrival_day}, after the "
            f"{state.horizon_days}-day horizon; no effect within it",
        )


def _apply_update_product_status(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """Off sale: the SKU's standalone demand is zero for the rest of the horizon.

    Zero, not reduced: a delisted product cannot be ordered at all, which is
    the entire point of the action — the store stops taking orders it cannot
    fill. The removed demand does NOT reappear on substitutes here; unlike a
    placement change, nothing is put in front of the shopper in its place, so
    claiming the traffic converts elsewhere would credit the plan with revenue
    no mechanism produces. Bundle draw on the SKU is unaffected: pausing the
    bundle is a separate decision, and its own tool.
    """
    tool = "update_product_status"
    sku_state = state.skus.get(params.get("sku", ""))
    active = params.get("active")
    if sku_state is None:
        _note(state, tool, f"unknown sku {params.get('sku')!r}; no effect")
        return
    if not isinstance(active, bool):
        _note(state, tool, f"invalid active {active!r}; no effect")
        return
    if not active:
        if sku_state.paused_demand_per_day is not None:
            # Off sale already — in the baseline (products.active) or by an
            # earlier step of this plan; either way there is nothing to stop.
            _note(state, tool, f"{sku_state.sku} is already off sale; no effect")
            return
        sku_state.active = False
        sku_state.paused_demand_per_day = sku_state.demand_per_day
        sku_state.demand_per_day = 0.0
        return
    if sku_state.paused_demand_per_day is None:
        # The baseline velocity of a SKU nobody paused already prices it as
        # listed, so there is no demand held back for this step to release.
        _note(
            state,
            tool,
            f"{sku_state.sku} was not taken off sale in this plan; its baseline "
            "demand already assumes it is on sale, so putting it back adds nothing",
        )
        return
    # Back on sale: release what the pause was holding — the demand this plan
    # removed, or (for a product paused before the plan) what its velocity
    # still evidences from before the pause.
    sku_state.active = True
    sku_state.demand_per_day = sku_state.paused_demand_per_day
    sku_state.paused_demand_per_day = None


def _apply_rollback_action(
    state: SimState, params: Mapping[str, Any], config: SimulationConfig
) -> None:
    """rollback_action restores a concrete prior action at the gateway; there is nothing to
    forward-simulate, so it contributes no effect (recorded as a note)."""
    _note(state, "rollback_action", "no forward effect model; step ignored")


_EFFECTS: Final[dict[str, Any]] = {
    "update_product_price": _apply_update_product_price,
    "update_product_discount": _apply_update_product_discount,
    "create_bundle": _apply_create_bundle,
    "pause_bundle": _apply_pause_bundle,
    "replace_bundle_product": _apply_replace_bundle_product,
    "reorder_storefront": _apply_reorder_storefront,
    "set_featured_product": _apply_set_featured_product,
    "create_campaign": _apply_create_campaign,
    "pause_campaign": _apply_pause_campaign,
    "update_free_shipping_threshold": _apply_update_free_shipping_threshold,
    "update_checkout_message": _apply_update_checkout_message,
    "request_restock": _apply_request_restock,
    "update_product_status": _apply_update_product_status,
    "rollback_action": _apply_rollback_action,
}
