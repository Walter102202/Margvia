"""Deterministic arrival instants for authored scenario event flows.

Scenario definitions own the exact number and payload of their raw events.  A
piecewise-constant non-homogeneous Poisson process, conditioned on that authored
count, allocates the events across hourly buckets with a multinomial draw; each
arrival is then uniform inside its bucket.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

__all__ = ["conditional_poisson_arrival_offsets"]

SECONDS_PER_HOUR = 3600


def conditional_poisson_arrival_offsets(
    count: int,
    *,
    start_offset_s: int,
    end_offset_s: int,
    hourly_rates: Sequence[float],
    seed: int,
) -> list[int]:
    """Return exactly ``count`` sorted arrival offsets inside a bounded window.

    The final bucket may be a partial hour. Individual bucket rates may be zero
    so a profile can deliberately exclude an hour, but the total rate must be
    positive.
    """
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        raise ValueError("count must be non-negative")
    if end_offset_s <= start_offset_s:
        raise ValueError("end must be after start")

    covered_hours = math.ceil((end_offset_s - start_offset_s) / SECONDS_PER_HOUR)
    rates = np.asarray(list(hourly_rates), dtype=float)
    if len(rates) != covered_hours:
        raise ValueError("provide one rate per covered hour")
    if not np.all(np.isfinite(rates)) or np.any(rates < 0):
        raise ValueError("rates must be non-negative finite numbers")
    total_rate = float(rates.sum())
    if total_rate <= 0:
        raise ValueError("at least one rate must be positive")
    if count == 0:
        return []

    rng = np.random.default_rng(seed)
    counts = rng.multinomial(count, rates / total_rate)
    offsets: list[int] = []
    for index, bucket_count in enumerate(counts):
        if bucket_count == 0:
            continue
        bucket_start = start_offset_s + index * SECONDS_PER_HOUR
        bucket_end = min(bucket_start + SECONDS_PER_HOUR, end_offset_s)
        offsets.extend(
            int(value)
            for value in rng.integers(bucket_start, bucket_end, size=int(bucket_count))
        )
    offsets.sort()
    return offsets
