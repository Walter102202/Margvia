"""The seven PRD section 14 detectors."""

from margvia_detectors.detectors.bundle_opportunity import BundleOpportunityDetector
from margvia_detectors.detectors.campaign_underperforming import CampaignUnderperformingDetector
from margvia_detectors.detectors.checkout_friction import CheckoutFrictionDetector
from margvia_detectors.detectors.conversion_drop import ConversionDropDetector
from margvia_detectors.detectors.inventory_risk import InventoryRiskDetector
from margvia_detectors.detectors.margin_floor import MarginFloorDetector
from margvia_detectors.detectors.overstock import OverstockDetector

__all__ = [
    "BundleOpportunityDetector",
    "CampaignUnderperformingDetector",
    "CheckoutFrictionDetector",
    "ConversionDropDetector",
    "InventoryRiskDetector",
    "MarginFloorDetector",
    "OverstockDetector",
]
