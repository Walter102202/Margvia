"""Detector registry and the batch evaluation entry point (PRD sections 13-14).

``REGISTRY`` holds one instance of each of the seven PRD section 14 detectors,
keyed by detector name, in PRD section 14 order. ``run_detectors`` evaluates
every registered detector against one deterministic context; every evaluation
yields a persisted ``DetectorRun`` even when nothing triggers (PRD 13.3).
"""

from __future__ import annotations

from typing import Final

from margvia_detectors.base import Detector, DetectorContext, DetectorOutcome
from margvia_detectors.detectors import (
    BundleOpportunityDetector,
    CampaignUnderperformingDetector,
    CheckoutFrictionDetector,
    ConversionDropDetector,
    InventoryRiskDetector,
    MarginFloorDetector,
    OverstockDetector,
)

__all__ = ["REGISTRY", "run_detectors"]

#: All seven detectors, keyed by name, in PRD section 14 order.
REGISTRY: Final[dict[str, Detector]] = {
    detector.name: detector
    for detector in (
        InventoryRiskDetector(),
        ConversionDropDetector(),
        MarginFloorDetector(),
        CampaignUnderperformingDetector(),
        BundleOpportunityDetector(),
        OverstockDetector(),
        CheckoutFrictionDetector(),
    )
}


def run_detectors(ctx: DetectorContext) -> list[DetectorOutcome]:
    """Evaluate all registered detectors in registry order (deterministic)."""
    return [detector.evaluate(ctx) for detector in REGISTRY.values()]
