"""Business-time inventory projection and consumption contracts."""

from datetime import date

import pytest
from margvia_domain import InboundLot, InventoryItem
from margvia_domain.inventory import (
    InsufficientInventoryError,
    apply_inventory_delta,
    consume_inventory,
    project_inventory,
)


def inventory_item() -> InventoryItem:
    return InventoryItem(
        sku="HAIR-OIL-100",
        store_id="demo_store",
        on_hand=10,
        reserved=3,
        safety_stock=2,
        inbound=[
            InboundLot(eta=date(2026, 8, 22), quantity=5),
            InboundLot(eta=date(2026, 8, 30), quantity=7),
        ],
    )


def test_projection_credits_only_matured_inbound_in_simulated_mode() -> None:
    item = inventory_item()

    simulated = project_inventory(item, date(2026, 8, 23))
    shopify = project_inventory(item, date(2026, 8, 23), authority="shopify")

    assert simulated.effective_on_hand == 15
    assert simulated.available == 12
    assert simulated.matured_inbound_units == 5
    assert [lot.quantity for lot in simulated.future_inbound] == [7]
    assert shopify.effective_on_hand == 10
    assert shopify.available == 7


def test_consumption_uses_raw_stock_then_matured_lots_without_materializing() -> None:
    item = InventoryItem(
        sku="HAIR-OIL-100",
        store_id="demo_store",
        on_hand=7,
        reserved=5,
        safety_stock=4,
        inbound=[
            InboundLot(eta=date(2026, 8, 22), quantity=6),
            InboundLot(eta=date(2026, 8, 30), quantity=9),
        ],
    )

    changed = consume_inventory(item, quantity=5, as_of=date(2026, 8, 23))

    assert changed.on_hand == 5
    assert [lot.quantity for lot in changed.inbound] == [3, 9]
    assert changed.reserved == 5
    assert changed.safety_stock == 4
    assert project_inventory(changed, date(2026, 8, 23)).available == 3


def test_consumption_preserves_matured_units_covering_reservations() -> None:
    item = InventoryItem(
        sku="HAIR-OIL-100",
        store_id="demo_store",
        on_hand=2,
        reserved=5,
        inbound=[InboundLot(eta=date(2026, 8, 22), quantity=10)],
    )

    changed = consume_inventory(item, quantity=4, as_of=date(2026, 8, 23))

    assert changed.on_hand == 2
    assert [lot.quantity for lot in changed.inbound] == [6]
    assert project_inventory(changed, date(2026, 8, 23)).available == 3


def test_consumption_rejects_quantity_above_projected_availability() -> None:
    item = inventory_item()

    with pytest.raises(InsufficientInventoryError) as exc_info:
        consume_inventory(item, quantity=13, as_of=date(2026, 8, 23))

    assert exc_info.value.available == 12
    assert exc_info.value.requested == 13


def test_negative_adjustment_consumes_all_available_stock_without_touching_reservations() -> None:
    item = inventory_item()

    changed = apply_inventory_delta(item, delta=-20, as_of=date(2026, 8, 23))

    assert changed.on_hand == 3
    assert [lot.quantity for lot in changed.inbound] == [0, 7]
    assert project_inventory(changed, date(2026, 8, 23)).available == 0
    assert changed.reserved == 3


def test_positive_adjustment_adds_to_stored_on_hand_only() -> None:
    item = inventory_item()

    changed = apply_inventory_delta(item, delta=4, as_of=date(2026, 8, 23))

    assert changed.on_hand == 14
    assert changed.inbound == item.inbound
