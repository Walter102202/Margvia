"""Commerce entities for the sandbox storefront (PRD sections 4, 20).

These entities back the seeded demo store (12 products, 3 categories, 60 days of
history). Monetary values are USD floats for the demo; model-cost accounting uses
``Decimal`` separately (see :mod:`margvia_domain.summaries`).
"""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field

from ._base import DomainModel


class Product(DomainModel):
    """Sellable SKU with cost, price and elasticity parameters (PRD section 4)."""

    product_id: str
    store_id: str
    sku: str
    name: str
    category: str
    unit_cost: float = Field(ge=0)
    price: float = Field(gt=0)
    discount_pct: float = Field(default=0.0, ge=0, lt=1)
    elasticity: float = Field(lt=0, description="Price elasticity of demand; always negative.")
    active: bool = True
    schema_version: int = 1


class InboundLot(DomainModel):
    """Confirmed inbound inventory arriving at a future date (PRD section 11)."""

    eta: date
    quantity: int = Field(ge=0)


class InventoryItem(DomainModel):
    """Per-SKU stock position; ``available = on_hand - reserved`` (PRD section 11)."""

    sku: str
    store_id: str
    on_hand: int = Field(ge=0)
    reserved: int = Field(default=0, ge=0)
    safety_stock: int = Field(default=0, ge=0)
    inbound: list[InboundLot] = Field(default_factory=list)
    stocked_at: datetime | None = None
    schema_version: int = 1

    @property
    def available(self) -> int:
        """Available inventory per PRD section 11 (``on_hand - reserved``)."""
        return self.on_hand - self.reserved


class OrderItem(DomainModel):
    """One order line. ``item_discount`` is an absolute USD amount per line (PRD section 11)."""

    sku: str
    quantity: int = Field(ge=1)
    unit_price: float = Field(ge=0)
    unit_cost: float = Field(ge=0)
    item_discount: float = Field(default=0.0, ge=0)


class Order(DomainModel):
    order_id: str
    store_id: str
    session_id: str | None = None
    campaign_id: str | None = None
    items: list[OrderItem] = Field(min_length=1)
    occurred_at: datetime
    status: Literal["created", "cancelled"] = "created"
    schema_version: int = 1


class WebSession(DomainModel):
    session_id: str
    store_id: str
    started_at: datetime
    completed_at: datetime | None = None
    viewed_product_ids: list[str] = Field(default_factory=list)
    cart_updates: int = Field(default=0, ge=0)
    converted: bool = False
    order_id: str | None = None
    segment_id: str | None = None
    schema_version: int = 1


class Checkout(DomainModel):
    checkout_id: str
    store_id: str
    session_id: str | None = None
    started_at: datetime
    status: Literal["started", "completed", "abandoned"] = "started"
    completed_at: datetime | None = None
    abandon_reason: str | None = None
    order_id: str | None = None
    cart_value: float = Field(default=0.0, ge=0)
    schema_version: int = 1


class Campaign(DomainModel):
    """Sandbox marketing campaign (simulated activation only, PRD section 8)."""

    campaign_id: str
    store_id: str
    name: str
    segment_id: str
    status: Literal["draft", "active", "paused", "ended"] = "draft"
    budget: float = Field(ge=0)
    spend: float = Field(default=0.0, ge=0)
    attributable_revenue: float = Field(default=0.0, ge=0)
    recipients: int = Field(default=0, ge=0)
    conversions: int = Field(default=0, ge=0)
    started_at: datetime | None = None
    paused_at: datetime | None = None
    offer: dict[str, Any] = Field(default_factory=dict)
    schema_version: int = 1


class Bundle(DomainModel):
    bundle_id: str
    store_id: str
    name: str
    product_skus: list[str] = Field(min_length=2)
    bundle_price: float = Field(gt=0)
    status: Literal["active", "paused"] = "active"
    created_at: datetime | None = None
    schema_version: int = 1


class CustomerSegment(DomainModel):
    """Predefined customer segment; campaigns require an allowlisted segment (PRD section 17)."""

    segment_id: str
    store_id: str
    name: str
    description: str = ""
    size: int = Field(default=0, ge=0)
    allowlisted: bool = True
    schema_version: int = 1


class StorefrontConfig(DomainModel):
    """Storefront layout and checkout configuration mutated by tools (PRD sections 17, 22.5)."""

    store_id: str
    product_order: list[str] = Field(default_factory=list)
    featured_product_id: str | None = None
    featured_bundle_ids: list[str] = Field(default_factory=list)
    free_shipping_threshold: float | None = None
    checkout_message: str = ""
    checkout_message_template_id: str | None = None
    schema_version: int = 1
