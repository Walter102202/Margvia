"""Importing the past, which is not the same as mutating the present.

``require_simulated_store`` refuses simulated commerce writes while Shopify is
authoritative, and it is right to: a simulated purchase would book revenue the
shop never took and move stock the shop owns. Historical import is the other
thing. Every detector in Margvia compares now against a baseline — velocity,
conversion, days of supply, margin — so a store connected this morning has no
baseline at all and the agent is blind until weeks of traffic accumulate.

So a real merchant's first minute should look like this: connect the store,
import the last N days of its own real orders, and the agent is immediately
operating on that merchant's actual history. That is what
:meth:`ShopifyHistoryImport.import_orders` does, reading paid orders straight
from the Admin API.

What Shopify does not expose is sessions: visit-level traffic lives in the
analytics product, not the Admin API, so the conversion baseline cannot be
imported the same way. Real-store mode fills it from checkout webhooks going
forward, and the batch route exists for the one caller that legitimately needs
to state history directly — the certification suite building a known-shaped
past to test detectors against.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from margvia_platform.ports import Platform

from .event_service import CheckoutIn, EventService, OrderIn, OrderItemIn, SessionIn

#: One page of orders per request; Shopify's cost-based limiter makes larger
#: pages slower overall, not faster.
PAGE_SIZE = 50

ORDERS_QUERY = """
query MargviaOrderHistory($query: String!, $first: Int!, $after: String) {
  orders(first: $first, after: $after, query: $query, sortKey: CREATED_AT) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id
      name
      createdAt
      displayFinancialStatus
      currentTotalPriceSet { shopMoney { amount } }
      lineItems(first: 50) {
        nodes {
          quantity
          sku
          variant { id sku }
          discountedTotalSet { shopMoney { amount } }
          originalUnitPriceSet { shopMoney { amount } }
        }
      }
    }
  }
}
"""


@dataclass
class ImportCounts:
    orders: int = 0
    skipped_unpaid: int = 0
    skipped_unlinked: int = 0
    line_items: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "orders": self.orders,
            "skipped_unpaid": self.skipped_unpaid,
            "skipped_unlinked": self.skipped_unlinked,
            "line_items": self.line_items,
        }


class ShopifyHistoryImport:
    """Reads a store's own past out of Shopify and into Margvia's baselines."""

    def __init__(self, platform: Platform, events: EventService) -> None:
        self._platform = platform
        self._settings = platform.settings
        self._clock = platform.clock
        self._events = events

    async def import_orders(self, client: Any, *, days: int) -> dict[str, int]:
        """Ingest the store's paid orders from the last ``days`` days.

        Inventory is NOT moved: these orders already happened, and the stock
        they consumed is already absent from the quantity the catalog sync read
        out of Shopify. Replaying their effect would subtract it twice.
        """
        since = (self._clock.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        query = f"created_at:>={since} financial_status:paid"
        counts = ImportCounts()
        cursor: str | None = None
        while True:
            data = await client.graphql(
                ORDERS_QUERY, {"query": query, "first": PAGE_SIZE, "after": cursor}
            )
            page = data.get("orders") or {}
            for node in page.get("nodes") or []:
                await self._ingest_one(node, counts)
            info = page.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                break
            cursor = info.get("endCursor")
        return counts.as_dict()

    async def _ingest_one(self, node: dict[str, Any], counts: ImportCounts) -> None:
        if str(node.get("displayFinancialStatus") or "").upper() != "PAID":
            counts.skipped_unpaid += 1
            return
        items: list[OrderItemIn] = []
        for line in (node.get("lineItems") or {}).get("nodes") or []:
            sku = str(line.get("sku") or (line.get("variant") or {}).get("sku") or "").strip()
            if not sku:
                # A line Margvia cannot attribute to a SKU would distort the
                # order's margin, so the whole order is skipped rather than
                # partially imported.
                counts.skipped_unlinked += 1
                return
            quantity = int(line.get("quantity") or 0)
            unit_price = float(
                ((line.get("originalUnitPriceSet") or {}).get("shopMoney") or {}).get("amount")
                or 0.0
            )
            discounted = float(
                ((line.get("discountedTotalSet") or {}).get("shopMoney") or {}).get("amount")
                or 0.0
            )
            gross = unit_price * quantity
            items.append(
                OrderItemIn(
                    sku=sku,
                    quantity=quantity,
                    unit_price=unit_price,
                    item_discount=round(max(gross - discounted, 0.0), 2),
                )
            )
        if not items:
            counts.skipped_unlinked += 1
            return
        numeric = str(node.get("id") or "").rsplit("/", 1)[-1]
        await self._events.ingest_order(
            OrderIn(
                event_id=f"evt_shop_history_{numeric}",
                occurred_at=str(node.get("createdAt") or ""),
                source="shopify_history",
                order_id=f"ord_shop_{numeric}",
                status="created",
                items=items,
            ),
            adjust_inventory=False,
        )
        counts.orders += 1
        counts.line_items += len(items)


class HistoryBatchImport:
    """Accepts stated history for the facts Shopify has no API for."""

    def __init__(self, events: EventService) -> None:
        self._events = events

    async def ingest(
        self,
        *,
        orders: list[OrderIn],
        sessions: list[SessionIn],
        checkouts: list[CheckoutIn],
    ) -> dict[str, int]:
        counts = {"orders": 0, "sessions": 0, "checkouts": 0}
        for order in orders:
            await self._events.ingest_order(order, adjust_inventory=False)
            counts["orders"] += 1
        for session in sessions:
            await self._events.ingest_session(session)
            counts["sessions"] += 1
        for checkout in checkouts:
            await self._events.ingest_checkout(checkout)
            counts["checkouts"] += 1
        return counts
