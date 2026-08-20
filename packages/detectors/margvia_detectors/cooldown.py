"""Cooldown rules (PRD section 13.4).

Defaults: six hours for reactive signals, 24 hours for opportunity signals
(``bundle_opportunity_detected``, ``overstock_risk_detected``). A cooldown is
active strictly before its ``cooldown_until`` instant; severity increases may
bypass an active cooldown (decided by the gate in
:mod:`margvia_detectors.materiality`).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Final

from margvia_detectors.base import CooldownConfig

__all__ = [
    "OPPORTUNITY_SIGNAL_TYPES",
    "cooldown_hours_for",
    "cooldown_until",
    "is_cooldown_active",
]

#: Proactive/opportunity signals get the longer 24-hour default cooldown (PRD 13.4).
OPPORTUNITY_SIGNAL_TYPES: Final[frozenset[str]] = frozenset(
    {"bundle_opportunity_detected", "overstock_risk_detected"}
)


def _as_utc(moment: datetime) -> datetime:
    """Coerce naive datetimes to UTC so cooldown comparisons never mix aware/naive."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def cooldown_hours_for(signal_type: str, config: CooldownConfig) -> float:
    """Cooldown duration in hours for one signal type (reactive vs opportunity)."""
    if signal_type in OPPORTUNITY_SIGNAL_TYPES:
        return config.opportunity_hours
    return config.reactive_hours


def is_cooldown_active(
    cooldowns: dict[str, datetime], deduplication_key: str, now: datetime
) -> bool:
    """True while ``now`` is strictly before the key's ``cooldown_until`` instant."""
    until = cooldowns.get(deduplication_key)
    if until is None:
        return False
    return _as_utc(now) < _as_utc(until)


def cooldown_until(now: datetime, signal_type: str, config: CooldownConfig) -> datetime:
    """Cooldown expiry to stamp on an emitted signal: ``now`` plus the type's duration."""
    return _as_utc(now) + timedelta(hours=cooldown_hours_for(signal_type, config))
