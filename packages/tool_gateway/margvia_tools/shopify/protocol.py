"""The only thing this package needs from a Shopify connection: one GraphQL call.

Declared structurally so ``margvia_tools`` never imports
``margvia_platform.shopify``. That import discipline is enforced by
``packages/platform/tests/test_no_shopify_imports.py``: with the flags off the
adapter must not land in ``sys.modules``, and the Tool Gateway is loaded in
every mode. :class:`margvia_platform.shopify.client.ShopifyClient` satisfies
this protocol without either side knowing about the other.
"""

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class ShopifyGraphQL(Protocol):
    """A transport that posts one Admin GraphQL document and returns ``data``."""

    async def graphql(
        self, query: str, variables: dict[str, Any] | None = None
    ) -> dict[str, Any]: ...
