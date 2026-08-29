"""Outbound Shopify: the operations a decision becomes in the real store."""

from .operations import OPERATIONS, REQUIRED_SCOPES, ShopifyOperation, ShopifyWriteError
from .protocol import ShopifyGraphQL
from .writer import Receipt, ShopifyIdentityError, ShopifyLink, ShopifyWriter

__all__ = [
    "OPERATIONS",
    "REQUIRED_SCOPES",
    "Receipt",
    "ShopifyGraphQL",
    "ShopifyIdentityError",
    "ShopifyLink",
    "ShopifyOperation",
    "ShopifyWriteError",
    "ShopifyWriter",
]
