"""Scenario definitions: engine-loader validity, full replay through the real
ingestion path, and trigger arithmetic (build plan Task 4.1).

The replay tests run every committed scenario through the actual
:class:`margvia_commerce.domain.scenario_engine.ScenarioEngine` against the real
seed, so every timeline endpoint and payload is validated by the same strict
models the commerce API uses (PRD 23 core rule: raw events only).
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta

import pytest
from margvia_commerce.domain.event_service import EventService
from margvia_commerce.domain.scenario_engine import ScenarioDefinition, ScenarioEngine
from margvia_detectors import DetectorConfig
from margvia_forecasting import (
    confidence,
    forecast_daily_demand,
    lift,
    stockout_probability,
    support,
)

from .conftest import (
    ANCHOR,
    GOAL_TEXT,
    SCENARIO_IDS,
    SCENARIOS_DIR,
    load_scenario_file,
    load_seed_file,
)
from .test_seed_data import _affinity_counts

sys.path.insert(0, str(SCENARIOS_DIR))
from intraday import CLOSE_HOUR, OPEN_HOUR, compile_definition  # noqa: E402

EXPECTED_SIGNAL_BY_SCENARIO = {
    "inventory_risk": "inventory_plan_at_risk",
    "conversion_drop": "conversion_drop_detected",
    "margin_risk": "margin_floor_at_risk",
    "campaign_failure": "campaign_underperforming",
    "bundle_opportunity": "bundle_opportunity_detected",
    "overstock": "overstock_risk_detected",
    "checkout_friction": "checkout_friction_detected",
}

SUPPORTED_EVENT_ENDPOINT_PREFIXES = (
    "/v1/orders",
    "/v1/inventory/adjustments",
    "/v1/inventory/inbound",
    "/v1/sessions",
    "/v1/checkouts",
    "/v1/products/",  # /v1/products/{product_id}/cost
    "/v1/campaigns/",  # /v1/campaigns/{campaign_id}/metrics
)
ARRIVAL_ENDPOINTS = {"/v1/orders", "/v1/sessions", "/v1/checkouts"}


@pytest.fixture
def engine(platform) -> ScenarioEngine:
    return ScenarioEngine(
        platform, EventService(platform, "test"), "test", base_dir=SCENARIOS_DIR
    )


# --- loader validity ---------------------------------------------------------------------------


def test_engine_lists_exactly_the_eight_scenarios(engine):
    listed = engine.list_scenarios()
    assert [scenario["scenario_id"] for scenario in listed] == SCENARIO_IDS


@pytest.mark.parametrize("scenario_id", SCENARIO_IDS)
def test_scenario_parses_via_engine_loader(engine, scenario_id):
    definition = engine.load_scenario(scenario_id)
    assert definition.scenario_id == scenario_id
    assert definition.title
    assert definition.description
    assert definition.goal_text == GOAL_TEXT  # the PRD section 1 sentence
    assert definition.time_scale > 1.0
    assert definition.timeline
    assert definition.expected

    offsets = [entry.offset_seconds for entry in definition.timeline]
    assert offsets == sorted(offsets), "timeline must be ordered by virtual offset"
    for entry in definition.timeline:
        if entry.kind == "event":
            assert entry.endpoint is not None
            assert entry.endpoint.startswith(SUPPORTED_EVENT_ENDPOINT_PREFIXES), entry.endpoint


@pytest.mark.parametrize("scenario_id", SCENARIO_IDS)
def test_scenario_events_span_the_trading_day(scenario_id):
    """Each day's events are spread 08:00-02:00 UTC (scenarios/intraday.py), so the
    console shows a trading day instead of a burst in the first hour after reset.
    Offsets count from the day's opening (the engine anchors day N at 08:00), so
    the whole trading day lies inside one business day: 0 <= offset < 18h."""
    definition = load_scenario_file(scenario_id)
    by_day: dict[int, list[float]] = {}
    for entry in definition["timeline"]:
        if entry["kind"] == "event":
            by_day.setdefault(entry.get("day", 0), []).append(entry.get("at_offset_s", 0))
    assert by_day
    for day, offsets in by_day.items():
        assert min(offsets) >= 0, (scenario_id, day, "before opening")
        assert max(offsets) < (CLOSE_HOUR - OPEN_HOUR) * 3600, (scenario_id, day, "after 02:00")
        if len(offsets) >= 20:
            assert max(offsets) - min(offsets) >= 12 * 3600, (scenario_id, day, "too dense")
    # Re-stamping is idempotent: the committed file IS the script's output.
    assert compile_definition(definition) == definition


@pytest.mark.parametrize("scenario_id", SCENARIO_IDS)
def test_every_committed_commerce_flow_names_a_valid_arrival_profile(scenario_id):
    definition = load_scenario_file(scenario_id)
    profiles = definition.get("arrival_profiles") or {}
    for entry in definition["timeline"]:
        if entry.get("endpoint") not in ARRIVAL_ENDPOINTS:
            assert entry.get("arrival_profile") is None
            continue
        profile_id = entry.get("arrival_profile")
        assert profile_id in profiles, (scenario_id, entry.get("endpoint"), profile_id)
        assert profiles[profile_id]["day"] == entry.get("day", 0)


def _profiled_definition(
    *,
    endpoint: str = "/v1/orders",
    entry_day: int = 0,
    profile_day: int = 0,
    profile_id: str = "morning-orders",
) -> dict:
    return {
        "scenario_id": "profiled",
        "title": "Profiled flow",
        "arrival_profiles": {
            "morning-orders": {
                "day": profile_day,
                "start_offset_s": 8 * 3600,
                "end_offset_s": 10 * 3600,
                "hourly_rates": [1.0, 2.0],
            }
        },
        "timeline": [
            {
                "kind": "event",
                "day": entry_day,
                "at_offset_s": 0,
                "endpoint": endpoint,
                "arrival_profile": profile_id,
                "payload": {"order_id": "ord_1", "items": []},
            },
            {
                "kind": "event",
                "day": entry_day,
                "at_offset_s": 1,
                "endpoint": endpoint,
                "arrival_profile": profile_id,
                "payload": {"order_id": "ord_2", "items": []},
            },
        ],
        "time_scale": 300,
        "expected": {},
    }


def test_arrival_profile_compiler_moves_only_named_flow_events():
    definition = _profiled_definition()
    definition["timeline"].append(
        {
            "kind": "event",
            "day": 0,
            "at_offset_s": 20 * 3600,
            "endpoint": "/v1/inventory/adjustments",
            "payload": {"sku": "SKU-1", "delta": -1},
        }
    )

    compiled = compile_definition(definition)
    flow_offsets = [entry["at_offset_s"] for entry in compiled["timeline"][:2]]

    assert flow_offsets == sorted(flow_offsets)
    # The profile window is 08:00-10:00 as a time of day; compiled offsets count from opening.
    assert all(0 <= offset < 2 * 3600 for offset in flow_offsets)
    assert compiled["timeline"][2]["at_offset_s"] == 20 * 3600


@pytest.mark.parametrize(
    "definition",
    [
        _profiled_definition(profile_id="missing"),
        _profiled_definition(entry_day=1),
        _profiled_definition(endpoint="/v1/inventory/adjustments"),
    ],
)
def test_arrival_profile_schema_rejects_invalid_references(definition):
    with pytest.raises(ValueError):
        ScenarioDefinition.model_validate(definition)


@pytest.mark.parametrize("scenario_id", sorted(EXPECTED_SIGNAL_BY_SCENARIO))
def test_individual_scenarios_declare_expected_signal(scenario_id):
    definition = load_scenario_file(scenario_id)
    expected = definition["expected"]
    assert expected["signal_type"] == EXPECTED_SIGNAL_BY_SCENARIO[scenario_id]
    assert expected["min_signals"] >= 1
    assert expected["min_actions"] >= 1
    assert expected["incident_opened"] is True
    assert expected["trigger"]["threshold"] is not None
    # Raw events only (PRD 23): 90-second budget in accelerated mode.
    total_virtual = max(
        entry.get("day", 0) * 86_400 + entry.get("at_offset_s", 0)
        for entry in definition["timeline"]
    )
    assert total_virtual / definition["time_scale"] < 90


# --- full replay through the real engine + seed -------------------------------------------------


@pytest.mark.parametrize("scenario_id", SCENARIO_IDS)
async def test_scenario_replays_through_engine_without_errors(engine, platform, scenario_id):
    run = await engine.reset(scenario_id)
    assert run["status"] == "ready"
    assert run["seed_counts"]["products"] == 12

    # Injection mechanics only — no goal is activated, so playback opts into the
    # goal-less override (every detector suppresses; e2e covers the full pipeline).
    for _ in range(int(run["total_entries"])):
        run = await engine.step(scenario_id, allow_without_goal=True)

    assert run["status"] == "completed"
    assert run["errors"] == [], run["errors"]
    assert run["injected_events"], "every scenario must inject at least one raw event"

    # Every injected raw event is in the immutable log and was published on the bus.
    for event_id in run["injected_events"]:
        assert await platform.store.get("events", event_id) is not None
    published_types = {attrs["event_type"] for _, _, attrs in platform.bus.published}
    assert "goal.daily_review_due" in published_types  # advance_day entries


async def test_weekly_autopilot_advances_seven_days(engine):
    run = await engine.reset("weekly_autopilot")
    for _ in range(int(run["total_entries"])):
        run = await engine.step("weekly_autopilot", allow_without_goal=True)
    assert run["status"] == "completed"
    assert run["errors"] == []
    assert run["virtual_day"] == 7


# --- inventory_risk trigger arithmetic (asserted with margvia_forecasting) ----------------------


def _seed_sku_window_units(sku: str) -> tuple[int, int]:
    """(last-7d units, same-weekday units over the previous 60 days) at the anchor."""
    recent = weekday = 0
    weekday_dates = {
        ANCHOR.date() - timedelta(days=offset)
        for offset in range(1, 61)
        if (ANCHOR.date() - timedelta(days=offset)).weekday() == ANCHOR.date().weekday()
    }
    for order in load_seed_file("orders_60d.json"):
        occurred = datetime.fromisoformat(order["occurred_at"])
        for item in order["items"]:
            if item["sku"] != sku:
                continue
            if ANCHOR - timedelta(days=7) < occurred <= ANCHOR:
                recent += item["quantity"]
            if occurred.date() in weekday_dates:
                weekday += item["quantity"]
    return recent, weekday


def test_inventory_risk_scenario_crosses_the_stockout_trigger():
    """Recompute the PRD 14.1 stockout-probability inputs from the committed seed plus
    the scenario's injected events, exactly as documented in the timeline notes."""
    sku = "HAIR-OIL-100"
    definition = load_scenario_file("inventory_risk")
    events = [entry for entry in definition["timeline"] if entry["kind"] == "event"]

    burst_units = sum(
        item["quantity"]
        for entry in events
        if entry["endpoint"] == "/v1/orders"
        for item in entry["payload"]["items"]
        if item["sku"] == sku
    )
    shrinkage = -sum(
        entry["payload"]["delta"]
        for entry in events
        if entry["endpoint"] == "/v1/inventory/adjustments" and entry["payload"]["sku"] == sku
    )
    assert burst_units > 0 and shrinkage > 0

    inventory = {doc["sku"]: doc for doc in load_seed_file("inventory.json")}[sku]
    available = inventory["on_hand"] - inventory["reserved"] - burst_units - shrinkage
    assert available > inventory["safety_stock"], "stock left, yet probabilistically doomed"

    recent_units, weekday_units = _seed_sku_window_units(sku)
    adjusted = forecast_daily_demand(
        (recent_units + burst_units) / 7.0, weekday_units / 8.0
    )

    config = DetectorConfig.model_validate(load_seed_file("detector_config.json"))
    cfg = config.inventory_risk
    probability = stockout_probability(
        [adjusted] * cfg.default_horizon_days,
        available,
        inventory["safety_stock"],
        seed=cfg.monte_carlo_seed,
        draws=cfg.monte_carlo_draws,
    )
    assert probability > cfg.activate_stockout_probability, probability
    assert probability > 0.75  # comfortably past the 0.65 gate, not just grazing it
    assert probability < 1.0  # a probabilistic risk, not an already-empty shelf

    # The scenario's expected block documents the same deterministic value.
    assert definition["expected"]["trigger"]["expected_observed"] == round(probability, 4)

    # Materiality (PRD 13.2): unmet forecast demand valued at the product price.
    price = next(
        doc["price"] for doc in load_seed_file("products.json") if doc["sku"] == sku
    )
    sellable = available - inventory["safety_stock"]
    impact = max(adjusted * cfg.default_horizon_days - sellable, 0.0) * price
    assert impact >= config.materiality.min_impact_usd


# --- bundle_opportunity burst arithmetic --------------------------------------------------------


def test_bundle_scenario_burst_makes_the_pair_material_and_dominant():
    sku_a, sku_b = "HAIR-SHAMPOO-250", "HAIR-CONDITIONER-250"
    definition = load_scenario_file("bundle_opportunity")
    burst_orders = [
        entry
        for entry in definition["timeline"]
        if entry["kind"] == "event" and entry["endpoint"] == "/v1/orders"
    ]
    n_burst = len(burst_orders)
    burst_units_a = sum(
        item["quantity"]
        for entry in burst_orders
        for item in entry["payload"]["items"]
        if item["sku"] == sku_a
    )
    for entry in burst_orders:  # every burst order contains the pair
        skus = {item["sku"] for item in entry["payload"]["items"]}
        assert skus == {sku_a, sku_b}

    orders_with, orders_with_both, total = _affinity_counts()
    both = orders_with_both[tuple(sorted((sku_a, sku_b)))] + n_burst
    with_a = orders_with[sku_a] + n_burst
    with_b = orders_with[sku_b] + n_burst
    new_total = total + n_burst

    pair_support = support(both, new_total)
    pair_confidence = confidence(both, with_a)
    b_share = with_b / new_total
    pair_lift = lift(pair_confidence, b_share)
    assert pair_support >= 0.05
    assert pair_confidence >= 0.20
    assert pair_lift >= 1.5

    # Post-burst impact clears the $100 materiality gate (PRD 13.2).
    recent_units, weekday_units = _seed_sku_window_units(sku_a)
    adjusted = forecast_daily_demand(
        (recent_units + burst_units_a) / 7.0, weekday_units / 8.0
    )
    prices = {doc["sku"]: doc["price"] for doc in load_seed_file("products.json")}
    discount = DetectorConfig().bundle_opportunity.feasible_discount_pct
    impact = (
        adjusted * 7.0 * max(pair_confidence - b_share, 0.0) * prices[sku_b] * (1.0 - discount)
    )
    assert impact >= 100.0, impact

    # The burst pair must own the highest lift, or the detector would pick the other
    # documented pair (whose seed-level impact is below materiality) and suppress.
    other_a, other_b = "SKIN-CLEANSER-150", "SKIN-TONER-200"
    other_both = orders_with_both[tuple(sorted((other_a, other_b)))]
    other_conf = confidence(other_both, orders_with[other_a])
    other_lift = lift(other_conf, orders_with[other_b] / new_total)
    assert pair_lift > other_lift


# --- weekly_autopilot structure -----------------------------------------------------------------


def test_weekly_autopilot_structure():
    definition = load_scenario_file("weekly_autopilot")
    timeline = definition["timeline"]

    advance_days = [entry for entry in timeline if entry["kind"] == "advance_day"]
    assert len(advance_days) == 7  # seven daily strategic reviews

    material_changes = [
        entry
        for entry in timeline
        if entry.get("note", "") and "MATERIAL CHANGE" in entry["note"]
    ]
    assert len(material_changes) >= 4

    # The campaign turns unprofitable: cumulative spend exceeds attributable revenue,
    # so incremental profit (revenue x margin - spend, margin < 1) is negative for
    # any gross margin - the replan driver (PRD 14.4).
    campaign_updates = [
        entry
        for entry in timeline
        if entry["kind"] == "event" and entry["endpoint"].startswith("/v1/campaigns/")
        and "spend" in entry["payload"]
        and "attributable_revenue" in entry["payload"]
    ]
    assert any(
        entry["payload"]["spend"] > entry["payload"]["attributable_revenue"]
        for entry in campaign_updates
    )
    # Spend stays inside the goal's $300 marketing budget (seed history: $75).
    max_scenario_spend = max(entry["payload"]["spend"] for entry in campaign_updates)
    assert 75.0 + max_scenario_spend <= 300.0

    # The conversion-harming change: a >= 100-session low-conversion burst inside one
    # virtual day (the PRD 14.2 sample gate), followed the next day by a sustained
    # harmful window that forces the verification-based rollback.
    sessions_by_day: dict[int, list[dict]] = {}
    for entry in timeline:
        if entry["kind"] == "event" and entry["endpoint"] == "/v1/sessions":
            sessions_by_day.setdefault(entry.get("day", 0), []).append(entry["payload"])
    harmful_days = []
    for day, payloads in sessions_by_day.items():
        if len(payloads) >= 50:
            converted = sum(1 for payload in payloads if payload.get("converted"))
            if converted / len(payloads) < 0.10:
                harmful_days.append((day, len(payloads)))
    assert any(count >= 100 for _, count in harmful_days), harmful_days
    assert len(harmful_days) >= 2, "harm must persist so verification forces a rollback"

    expected = definition["expected"]
    assert expected["advance_days"] == 7
    assert expected["material_changes_min"] >= 3
    assert expected["replans_min"] >= 1
    assert expected["rollbacks_min"] >= 1
    assert expected["final"]["minimum_gross_margin_pct"] == 0.30
    assert expected["final"]["maximum_marketing_spend"] == 300.0
    assert set(expected["signals_expected"]) >= {
        "inventory_plan_at_risk",
        "campaign_underperforming",
        "conversion_drop_detected",
        "bundle_opportunity_detected",
    }
    observer_kinds = {
        entry.get("action_observer", {}).get("kind")
        for entry in timeline
        if entry.get("action_observer")
    }
    assert observer_kinds == {"promotion_purchase", "campaign_metrics"}
