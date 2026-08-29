"""Thin async client for the Shopify Admin GraphQL API.

Part of the flag-gated real-store mode (docs/shopify-connection.md), a
documented deviation from the PRD's production-integration non-goals. The
client is deliberately dumb: it speaks GraphQL and returns parsed payloads;
mapping to Margvia documents happens in the services that use it.

Only constructed when ``Settings.shopify_enabled`` is on — keep every import
of this module local to the call site.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

API_VERSION = "2026-07"
AsyncSleep = Callable[[float], Awaitable[None]]


class ShopifyApiError(RuntimeError):
    """Raised when the Admin API answers with HTTP or GraphQL errors."""


_VARIANTS_PAGE_QUERY = """
query VariantsPage($cursor: String, $locationId: ID!) {
  productVariants(first: 100, after: $cursor) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id
      sku
      price
      compareAtPrice
      product { id title status productType }
      inventoryItem {
        id
        unitCost { amount }
        inventoryLevel(locationId: $locationId) {
          updatedAt
          quantities(names: ["available"]) { name quantity }
        }
      }
    }
  }
}
"""

_VARIANT_PRICE_MUTATION = """
mutation VariantPrice($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
  productVariantsBulkUpdate(productId: $productId, variants: $variants) {
    productVariants { id price compareAtPrice }
    userErrors { field message }
  }
}
"""

_COLLECTION_ADD_MUTATION = """
mutation CollectionAdd($id: ID!, $productIds: [ID!]!) {
  collectionAddProducts(id: $id, productIds: $productIds) {
    collection { id }
    userErrors { field message }
  }
}
"""

_COLLECTION_REORDER_MUTATION = """
mutation CollectionReorder($id: ID!, $moves: [MoveInput!]!) {
  collectionReorderProducts(id: $id, moves: $moves) {
    job { id }
    userErrors { field message }
  }
}
"""


#: Transport errors raised before any byte reached the store: the connection
#: was refused, timed out, or was never acquired from the pool. Re-sending after
#: one of these cannot apply a mutation twice.
_NEVER_LEFT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def is_mutation(query: str) -> bool:
    """Whether a GraphQL document writes: it opens with the ``mutation`` keyword.

    A document that opens with ``query`` or a bare selection set only reads,
    and a read repeated after a lost reply changes nothing in the store.
    """
    return query.lstrip().startswith("mutation")


class ShopifyClient:
    """Minimal Admin GraphQL wrapper for the operations Margvia mirrors."""

    def __init__(
        self,
        shop_domain: str,
        admin_token: str,
        *,
        client: httpx.AsyncClient | None = None,
        max_attempts: int = 5,
        sleep: AsyncSleep = asyncio.sleep,
    ) -> None:
        self._endpoint = f"https://{shop_domain}/admin/api/{API_VERSION}/graphql.json"
        self._headers = {
            "X-Shopify-Access-Token": admin_token,
            "Content-Type": "application/json",
        }
        self._client = client or httpx.AsyncClient(timeout=20.0)
        self._max_attempts = max(1, max_attempts)
        self._sleep = sleep

    async def aclose(self) -> None:
        await self._client.aclose()

    async def graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        """POST one query or mutation and return its ``data``.

        Re-sent on a 429 / 5xx answer, and on a transport error when re-sending
        cannot apply anything twice: a request that provably never left the
        client (no connection was made or acquired), or a read — a repeated
        query changes nothing in the store. A mutation may create a discount,
        a transfer or a campaign, and a lost reply looks exactly like a
        transport failure — re-POSTing it could apply the create twice, so
        for a mutation every other transport error surfaces at once and the
        caller's own idempotency (lookup-before-create, ``remoteId``, absolute
        sets) decides what the next attempt does.
        """
        response: httpx.Response | None = None
        for attempt in range(self._max_attempts):
            try:
                response = await self._client.post(
                    self._endpoint,
                    headers=self._headers,
                    json={"query": query, "variables": variables or {}},
                )
            except httpx.TransportError as exc:
                if not (isinstance(exc, _NEVER_LEFT) or not is_mutation(query)):
                    # A lost reply to a mutation, and Shopify may already have
                    # applied it: re-sending a create could duplicate it. Only
                    # the exception's type is quoted: it is the fact the caller
                    # acts on, and it keeps the merchant-facing reason free of
                    # whatever wording the transport layer chose.
                    raise ShopifyApiError(
                        f"Admin API transport error: {type(exc).__name__}; not retried "
                        "because the request may have reached the store"
                    ) from exc
                if attempt + 1 == self._max_attempts:
                    raise ShopifyApiError(
                        f"Admin API transport error after {self._max_attempts} attempts"
                    ) from exc
                await self._sleep(min(2.0**attempt, 4.0))
                continue
            retryable = response.status_code == 429 or response.status_code >= 500
            if response.status_code == 200 or not retryable or attempt + 1 == self._max_attempts:
                break
            try:
                delay = max(0.0, float(response.headers.get("Retry-After", "0")))
            except ValueError:
                delay = 0.0
            await self._sleep(delay)

        assert response is not None
        if response.status_code != 200:
            raise ShopifyApiError(f"Admin API HTTP {response.status_code}")
        body = response.json()
        if body.get("errors"):
            raise ShopifyApiError(f"Admin API GraphQL errors: {body['errors']}")
        return body["data"]

    @staticmethod
    def _raise_on_user_errors(payload: dict[str, Any], operation: str) -> None:
        errors = payload.get("userErrors") or []
        if errors:
            raise ShopifyApiError(f"{operation} userErrors: {errors}")

    async def get_variants_page(
        self, cursor: str | None, location_id: str
    ) -> dict[str, Any]:
        """Return one location-specific, cursor-paginated variant page."""
        data = await self.graphql(
            _VARIANTS_PAGE_QUERY,
            {"cursor": cursor, "locationId": location_id},
        )
        return data["productVariants"]

    async def update_variant_price(
        self,
        product_gid: str,
        variant_gid: str,
        price: str,
        compare_at_price: str | None = None,
    ) -> dict[str, Any]:
        """Set a variant's price (and optional compare-at strikethrough price)."""
        variant: dict[str, Any] = {"id": variant_gid, "price": price}
        # compareAtPrice is cleared explicitly with null, so always send the key.
        variant["compareAtPrice"] = compare_at_price
        data = await self.graphql(
            _VARIANT_PRICE_MUTATION, {"productId": product_gid, "variants": [variant]}
        )
        payload = data["productVariantsBulkUpdate"]
        self._raise_on_user_errors(payload, "productVariantsBulkUpdate")
        return payload

    async def collection_add_products(
        self, collection_gid: str, product_gids: list[str]
    ) -> dict[str, Any]:
        data = await self.graphql(
            _COLLECTION_ADD_MUTATION, {"id": collection_gid, "productIds": product_gids}
        )
        payload = data["collectionAddProducts"]
        self._raise_on_user_errors(payload, "collectionAddProducts")
        return payload

    async def collection_reorder(
        self, collection_gid: str, moves: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Reorder a manual collection; ``moves`` items are {id, newPosition} inputs."""
        data = await self.graphql(
            _COLLECTION_REORDER_MUTATION, {"id": collection_gid, "moves": moves}
        )
        payload = data["collectionReorderProducts"]
        self._raise_on_user_errors(payload, "collectionReorderProducts")
        return payload
