"""Deterministic plan simulation producing PRD section 16.2 output.

:func:`simulate_plan` composes the per-tool effect models of
:mod:`margvia_sim.effects` sequentially over a deep-copied snapshot and derives
the :class:`~margvia_domain.plan.SimulationResult` fields:

- ``expected_incremental_revenue`` — post-plan minus baseline horizon revenue.
- ``expected_gross_margin_pct`` — post-plan margin recomputed with
  :func:`margvia_forecasting.gross_margin_pct` (shipping subsidy counts as
  fulfillment COGS; marketing spend never does, PRD section 11).
- ``expected_marketing_spend`` — net new committed spend over the horizon
  (negative when the plan pauses spend).
- ``stockout_probability`` — max over SKUs of the seeded Monte Carlo
  :func:`margvia_forecasting.stockout_probability` on post-plan inventory demand.
- ``expected_downside`` — the pessimistic branch: only ``pessimism_factor`` of a
  positive gross-profit effect materializes (a negative effect materializes in
  full — pessimism never shrinks a loss) while committed fixed costs (net
  marketing spend + shipping subsidy) are still paid;
  ``downside = max(0, fixed_costs - pessimistic_effect)``.
- ``confidence`` — per-tool-family table, weakest step wins.
- ``risk_adjusted_score`` — left at ``0.0``; plan ranking owns it (PRD 16.4).

``constraint_results`` carries the evaluated diagnostics (baseline/post totals,
per-SKU stockout, fixed costs, notes) so every downstream policy decision and
UI rationale is explainable without re-running the simulation.
"""

from __future__ import annotations

import copy

from margvia_domain.goal import GoalContract
from margvia_domain.plan import CandidatePlan, SimulationResult
from margvia_domain.summaries import BusinessSnapshot
from margvia_forecasting import gross_margin_pct, stockout_probability

from margvia_sim.effects import (
    SimState,
    SimulationConfig,
    apply_step,
    build_state,
    plan_confidence,
    state_totals,
)

__all__ = ["simulate_plan"]


def simulate_plan(
    plan: CandidatePlan,
    snapshot: BusinessSnapshot,
    goal: GoalContract,
    config: SimulationConfig,
    *,
    seed: int,
) -> SimulationResult:
    """Simulate one candidate plan deterministically (same inputs + seed = same result).

    The input ``snapshot`` is never mutated: effects compose sequentially over a
    deep-copied state. The horizon is the goal contract's horizon in whole days.
    """
    working_snapshot = snapshot.model_copy(deep=True)
    horizon_days = _horizon_days(goal)

    baseline = build_state(working_snapshot, horizon_days, config)
    post = copy.deepcopy(baseline)
    for step in sorted(plan.steps, key=lambda item: item.step):
        apply_step(post, step, config)

    base_totals = state_totals(baseline, config)
    post_totals = state_totals(post, config)
    base_stockout, base_by_sku = _max_stockout(baseline, seed=seed, draws=config.mc_draws)
    post_stockout, post_by_sku = _max_stockout(post, seed=seed, draws=config.mc_draws)

    expected_incremental_revenue = post_totals.revenue - base_totals.revenue
    gross_profit_effect = expected_incremental_revenue - (
        post_totals.variable_cogs - base_totals.variable_cogs
    )
    fixed_costs = (post_totals.marketing_spend - base_totals.marketing_spend) + (
        post_totals.shipping_subsidy - base_totals.shipping_subsidy
    )
    pessimistic_effect = (
        config.pessimism_factor * gross_profit_effect
        if gross_profit_effect > 0
        else gross_profit_effect
    )
    expected_downside = max(0.0, fixed_costs - pessimistic_effect)

    return SimulationResult(
        plan_id=plan.plan_id,
        expected_incremental_revenue=expected_incremental_revenue,
        expected_gross_margin_pct=gross_margin_pct(post_totals.revenue, post_totals.total_cogs),
        expected_marketing_spend=post_totals.marketing_spend,
        stockout_probability=post_stockout,
        expected_downside=expected_downside,
        confidence=plan_confidence(plan.steps, config),
        constraint_results={
            "horizon_days": horizon_days,
            "baseline": {
                "revenue": base_totals.revenue,
                "cogs": base_totals.total_cogs,
                "gross_margin_pct": gross_margin_pct(base_totals.revenue, base_totals.total_cogs),
                "stockout_probability": base_stockout,
            },
            "post": {
                "revenue": post_totals.revenue,
                "cogs": post_totals.total_cogs,
                "gross_margin_pct": gross_margin_pct(post_totals.revenue, post_totals.total_cogs),
                "stockout_probability": post_stockout,
            },
            "gross_profit_effect": gross_profit_effect,
            "fixed_costs": fixed_costs,
            "pessimism_factor": config.pessimism_factor,
            "stockout_by_sku": post_by_sku,
            "baseline_stockout_by_sku": base_by_sku,
            "notes": list(post.notes),
        },
        risk_adjusted_score=0.0,
    )


def _horizon_days(goal: GoalContract) -> int:
    """Goal horizon in whole days (contract validation guarantees 3-14; floor at 1)."""
    seconds = (goal.horizon.end_at - goal.horizon.start_at).total_seconds()
    return max(1, round(seconds / 86_400))


def _max_stockout(state: SimState, *, seed: int, draws: int) -> tuple[float, dict[str, float]]:
    """Seeded Monte Carlo stockout probability per SKU with stock data; returns (max, per-SKU).

    Each SKU gets a deterministic sub-seed ``seed + index`` (index over the sorted
    SKU keys) so results are reproducible and independent of dict ordering. The
    demand path is the SKU's post-effect inventory demand (standalone plus active
    bundle draw) held constant over the horizon.
    """
    by_sku: dict[str, float] = {}
    for index, sku in enumerate(sorted(state.skus)):
        sku_state = state.skus[sku]
        if sku_state.available is None:
            continue
        demand = state.inventory_demand_per_day(sku)
        if demand <= 0:
            # Nothing is forecast to be bought, so there is nothing to fail to
            # serve. Without this the aggregate is a MAX over every SKU the
            # store has ever carried, and any archived or never-selling product
            # sitting at zero stock scores 1.0 — it is below its safety buffer
            # on day zero, which the Monte Carlo reports faithfully. One such
            # product then pins the store-wide figure at 1.0 forever and policy
            # rule STOCKOUT_RISK_LIMIT blocks every plan the agent will ever
            # propose. Real catalogs always contain one: found against a
            # connected Shopify store whose archived demo products left the
            # agent permanently unable to act.
            #
            # Recorded as an explicit zero rather than omitted: the per-SKU map
            # is what the console and the trace show, and a SKU silently
            # missing from it reads as a gap in the analysis.
            by_sku[sku] = 0.0
            continue
        by_sku[sku] = stockout_probability(
            [demand] * state.horizon_days,
            sku_state.available,
            sku_state.safety_stock,
            seed=seed + index,
            draws=draws,
            inbound=sku_state.inbound_arrivals,
        )
    return (max(by_sku.values()) if by_sku else 0.0), by_sku
