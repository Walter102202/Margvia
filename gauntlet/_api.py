"""Clients for the gauntlet: Margvia's public API, the Shopify Admin API and
a signed-webhook forge (for stimuli Shopify offers no API for).

Everything reads the same ``MARGVIA_*`` environment (.env) as the stack, so
the gauntlet and the services under test can never disagree about the store.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time
from typing import Any

import httpx
from margvia_platform.settings import Settings
from margvia_platform.shopify.client import ShopifyClient


class GauntletError(RuntimeError):
    pass


def load_settings() -> Settings:
    settings = Settings()
    if not settings.shopify_enabled:
        raise GauntletError("real-store mode is off: set the MARGVIA_SHOPIFY_* variables in .env")
    return settings


class MargviaApi:
    """The public + internal surface the gauntlet drives and observes."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._base = settings.commerce_api_url
        # Real-model backends take tens of seconds per agent stage; generous
        # read timeout, short connect so a dead stack still fails fast.
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=5.0))
        self._internal = {"X-Margvia-Internal": settings.internal_token}

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _post(self, path: str, payload: dict | None = None, *, internal: bool = False) -> dict:
        response = await self._client.post(
            f"{self._base}{path}", json=payload, headers=self._internal if internal else None
        )
        if response.status_code >= 400:
            raise GauntletError(f"POST {path} -> {response.status_code}: {response.text[:200]}")
        return response.json()

    async def _get(self, path: str) -> Any:
        response = await self._client.get(f"{self._base}{path}")
        response.raise_for_status()
        return response.json()

    # -- world building -----------------------------------------------------

    async def reset_seed(self) -> dict:
        return await self._post("/v1/scenarios/weekly_autopilot/reset")

    async def bootstrap_configuration(self) -> dict:
        """Load the settings Shopify does not hold (storefront, segments, thresholds)."""
        return await self._post("/internal/history/bootstrap-configuration", internal=True)

    async def import_history(self, batch: dict) -> dict:
        """State past commerce in one call — the past, never the present."""
        return await self._post("/internal/history/import", batch, internal=True)

    async def import_shopify_orders(self, days: int = 60) -> dict:
        return await self._post(
            f"/internal/history/import-shopify-orders?days={days}", internal=True
        )

    async def sync_catalog(self) -> dict:
        return await self._post("/internal/shopify/sync-catalog", internal=True)

    async def activate_goal(self, source_text: str) -> str:
        """Compile, persist and activate the goal, replacing whatever is live.

        Only one goal may be active (PRD 10.1), so re-preparing a world that
        already has one has to cancel it first — otherwise every prepare after
        the first fails on activation and leaves the run half-built.
        """
        current = await self.current_goal()
        active_id = str(current.get("goal_id") or "")
        if active_id and str(current.get("status") or "") == "active":
            await self._post(f"/v1/goals/{active_id}/cancel")
        compiled = await self._post("/v1/goals/compile", {"source_text": source_text})
        created = await self._post("/v1/goals", compiled)
        await self._post(f"/v1/goals/{created['goal_id']}/activate")
        return created["goal_id"]

    async def post_order(self, payload: dict) -> dict:
        return await self._post("/v1/orders", payload)

    async def post_session(self, payload: dict) -> dict:
        return await self._post("/v1/sessions", payload)

    async def post_checkout(self, payload: dict) -> dict:
        return await self._post("/v1/checkouts", payload)

    # -- observation --------------------------------------------------------

    async def execute_tool(self, tool: str, payload: dict) -> dict:
        """Run one gateway tool call through the internal route (PRD 17)."""
        return await self._post(f"/internal/actions/{tool}", payload, internal=True)

    async def rollback(self, action_id: str, *, requested_by: str = "gauntlet") -> dict:
        return await self._post(
            "/internal/actions/rollback",
            {"action_id": action_id, "requested_by": requested_by},
            internal=True,
        )

    async def current_goal(self) -> dict:
        """The active goal, or an empty dict when the store has none yet."""
        response = await self._client.get(f"{self._base}/v1/goals/current")
        if response.status_code == 404:
            return {}
        response.raise_for_status()
        data = response.json()
        goal = data.get("goal", data) if isinstance(data, dict) else {}
        return goal or {}

    async def incidents(self) -> list[dict]:
        data = await self._get("/v1/incidents")
        return data if isinstance(data, list) else data.get("incidents", [])

    async def decisions(self) -> list[dict]:
        data = await self._get("/v1/decisions")
        return data if isinstance(data, list) else data.get("decisions", [])

    async def incident_trace(self, incident_id: str) -> dict:
        return await self._get(f"/v1/incidents/{incident_id}/trace")

    async def detector_runs(self, limit: int = 200) -> list[dict]:
        data = await self._get(f"/v1/detector-runs?limit={limit}")
        return data if isinstance(data, list) else data.get("detector_runs", data.get("items", []))

    async def dashboard(self) -> dict:
        return await self._get("/v1/dashboard")

    async def storefront(self) -> dict:
        return await self._get("/v1/storefront")

    async def goal_costs(self, goal_id: str) -> dict:
        return await self._get(f"/v1/goals/{goal_id}/costs")

    async def poll(
        self,
        predicate,
        *,
        timeout_s: float = 120.0,
        interval_s: float = 3.0,
        label: str = "condition",
    ):
        """Await ``predicate()`` (async, returns falsy/value) until it holds."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            value = await predicate()
            if value:
                return value
            await asyncio.sleep(interval_s)
        return None


class ShopifyAdmin:
    """Admin GraphQL operations the gauntlet uses to stimulate the REAL store."""

    def __init__(self, settings: Settings) -> None:
        assert settings.shopify_shop_domain and settings.shopify_admin_token
        self._client = ShopifyClient(
            settings.shopify_shop_domain,
            settings.shopify_admin_token,
            max_attempts=5,
        )
        self._settings = settings
        self.location_gid = settings.shopify_location_id or ""

    async def aclose(self) -> None:
        await self._client.aclose()

    async def graphql(self, query: str, variables: dict | None = None) -> dict:
        return await self._client.graphql(query, variables)

    async def granted_scopes(self) -> set[str]:
        data = await self.graphql("{ currentAppInstallation { accessScopes { handle } } }")
        return {s["handle"] for s in data["currentAppInstallation"]["accessScopes"]}

    async def product_set(self, product: dict) -> dict:
        """Create/update one product with variants via productSet (synchronous)."""
        data = await self.graphql(
            """
            mutation Set($input: ProductSetInput!) {
              productSet(input: $input, synchronous: true) {
                product { id variants(first: 10) { nodes { id sku inventoryItem { id } } } }
                userErrors { field message }
              }
            }
            """,
            {"input": product},
        )
        payload = data["productSet"]
        if payload["userErrors"]:
            raise GauntletError(f"productSet: {payload['userErrors']}")
        return payload["product"]

    async def archive_product(self, product_gid: str) -> None:
        data = await self.graphql(
            """
            mutation Archive($product: ProductUpdateInput!) {
              productUpdate(product: $product) { userErrors { field message } }
            }
            """,
            {"product": {"id": product_gid, "status": "ARCHIVED"}},
        )
        errors = data["productUpdate"]["userErrors"]
        if errors:
            raise GauntletError(f"productUpdate(archive): {errors}")

    async def list_products(self, first: int = 50) -> list[dict]:
        data = await self.graphql(
            """
            query List($first: Int!) {
              products(first: $first) {
                nodes { id title status
                  variants(first: 10) { nodes { id sku inventoryItem { id } } } }
              }
            }
            """,
            {"first": first},
        )
        return data["products"]["nodes"]

    async def restore_variant(
        self, sku: str, *, price: str, cost: str, active: bool = True
    ) -> dict[str, str]:
        """Return one catalog row to its declared price, cost and status.

        The agent changes the store, which is the point — so a world rebuild
        that only restored stock would start every later demo from whatever the
        last run happened to leave behind. Returns what actually moved.
        """
        data = await self.graphql(
            """
            query Row($query: String!) {
              productVariants(first: 1, query: $query) {
                nodes {
                  id price compareAtPrice
                  product { id status }
                  inventoryItem { id unitCost { amount } }
                }
              }
            }
            """,
            {"query": f"sku:{sku}"},
        )
        nodes = data["productVariants"]["nodes"]
        if not nodes:
            raise GauntletError(f"cannot restore {sku}: not in the store")
        variant = nodes[0]
        moved: dict[str, str] = {}
        current_cost = ((variant.get("inventoryItem") or {}).get("unitCost") or {}).get("amount")
        if (
            variant["price"] != price
            or variant["compareAtPrice"] is not None
            or (current_cost is not None and float(current_cost) != float(cost))
        ):
            result = await self.graphql(
                """
                mutation Restore($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
                  productVariantsBulkUpdate(productId: $productId, variants: $variants) {
                    userErrors { field message }
                  }
                }
                """,
                {
                    "productId": variant["product"]["id"],
                    "variants": [
                        {
                            "id": variant["id"],
                            "price": price,
                            "compareAtPrice": None,
                            "inventoryItem": {"cost": cost},
                        }
                    ],
                },
            )
            errors = result["productVariantsBulkUpdate"]["userErrors"]
            if errors:
                raise GauntletError(f"restore {sku}: {errors}")
            moved["price"] = f"{variant['price']} -> {price}"
        wanted = "ACTIVE" if active else "DRAFT"
        if variant["product"]["status"] != wanted:
            result = await self.graphql(
                """
                mutation Status($product: ProductUpdateInput!) {
                  productUpdate(product: $product) { userErrors { field message } }
                }
                """,
                {"product": {"id": variant["product"]["id"], "status": wanted}},
            )
            errors = result["productUpdate"]["userErrors"]
            if errors:
                raise GauntletError(f"restore status {sku}: {errors}")
            moved["status"] = f"{variant['product']['status']} -> {wanted}"
        return moved

    async def create_paid_order(self, lines: list[dict], total: str, currency: str = "USD") -> str:
        """A REAL paid order: Shopify emits orders/create + inventory webhooks itself.

        ``lines``: [{"variantId": gid, "quantity": n}]. Requires write_orders.
        """
        data = await self.graphql(
            """
            mutation Create($order: OrderCreateOrderInput!, $options: OrderCreateOptionsInput) {
              orderCreate(order: $order, options: $options) {
                order { id name }
                userErrors { field message }
              }
            }
            """,
            {
                "order": {
                    "lineItems": lines,
                    "transactions": [
                        {
                            "kind": "SALE",
                            "status": "SUCCESS",
                            "gateway": "manual",
                            "amountSet": {"shopMoney": {"amount": total, "currencyCode": currency}},
                        }
                    ],
                },
                "options": {"inventoryBehaviour": "DECREMENT_OBEYING_POLICY", "sendReceipt": False},
            },
        )
        payload = data["orderCreate"]
        if payload["userErrors"]:
            raise GauntletError(f"orderCreate: {payload['userErrors']}")
        return payload["order"]["id"]

    async def create_paid_order_with_backoff(
        self, lines: list[dict], total: str, *, attempts: int = 4
    ) -> str:
        """Dev stores throttle order creation ("Too many attempts"); back off and retry."""
        delay = 20.0
        for attempt in range(attempts):
            try:
                return await self.create_paid_order(lines, total)
            except GauntletError as exc:
                if "Too many attempts" not in str(exc) or attempt == attempts - 1:
                    raise
                await asyncio.sleep(delay)
                delay *= 2

    async def cancel_order(self, order_gid: str, *, restock: bool = True) -> None:
        data = await self.graphql(
            """
            mutation Cancel($orderId: ID!, $restock: Boolean!, $refund: Boolean!, $reason: OrderCancelReason!) {
              orderCancel(orderId: $orderId, restock: $restock, refund: $refund, reason: $reason) {
                userErrors { field message }
              }
            }
            """,
            {"orderId": order_gid, "restock": restock, "refund": False, "reason": "OTHER"},
        )
        errors = data["orderCancel"]["userErrors"]
        if errors:
            raise GauntletError(f"orderCancel: {errors}")

    async def get_available(self, inventory_item_gid: str) -> int:
        data = await self.graphql(
            """
            query Avail($id: ID!, $locationId: ID!) {
              inventoryItem(id: $id) {
                inventoryLevel(locationId: $locationId) {
                  quantities(names: ["available"]) { quantity }
                }
              }
            }
            """,
            {"id": inventory_item_gid, "locationId": self.location_gid},
        )
        return int(data["inventoryItem"]["inventoryLevel"]["quantities"][0]["quantity"])

    async def set_inventory(self, inventory_item_gid: str, quantity: int) -> None:
        """Set the REAL available quantity: Shopify emits inventory_levels/update.

        2026-07 requires changeFromQuantity (the concurrency-safe compare) on
        every entry, so the current level is read first.
        """
        import uuid

        current = await self.get_available(inventory_item_gid)
        data = await self.graphql(
            """
            mutation SetQty($input: InventorySetQuantitiesInput!, $key: String!) {
              inventorySetQuantities(input: $input) @idempotent(key: $key) {
                userErrors { field message }
              }
            }
            """,
            {
                "key": str(uuid.uuid4()),
                "input": {
                    "name": "available",
                    "reason": "correction",
                    "quantities": [
                        {
                            "inventoryItemId": inventory_item_gid,
                            "locationId": self.location_gid,
                            "quantity": quantity,
                            "changeFromQuantity": current,
                        }
                    ],
                }
            },
        )
        errors = data["inventorySetQuantities"]["userErrors"]
        if errors:
            raise GauntletError(f"inventorySetQuantities: {errors}")


class WebhookForge:
    """Signed synthetic deliveries, for stimuli Shopify exposes no API for.

    The signature and shapes are exactly what Shopify sends; the report marks
    these stimuli SYNTHETIC so the certification never overclaims.
    """

    def __init__(self, settings: Settings) -> None:
        assert settings.shopify_webhook_secret and settings.shopify_shop_domain
        self._secret = settings.shopify_webhook_secret.encode()
        self._domain = settings.shopify_shop_domain
        self._url = f"{settings.commerce_api_url}/v1/shopify/webhooks"
        # dev_all runs all services in one process: while a real-model agent
        # run is in flight the loop can stall well past 15s even on localhost.
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=5.0))
        self._counter = 0

    async def aclose(self) -> None:
        await self._client.aclose()

    async def send(self, topic: str, payload: dict, *, webhook_id: str | None = None) -> httpx.Response:
        self._counter += 1
        body = json.dumps(payload).encode()
        signature = base64.b64encode(hmac.new(self._secret, body, hashlib.sha256).digest()).decode()
        headers = {
            "X-Shopify-Topic": topic,
            "X-Shopify-Shop-Domain": self._domain,
            "X-Shopify-Hmac-Sha256": signature,
            "X-Shopify-Webhook-Id": webhook_id or f"gauntlet-{self._counter}",
            "Content-Type": "application/json",
        }
        return await self._client.post(self._url, content=body, headers=headers)
