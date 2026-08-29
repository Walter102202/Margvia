"""ShopifyClient contract tests against an httpx.MockTransport (no network)."""

import json

import httpx
import pytest
from margvia_platform.shopify.client import API_VERSION, ShopifyApiError, ShopifyClient, is_mutation

DOMAIN = "margvia-dev.myshopify.com"
TOKEN = "shpat_test_token"


def make_client(handler, **kwargs) -> ShopifyClient:
    transport = httpx.MockTransport(handler)
    return ShopifyClient(
        DOMAIN,
        TOKEN,
        client=httpx.AsyncClient(transport=transport),
        **kwargs,
    )


async def test_graphql_sends_token_and_versioned_endpoint():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["token"] = request.headers.get("X-Shopify-Access-Token")
        return httpx.Response(200, json={"data": {"ok": True}})

    client = make_client(handler)
    data = await client.graphql("query { shop { name } }")
    assert data == {"ok": True}
    assert seen["url"] == f"https://{DOMAIN}/admin/api/{API_VERSION}/graphql.json"
    assert seen["token"] == TOKEN


async def test_http_error_raises():
    client = make_client(lambda request: httpx.Response(401, text="unauthorized"))
    with pytest.raises(ShopifyApiError, match="HTTP 401"):
        await client.graphql("query { shop { name } }")


async def test_graphql_errors_raise():
    client = make_client(
        lambda request: httpx.Response(200, json={"errors": [{"message": "boom"}]})
    )
    with pytest.raises(ShopifyApiError, match="GraphQL errors"):
        await client.graphql("query { shop { name } }")


async def test_variants_page_is_paginated_and_location_specific():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.update(body)
        return httpx.Response(
            200,
            json={
                "data": {
                    "productVariants": {
                        "pageInfo": {"hasNextPage": True, "endCursor": "cursor-2"},
                        "nodes": [],
                    }
                }
            },
        )

    client = make_client(handler)
    page = await client.get_variants_page("cursor-1", "gid://shopify/Location/42")

    assert page["pageInfo"]["endCursor"] == "cursor-2"
    assert seen["variables"] == {
        "cursor": "cursor-1",
        "locationId": "gid://shopify/Location/42",
    }
    assert "productVariants(first: 100" in seen["query"]
    assert "inventoryLevel(locationId: $locationId)" in seen["query"]
    assert "updatedAt" in seen["query"]


async def test_graphql_retries_429_and_5xx_with_retry_after():
    attempts = 0
    sleeps = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0.25"})
        if attempts == 2:
            return httpx.Response(503)
        return httpx.Response(200, json={"data": {"ok": True}})

    client = make_client(handler, sleep=fake_sleep, max_attempts=3)
    assert await client.graphql("query { shop { name } }") == {"ok": True}
    assert attempts == 3
    assert sleeps == [0.25, 0.0]


async def test_graphql_retries_transient_transport_errors():
    attempts = 0
    sleeps = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ConnectError("temporary network failure", request=request)
        return httpx.Response(200, json={"data": {"ok": True}})

    client = make_client(handler, sleep=fake_sleep, max_attempts=3)
    assert await client.graphql("query { shop { name } }") == {"ok": True}
    assert attempts == 2
    assert sleeps == [1.0]


async def test_graphql_surfaces_transport_error_after_retry_budget():
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ConnectTimeout("still unavailable", request=request)

    client = make_client(handler, max_attempts=3)
    with pytest.raises(ShopifyApiError, match="transport error after 3 attempts"):
        await client.graphql("query { shop { name } }")
    assert attempts == 3


async def test_graphql_does_not_retry_permanent_http_error_or_leak_token():
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(401, text=f"echoed {TOKEN}")

    client = make_client(handler, max_attempts=3)
    with pytest.raises(ShopifyApiError) as caught:
        await client.graphql("query { shop { name } }")

    assert attempts == 1
    assert "HTTP 401" in str(caught.value)
    assert TOKEN not in str(caught.value)


async def test_update_variant_price_surfaces_user_errors():
    payload = {
        "data": {
            "productVariantsBulkUpdate": {
                "productVariants": [],
                "userErrors": [{"field": ["variants"], "message": "invalid price"}],
            }
        }
    }
    client = make_client(lambda request: httpx.Response(200, json=payload))
    with pytest.raises(ShopifyApiError, match="invalid price"):
        await client.update_variant_price("gid://shopify/Product/1", "gid://shopify/Variant/2", "10")


async def test_update_variant_price_always_sends_compare_at_key():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["variables"] = json.loads(request.content)["variables"]
        return httpx.Response(
            200,
            json={"data": {"productVariantsBulkUpdate": {"productVariants": [], "userErrors": []}}},
        )

    client = make_client(handler)
    await client.update_variant_price("gid://shopify/Product/1", "gid://shopify/Variant/2", "10")
    variant = seen["variables"]["variants"][0]
    # The key must be present with null so a previous strikethrough price is cleared.
    assert "compareAtPrice" in variant and variant["compareAtPrice"] is None


async def test_graphql_does_not_retry_a_lost_reply():
    """A ReadTimeout may mean Shopify applied the mutation and the answer was lost;
    re-POSTing it could apply a create twice, so it fails at once."""
    attempts = 0
    sleeps = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        # The transport's own wording may echo the request; the error must not.
        raise httpx.ReadTimeout(f"reply lost after sending {TOKEN}", request=request)

    client = make_client(handler, sleep=fake_sleep, max_attempts=5)
    with pytest.raises(ShopifyApiError, match="not retried") as caught:
        await client.graphql("mutation { x }")
    assert attempts == 1
    assert sleeps == []
    assert isinstance(caught.value.__cause__, httpx.ReadTimeout)
    assert TOKEN not in str(caught.value)


async def test_graphql_does_not_retry_a_broken_reply_either():
    """A connection that drops mid-response is the same ambiguity as a lost reply:
    the request may have reached the store, so for a mutation no transport error
    other than one raised before any byte left the client is re-sent."""
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.RemoteProtocolError("peer closed connection", request=request)

    client = make_client(handler, max_attempts=5)
    with pytest.raises(ShopifyApiError, match="RemoteProtocolError; not retried"):
        await client.graphql("mutation { x }")
    assert attempts == 1


async def test_graphql_retries_a_read_after_a_lost_reply():
    """A repeated query changes nothing in the store, so a slow page of the
    catalog sync or the history import is re-read instead of aborting the run."""
    attempts = 0
    sleeps = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout("slow page", request=request)
        return httpx.Response(200, json={"data": {"ok": True}})

    client = make_client(handler, sleep=fake_sleep, max_attempts=3)
    assert await client.graphql("query { products(first: 50) { nodes { id } } }") == {"ok": True}
    assert attempts == 2
    assert sleeps == [1.0]


async def test_graphql_retries_a_mutation_the_pool_never_sent():
    """A connection never acquired from the pool carried no bytes to the store:
    re-sending the mutation cannot apply it twice."""
    attempts = 0
    sleeps = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.PoolTimeout("no connection free", request=request)
        return httpx.Response(200, json={"data": {"ok": True}})

    client = make_client(handler, sleep=fake_sleep, max_attempts=3)
    assert await client.graphql("mutation { x }") == {"ok": True}
    assert attempts == 2
    assert sleeps == [1.0]


def test_is_mutation_reads_the_first_keyword_of_the_document():
    assert is_mutation("mutation M($id: ID!) { x(id: $id) { id } }")
    assert is_mutation("\n    mutation { x }")
    assert not is_mutation("query { shop { id } }")
    assert not is_mutation("{ shop { id } }")
