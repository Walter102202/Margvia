"""Re-point every Shopify webhook subscription at a fresh tunnel URL.

trycloudflare quick tunnels are ephemeral: every stack restart needs a new
tunnel and this re-point, or Shopify keeps delivering to a dead URL
(skill `shopify-real-store`).

    uv run python -m gauntlet.repoint https://<fresh>.trycloudflare.com
"""

from __future__ import annotations

import asyncio
import sys

from ._api import ShopifyAdmin, load_settings

LIST_QUERY = "{ webhookSubscriptions(first: 20) { nodes { id topic } } }"
UPDATE_MUTATION = """
mutation Repoint($id: ID!, $sub: WebhookSubscriptionInput!) {
  webhookSubscriptionUpdate(id: $id, webhookSubscription: $sub) {
    userErrors { field message }
  }
}
"""


async def repoint(base_url: str) -> int:
    callback = f"{base_url.rstrip('/')}/v1/shopify/webhooks"
    admin = ShopifyAdmin(load_settings())
    failures = 0
    try:
        data = await admin._client.graphql(LIST_QUERY)
        for node in data["webhookSubscriptions"]["nodes"]:
            result = await admin._client.graphql(
                UPDATE_MUTATION, {"id": node["id"], "sub": {"callbackUrl": callback}}
            )
            errors = result["webhookSubscriptionUpdate"]["userErrors"]
            print(node["topic"], "->", "OK" if not errors else errors)
            failures += bool(errors)
    finally:
        await admin.aclose()
    return failures


def main() -> None:
    if len(sys.argv) != 2 or not sys.argv[1].startswith("https://"):
        sys.exit(f"usage: {__doc__.strip().splitlines()[-1].strip()}")
    sys.exit(asyncio.run(repoint(sys.argv[1])))


if __name__ == "__main__":
    main()
