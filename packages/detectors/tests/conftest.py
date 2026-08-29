"""Shared deterministic fixtures for the detector test suite."""

from datetime import UTC, datetime
from typing import Any

import pytest
from margvia_detectors import AffinityPair, DetectorConfig, DetectorContext
from margvia_domain import (
    BusinessSnapshot,
    GoalContract,
    GoalStatus,
    Incident,
    IncidentPriority,
    IncidentStatus,
    Severity,
    new_id,
)

#: Frozen evaluation instant used across the suite (goal horizon Aug 22 -> Aug 29).
NOW = datetime(2026, 8, 25, 14, 0, tzinfo=UTC)

ALL_TOOLS = [
    "update_product_price",
    "update_product_discount",
    "create_bundle",
    "pause_bundle",
    "replace_bundle_product",
    "reorder_storefront",
    "set_featured_product",
    "create_campaign",
    "pause_campaign",
    "update_free_shipping_threshold",
    "update_checkout_message",
    "request_restock",
    "update_product_status",
    "rollback_action",
]


def _make_goal(
    *,
    status: GoalStatus = GoalStatus.ACTIVE,
    allowed_actions: list[str] | None = None,
    minimum_gross_margin_pct: float = 0.30,
    maximum_marketing_spend: float = 300.0,
) -> GoalContract:
    return GoalContract(
        goal_id="goal_001",
        store_id="demo_store",
        source_text="Maximize net revenue for 7 days with margin >= 30% and spend <= $300.",
        objective={"metric": "net_revenue", "direction": "maximize"},
        horizon={
            "start_at": datetime(2026, 8, 22, 0, 0, tzinfo=UTC),
            "end_at": datetime(2026, 8, 29, 0, 0, tzinfo=UTC),
            "timezone": "UTC",
        },
        hard_constraints={
            "minimum_gross_margin_pct": minimum_gross_margin_pct,
            "maximum_marketing_spend": maximum_marketing_spend,
        },
        risk_constraints={
            "maximum_price_change_pct_per_action": 0.15,
            "maximum_discount_pct": 0.25,
            "maximum_stockout_probability_after_action": 0.25,
            "maximum_expected_downside": 150.0,
            "minimum_plan_confidence": 0.55,
        },
        allowed_actions=allowed_actions if allowed_actions is not None else list(ALL_TOOLS),
        status=status,
    )


def _make_snapshot(**overrides: Any) -> BusinessSnapshot:
    data: dict[str, Any] = {
        "snapshot_id": "snap_000000000001",
        "store_id": "demo_store",
        "state_version": 827,
        "as_of": NOW,
        "rolling_7d_net_revenue": 4800.0,
        "rolling_7d_cogs": 3168.0,
        "rolling_7d_gross_margin_pct": 0.34,
        "projected_weekly_revenue": 5000.0,
    }
    data.update(overrides)
    return BusinessSnapshot(**data)


def _make_incident(
    *,
    signal_type: str,
    deduplication_key: str,
    severity: Severity,
    entity_ids: list[str] | None = None,
    status: IncidentStatus = IncidentStatus.OPEN,
) -> Incident:
    return Incident(
        incident_id=new_id("inc"),
        store_id="demo_store",
        goal_id="goal_001",
        signal_type=signal_type,
        severity=severity,
        status=status,
        priority=IncidentPriority.MARGIN_RISK,
        deduplication_key=deduplication_key,
        entity_ids=entity_ids or [],
        correlation_id="corr_000000000001",
        root_trigger_id="evt_000000000001",
        opened_at=NOW,
    )


def _make_ctx(
    snapshot: BusinessSnapshot,
    *,
    goal: GoalContract | None | str = "default",
    open_incidents: list[Incident] | None = None,
    cooldowns: dict[str, datetime] | None = None,
    config: DetectorConfig | None = None,
    sku_prices: dict[str, float] | None = None,
    sku_unit_costs: dict[str, float] | None = None,
    affinity_pairs: list[AffinityPair] | None = None,
    now: datetime = NOW,
    off_sale_skus: frozenset[str] | None = None,
) -> DetectorContext:
    return DetectorContext(
        store_id="demo_store",
        goal=_make_goal() if goal == "default" else goal,
        state_version=snapshot.state_version,
        snapshot=snapshot,
        open_incidents=open_incidents or [],
        cooldowns=cooldowns or {},
        input_event_ids=["evt_000000000001"],
        root_trigger_id="evt_000000000001",
        correlation_id="corr_000000000001",
        now=now,
        config=config or DetectorConfig(),
        sku_prices=sku_prices or {},
        sku_unit_costs=sku_unit_costs or {},
        affinity_pairs=affinity_pairs or [],
        off_sale_skus=off_sale_skus or frozenset(),
    )


@pytest.fixture
def make_goal():
    return _make_goal


@pytest.fixture
def make_snapshot():
    return _make_snapshot


@pytest.fixture
def make_incident():
    return _make_incident


@pytest.fixture
def make_ctx():
    return _make_ctx


@pytest.fixture
def now() -> datetime:
    return NOW
