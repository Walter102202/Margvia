"""Margvia deterministic plan simulator (build plan Task 2.3, PRD section 16.2).

Pure, seed-deterministic effect models for the twelve gateway tools plus
:func:`simulate_plan`, which composes them sequentially over a deep-copied
business snapshot and emits a PRD 16.2 ``SimulationResult``
(``risk_adjusted_score`` stays 0.0 — plan ranking owns it).
"""

from margvia_sim.effects import (
    TOOL_FAMILIES,
    BundleEconomics,
    BundleState,
    SimState,
    SimulationConfig,
    SkuEconomics,
    SkuState,
    StateTotals,
    apply_step,
    build_state,
    plan_confidence,
    state_totals,
)
from margvia_sim.simulate import simulate_plan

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
    "simulate_plan",
    "state_totals",
]
