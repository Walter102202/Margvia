"""Registry and run_detectors tests (PRD 13.3: every evaluation persists a DetectorRun)."""

from margvia_detectors import REGISTRY, Detector, run_detectors
from margvia_domain import DetectorDecision

EXPECTED_ORDER = [
    "inventory_risk",
    "conversion_drop",
    "margin_floor",
    "campaign_underperforming",
    "bundle_opportunity",
    "overstock",
    "checkout_friction",
]

EXPECTED_SIGNAL_TYPES = {
    "inventory_risk": "inventory_plan_at_risk",
    "conversion_drop": "conversion_drop_detected",
    "margin_floor": "margin_floor_at_risk",
    "campaign_underperforming": "campaign_underperforming",
    "bundle_opportunity": "bundle_opportunity_detected",
    "overstock": "overstock_risk_detected",
    "checkout_friction": "checkout_friction_detected",
}


def test_registry_contains_all_seven_in_prd_order():
    assert list(REGISTRY) == EXPECTED_ORDER
    for name, detector in REGISTRY.items():
        assert isinstance(detector, Detector)
        assert detector.name == name
        assert detector.signal_type == EXPECTED_SIGNAL_TYPES[name]


def test_run_detectors_always_yields_a_detector_run(make_snapshot, make_ctx, now):
    # Quiet snapshot: nothing triggers, yet all seven runs are produced (PRD 13.3).
    outcomes = run_detectors(make_ctx(make_snapshot()))
    assert len(outcomes) == 7
    assert [o.detector_run.detector_name for o in outcomes] == [
        EXPECTED_SIGNAL_TYPES[name] for name in EXPECTED_ORDER
    ]
    for outcome in outcomes:
        run = outcome.detector_run
        assert outcome.signal is None
        assert run.decision in (
            DetectorDecision.NO_MATERIAL_CHANGE,
            DetectorDecision.SUPPRESSED,
        )
        # Causal envelope on every run.
        assert run.detector_run_id.startswith("detector_")
        assert run.correlation_id == "corr_000000000001"
        assert run.root_trigger_id == "evt_000000000001"
        assert run.input_event_ids == ["evt_000000000001"]
        assert run.input_state_version == 827
        assert run.causation_ref is not None
        assert run.causation_ref.artifact_type == "event"
        assert run.evaluated_at == now
        assert run.store_id == "demo_store"
        assert run.goal_id == "goal_001"


def test_run_detectors_emits_signal_only_for_triggered(make_snapshot, make_ctx):
    sku = "sku_shampoo_500"
    snapshot = make_snapshot(
        sku_velocity={sku: {"adjusted_daily_forecast": 10.0}},
        stock={sku: {"on_hand": 22, "reserved": 2, "available": 20, "safety_stock": 5}},
    )
    outcomes = run_detectors(make_ctx(snapshot, sku_prices={sku: 18.0}))
    by_name = dict(zip(EXPECTED_ORDER, outcomes, strict=True))
    inventory = by_name["inventory_risk"]
    assert inventory.detector_run.decision is DetectorDecision.TRIGGERED
    assert inventory.signal is not None
    for name, outcome in by_name.items():
        if name == "inventory_risk":
            continue
        assert outcome.signal is None, f"{name} should not emit a signal on this snapshot"
