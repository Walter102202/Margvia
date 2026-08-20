"""Margvia deterministic signal detectors (PRD sections 13-14).

Seven pure, deterministic detectors evaluate the business snapshot against the
PRD section 14 trigger tables, behind the section 13.2 materiality gate and the
section 13.4 deduplication/cooldown/hysteresis rules. Every evaluation persists
a ``DetectorRun``; signals are emitted only for ``TRIGGERED`` /
``UPDATED_EXISTING_INCIDENT`` decisions.
"""

from margvia_detectors.base import (
    AffinityPair,
    BaseDetector,
    BundleOpportunityConfig,
    CampaignUnderperformingConfig,
    CheckoutFrictionConfig,
    ConversionDropConfig,
    CooldownConfig,
    Detection,
    Detector,
    DetectorConfig,
    DetectorContext,
    DetectorOutcome,
    InventoryRiskConfig,
    MarginFloorConfig,
    MaterialityConfig,
    OverstockConfig,
)
from margvia_detectors.cooldown import (
    OPPORTUNITY_SIGNAL_TYPES,
    cooldown_hours_for,
    cooldown_until,
    is_cooldown_active,
)
from margvia_detectors.materiality import (
    find_equivalent_open_incident,
    materiality_score,
    materiality_threshold,
    resolve_outcome,
)
from margvia_detectors.registry import REGISTRY, run_detectors

__all__ = [
    "OPPORTUNITY_SIGNAL_TYPES",
    "REGISTRY",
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
    "cooldown_hours_for",
    "cooldown_until",
    "find_equivalent_open_incident",
    "is_cooldown_active",
    "materiality_score",
    "materiality_threshold",
    "resolve_outcome",
    "run_detectors",
]
