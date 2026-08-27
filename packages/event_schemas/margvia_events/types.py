"""Raw event type registry (PRD §12.2).

`EventType` is the closed set of raw event types the platform accepts.
Any other string is rejected at validation time by `RawEvent`.
"""

from typing import Literal, get_args

EventType = Literal[
    "goal.activated",
    "goal.amended",
    "goal.daily_review_due",
    "goal.horizon_ended",
    "order.created",
    "order.cancelled",
    "inventory.adjusted",
    "inventory.inbound_confirmed",
    "product.cost_changed",
    "product.price_changed",
    "storefront.layout_changed",
    "session.completed",
    "product.viewed",
    "cart.updated",
    "checkout.started",
    "checkout.completed",
    "checkout.abandoned",
    "campaign.started",
    "campaign.metrics_updated",
    "campaign.paused",
    "action.executed",
    "action.verification_due",
]
"""Closed set of raw event types, verbatim from PRD §12.2."""

EVENT_TYPES: frozenset[str] = frozenset(get_args(EventType))
"""Runtime set of every valid event type string."""
