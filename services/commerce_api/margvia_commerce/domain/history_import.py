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

The past is recorded, never announced. Both importers write through the same
:class:`EventService` handlers as the live routes — same documents, same causal
envelope in the immutable ``events`` log — but with ``publish=False``: nothing
reaches the live bus. The detectors read the collections (velocities from
``orders``, conversion from ``sessions`` and ``checkouts``), exactly as they do
for the seed loader's direct writes, so a published back-dated ``order.created``
would only wake the signal worker on history — detectors, incidents and agent
runs firing mid-import, against a real store, with real tool calls.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from margvia_platform.ports import Platform

from .event_service import (
    CheckoutIn,
    EventIngestError,
    EventService,
    OrderIn,
    OrderItemIn,
    SessionIn,
)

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
    """What the import did with every node it read.

    Every order is either imported or counted under the reason it was not:
    ``already_imported`` (the log already holds it — a retry or a wider window
    replays it and the ingest deduplicates it, so ``orders`` states what this
    run added, not what Shopify answered), ``skipped_unpaid`` (not ``PAID``),
    ``skipped_unlinked`` (a line without a SKU, or a SKU the synced catalog
    does not hold — a product archived since the sale) or
    ``skipped_malformed`` (a node Margvia cannot read: no id, no
    ``createdAt``, a quantity that is not a positive integer). A skip never
    aborts the page.
    """

    orders: int = 0
    already_imported: int = 0
    skipped_unpaid: int = 0
    skipped_unlinked: int = 0
    skipped_malformed: int = 0
    line_items: int = 0

    def as_dict(self) -> dict[str, int]:
        return {
            "orders": self.orders,
            "already_imported": self.already_imported,
            "skipped_unpaid": self.skipped_unpaid,
            "skipped_unlinked": self.skipped_unlinked,
            "skipped_malformed": self.skipped_malformed,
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
            # The catalog sync's guard: a page that claims more without a
            # cursor to follow (or with the one just used) would be requested
            # again until the process dies.
            next_cursor = info.get("endCursor")
            if not next_cursor or next_cursor == cursor:
                raise ValueError("Shopify orders page has an invalid endCursor")
            cursor = str(next_cursor)
        return counts.as_dict()

    async def _ingest_one(self, node: dict[str, Any], counts: ImportCounts) -> None:
        if str(node.get("displayFinancialStatus") or "").upper() != "PAID":
            counts.skipped_unpaid += 1
            return
        try:
            order = self._order_in(node)
        except ValueError:  # pydantic's ValidationError included
            counts.skipped_malformed += 1
            return
        if order is None:
            counts.skipped_unlinked += 1
            return
        try:
            result = await self._events.ingest_order(
                order, adjust_inventory=False, publish=False
            )
        except EventIngestError:
            # The only ingest refusal a well-formed created order can meet: a
            # SKU the synced catalog does not hold (a product archived since
            # the sale), which cannot be priced at cost. Unlinked, like a line
            # without a SKU — not a 422 that aborts the whole import.
            counts.skipped_unlinked += 1
            return
        if result.get("deduplicated"):
            counts.already_imported += 1
            return
        counts.orders += 1
        counts.line_items += len(order.items)

    @staticmethod
    def _order_in(node: dict[str, Any]) -> OrderIn | None:
        """The order payload for a Shopify node; ``None`` when a line has no SKU.

        Raises :class:`ValueError` (pydantic's ``ValidationError`` is one) for
        a node Margvia cannot read — no id, no ``createdAt``, a quantity that
        is not a positive integer.
        """
        numeric = str(node.get("id") or "").rsplit("/", 1)[-1]
        if not numeric:
            raise ValueError("Shopify order node has no id")
        created_at = node.get("createdAt")
        if not created_at:
            # Without its instant the order would be stamped with the business
            # clock and enter the baselines as a sale made today.
            raise ValueError("Shopify order node has no createdAt")
        items: list[OrderItemIn] = []
        for line in (node.get("lineItems") or {}).get("nodes") or []:
            sku = str(line.get("sku") or (line.get("variant") or {}).get("sku") or "").strip()
            if not sku:
                # A line Margvia cannot attribute to a SKU would distort the
                # order's margin, so the whole order is skipped rather than
                # partially imported.
                return None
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
            return None
        return OrderIn(
            event_id=f"evt_shop_history_{numeric}",
            occurred_at=created_at,
            source="shopify_history",
            order_id=f"ord_shop_{numeric}",
            status="created",
            items=items,
        )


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
        # A retry posts the same batch again; the ingest deduplicates every
        # event the log already holds, and the counts state what was added.
        counts = {"orders": 0, "sessions": 0, "checkouts": 0, "already_imported": 0}

        def tally(kind: str, result: dict[str, Any]) -> None:
            counts["already_imported" if result.get("deduplicated") else kind] += 1

        for order in orders:
            tally(
                "orders",
                await self._events.ingest_order(order, adjust_inventory=False, publish=False),
            )
        for session in sessions:
            tally("sessions", await self._events.ingest_session(session, publish=False))
        for checkout in checkouts:
            tally("checkouts", await self._events.ingest_checkout(checkout, publish=False))
        return counts
