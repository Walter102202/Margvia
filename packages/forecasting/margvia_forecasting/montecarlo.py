"""Seeded Monte Carlo stockout probability (PRD section 11).

Daily demand is sampled from a Poisson distribution with the adjusted daily
forecast as lambda; the probability is the proportion of simulated runs that
exhaust available inventory (net of safety stock) before the horizon ends.
Same seed ⇒ same probability, always.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

__all__ = ["stockout_probability"]

#: Largest lambda handed to one inverse-CDF draw; exp(-500) is far inside float64.
_MAX_LAMBDA_PER_PART = 500.0


def stockout_probability(
    adjusted_daily_forecasts: list[float],
    available: int,
    safety_stock: int,
    *,
    seed: int,
    draws: int = 500,
    inbound: Sequence[tuple[int, int]] | None = None,
) -> float:
    """Probability of stocking out before the goal horizon ends (PRD §11).

    Runs ``draws`` (default 500, per PRD) simulations with
    ``numpy.random.default_rng(seed)``. In each run, demand for every horizon
    day is sampled from ``Poisson(lambda=adjusted_daily_forecast[day])``; the
    run counts as a stockout when cumulative demand exceeds
    ``available − safety_stock`` on any day — the same strict-``>`` threshold
    used by :func:`margvia_forecasting.forecast.projected_stockout_date`.

    **Common random numbers.** The generator draws one uniform per (run, day)
    and turns it into a Poisson sample by inverse CDF, so for a fixed seed the
    sample is a monotone function of the forecast: the same forecast yields
    the identical demand path, and a lower forecast can never yield a higher
    one. That is what makes a before/after comparison of two simulations
    exact — a SKU a plan does not touch cancels bit for bit, and a plan that
    lowers a SKU's demand cannot raise its stockout estimate — instead of
    differing by sampling noise larger than policy rule 4's tolerance
    (``numpy``'s native Poisson sampler is not monotone in lambda for a fixed
    generator state).

    ``inbound`` optionally credits confirmed replenishment as
    ``(day_offset, quantity)`` pairs, mirroring
    :func:`margvia_forecasting.forecast.projected_stockout_date`: a lot is
    added to the supply threshold from its arrival day onward (stock arriving
    on a day is sellable that day), an offset at or before day 0 is credited
    immediately, and an offset past the horizon never helps. Passing ``None``
    or an empty sequence reproduces the no-inbound result bit for bit.

    Returns stockout runs ÷ total runs as a float in ``[0.0, 1.0]``. An empty
    horizon yields ``0.0`` (no day on which to stock out).

    Documented determinism anchor (asserted in tests): with
    ``adjusted_daily_forecasts=[5.0] * 7``, ``available=40``,
    ``safety_stock=5``, ``seed=42`` and the default 500 draws, the result is
    exactly ``0.452``.

    Raises ``ValueError`` if any forecast is negative (invalid Poisson lambda)
    or ``draws`` is not positive.
    """
    if draws <= 0:
        raise ValueError("draws must be a positive integer")
    if not adjusted_daily_forecasts:
        return 0.0
    lam = np.asarray(adjusted_daily_forecasts, dtype=float)
    if (lam < 0).any():
        raise ValueError("adjusted daily forecasts must be non-negative")

    rng = np.random.default_rng(seed)
    # Shape (draws, horizon_days): each row is one simulated demand path,
    # built from common random numbers (see the docstring).
    # A day's Poisson(lam) is the sum of ``parts`` independent Poisson(lam /
    # parts) draws, one uniform each: this keeps every partial lambda where
    # exp(-lambda) is representable, so a forecast in the many hundreds per
    # day is still an exact inverse-CDF sample (and monotone) instead of an
    # underflow. Typical forecasts give parts == 1 and the same uniforms as a
    # plain (draws, days) draw.
    parts = max(1, int(np.ceil(float(lam.max()) / _MAX_LAMBDA_PER_PART)))
    uniforms = rng.random(size=(draws, lam.size, parts))
    demand_paths = _poisson_from_uniforms(uniforms, lam / parts).sum(axis=2)
    cumulative = demand_paths.cumsum(axis=1)
    # Per-day supply threshold: base stock plus every inbound lot already arrived.
    threshold = np.full(lam.size, float(available - safety_stock))
    for day_offset, quantity in inbound or ():
        if quantity <= 0:
            continue
        arrival = max(0, int(day_offset))
        if arrival < lam.size:
            threshold[arrival:] += float(quantity)
    stockout_runs = (cumulative > threshold).any(axis=1)
    return float(stockout_runs.sum()) / draws


def _poisson_from_uniforms(uniforms: np.ndarray, lam: np.ndarray) -> np.ndarray:
    """Inverse-CDF Poisson samples: ``k = min{k : F(k; lam) >= u}`` per cell.

    Vectorised over ``uniforms`` (shape ``(draws, days, parts)``) with
    ``lam`` (shape ``(days,)``) broadcast over runs and parts. The CDF is accumulated term by term from
    ``P(0) = exp(-lam)``; a cell stops at the first ``k`` whose CDF reaches
    its uniform. Monotone in ``lam`` for a fixed uniform by construction.

    The accumulation is capped at ``lam + 10*sqrt(lam) + 20`` terms, far past
    any mass a float64 CDF can still add for the lambdas this receives (the
    caller splits large forecasts into parts of at most
    :data:`_MAX_LAMBDA_PER_PART`); a cell still pending at the cap takes the
    cap, which over-estimates demand and therefore stockout risk (fails safe).
    """
    lam_b = np.broadcast_to(np.asarray(lam, dtype=float)[None, :, None], uniforms.shape)
    pmf = np.exp(-lam_b)
    cdf = pmf.copy()
    k = np.zeros(uniforms.shape, dtype=np.int64)
    pending = uniforms > cdf
    cap = int(np.ceil(lam_b.max() + 10.0 * np.sqrt(lam_b.max()) + 20.0)) if lam_b.size else 0
    step = 0
    while pending.any() and step < cap:
        step += 1
        pmf = pmf * lam_b / step
        cdf = cdf + pmf
        k = np.where(pending, step, k)
        pending = uniforms > cdf
    return k
