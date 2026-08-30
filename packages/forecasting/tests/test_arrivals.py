"""Conditional-Poisson arrival offsets for deterministic scenario flows."""

import pytest
from margvia_forecasting import conditional_poisson_arrival_offsets


def test_arrivals_keep_the_authored_count_inside_positive_rate_hours():
    offsets = conditional_poisson_arrival_offsets(
        6,
        start_offset_s=8 * 3600,
        end_offset_s=10 * 3600,
        hourly_rates=[1.0, 0.0],
        seed=20260830,
    )

    assert len(offsets) == 6
    assert offsets == sorted(offsets)
    assert all(8 * 3600 <= offset < 9 * 3600 for offset in offsets)


def test_arrivals_are_reproducible_and_seeded():
    kwargs = {
        "count": 12,
        "start_offset_s": 8 * 3600,
        "end_offset_s": 11 * 3600,
        "hourly_rates": [1.0, 3.0, 1.0],
    }

    first = conditional_poisson_arrival_offsets(seed=17, **kwargs)

    assert first == conditional_poisson_arrival_offsets(seed=17, **kwargs)
    assert first != conditional_poisson_arrival_offsets(seed=18, **kwargs)


def test_partial_last_hour_stays_inside_the_exact_end():
    offsets = conditional_poisson_arrival_offsets(
        20,
        start_offset_s=23 * 3600,
        end_offset_s=25 * 3600 + 30 * 60,
        hourly_rates=[0.0, 0.0, 1.0],
        seed=9,
    )

    assert offsets
    assert all(25 * 3600 <= offset < 25 * 3600 + 30 * 60 for offset in offsets)


def test_zero_authored_events_returns_no_arrivals():
    assert conditional_poisson_arrival_offsets(
        0,
        start_offset_s=8 * 3600,
        end_offset_s=9 * 3600,
        hourly_rates=[1.0],
        seed=1,
    ) == []


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"count": -1}, "count must be non-negative"),
        ({"start_offset_s": 3600, "end_offset_s": 3600}, "end must be after start"),
        ({"hourly_rates": []}, "one rate per covered hour"),
        ({"hourly_rates": [1.0, 2.0]}, "one rate per covered hour"),
        ({"hourly_rates": [-1.0]}, "rates must be non-negative"),
        ({"hourly_rates": [0.0]}, "at least one rate must be positive"),
    ],
)
def test_invalid_arrival_profiles_fail_closed(kwargs, message):
    values = {
        "count": 1,
        "start_offset_s": 8 * 3600,
        "end_offset_s": 9 * 3600,
        "hourly_rates": [1.0],
        "seed": 1,
        **kwargs,
    }

    with pytest.raises(ValueError, match=message):
        conditional_poisson_arrival_offsets(**values)
