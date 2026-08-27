"""Pure business-time inventory projection and simulated stock consumption."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from .entities import InboundLot, InventoryItem

InventoryAuthority = Literal["simulated", "shopify"]


class InsufficientInventoryError(ValueError):
    """A requested consumption exceeds projected shopper availability."""

    def __init__(self, *, available: int, requested: int) -> None:
        super().__init__(f"requested {requested} units with {available} available")
        self.available = available
        self.requested = requested


@dataclass(frozen=True, slots=True)
class InventoryProjection:
    """Inventory interpreted at one business instant without mutating storage."""

    effective_on_hand: int
    reserved: int
    available: int
    safety_stock: int
    matured_inbound_units: int
    matured_inbound: tuple[InboundLot, ...]
    future_inbound: tuple[InboundLot, ...]


def _business_date(as_of: date | datetime) -> date:
    return as_of.date() if isinstance(as_of, datetime) else as_of


def project_inventory(
    item: InventoryItem,
    as_of: date | datetime,
    *,
    authority: InventoryAuthority = "simulated",
) -> InventoryProjection:
    """Project sellable stock, crediting matured inbound only in simulated mode."""
    business_date = _business_date(as_of)
    matured = tuple(lot for lot in item.inbound if lot.eta <= business_date)
    future = tuple(lot for lot in item.inbound if lot.eta > business_date)
    matured_units = sum(lot.quantity for lot in matured)
    credited_inbound = matured_units if authority == "simulated" else 0
    effective_on_hand = item.on_hand + credited_inbound
    return InventoryProjection(
        effective_on_hand=effective_on_hand,
        reserved=item.reserved,
        available=max(effective_on_hand - item.reserved, 0),
        safety_stock=item.safety_stock,
        matured_inbound_units=matured_units,
        matured_inbound=matured,
        future_inbound=future,
    )


def consume_inventory(
    item: InventoryItem,
    *,
    quantity: int,
    as_of: date | datetime,
) -> InventoryItem:
    """Consume simulated availability without materializing matured inbound lots."""
    if quantity < 0:
        raise ValueError("quantity must be non-negative")
    projection = project_inventory(item, as_of)
    if quantity > projection.available:
        raise InsufficientInventoryError(
            available=projection.available,
            requested=quantity,
        )
    if quantity == 0:
        return item.model_copy(deep=True)

    on_hand = item.on_hand
    from_on_hand = min(quantity, max(on_hand - item.reserved, 0))
    on_hand -= from_on_hand
    remaining = quantity - from_on_hand

    business_date = _business_date(as_of)
    inbound: list[InboundLot] = []
    for lot in item.inbound:
        lot_quantity = lot.quantity
        if remaining and lot.eta <= business_date:
            consumed = min(remaining, lot_quantity)
            lot_quantity -= consumed
            remaining -= consumed
        inbound.append(lot.model_copy(update={"quantity": lot_quantity}))

    return item.model_copy(update={"on_hand": on_hand, "inbound": inbound})


def apply_inventory_delta(
    item: InventoryItem,
    *,
    delta: int,
    as_of: date | datetime,
) -> InventoryItem:
    """Apply a simulated delta while preserving reserved and inbound audit fields."""
    if delta >= 0:
        return item.model_copy(update={"on_hand": item.on_hand + delta})
    available = project_inventory(item, as_of).available
    return consume_inventory(item, quantity=min(-delta, available), as_of=as_of)
